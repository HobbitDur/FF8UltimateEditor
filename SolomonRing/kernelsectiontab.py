import os
import textwrap

from PyQt6.QtCore import Qt, pyqtSignal, QSize, QEvent
from PyQt6.QtGui import QIntValidator, QPalette
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QFormLayout, QLabel,
    QComboBox, QSpinBox, QLineEdit, QListWidget, QGroupBox, QScrollArea, QCheckBox,
    QPushButton, QToolButton, QFileDialog, QMessageBox, QDialog, QDialogButtonBox, QListWidgetItem, QSizePolicy
)

from SolomonRing.kernelentry import KernelEntry
from SolomonRing.menu_refine_reference import MenuRefineReference
from SolomonRing import attack_reads, formula_specs
from SolomonRing.formula_popup import FormulaPopup
from SolomonRing.attack_behaviour import AttackBehaviourPanel
from SolomonRing.duel_buttons_panel import DuelButtonsPanel
from SolomonRing.gf_learn_panel import GfLearnPanel
from SolomonRing.slot_array_panel import SlotArrayPanel
from SmallWidget.listsearchbar import ListSearchBar
from SmallWidget.nowheel import NoWheelComboBox, NoWheelSpinBox


# Copied field-group values, shared by every tab: (section id, group name) -> {field: value}.
# Keyed by section AND group, so a paste can only land on the same kind of data.
_GROUP_CLIPBOARD = {}


def _prettify(name: str) -> str:
    return name.replace("_", " ").strip().title()


def _wrap_tooltip(text: str, width: int = 62) -> str:
    """Word-wrap a tooltip so it grows in height, not width (Qt does not wrap
    plain-text tooltips itself). Existing line breaks are preserved; each logical
    line is wrapped to ``width`` columns."""
    lines = []
    for line in text.split("\n"):
        if len(line) <= width:
            lines.append(line)
        else:
            lines.append(textwrap.fill(line, width=width,
                                       break_long_words=False, break_on_hyphens=False))
    return "\n".join(lines)



def _number_shift(field):
    """A plain number (no lookup, not a bool) stored in the high bits of its byte, under a "mask" (e.g. 0xF0,
    the high half of a byte split in two 4-bit values): the form shows it without its low zeros (0-15, not
    0-240) and writes it back in place. KernelEntry keeps the raw masked value either way."""
    mask = field.get("mask")
    if not mask or field.get("lookup") or field.get("bool"):
        return 0
    return (mask & -mask).bit_length() - 1


def _gating_bit(field):
    """The {"field", "mask"} checkbox a field is greyed by: "enabled_unless_bit" (enabled while
    unticked) or "enabled_if_bit" (enabled while ticked), or None."""
    return field.get("enabled_unless_bit") or field.get("enabled_if_bit")

class _ContentWidthScrollArea(QScrollArea):
    """Reserve the form's natural width, leaving spare space for its preview."""

    def __init__(self):
        super().__init__()
        self._compact = False

    def set_compact(self, compact):
        self._compact = compact
        tab = self.parentWidget()
        if compact:
            self._fit_width()
        else:
            self.setMinimumWidth(0)
            self.setMaximumWidth(16777215)
            tab.setMaximumWidth(16777215)
        self.setSizePolicy(QSizePolicy.Policy.Fixed if compact else QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Expanding)
        tab.updateGeometry()

    def _fit_width(self):
        self.setFixedWidth(self.sizeHint().width())
        tab = self.parentWidget()
        if tab is not None and tab.layout() is not None:
            tab.layout().invalidate()
            tab.setMaximumWidth(tab.layout().minimumSize().width())

    def setWidget(self, widget):
        super().setWidget(widget)
        widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if self._compact and watched is self.widget() \
                and event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Show):
            self._fit_width()
        return super().eventFilter(watched, event)

    def sizeHint(self):
        hint = super().sizeHint()
        if self._compact and self.widget() is not None:
            width = self.widget().minimumSizeHint().width()
            width += 2 * self.frameWidth()
            width += self.verticalScrollBar().sizeHint().width()
            return QSize(width, hint.height())
        return hint


class _FixedWidthWrapLabel(QLabel):
    """Word-wrapped label of a fixed width that does NOT report height-for-width: one such
    widget makes its whole page height-for-width, and the main window's resizable tool scroll
    area then stretches the page to its full preferred height (a long empty scroll). The
    width being fixed, its height is simply the wrapped text's height at that width."""

    def __init__(self, width):
        super().__init__()
        self.setWordWrap(True)
        self.setFixedWidth(width)

    def hasHeightForWidth(self):
        return False

    def sizeHint(self):
        return QSize(self.width(), super().heightForWidth(self.width()))

    def minimumSizeHint(self):
        return self.sizeHint()


class KernelSectionTab(QWidget):
    """Generic list + form editor for one kernel data section, driven by JSON field defs.

    ``config`` keys:
      * ``section_id``   : kernel section id (index into ``KernelManager.section_list``)
      * ``text_labels``  : labels for the section's text offsets, e.g. ``["Name", "Description"]``
      * ``entry_names``  : optional static labels when the section has no names
      * ``fields``       : list of field defs (see ``kernel_bin_data.json`` -> ``section_fields``)
    """

    # A change made by code rather than by typing in a field (a group paste / "Apply to..."):
    # the widget listening marks the file as having unsaved edits.
    edited = pyqtSignal()
    command_type_requested = pyqtSignal()

    def __init__(self, game_data, registry, config, game_data_folder="FF8GameData", jump_callback=None,
                 add_entry_callback=None, remove_entry_callback=None, protected_count=0,
                 pool_callback=None, copy_between_entries=True, pool_tooltip=None):
        super().__init__()
        self.game_data = game_data
        self.registry = registry
        self.config = config
        self.section_id = config["section_id"]
        self.text_labels = config.get("text_labels", [])
        self.entry_names = config.get("entry_names")
        self.fields = config.get("fields", [])
        # Optional callable(section_id, label) -> switch the app to another section's tab,
        # used by fields whose value only makes sense alongside another section's data
        # (e.g. the Slot array's set-id references the Selphie limit-break sets tab).
        self._jump_callback = jump_callback
        # Optional callable() -> append a new blank entry to a "growable" section (today,
        # only Magic) and refresh this tab in place; shown as an "Add" button under the list.
        self._add_entry_callback = add_entry_callback
        # Optional callable() -> delete the selected entry of a "growable" section. Only
        # entries added beyond the vanilla count may go: everything below protected_count is
        # what the unmodded engine indexes itself, so the button greys out there.
        self._remove_entry_callback = remove_entry_callback
        self._protected_count = protected_count
        self._remove_btn = None
        self._add_btn = None
        # Sections sharing an entry budget with others (the seven ability sections share
        # one 255-id space) get a "N left" line under Add, refreshed by the owner through
        # set_pool_status(); pool_callback() -> (text, can_add) supplies it on rebuild. A
        # section with a cap of its own (battle commands, command ability data) uses the same
        # line, with pool_tooltip explaining where its limit comes from.
        self._pool_callback = pool_callback
        self._pool_tooltip = pool_tooltip
        self._pool_label = None
        # Copy / Paste / Apply to... move a field group from one entry to another, so a section
        # with a single entry (Misc, Duel Params, Slot Array) gets no such bar at all.
        self._copy_between_entries = copy_between_entries
        # Menu abilities' Refine data lives entirely outside kernel.bin (menu.fs's mngrp
        # files) - loaded on demand via a button, not part of the normal file-load flow.
        self._menu_refine_ref = None
        self._menu_refine_label = None
        self._menu_refine_button = None
        self._formula_popup = None       # single live formula preview window for this tab
        self._attack_behaviour_panel = None
        self._learn_panel = None         # G-Forces: the learn slots + learn tree
        self._slot_panel = None          # Slot Array: the sets by row and column

        self._entries = []
        self._borrowed_names = {}        # entry index -> name from another section (set_borrowed_names)
        self._borrowed_texts = {}        # entry index -> [texts] shown greyed in its text fields
        self._group_paste_buttons = {}  # group name -> its Paste button (enabled once copied)
        self._unit_hints = []            # callables refreshing the "≈ N s" hints from their spinbox
        self._visible_indices = []       # list_widget row -> self._entries index (hides reserved ids)
        self._current_index = -1
        self._text_widgets = []          # list of QLineEdit, one per text offset
        self._field_widgets = {}         # field name -> widget descriptor
        self._embed_map = {}             # flags-field name -> [dependent field defs to nest inside it]
        # "Unlock all fields": by default anything the unmodified game never reads is shown but
        # greyed out (padding, dead bytes, flags with no consumer, fields whose owning enum makes
        # them meaningless). A mod can give those a meaning, so the tool offers a global override -
        # _locked_widgets holds what the default greys, _enable_syncs the live grey/ungrey rules.
        self._unlock_all = False
        self._locked_widgets = []        # (widget, kind) frozen by the default, re-enabled on unlock
        self._enable_syncs = []          # callables re-applying the live "enabled_when" rules
        # A field with a "cronos" entry is a byte a Cronos DLL gives a meaning (e.g. RevivePercent's
        # revive %): while the Cronos box is ticked, that entry's keys (label, help, readonly, max)
        # replace the field's own. (field, label, outer widget) of each, and the widgets it unlocks.
        self._cronos_fields = []
        self._cronos_unlocked = set()    # id() of the locked widgets the Cronos box opens
        self._cronos_formula_buttons = []    # f(x) buttons of the values only a Cronos DLL reads
        self._cronos = False
        # A byte a Cronos DLL reads as other fields (HP c4 = EvaFormula's two 4-bit values): the vanilla field
        # says "hidden_with_cronos", the Cronos ones "cronos_only", and the box shows one side or the other:
        # name -> (shown with the box ticked, label, widget). A sub-box holding only Cronos fields hides with them.
        self._cronos_gated = {}
        self._cronos_only_boxes = []
        # Fields shown only on some entries - "visible_from_index" (entries a mod added) or
        # "visible_below_index" (the vanilla ones) - so one byte can read differently on
        # each: name -> (first index, end index, label, widget).
        self._index_gated = {}

        layout = QHBoxLayout(self)

        self.list_widget = QListWidget()
        self.list_widget.setFixedWidth(180)
        self.list_widget.setStyleSheet("font-size: 11pt;")
        self.list_widget.currentRowChanged.connect(self._on_row_changed)
        # Ctrl+F filter over this section's entries (the label carries the id, so "12" or a name work)
        self.search_bar = ListSearchBar(self.list_widget)
        list_col = QVBoxLayout()
        list_col.setContentsMargins(0, 0, 0, 0)
        list_col.addWidget(self.search_bar)
        list_col.addWidget(self.list_widget)
        if self.config.get("growable") and self._add_entry_callback:
            self._add_btn = add_btn = QPushButton("+ Add entry")
            add_btn.setToolTip(
                "Append a new blank entry at the end of this section (kernel.bin grows to fit - "
                "not something the original game supports without a loader patch like FFNx's "
                "kernel-relocation hook. Fill in the name/description/fields, then save as usual.")
            add_btn.clicked.connect(self._add_entry_callback)
            list_col.addWidget(add_btn)
            if self._remove_entry_callback:
                self._remove_btn = QPushButton("- Remove entry")
                self._remove_btn.setToolTip(
                    "Delete the selected entry and its name/description. Entries after it\n"
                    "shift down by one id, and anything already pointing at them follows\n"
                    "(a GF's learn list here, a save's junctioned magic and mmagic.bin for\n"
                    "spells).\n\n"
                    "Magic keeps its vanilla spells: the unmodded engine indexes those by id\n"
                    "itself, and an entry whose removal would shift the reserved GF id block\n"
                    "cannot go either. Abilities have no such fixed ids - the loader reads\n"
                    "every group boundary from the section sizes - so a vanilla ability may\n"
                    "be removed to spend its id somewhere else.")
                self._remove_btn.clicked.connect(self._remove_entry_callback)
                list_col.addWidget(self._remove_btn)
            if self._pool_callback:
                self._pool_label = _FixedWidthWrapLabel(self.list_widget.width())
                # No colour: a hardcoded grey vanishes into the dark theme's background.
                self._pool_label.setStyleSheet("font-size: 9pt;")
                self._pool_label.setToolTip(self._pool_tooltip or
                    "The seven ability sections share one id space - the engine reads\n"
                    "them as a single array - of at most 255 ids (FFNx saves learned ids\n"
                    "128+ in its own block of the save). That is the budget: spend it in\n"
                    "whichever sections you like, and free some again by removing entries\n"
                    "from another one.")
                list_col.addWidget(self._pool_label)
                self.refresh_pool_status()
        self._list_col = list_col
        layout.addLayout(list_col)

        scroll = self._form_scroll = _ContentWidthScrollArea() if config.get("compact_form") else QScrollArea()
        scroll.setWidgetResizable(True)
        self._form_host = QWidget()
        self._form_layout = QVBoxLayout(self._form_host)
        self._build_form()
        self._wire_enable_when()
        self._wire_attack_type_reads()
        self.set_cronos(getattr(self.registry, "cronos_effects", False))
        self._form_layout.addStretch()
        scroll.setWidget(self._form_host)
        layout.addWidget(scroll, 1)

        self.setEnabled(False)

    def set_render_preview_active(self, active):
        if isinstance(self._form_scroll, _ContentWidthScrollArea):
            self._form_scroll.set_compact(active)

    # --------------------------------------------------------------------- build
    def _field_tooltip(self, field):
        parts = []
        if field.get("help"):
            parts.append(field["help"])
        size = field["size"]
        offset = field["offset"]
        mask = field.get("mask")
        meta = f"Offset 0x{offset:02X} · {size} byte{'s' if size > 1 else ''}"
        if field.get("bool"):
            if mask is not None:
                meta += f" · single bit (mask 0x{mask:X} of the word at this offset)"
            else:
                meta += " · boolean (0/1 - the engine only ever checks this byte for zero/nonzero)"
        else:
            max_value = field.get("max", mask >> _number_shift(field) if mask is not None else (1 << (8 * size)) - 1)
            meta += f" · range 0–{max_value}"
            if mask is not None:
                meta += f" (mask 0x{mask:02X})"
        lookup_name = field.get("lookup")
        if lookup_name:
            lookup = self.registry.resolve(lookup_name)
            if lookup:
                kind = "flags" if lookup["type"] == "flags" else "options"
                meta += f" · {len(lookup['entries'])} {kind}"
        parts.append(meta)
        return _wrap_tooltip("\n".join(parts))

    def _build_form(self):
        # Text (name / description) editors
        if self.text_labels:
            box = QGroupBox("Text")
            box.setToolTip(_wrap_tooltip(
                "Name / description strings. Text offsets are recomputed automatically "
                "on save; use the toolbar to (un)compress all kernel text."))
            form = QFormLayout(box)
            form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
            for label in self.text_labels:
                edit = QLineEdit()
                edit.setToolTip(f"{label} string for this entry.")
                # Names are short; descriptions a bit longer, but neither needs full width.
                edit.setFixedWidth(200 if label == "Name" else 280 if self.config.get("compact_form") else 380)
                self._text_widgets.append(edit)
                form.addRow(QLabel(label), edit)
            self._form_layout.addWidget(box)

        # Group fields by their optional "group" key, preserving order of appearance.
        groups = []
        group_map = {}
        for field in self.fields:
            gname = field.get("group", "Data")
            if gname not in group_map:
                group_map[gname] = []
                groups.append(gname)
            group_map[gname].append(field)

        for gname in groups:
            box = QGroupBox(gname)
            box.setProperty("group_name", gname)
            vbox = QVBoxLayout(box)
            vbox.setSpacing(4)
            if self._copy_between_entries:
                self._add_group_copy_bar(vbox, gname, group_map[gname])

            # A field can opt into a named nested sub-box via "subgroup"; those fields (and
            # any button/panel their fields trigger) render inside that inner QGroupBox
            # instead of the main group flow. Order of first appearance is preserved.
            sub_order = []
            sub_map = {}
            main_fields = []
            for field in group_map[gname]:
                sg = field.get("subgroup")
                if sg:
                    if sg not in sub_map:
                        sub_map[sg] = []
                        sub_order.append(sg)
                    sub_map[sg].append(field)
                else:
                    main_fields.append(field)

            self._render_field_block(vbox, main_fields)
            for sg in sub_order:
                sub_box = QGroupBox(sg)
                sub_vbox = QVBoxLayout(sub_box)
                sub_vbox.setSpacing(4)
                # Inside a subgroup, lead with the combos (e.g. a "Refine table" selector
                # reads better above the offset spinboxes that pick rows within it).
                self._render_field_block(sub_vbox, sub_map[sg], combos_first=True)
                vbox.addWidget(sub_box)
                if all(f.get("cronos_only") for f in sub_map[sg]):
                    self._cronos_only_boxes.append(sub_box)

            self._form_layout.addWidget(box)

    # ── Copy a whole field group between entries ─────────────────────────

    def _group_field_names(self, fields):
        """The fields of a group that copying carries: every editable one (read-only padding
        and unused bytes stay as each entry has them)."""
        return [f["name"] for f in fields
                if not f.get("readonly") and f["name"] in self._field_widgets]

    def _add_group_copy_bar(self, vbox, gname, fields):
        """Copy / Paste / Apply to... for this group: several entries often share the same
        values (spells with the same junction stats), so the whole group moves in one go."""
        # Top-left of the group, right under its title - the first thing seen, above the values.
        bar = QHBoxLayout()
        copy_btn = QToolButton()
        copy_btn.setText("Copy")
        copy_btn.setToolTip(_wrap_tooltip(
            f"Copy every value of \"{gname}\" of this entry, to paste it on another entry."))
        paste_btn = QToolButton()
        paste_btn.setText("Paste")
        paste_btn.setToolTip(_wrap_tooltip(
            f"Replace every value of \"{gname}\" of this entry with the copied ones."))
        apply_btn = QToolButton()
        apply_btn.setText("Apply to…")
        apply_btn.setToolTip(_wrap_tooltip(
            f"Give several entries at once the \"{gname}\" values of this entry: tick them in "
            "the list (searchable) and apply. Faster than copy/paste for a family of entries "
            "that share the same values."))
        # The widgets of the group only exist once rendered below, so the names are resolved
        # when a button is clicked.
        copy_btn.clicked.connect(lambda _=False: self.copy_group(gname, fields))
        paste_btn.clicked.connect(lambda _=False: self.paste_group(gname))
        apply_btn.clicked.connect(lambda _=False: self._apply_group_dialog(gname, fields))
        paste_btn.setEnabled((self.section_id, gname) in _GROUP_CLIPBOARD)
        self._group_paste_buttons[gname] = paste_btn
        for button in (copy_btn, paste_btn, apply_btn):
            bar.addWidget(button)
        bar.addStretch(1)
        vbox.addLayout(bar)

    def _current_entry(self):
        index = self.current_entry_index()
        return None if index is None else self._entries[index]

    def copy_group(self, gname, fields):
        """Remember the group's values of the shown entry (form edits included)."""
        entry = self._current_entry()
        if entry is None:
            return
        self.commit()
        _GROUP_CLIPBOARD[(self.section_id, gname)] = {
            name: entry.get(name) for name in self._group_field_names(fields)}
        self._group_paste_buttons[gname].setEnabled(True)

    def paste_group(self, gname):
        """Put the copied values of the group on the shown entry."""
        values = _GROUP_CLIPBOARD.get((self.section_id, gname))
        if values is None or self._current_entry() is None:
            return
        self.commit()
        self.apply_group_values(values, [self.current_entry_index()])

    def apply_group_values(self, values, entry_indices):
        """Write `values` ({field: value}) on those entries, refresh the shown one and signal
        the edit. Returns how many entries were written."""
        entry_indices = [index for index in entry_indices if not self.entry_disabled(index)]
        for index in entry_indices:
            for name, value in values.items():
                self._entries[index].set(name, value)
        if self._current_index >= 0:
            self._load_entry(self._current_index)
        if entry_indices:
            self.edited.emit()
        return len(entry_indices)

    def _apply_group_dialog(self, gname, fields):
        entry = self._current_entry()
        if entry is None:
            return
        self.commit()
        source_index = self.current_entry_index()
        values = {name: entry.get(name) for name in self._group_field_names(fields)}
        targets = self._pick_entries(
            f"Apply \"{gname}\" to…",
            f"Give the ticked entries the {len(values)} \"{gname}\" values of "
            f"{self._entry_label(source_index, entry)}.", exclude=source_index)
        if targets is None:
            return
        count = self.apply_group_values(values, targets)
        QMessageBox.information(self, f"Apply \"{gname}\"",
                                f"\"{gname}\" applied to {count} entr{'y' if count == 1 else 'ies'}.")

    def _pick_entries(self, title, text, exclude=None):
        """A searchable, checkable list of this section's entries. Returns the ticked entry
        indices, or None when cancelled."""
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        layout = QVBoxLayout(dialog)
        label = QLabel(text)
        label.setWordWrap(True)
        layout.addWidget(label)
        entry_list = QListWidget()
        for index in self._visible_indices:
            if index == exclude or self.entry_disabled(index):
                continue
            item = QListWidgetItem(self._entry_label(index, self._entries[index]))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, index)
            entry_list.addItem(item)
        search = ListSearchBar(entry_list)
        layout.addWidget(search)
        layout.addWidget(entry_list, 1)
        tick_row = QHBoxLayout()
        for caption, state in (("Tick shown", Qt.CheckState.Checked),
                               ("Untick all", Qt.CheckState.Unchecked)):
            button = QPushButton(caption)

            def _set(_=False, st=state, only_shown=(state == Qt.CheckState.Checked)):
                for row in range(entry_list.count()):
                    item = entry_list.item(row)
                    if not only_shown or not item.isHidden():
                        item.setCheckState(st)
            button.clicked.connect(_set)
            tick_row.addWidget(button)
        tick_row.addStretch(1)
        layout.addLayout(tick_row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Apply")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(420, 520)
        self._pick_dialog = dialog  # reachable from tests
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return [entry_list.item(row).data(Qt.ItemDataRole.UserRole)
                for row in range(entry_list.count())
                if entry_list.item(row).checkState() == Qt.CheckState.Checked]

    def _render_field_block(self, vbox, fields, combos_first=False):
        """Render a set of fields into ``vbox``: any reference button/panel their fields
        trigger, then the fields themselves grouped by editor kind (spinboxes, then combos,
        then bitfields; explicit ``row`` groups stay on one line). ``combos_first`` swaps the
        spinbox/combo order for the block."""
        if not fields:
            return

        # A field can name another section whose data it references but can't itself
        # display; a button jumps the app to that section's tab.
        jump_target = next((f["jump_to_section"] for f in fields if f.get("jump_to_section")), None)
        if jump_target is not None and self._jump_callback:
            jump_btn = QPushButton(f"Open {jump_target[1]} →")
            jump_btn.setToolTip(f"Switch to the {jump_target[1]} tab to see/edit what these "
                                f"values reference.")
            jump_btn.clicked.connect(lambda _, sid=jump_target[0]: self._jump_callback(sid))
            jump_row = QHBoxLayout()
            jump_row.addWidget(jump_btn)
            jump_row.addStretch(1)
            vbox.addLayout(jump_row)

        # The Refine reference button loads menu.fs's mngrp data for the WHOLE tab (all menu
        # abilities share it), so it sits at the top of the main group as a one-time action,
        # separate from the per-entry decoded panel (which lives in the Refine sub-box below).
        if any(f.get("menu_refine_button") for f in fields):
            load_btn = QPushButton("Load Refine reference (mngrp.bin)...")
            load_btn.setToolTip(
                "The item/magic/card conversions each Refine ability performs live in menu.fs, "
                "not kernel.bin. Pick mngrphd.bin (mngrp.bin must be alongside it) once to decode "
                "them for every Refine ability in this tab. Reference only - nothing here is saved.")
            load_btn.clicked.connect(self._load_menu_refine_reference)
            self._menu_refine_button = load_btn
            load_row = QHBoxLayout()
            load_row.addWidget(load_btn)
            load_row.addStretch(1)
            vbox.addLayout(load_row)

        # Fields are nested inside a flags field's box instead of getting a separate block
        # when they say so: "embed_in" names the host outright (a sub-field carved out of the
        # same byte, e.g. Cursor sides out of Target info), while "enabled_unless_bit" /
        # "enabled_if_bit" both pick the host and couple the field to one of its checkboxes (a
        # battle command's Submenu picker, greyed while "Instant" is ticked, and its "Skip target
        # selection", greyed while it is not).
        embed_map = {}
        embedded_names = set()
        for field in fields:
            dep = _gating_bit(field)
            host = field.get("embed_in") or (dep["field"] if dep else None)
            if host:
                embed_map.setdefault(host, []).append(field)
                embedded_names.add(field["name"])
        self._embed_map = embed_map

        # Keep the two stored values independent, but present their combined behaviour
        # in one panel rather than scattering apparently contradictory physical/magic
        # selectors among unrelated fields. Register each editor exactly once as usual.
        calculation = next((f for f in fields if f.get("lookup") == "attack_type"), None)
        category = next((f for f in fields if f.get("lookup") == "attack_damage_type"), None)
        if calculation and category:
            calculation_label, calculation_widget = self._labeled_widget(calculation)
            category_label, category_widget = self._labeled_widget(category)
            self._attack_behaviour_panel = AttackBehaviourPanel(
                calculation_label, calculation_widget, category_label, category_widget,
                cronos=self.registry.cronos_effects)
            vbox.addWidget(self._attack_behaviour_panel)
            fields = [f for f in fields if f is not calculation and f is not category]

        # A GF's 21 learn slots: one row per slot (ability + what unlocks it) beside the learn
        # tree, instead of three loose fields per slot.
        learn_fields = [f for f in fields if f.get("gf_learn")]
        if learn_fields:
            rows = [{} for _ in range(max(f["gf_learn"]["slot"] for f in learn_fields) + 1)]
            for f in learn_fields:
                rows[f["gf_learn"]["slot"]][f["gf_learn"]["role"]] = f
            self._learn_panel = GfLearnPanel(self, rows)
            self._enable_syncs.append(self._learn_panel.refresh)
            vbox.addWidget(self._learn_panel)
            fields = [f for f in fields if not f.get("gf_learn")]

        # Zell's Duel: the 5 inputs on one row, their second buttons under them, "Ends the Duel" below.
        duel_fields = [f for f in fields if f.get("lookup") == "duel_button"]
        if duel_fields:
            self._duel_panel = DuelButtonsPanel(self, duel_fields, [f for f in fields if f not in duel_fields],
                                                self.registry.resolve("duel_button")["entries"])
            self._duel_panel.set_cronos(getattr(self, "_cronos", False))
            vbox.addWidget(self._duel_panel)
            return

        # Selphie's Slot: the set ids as the game reads them, 5 rows of 12 columns (18 with the Cronos box).
        if fields and fields[0].get("lookup") == "slot_set_summary":
            self._slot_panel = SlotArrayPanel(self, fields)
            self._enable_syncs.append(self._slot_panel.refresh)
            vbox.addWidget(self._slot_panel)
            return

        # Group fields by editor kind so like-widgets line up: spinboxes, then combos, then
        # bitfields; fields sharing a "row" stay on one line together.
        row_order = []
        row_groups = {}
        spins, combos, flag_fields = [], [], []
        for field in fields:
            if field["name"] in embedded_names:
                continue
            rid = field.get("row")
            if rid is not None:
                if rid not in row_groups:
                    row_groups[rid] = []
                    row_order.append(rid)
                row_groups[rid].append(field)
            elif self._is_flags(field) or field.get("camera_selector"):
                flag_fields.append(field)
            elif field.get("lookup"):
                combos.append(field)
            else:
                spins.append(field)
        # "order" moves a field ahead of its neighbours on screen without moving it in the
        # field list, whose order the CSV export/import columns follow.
        spins.sort(key=lambda f: f.get("order", 0))

        # Convention: Status 1 is always displayed before Status 2, regardless of their
        # physical byte order (some sections store Status 2 first).
        names = [f["name"] for f in flag_fields]
        if "status_1" in names and "status_2" in names and \
                names.index("status_2") < names.index("status_1"):
            s1 = flag_fields.pop(names.index("status_1"))
            flag_fields.insert([f["name"] for f in flag_fields].index("status_2"), s1)

        if combos_first:
            self._emit_aligned_rows(vbox, self._chunk(combos, 2))
            self._emit_aligned_rows(vbox, self._chunk(spins, 2))
        else:
            self._emit_aligned_rows(vbox, self._chunk(spins, 2))
            self._emit_aligned_rows(vbox, self._chunk(combos, 2))
        if row_order:
            self._emit_aligned_rows(vbox, [row_groups[rid] for rid in row_order])
        for field in flag_fields:
            self._emit_single_row(vbox, [field], flags=True)

        # Per-entry decoded Refine table for the current ability (the load button that fills
        # it lives at the top of the main group - it's shared by every menu ability).
        if any(f.get("menu_refine_reference") for f in fields):
            self._menu_refine_label = QLabel("(load the Refine reference above to see what this "
                                             "ability refines)")
            self._menu_refine_label.setStyleSheet("color: gray; font-size: 9pt;")
            self._menu_refine_label.setWordWrap(True)
            vbox.addWidget(self._menu_refine_label)

    @staticmethod
    def _chunk(items, n):
        return [items[i:i + n] for i in range(0, len(items), n)]

    def _labeled_widget(self, field):
        tooltip = self._field_tooltip(field)
        widget = self._make_field_widget(field)
        widget.setToolTip(tooltip)
        label = QLabel(field.get("label", _prettify(field["name"])))
        label.setToolTip(tooltip)
        if field.get("cronos"):
            self._cronos_fields.append((field, label, widget))
        if field.get("cronos_only") or field.get("hidden_with_cronos"):
            self._cronos_gated[field["name"]] = (bool(field.get("cronos_only")), label, widget)
        if field.get("visible_from_index") is not None or field.get("visible_below_index") is not None:
            self._index_gated[field["name"]] = (field.get("visible_from_index", 0),
                                                field.get("visible_below_index", float("inf")),
                                                label, widget)
        return label, widget

    def _shown_for(self, name, entry_index):
        """Whether a field applies to that entry (always, unless index-gated)."""
        gate = self._index_gated.get(name)
        if gate is not None and not gate[0] <= entry_index < gate[1]:
            return False
        cronos_gate = self._cronos_gated.get(name)
        return cronos_gate is None or cronos_gate[0] == self._cronos

    def _emit_aligned_rows(self, vbox, rows):
        """Render a set of rows (each a list of fields). Labels are aligned *per column*
        so a long label in one column never pushes a short label's editor away in another
        (fixes both the 'value far from title' gaps and the Ability 9→10 shift). Editor
        widgets are aligned per column too - a field with an extra 'f(x)' button or a
        seconds/percent hint is wider than a bare spinbox, and without this a column would
        drift left/right depending on which row it landed in (e.g. a lone field lacking a
        formula button next to siblings that all have one)."""
        rows = [r for r in rows if r]
        if self.config.get("compact_form"):
            rows = [[field] for row in rows for field in row]
        if not rows:
            return
        metrics = self.fontMetrics()
        ncol = max(len(r) for r in rows)
        col_w = [0] * ncol

        def _label_width(text):
            # A label may be multi-line ("\n"); size the column to its widest LINE, not the
            # whole string, so a two-line label stays narrow.
            return max(metrics.horizontalAdvance(line) for line in text.split("\n"))

        for r in rows:
            for i, f in enumerate(r):
                col_w[i] = max(col_w[i], _label_width(f.get("label", _prettify(f["name"]))))
                if f.get("cronos", {}).get("label"):   # the label the Cronos box gives it fits too
                    col_w[i] = max(col_w[i], _label_width(f["cronos"]["label"]))

        # Build every editor widget once (building twice would leave duplicate registered
        # widgets), measuring its natural width so the layout pass can equalize per column.
        built = []
        editor_w = [0] * ncol
        for r in rows:
            built_row = []
            for i, f in enumerate(r):
                lbl, wdg = self._labeled_widget(f)
                editor_w[i] = max(editor_w[i], wdg.sizeHint().width())
                built_row.append((lbl, wdg))
            built.append(built_row)

        for r in built:
            row = QHBoxLayout()
            row.setSpacing(6)
            for i, (lbl, wdg) in enumerate(r):
                lbl.setFixedWidth(col_w[i] + 6)
                lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                wdg.setMinimumWidth(editor_w[i])
                row.addWidget(lbl)
                row.addWidget(wdg)
                row.addSpacing(18)
            row.addStretch(1)
            vbox.addLayout(row)

    def _wire_enable_when(self):
        """Grey out a field's widget unless another (enum) field's current value is in a
        set, driven by ``enabled_when``: ``{"field": <enum name>, "values": [...]}``. Live -
        re-evaluates whenever the source combo changes (incl. each entry load). A field that
        also owns the per-entry Refine panel greys it too (so Start/End offset + the decoded
        panel dim together for a non-Refine ability); the load button stays enabled since it
        loads data for the whole tab, not the current entry."""
        for field in self.fields:
            dep = field.get("enabled_when")
            if not dep:
                continue
            target = self._field_widgets.get(field["name"])
            source = self._field_widgets.get(dep["field"])
            if not target or not source or source[0] != "enum":
                continue
            src_widget = source[2]
            values = set(dep["values"])
            targets = [target[2]]
            if field.get("menu_refine_reference") and self._menu_refine_label is not None:
                targets.append(self._menu_refine_label)

            def _sync(_=None, sw=src_widget, vals=values, tgts=targets):
                on = self._unlock_all or sw.currentData() in vals
                for t in tgts:
                    t.setEnabled(on)

            src_widget.currentIndexChanged.connect(_sync)
            self._enable_syncs.append(_sync)
            _sync()

    def _wire_attack_type_reads(self):
        """Grey the values the entry's attack type never reads (a magic attack's crit bonus, Scan's power...), per
        attack_reads, and say why in their tooltip. Live: follows the attack type, the Cronos box and the unlock box."""
        roles = {name: role for name, role in attack_reads.FIELD_ROLES.get(self.section_id, {}).items()
                 if name in self._field_widgets}
        if not roles:
            return
        self._attack_read_roles = roles
        self._attack_read_unused = {}           # field name -> why it is greyed now, for the tooltip
        source = self._field_widgets.get("attack_type")
        if source is not None:
            source[2].currentIndexChanged.connect(self._sync_attack_type_reads)
        self._enable_syncs.append(self._sync_attack_type_reads)

    def _shown_attack_type(self):
        """The attack type the game runs for the entry shown, or None when there is none to read."""
        if self.section_id == attack_reads.BLUE_MAGIC_PARAM_SECTION:     # the row's spell holds it
            index = self.current_entry_index()
            if index is None or formula_specs.SECTION_ENTRY is None:
                return None
            spell = formula_specs.SECTION_ENTRY(attack_reads.BLUE_MAGIC_SECTION,
                                                index // formula_specs.BLUE_MAGIC_CRISIS_LEVELS)
            return None if spell is None else spell.get("attack_type")
        attack_type = self._field_widgets["attack_type"][2].currentData()
        if self.section_id == attack_reads.WEAPON_SECTION:
            attack_type = attack_reads.weapon_type(attack_type, self._field_widgets["character_id"][2].currentData())
        return attack_type

    def _sync_attack_type_reads(self, _=None):
        attack_type = self._shown_attack_type()
        for name, role in self._attack_read_roles.items():
            field, widget = self._field_widgets[name][1:]
            if field.get("readonly") and id(widget) not in self._cronos_unlocked:
                self._attack_read_unused.pop(name, None)
                continue                        # padding for the vanilla game: _apply_locks greys it
            reason = None if attack_type is None else attack_reads.unused_reason(role, attack_type, self._cronos)
            widget.setEnabled(self._unlock_all or reason is None)
            shown = {**field, **field["cronos"]} if self._cronos and field.get("cronos") else field
            tooltip = self._field_tooltip(shown)
            if reason is not None:
                tooltip = _wrap_tooltip(reason) + "\n\n" + tooltip
            widget.setToolTip(tooltip)

    def _lock(self, widget, kind="plain"):
        """Grey ``widget`` out because the unmodified game never reads that value, and remember
        it so "Unlock all fields" can hand it back. ``kind`` says what else the default freezes
        beyond the enabled state ("spin"/"edit" are also made read-only)."""
        widget.setEnabled(False)
        if kind == "spin":
            widget.setReadOnly(True)
            widget.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        elif kind == "edit":
            widget.setReadOnly(True)
        self._locked_widgets.append((widget, kind))

    def set_unlock_all(self, unlocked: bool):
        """Enable (or re-grey) every field the default hides as unused by the vanilla game.
        Values are read and written the same either way - this only changes what the UI lets you
        touch, for a mod that gave an unused byte or flag a meaning."""
        self._unlock_all = bool(unlocked)
        self._apply_locks()
        for sync in self._enable_syncs:
            sync()

    def _apply_locks(self):
        """Grey or hand back each locked widget: open while "Unlock all fields" is on, or while the
        Cronos box gives its byte a meaning."""
        for widget, kind in self._locked_widgets:
            on = self._unlock_all or id(widget) in self._cronos_unlocked
            widget.setEnabled(on)
            if kind == "spin":
                widget.setReadOnly(not on)
                widget.setButtonSymbols(QSpinBox.ButtonSymbols.UpDownArrows if on
                                        else QSpinBox.ButtonSymbols.NoButtons)
            elif kind == "edit":
                widget.setReadOnly(not on)

    def set_cronos(self, enabled: bool):
        """The Cronos box: each field with a "cronos" entry reads as what the Cronos DLL makes of that
        byte (its label, help, editable state and range); off, as the vanilla field. Only the form
        changes: the value loaded and saved is the same byte either way (a value above the Cronos
        range shows clamped to it). A byte shown as other fields with the box ticked (HP c4) is saved from
        the fields shown before the switch, then the entry is shown again with the new ones."""
        reload = self._current_index >= 0 and bool(self._cronos_gated) and bool(enabled) != self._cronos
        if reload:
            self._save_entry(self._current_index)
        self._cronos = bool(enabled)
        self._cronos_unlocked = set()
        for field, label, outer in self._cronos_fields:
            shown = {**field, **field["cronos"]} if self._cronos else field
            label.setText(shown.get("label", _prettify(field["name"])))
            tooltip = self._field_tooltip(shown)
            label.setToolTip(tooltip)
            outer.setToolTip(tooltip)
            kind, _field, widget = self._field_widgets[field["name"]]
            if kind == "int":
                mask = field.get("mask")
                was_blocked = widget.blockSignals(True)    # a new range is not an edit
                widget.setRange(0, shown.get("max", mask >> _number_shift(field) if mask is not None
                                             else (1 << (8 * field["size"])) - 1))
                widget.blockSignals(was_blocked)
            if not shown.get("readonly"):
                self._cronos_unlocked.update(id(w) for w in self._concrete_widgets(kind, widget))
        self._apply_locks()
        for button in self._cronos_formula_buttons:
            button.setVisible(self._cronos)
        if getattr(self, "_duel_panel", None) is not None:
            self._duel_panel.set_cronos(self._cronos)     # a Duel pair in its kept order (bit 0x400)
        if self._slot_panel is not None:
            self._slot_panel.set_cronos(self._cronos)     # Slot's 12 or 18 columns
        for sync in self._enable_syncs:
            sync()
        if self._formula_popup is not None:
            self._formula_popup.refresh()
        if reload:
            self._load_entry(self._current_index)
        elif self._current_index < 0:
            self._apply_field_visibility()

    def _emit_single_row(self, vbox, fields, flags=False):
        """One line holding all given fields (natural widths), left-hugged."""
        row = QHBoxLayout()
        row.setSpacing(6)
        for field in fields:
            if flags:
                tooltip = self._field_tooltip(field)
                widget = self._make_field_widget(field)
                widget.setToolTip(tooltip)
                row.addWidget(widget)
            else:
                lbl, wdg = self._labeled_widget(field)
                row.addWidget(lbl)
                row.addWidget(wdg)
                row.addSpacing(18)
        row.addStretch(1)
        vbox.addLayout(row)

    def _is_flags(self, field):
        lookup_name = field.get("lookup")
        if not lookup_name:
            return False
        lookup = self.registry.resolve(lookup_name)
        return bool(lookup) and lookup["type"] == "flags"

    def _with_formula_button(self, field, inner, cronos_only=False):
        """Wrap ``inner`` (the editor) with a small trailing 'f(x)' button that opens the
        live formula preview for ``field``. ``cronos_only``: only shown while the Cronos box is ticked."""
        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        row.addWidget(inner)
        btn = QToolButton()
        btn.setText("ƒ(x)")            # ƒ(x)
        btn.setAutoRaise(True)
        btn.setToolTip("Show this value plugged into its formula (with editable "
                       "battle assumptions).")
        btn.setStyleSheet("QToolButton { color: palette(highlight); font-style: italic; }")
        btn.clicked.connect(lambda _=False, f=field: self._open_formula_popup(f))
        row.addWidget(btn)
        row.addStretch(1)
        if cronos_only:
            btn.setVisible(False)
            self._cronos_formula_buttons.append(btn)
        return container

    def _open_formula_popup(self, field):
        if self._formula_popup is None:
            self._formula_popup = FormulaPopup(self, self)
        self._formula_popup.show_for(field)

    def _make_camera_widget(self, field):
        """Composite editor for the enemy-attack Camera byte: a 'no opening shot' checkbox
        (0xFF) that greys the rest, the shot's set (bits 4-6) and slot (bits 0-2) in the
        monster's camera section, bit 0x08 (no effect on the shot, only on camera variable 0)
        and the 'force' bit 0x80, then a read-only 'Camera var 0' line: the value the game
        leaves in camera variable 0 for this byte. Registered as kind 'camera'; load/save
        (de)composes the single byte."""
        box = QGroupBox(field.get("label", "Camera"))
        box.setToolTip(_wrap_tooltip(field.get("help", "")))
        v = QVBoxLayout(box)
        v.setSpacing(3)
        unused = QCheckBox("No opening shot (0xFF)")
        shot_row = QHBoxLayout()
        set_lbl = QLabel("Set")
        set_spin = NoWheelSpinBox()
        set_spin.setRange(0, 7)
        set_spin.setToolTip("Camera set in the monster's camera section (bits 4-6). "
                            "A set the monster does not have plays nothing.")
        slot_lbl = QLabel("Slot")
        slot_spin = NoWheelSpinBox()
        slot_spin.setRange(0, 7)
        slot_spin.setToolTip("Camera animation slot within the set (bits 0-2).")
        for spin in (set_spin, slot_spin):
            spin.setFixedWidth(spin.fontMetrics().horizontalAdvance("7") + 36)
        shot_row.addWidget(set_lbl)
        shot_row.addWidget(set_spin)
        shot_row.addSpacing(12)
        shot_row.addWidget(slot_lbl)
        shot_row.addWidget(slot_spin)
        shot_row.addStretch(1)
        bit3 = QCheckBox("Bit 0x08")
        bit3.setToolTip("Not used for the shot: the game reads only bits 0-2 for the slot.\n"
                        "It only adds 8 to Camera var 0 (shown below).")
        force = QCheckBox("Force this shot (bit 0x80)")
        force.setToolTip(
            "Without it, the shot is optional. It plays only if both are true:\n"
            "1. The roll passes: Random(0..192) >= Threshold.\n"
            "   Config > Camera Movement picks the threshold:\n"
            "   - bar full: 0 (always)\n"
            "   - bar 3/4: 64 (67%)\n"
            "   - bar half: 128 (34%)\n"
            "   - bar 1/4: 160 (17%)\n"
            "   - bar empty: 256 (never)\n"
            "2. The player is not choosing a target with the finger on\n"
            "   the models. While the finger is up, the camera stays still.\n"
            "\n"
            "With it, the shot is mandatory: no roll, no finger check.\n"
            "It always plays, even while the finger is up (the game then\n"
            "shows the targets as a name list).")
        # Read only: what BattleCam_PlayOpeningShot @0x506190 leaves in camera variable 0
        # (g_CameraSeq_Variables @0x1D97728) for this byte.
        var0 = QLabel()
        var0.setToolTip(
            "Read only: the number the game puts in camera variable 0\n"
            "for this attack. The attack effect's own camera may read it.\n"
            "\n"
            "- When the opening shot plays: the byte without bit 0x80\n"
            "  (Set x 16 + Bit 0x08 + Slot).\n"
            "- When it does not: -1 (0xFF, a lost roll, or the finger on\n"
            "  the models without Force).\n"
            "\n"
            "Fire, Fira and the other spell cameras with the same test:\n"
            "- -1: no effect camera at all.\n"
            "- 0-7: framed like a character's shot (characters give 0-5).\n"
            "- 8 and more: framed like a monster's Magic (which gives 8).\n"
            "Effects whose camera does not read it ignore it.")
        v.addWidget(unused)
        v.addLayout(shot_row)
        v.addWidget(bit3)
        v.addWidget(force)
        v.addWidget(var0)

        def _show_var0():
            if unused.isChecked():
                var0.setText("Camera var 0: -1 (no shot)")
                return
            value = set_spin.value() << 4 | (8 if bit3.isChecked() else 0) | slot_spin.value()
            if force.isChecked():
                var0.setText(f"Camera var 0: {value}")
            else:
                var0.setText(f"Camera var 0: {value} when the shot plays, -1 when it does not")

        def _sync(_=None):
            on = not unused.isChecked()
            for w in (set_lbl, set_spin, slot_lbl, slot_spin, bit3, force):
                w.setEnabled(on)
            _show_var0()
        unused.toggled.connect(_sync)
        for spin in (set_spin, slot_spin):
            spin.valueChanged.connect(lambda _value: _show_var0())
        for check in (bit3, force):
            check.toggled.connect(lambda _checked: _show_var0())
        _show_var0()

        box._cam_unused, box._cam_force, box._cam_sync = unused, force, _sync
        box._cam_set, box._cam_slot, box._cam_bit3 = set_spin, slot_spin, bit3
        box._cam_var0 = var0
        self._field_widgets[field["name"]] = ("camera", field, box)
        return box

    def _make_field_widget(self, field):
        name = field["name"]
        readonly = field.get("readonly", False)
        lookup_name = field.get("lookup")
        lookup = self.registry.resolve(lookup_name) if lookup_name else None

        if field.get("camera_selector"):
            return self._make_camera_widget(field)

        if lookup and lookup["type"] == "flags":
            box = QGroupBox(field.get("label", _prettify(name)))
            outer = QVBoxLayout(box)
            outer.setSpacing(4)

            # Checkboxes that gate an embedded field (e.g. "Instant" gates the Submenu
            # picker) are pulled out of the main grid into their own nested sub-box
            # together with what they gate, so the coupling reads as one unit rather
            # than being lost among the other independent flags.
            embedded = self._embed_map.get(name, [])
            coupling_masks = {_gating_bit(dep_field)["mask"] for dep_field in embedded if _gating_bit(dep_field)}

            grid = QGridLayout()
            checks = []
            coupled_checks = {}
            grid_i = 0
            for entry in lookup["entries"]:
                # A field carved out of a shared byte only shows its own bits (the battle command
                # Target info leaves 0x80 to its own "Skip target selection" checkbox).
                if "mask" in field and not entry["mask"] & field["mask"]:
                    continue
                cb = QCheckBox(entry["name"])
                # Individual bits proven unused/inert here are shown (so the current value is
                # visible) but not editable: "unused"/"padding" names, or an explicit
                # "disabled" flag on the lookup entry (e.g. the attack-flags 0x20 bit, which
                # does nothing outside the Battle Items tab).
                if readonly or entry.get("disabled") or \
                        entry["name"].lower().startswith(("unused", "padding")):
                    self._lock(cb)
                checks.append((entry["mask"], cb))
                if entry["mask"] in coupling_masks:
                    coupled_checks[entry["mask"]] = cb
                else:
                    columns = 1 if self.config.get("compact_form") else 4
                    grid.addWidget(cb, grid_i // columns, grid_i % columns)
                    grid_i += 1
            outer.addLayout(grid)
            self._field_widgets[name] = ("flags", field, checks)

            # Each gating checkbox sits in a box of its own, above every widget it greys out.
            sub_boxes = {}
            for dep_field in embedded:
                dep = _gating_bit(dep_field)
                cb = coupled_checks.get(dep["mask"]) if dep else None
                lbl, wdg = self._labeled_widget(dep_field)
                row = QHBoxLayout()
                row.setSpacing(6)
                if lbl is not None:
                    row.addWidget(lbl)
                row.addWidget(wdg)
                row.addStretch(1)
                if cb:
                    # The gating checkbox and the widgets it greys out read as one unit, so
                    # they keep a box around them.
                    if dep["mask"] not in sub_boxes:
                        sub_box = QGroupBox()
                        sub_vbox = QVBoxLayout(sub_box)
                        sub_vbox.setSpacing(4)
                        sub_vbox.addWidget(cb)
                        outer.addWidget(sub_box)
                        sub_boxes[dep["mask"]] = sub_vbox
                    sub_boxes[dep["mask"]].addLayout(row)
                    when_checked = bool(dep_field.get("enabled_if_bit"))

                    def _sync(_=None, widget=wdg, label=lbl, box=cb, when_checked=when_checked):
                        enabled = self._unlock_all or box.isChecked() == when_checked
                        widget.setEnabled(enabled)
                        if label is not None:
                            label.setEnabled(enabled)
                    cb.toggled.connect(_sync)
                    self._enable_syncs.append(_sync)
                    _sync()
                else:
                    # A plain embedded field is one labelled control; a box of its own around
                    # it is pure chrome (Cursor sides / Target scope inside Target info).
                    outer.addLayout(row)
            return box

        if lookup and lookup["type"] == "enum":
            combo = NoWheelComboBox()
            for entry in lookup["entries"]:
                combo.addItem(entry["name"], entry["value"])
            # Size the closed combo to its longest entry (plus arrow/frame), capped so a
            # few very long names don't blow up the row; the dropdown list always gets
            # the full width of the longest entry.
            metrics = combo.fontMetrics()
            widest = max((metrics.horizontalAdvance(e["name"]) for e in lookup["entries"]),
                         default=60)
            combo.setFixedWidth(min(widest + 40, 240 if self.config.get("compact_form") else 320))
            combo.view().setMinimumWidth(widest + 40)
            if readonly:
                self._lock(combo)
            self._field_widgets[name] = ("enum", field, combo)
            if field.get("lookup") == "command_family":
                box = QWidget()
                row = QHBoxLayout(box)
                row.setContentsMargins(0, 0, 0, 0)
                row.addWidget(combo)
                combo.add_id_button = QPushButton("+ Add ID")
                combo.add_id_button.setToolTip("Add an execution ID for an independent DLL to implement.")
                combo.add_id_button.clicked.connect(lambda _checked=False: self.command_type_requested.emit())
                row.addWidget(combo.add_id_button)
                return box
            if field.get("formula") and not readonly:
                return self._with_formula_button(field, combo)
            return combo

        if field.get("bool"):
            cb = QCheckBox()
            if readonly:
                self._lock(cb)
            self._field_widgets[name] = ("bool", field, cb)
            return cb

        # Plain integer. A mask (a sub-byte/sub-word field sharing its offset with a
        # sibling, or - as here - the meaningful low bits of a WORD whose high bits are
        # proven inert) caps the editable range to just those bits.
        mask = field.get("mask")
        max_value = mask >> _number_shift(field) if mask is not None else (1 << (8 * field["size"])) - 1
        if max_value <= 0x7FFFFFFF:
            spin = NoWheelSpinBox()
            spin.setRange(0, max_value)
            # Size the spinbox to its biggest possible value (plus buttons/frame).
            spin.setFixedWidth(spin.fontMetrics().horizontalAdvance(str(max_value)) + 36)
            if readonly:
                self._lock(spin, "spin")
            self._field_widgets[name] = ("int", field, spin)
            # Optional live "≈ N <unit>" hint under the spinbox for a raw byte that's
            # actually value*factor in some other unit (seconds, percent, ...).
            unit = None
            if field.get("seconds_factor"):
                unit = (field["seconds_factor"], "s", 1, field.get("seconds_note"))
            elif field.get("percent_factor"):
                unit = (field["percent_factor"], "%", 2, field.get("percent_note"))
            inner = spin
            if unit:
                factor, suffix, decimals, note = unit
                container = QWidget()
                vbox = QVBoxLayout(container)
                vbox.setContentsMargins(0, 0, 0, 0)
                vbox.setSpacing(0)
                vbox.addWidget(spin)
                hint_label = QLabel()
                hint_label.setStyleSheet("color: gray; font-size: 8pt;")
                if note:
                    hint_label.setToolTip(_wrap_tooltip(note))
                hint_label.setFixedWidth(spin.width())

                def _update_hint(value, lbl=hint_label, fac=factor, sfx=suffix, dec=decimals):
                    lbl.setText(f"≈ {value * fac:.{dec}f}{sfx}")

                spin.valueChanged.connect(_update_hint)
                _update_hint(spin.value())
                # Loading an entry sets the spinbox with its signals blocked, so the hint is
                # also refreshed by hand after each load (see _load_entry).
                self._unit_hints.append(lambda sp=spin, upd=_update_hint: upd(sp.value()))
                vbox.addWidget(hint_label)
                inner = container
            # A field that feeds a runtime formula gets a small "f(x)" button that opens
            # a live formula preview (formula + this value + assumptions -> result).
            if field.get("formula") and not readonly:
                return self._with_formula_button(field, inner)
            cronos_formula = field.get("cronos", {}).get("formula")
            if cronos_formula:     # padding for the vanilla game, a value with a formula for a Cronos DLL
                return self._with_formula_button({**field, **field["cronos"]}, inner, cronos_only=True)
            return inner
        # 32-bit values overflow QSpinBox -> hex line edit
        edit = QLineEdit()
        edit.setFixedWidth(edit.fontMetrics().horizontalAdvance("0x" + "F" * 2 * field["size"]) + 16)
        if readonly:
            self._lock(edit, "edit")
        self._field_widgets[name] = ("hex", field, edit)
        return edit

    # ---------------------------------------------------------------- load/save
    def load_section(self, section, text_section):
        """Bind this tab to a freshly loaded section + its linked text section.

        Preserves the current selection (by ENTRY index, not row - robust to the
        visible list's shape changing around a hidden id range) and the list's scroll
        position across a reload, so re-opening the same file - e.g. via the Reload
        button after an external tool changed it - doesn't jump the user back to
        entry 0. A genuinely different file (different entry count/order) just falls
        back to entry 0 as before, since there's nothing meaningful to restore."""
        prev_entry_index = (self._visible_indices[self._current_index]
                            if 0 <= self._current_index < len(self._visible_indices) else None)
        prev_scroll = self.list_widget.verticalScrollBar().value()

        self._current_index = -1
        self._entries = []
        nb_text = len(self.text_labels)
        subsections = section.get_subsection_list()
        for i, subsection in enumerate(subsections):
            self._entries.append(
                KernelEntry(subsection, text_section, nb_text, i, self.fields, self.game_data))

        # A "hidden" id range (today: Magic ids 64-79, permanently reserved for GFs by the
        # exe's own id<64/id>=64 classification - real magic data can never live there, per
        # kernel_bin_data.json's gf_reserved_start/count) is excluded from the visible list
        # entirely rather than just labelled, since editing it would always be pointless.
        # The hidden entries still exist in self._entries (needed for correct byte layout
        # on save) - self._visible_indices maps "list_widget row" -> "self._entries index"
        # for every entry that ISN'T in that block.
        hidden_start = self.config.get("hidden_id_start")
        hidden_count = self.config.get("hidden_id_count") or 0
        hidden_end = hidden_start + hidden_count if hidden_start is not None else None
        self._visible_indices = [
            i for i in range(len(self._entries))
            if (hidden_start is None or not (hidden_start <= i < hidden_end))
            and not (not self.config.get("keep_removed_entries")
                     and self.config.get("removed_entry_field")
                     and self._entries[i].get(self.config["removed_entry_field"]) == self.config["removed_entry_value"])
        ]

        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for entry_index in self._visible_indices:
            self.list_widget.addItem(self._entry_label(entry_index, self._entries[entry_index]))
            if self.entry_disabled(entry_index):
                item = self.list_widget.item(self.list_widget.count() - 1)
                item.setForeground(self.palette().brush(QPalette.ColorGroup.Disabled,
                                                        QPalette.ColorRole.Text))
        self.list_widget.blockSignals(False)

        self.setEnabled(True)
        self._update_remove_button()
        if self._visible_indices:
            if prev_entry_index in self._visible_indices:
                target_row = self._visible_indices.index(prev_entry_index)
            elif prev_entry_index is not None:
                target_row = min(prev_entry_index, len(self._visible_indices) - 1)
            else:
                target_row = 0
            self.list_widget.setCurrentRow(target_row)
            self._load_entry(target_row)
            self._current_index = target_row
            self.list_widget.verticalScrollBar().setValue(prev_scroll)

    def entry_id(self, index):
        """The id an entry is known by: its position, unless the section numbers its entries
        from elsewhere (the item names start at item 33, and the battle items added by FFNx's
        AddMoreItems jump to 199 after the original 33 - "first_entry_id" / "appended_first_id")."""
        appended_first = self.config.get("appended_first_id")
        vanilla_count = self.config.get("vanilla_count")
        if appended_first is not None and vanilla_count is not None and index >= vanilla_count:
            return appended_first + index - vanilla_count
        return self.config.get("first_entry_id", 0) + index

    BORROWED_TEXT_TOOLTIP = ("The game never shows this entry's own {label}: it is edited on {source}.")

    def set_borrowed_names(self, names, texts=None, source=""):
        """{entry index: name} shown for entries whose own text the game never displays (an added
        battle item is named by its Item Names row); it is shown instead of their own text.
        `texts` ({entry index: [name, description...]}) fills those entries' text fields with
        what the game shows, greyed: they are edited on `source`, not here."""
        self._borrowed_names = dict(names)
        self._borrowed_texts = dict(texts or {})
        self._borrowed_source = source
        for row, entry_index in enumerate(self._visible_indices):
            item = self.list_widget.item(row)
            if item is not None:
                item.setText(self._entry_label(entry_index, self._entries[entry_index]))
        if 0 <= self._current_index < len(self._visible_indices):
            self._load_texts(self._visible_indices[self._current_index])

    def _load_texts(self, entry_index):
        entry = self._entries[entry_index]
        borrowed = self._borrowed_texts.get(entry_index)
        for i, edit in enumerate(self._text_widgets):
            edit.blockSignals(True)
            if borrowed is not None:
                edit.setEnabled(False)
                edit.setText(borrowed[i] if i < len(borrowed) else "")
                edit.setToolTip(self.BORROWED_TEXT_TOOLTIP.format(
                    label=self.text_labels[i].lower(), source=getattr(self, "_borrowed_source", "") or "another tab"))
            else:
                edit.setEnabled(entry.has_text(i))
                edit.setText(entry.get_text(i))
                edit.setToolTip(f"{self.text_labels[i]} string for this entry.")
            edit.blockSignals(False)

    def _entry_label(self, index, entry):
        shown_id = self.entry_id(index)
        if self.entry_placeholder(index):
            return f"{shown_id}: {self._borrowed_names.get(index) or 'Item'} (field item)"
        if self.entry_disabled(index):
            return f"{shown_id}: {entry.display_name(self.config.get('entry_fallback_name', 'Entry'))} (disabled)"
        text_name = entry.display_name("") if (self.text_labels and entry.has_text(0)) else ""
        static = self.entry_names[index] if (self.entry_names and index < len(self.entry_names)) else ""
        if self._borrowed_names.get(index):
            # The name the game shows wins over the entry's own, never-shown text.
            return f"{shown_id}: {self._borrowed_names[index]}"
        # entry_name_primary: the static name (e.g. the GF name) is the identity; the
        # editable text (its attack name) is shown in parentheses.
        if self.config.get("entry_name_primary") and static:
            return f"{shown_id}: {static}" + (f" ({text_name})" if text_name else "")
        if text_name:
            return f"{shown_id}: {text_name}"
        if static:
            return f"{shown_id}: {static}"
        return f"{shown_id}: {self.config.get('entry_fallback_name', 'Entry')}"

    def current_entry_index(self):
        """``self._entries`` index of the selected row, or None when nothing is selected."""
        row = self.list_widget.currentRow()
        if row < 0 or row >= len(self._visible_indices):
            return None
        return self._visible_indices[row]

    def add_list_widget(self, widget):
        """Put a widget of the owner's under the entry list (and its Add / Remove buttons)."""
        self._list_col.insertWidget(self._list_col.indexOf(self._remove_btn) + 1
                                    if self._remove_btn is not None else self._list_col.count(), widget)

    def entry_placeholder(self, index):
        """An added entry with all-zero data that only keeps the ids after it in place (a battle
        item record of an item with no battle use - "placeholder_from_index")."""
        start = self.config.get("placeholder_from_index")
        return (start is not None and index is not None and index >= start
                and not any(self._entries[index]._payload))

    def entry_disabled(self, index):
        if self.entry_placeholder(index):
            return True
        field = self.config.get("removed_entry_field")
        if not self.config.get("keep_removed_entries") or not field or index is None:
            return False
        return self._entries[index].get(field) == self.config["removed_entry_value"]

    def set_pool_status(self, text, can_add):
        """Show how much of a shared entry budget is left, and grey Add when it is
        spent. No-op on a tab that does not share one."""
        if self._pool_label is not None:
            self._pool_label.setText(text)
            self._pool_label.updateGeometry()  # its wrapped height may change with the text
        if self._add_btn is not None:
            self._add_btn.setEnabled(can_add)

    def refresh_pool_status(self):
        """Pull the current budget from the owner (used on build and after a reload)."""
        if self._pool_callback:
            self.set_pool_status(*self._pool_callback())

    def can_remove(self, index):
        """Whether that entry may be deleted.

        Two things block it. Entries the section originally had are what the unmodded
        engine indexes by id, so they stay. And deleting shifts every later entry down
        one id: if that would move the reserved block (Magic: the 32 GF rows at 64-95)
        it is refused, because the engine reads ids 64-79 as GFs wherever the rows
        happen to sit - the placeholders would land on 63-94 and a real spell above
        them would land inside the block. So an entry below the block can only go
        while the block does not exist yet."""
        if len(self._entries) <= self.config.get("min_count", 0):
            return False
        if index is None or index < self._protected_count:
            return False
        # An id other data stores (an item) may only go from the end: removing one in the
        # middle would hand every later id's inventory, shop and drop entries to its neighbour.
        if self.config.get("remove_last_only") and index != len(self._entries) - 1:
            return False
        reserved_start = self.config.get("hidden_id_start")
        reserved_count = self.config.get("hidden_id_count") or 0
        if reserved_start is None or index >= reserved_start + reserved_count:
            return True
        return len(self._entries) <= reserved_start

    def _update_remove_button(self):
        """Update the selected entry's action and availability."""
        if self._remove_btn is None:
            return
        index = self.current_entry_index()
        if self.config.get("keep_removed_entries") and index is not None \
                and index < self.config["disable_entry_count"]:
            self._remove_btn.setText("Reactivate command" if self.entry_disabled(index)
                                     else "Disable command")
            self._remove_btn.setToolTip("Keep this command's numbered slot and settings. "
                                       "Disabled commands cannot be edited or used by the player.")
        elif self.config.get("keep_removed_entries"):
            self._remove_btn.setText("Delete command")
            self._remove_btn.setToolTip("Delete this added command and free its slot. Later added IDs "
                                       "shift down; kernel references are updated.")
        self._remove_btn.setEnabled(self.can_remove(index))

    def _on_row_changed(self, row):
        self._update_remove_button()
        if row < 0 or row >= len(self._visible_indices):
            return
        if self._current_index >= 0:
            self._save_entry(self._current_index)
        self._load_entry(row)
        self._current_index = row

    def _load_entry(self, row):
        entry = self._entries[self._visible_indices[row]]
        self._form_host.setEnabled(not self.entry_disabled(self._visible_indices[row]))
        self._load_texts(self._visible_indices[row])
        # Signals stay blocked for the whole repopulation: merely SELECTING another entry must
        # not look like an edit. DirtyState listens to user-only signals where Qt offers one
        # (textEdited / activated / clicked), but a QSpinBox has none - its valueChanged fires
        # on setValue too - so without this, picking a different entry whose numbers differ
        # marked the file dirty and put a "*" in the title without anything being changed.
        for name, (kind, field, widget) in self._field_widgets.items():
            value = entry.get(name)
            blocked = [(w, w.blockSignals(True)) for w in self._concrete_widgets(kind, widget)]
            try:
                if kind == "int":
                    widget.setValue(value >> _number_shift(field))
                elif kind == "hex":
                    widget.setText(f"0x{value:X}")
                elif kind == "enum":
                    pos = widget.findData(value)
                    if pos < 0:
                        widget.addItem(f"0x{value:X} (raw)", value)
                        pos = widget.findData(value)
                    widget.setCurrentIndex(pos)
                elif kind == "flags":
                    for mask, cb in widget:
                        cb.setChecked(bool(value & mask))
                elif kind == "bool":
                    widget.setChecked(bool(value))
                elif kind == "custom":
                    widget.set_value(value)
                elif kind == "camera":
                    widget._cam_unused.setChecked(value == 0xFF)
                    widget._cam_force.setChecked(bool(value & 0x80))
                    widget._cam_set.setValue((value >> 4) & 0x07)
                    widget._cam_slot.setValue(value & 0x07)
                    widget._cam_bit3.setChecked(bool(value & 0x08))
            finally:
                for blocked_widget, was_blocked in blocked:
                    blocked_widget.blockSignals(was_blocked)
            if kind == "camera":
                widget._cam_sync()
        # The grey/ungrey rules and the "≈ N s" hints normally ride on those same signals, so
        # re-apply them by hand now that they have been suppressed.
        for sync in self._enable_syncs:
            sync()
        for refresh_hint in self._unit_hints:
            refresh_hint()
        if self._attack_behaviour_panel is not None:
            self._attack_behaviour_panel.refresh()
        # A byte that means one thing on the vanilla entries and another on entries a mod
        # added (a battle command's padding, then "Behaves like") shows only the field
        # that applies to this entry.
        self._apply_field_visibility(self._visible_indices[row])
        self._refresh_menu_refine_display(entry)

    def _apply_field_visibility(self, entry_index=None):
        """Show the fields that apply: to this entry (index-gated) and to the Cronos box's state."""
        gated = [(name, label, widget) for name, (_, _, label, widget) in self._index_gated.items()]
        gated += [(name, label, widget) for name, (_, label, widget) in self._cronos_gated.items()]
        for name, label, widget in gated:
            shown = self._shown_for(name, entry_index) if entry_index is not None \
                else self._cronos_gated.get(name, (self._cronos,))[0] == self._cronos
            label.setVisible(shown)
            widget.setVisible(shown)
        for box in self._cronos_only_boxes:
            box.setVisible(self._cronos)

    @staticmethod
    def _concrete_widgets(kind, widget):
        """The real QWidgets behind a field descriptor - "flags" holds a list of (mask,
        checkbox) pairs, "camera" a box with five named children and "custom" a composite
        editor that lists its own, not a single widget."""
        if kind == "flags":
            return [cb for _mask, cb in widget]
        if kind == "camera":
            return [widget._cam_unused, widget._cam_force, widget._cam_set, widget._cam_slot,
                    widget._cam_bit3]
        if kind == "custom":
            return widget.concrete_widgets()
        return [widget]

    def _load_menu_refine_reference(self):
        mngrphd_path, _ = QFileDialog.getOpenFileName(
            self, "Open mngrphd.bin (mngrp.bin must be alongside it)", "", "mngrphd.bin (mngrphd.bin)")
        if not mngrphd_path:
            return
        mngrp_path = os.path.join(os.path.dirname(mngrphd_path), "mngrp.bin")
        if not os.path.isfile(mngrp_path):
            QMessageBox.warning(self, "Refine reference",
                                f"Couldn't find mngrp.bin next to that file:\n{mngrp_path}")
            return
        try:
            self._menu_refine_ref = MenuRefineReference(mngrphd_path, mngrp_path)
        except Exception as exc:
            QMessageBox.warning(self, "Refine reference", f"Failed to read those files:\n{exc}")
            return
        if self._current_index >= 0:
            self._refresh_menu_refine_display(self._entries[self._visible_indices[self._current_index]])

    def _refresh_menu_refine_display(self, entry):
        if self._menu_refine_label is None:
            return
        if self._menu_refine_ref is None or not entry.has_field("menu_index"):
            return
        def _names(lookup_name):
            lk = self.registry.resolve(lookup_name)
            return {e["value"]: e["name"] for e in lk["entries"]} if lk else {}
        lines = self._menu_refine_ref.describe(
            entry.get("menu_index"), entry.get("start_offset"), entry.get("end_offset"),
            _names("item"), _names("magic"), _names("card"))
        self._menu_refine_label.setText("\n".join(lines))

    def _save_entry(self, row):
        entry_index = self._visible_indices[row]
        if self.entry_disabled(entry_index):
            return
        entry = self._entries[entry_index]
        for i, edit in enumerate(self._text_widgets):
            # Borrowed texts are shown, not this entry's: writing them back would copy them in.
            if entry.has_text(i) and entry_index not in self._borrowed_texts:
                entry.set_text(i, edit.text())
        for name, (kind, field, widget) in self._field_widgets.items():
            # The hidden twin of a shared byte still holds that byte's loaded value, and
            # writing it after the shown one would undo the edit.
            if not self._shown_for(name, entry_index):
                continue
            if kind == "int":
                entry.set(name, widget.value() << _number_shift(field))
            elif kind == "hex":
                text = widget.text().strip()
                try:
                    value = int(text, 16) if text.lower().startswith("0x") else int(text or "0")
                except ValueError:
                    value = entry.get(name)
                entry.set(name, value)
            elif kind == "enum":
                entry.set(name, widget.currentData())
            elif kind == "flags":
                value = 0
                for mask, cb in widget:
                    if cb.isChecked():
                        value |= mask
                entry.set(name, value)
            elif kind == "bool":
                # A masked bool owns one bit of a wider word (e.g. the Duel finisher flag,
                # bit 0x100 of sequence button 1), so ticking it writes that bit, not 1.
                on_value = field.get("mask") or 1
                entry.set(name, on_value if widget.isChecked() else 0)
            elif kind == "custom":
                entry.set(name, widget.value())
            elif kind == "camera":
                if widget._cam_unused.isChecked():
                    entry.set(name, 0xFF)
                else:
                    entry.set(name, (0x80 if widget._cam_force.isChecked() else 0)
                              | (widget._cam_set.value() & 0x07) << 4
                              | (0x08 if widget._cam_bit3.isChecked() else 0)
                              | (widget._cam_slot.value() & 0x07))
        # Refresh the list label in case the name changed.
        self.list_widget.item(row).setText(self._entry_label(entry_index, entry))

    def commit(self):
        """Flush the currently selected entry back to the underlying data."""
        if self._current_index >= 0:
            self._save_entry(self._current_index)

    def refresh_dynamic_combos(self, lookups=()):
        """Re-populate every combo built from a "dynamic_lookup" field (content computed
        from another section's just-loaded data, e.g. Slot array's per-set summaries) - and
        every one built from a lookup named in `lookups` (the effect list once the Cronos box
        changed) - with the registry's current entries for it, preserving the selected value."""
        widest_by_lookup = {}
        for name, (kind, field, widget) in self._field_widgets.items():
            if kind != "enum" or not (field.get("dynamic_lookup") or field.get("lookup") in lookups):
                continue
            lookup = self.registry.resolve(field["lookup"])
            if not lookup:
                continue
            current = widget.currentData()
            widget.blockSignals(True)
            widget.clear()
            # One addItems call, then the values: one addItem per entry costs about 5 times as much,
            # and the G-Forces tab refills its 21 learn-slot combos with every ability (up to 255) each
            # time an ability is added - 0.8 s a click at 186 abilities, minutes for a full pool.
            # setItemData's default role is the UserRole addItem(text, value) stores the value in.
            widget.addItems([entry["name"] for entry in lookup["entries"]])
            for index, entry in enumerate(lookup["entries"]):
                widget.setItemData(index, entry["value"])
            # Real content can be much longer than the placeholder it was first sized for
            # (e.g. "Set 0" -> "0: Cure x10, Curaga x5, ..."); resize to fit. The attack behaviour
            # panel's combos stretch with the panel instead.
            if field["lookup"] not in widest_by_lookup:
                metrics = widget.fontMetrics()
                widest_by_lookup[field["lookup"]] = max(
                    (metrics.horizontalAdvance(e["name"]) for e in lookup["entries"]), default=60)
            widest = widest_by_lookup[field["lookup"]]
            panel = self._attack_behaviour_panel
            if panel is None or widget not in (panel.calculation, panel.category):
                widget.setFixedWidth(min(widest + 40, 240 if self.config.get("compact_form") else 480))
            widget.view().setMinimumWidth(widest + 40)
            pos = widget.findData(current)
            if pos < 0 and current is not None:
                widget.addItem(f"0x{current:X} (raw)", current)
                pos = widget.findData(current)
            if pos >= 0:
                widget.setCurrentIndex(pos)
            widget.blockSignals(False)
        if self._attack_behaviour_panel is not None:
            self._attack_behaviour_panel.cronos = self.registry.cronos_effects
            self._attack_behaviour_panel.refresh()
        if self._learn_panel is not None:
            self._learn_panel.refresh()
        if self._slot_panel is not None:
            self._slot_panel.fit()
