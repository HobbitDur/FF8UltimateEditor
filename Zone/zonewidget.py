import os

from PyQt6.QtCore import Qt, QTimer, QSettings
from PyQt6.QtGui import QIcon, QImage, QPixmap
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QListWidget, QGroupBox, QMessageBox, QSpinBox, QComboBox, QCheckBox,
                             QGridLayout, QScrollArea, QFormLayout, QPushButton, QPlainTextEdit, QToolTip,
                             QFileDialog)

from Common.filebinding import FileBinding
from Common.fileregistry import FileRegistry
from Common.kernelnamesource import KernelNameSource
from Common.pagefontsource import PageFontSource
from FF8GameData.gamedata import GameData
from FF8GameData.menu.magpage import (MagPageEntry, UNUSED_ID, VANILLA_PAPER_E1, VANILLA_PAPER_E2,
                                      paper_tile_vram)
from FF8GameData.menu.magpicture import is_added_slot, pc_picture_file_name
from SmallWidget.listsearchbar import ListSearchBar
from SmallWidget.fitwidth import fit_combo, fit_combo_popup, fit_list_width
from SmallWidget.valuecombo import ValueComboBox
from Zone.spritepicker import SpritePickerDialog
from Zone.zoneexevalues import EXE_VALUES, GROUPS
from Zone.zonemanager import (ZoneManager, TEXTURE_CATEGORIES, DUEL_MOVE_NAMES,
                              ANGELO_MOVE_NAMES, BOOK_TEXT_FIRST_RAW_FILE)
from Zone.zonerender import (PageRenderer, BUTTON_STYLE_BOXES, BUTTON_STYLE_ICONS,
                             CANVAS_WIDTH, CANVAS_HEIGHT)

PREVIEW_SCALE = 2

# The book text a page's text overlays read (mngrp raw file 87 + this). The Item menu's magazines
# always read 87, whatever the page says; the tutorial books read theirs.
BOOK_TEXT_FILES = [
    (0, "0: Book text (raw 87, the magazines)"),
    (1, "1: Battle tutorial (raw 88)"),
    (2, "2: Card rules and icons (raw 89)"),
    (3, "3: Chocobo World tutorial (raw 90)"),
]

# Menu_Magazine_LoadPageTexture adds a base slot only for the categories 0-6: any other value is
# "the page number is the slot". 7 is the first such value.
DIRECT_TEXTURE_CATEGORY = 7

# The file this editor edits. The open dialog filters on its exact name.
MAIN_FILE = "mmag.bin"

# The rest of the page is spread over other files, each edited in another tool and read
# here read-only through the registry (shared in every direction). Exact name -> what it
# adds. Each only fills in its own part of the manager, which the renderer reads as it draws.
COMPLEMENTARY_FILES = {
    "mngrp.bin": "the page art, the overlay sprites and the book text (needs mngrphd.bin beside it); "
                 "the book text and the pictures are edited here too",
    "kernel.bin": "Zell's Duel button combos, drawn on the Combat King pages",
    "mwepon.bin": "the weapon remodel item lists, drawn on the Weapons Monthly pages",
    "icon.sp1": "the button and item icons of those two lists (needs icon.TEX beside it)",
    "mitem.bin": "which type icon each remodel item uses",
    "sysfnt.TEX": "the menu font's glyphs, for the page text (boxes without it)",
    "sysfnt.tdw": "the menu font's glyph widths, for the page text",
    "FF8 exe": "the values the readers hardcode (footer, book text line height, Duel and remodel list "
               "spacing), edited in Exe values and saved as a .hext (the 2013 Steam FF8_EN.exe)",
}


BOOK_LINE_TOOLTIP = ("The book text line this slot shows, edited in mngrp.bin (written at Save).\n"
                     "A line can be shown by several pages: they all show the edit.")


class BookLineEdit(QPlainTextEdit):
    """A book text line's editor: what is pasted (from Word, a web page...) comes in as plain text the
    game's font can write, through `clean` (text -> (text, characters left out))."""

    def __init__(self, clean, parent=None):
        super().__init__(parent)
        self._clean = clean

    def insertFromMimeData(self, source):
        if not source.hasText():
            return
        text, dropped = self._clean(source.text())
        self.insertPlainText(text)
        if dropped:
            QToolTip.showText(self.mapToGlobal(self.cursorRect().bottomLeft()),
                              "Left out, the game's font has no: " + " ".join(dropped), self)


class ZoneWidget(QWidget):
    """mmag.bin editor: the in-menu magazine page definitions (Weapons Monthly,
    Combat King, Pet Pals, Occult Fan and the tutorial-menu books). Each entry
    describes one page view: text window, page picture, unlock fields and up to
    4 picture + 4 text overlays. Load mngrp.bin to preview the overlay texts.

    Named after Zone, the Forest Owls member and devoted magazine collector."""

    CRONOS_KEY = "zone/cronos_checkbox"

    def __init__(self, icon_path="Resources", game_data_folder="FF8GameData", file_registry=None):
        QWidget.__init__(self)

        if file_registry is None:  # The tool is used alone, it shares its files with nobody
            file_registry = FileRegistry()
        self.file_registry = file_registry

        self.game_data = GameData(game_data_folder)
        self.game_data.load_sysfnt_data()  # for the mngrp book-text preview
        self.manager = ZoneManager(self.game_data)
        self.current_entry_index = -1
        self.renderer = None  # Built once mngrp.bin is loaded (it carries the art)

        self.setWindowTitle("Zone")
        self.setWindowIcon(QIcon(os.path.join(icon_path, 'hobbitdur.ico')))

        # Files, driven by the shared header toolbar. mmag.bin is the edited file. mngrp.bin is a
        # complementary file Zone also edits - the book text and the page pictures, so a whole book
        # is made here - written by the shared Save only when one of those changed. The four others
        # (kernel/mwepon/icon.sp1/mitem) only decorate the pages and are read-only here - each is
        # edited in another tool (SolomonRing/Junkshop/Minimog/Kadowaki) and shared in every
        # direction through the registry.
        self.mmag_binding = FileBinding(MAIN_FILE, file_registry,
                                        load_callback=self.load_file, save_callback=self.save_file)
        self.companion_bindings = {
            "mngrp.bin": FileBinding("mngrp.bin", file_registry, load_callback=self._apply_mngrp,
                                     save_callback=self._save_mngrp, complementary=True),
            "kernel.bin": FileBinding("kernel.bin", file_registry, load_callback=self._apply_kernel,
                                      read_only=True),
            "mwepon.bin": FileBinding("mwepon.bin", file_registry, load_callback=self._apply_mwepon,
                                      read_only=True),
            "icon.sp1": FileBinding("icon.sp1", file_registry, load_callback=self._apply_icons,
                                    read_only=True),
            "mitem.bin": FileBinding("mitem.bin", file_registry, load_callback=self._apply_mitem,
                                     read_only=True),
            # The shared FF8 exe (ShumiTranslator, Cid, Fujin...): the values its code holds
            "FF8 exe": FileBinding("FF8 exe", file_registry, load_callback=self._apply_exe,
                                   file_filter="*.exe", read_only=True),
        }
        # The menu font: two more side files, opened like the others (never looked up elsewhere)
        self.font_source = PageFontSource(file_registry)
        self.companion_bindings["sysfnt.TEX"] = self.font_source.tex_binding
        self.companion_bindings["sysfnt.tdw"] = self.font_source.tdw_binding
        self.font_source.changed.connect(self._on_font_changed)
        # The same kernel.bin also names the weapons - the only source of those names.
        self.kernel_names = KernelNameSource(self.game_data, file_registry,
                                             binding=self.companion_bindings["kernel.bin"])
        self.kernel_names.changed.connect(self._on_kernel_names_changed)

        # Entry list (left), with a Ctrl+F search bar filtering it
        self.entry_list = QListWidget()
        self.entry_list.setFixedWidth(240)
        self.entry_list.currentRowChanged.connect(self._entry_changed)
        self.entry_search = ListSearchBar.wrap(self.entry_list)
        self.entry_search.column.layout().addWidget(self._build_page_buttons())

        # Entry form (right, scrollable)
        form_widget = QWidget()
        form_layout = QVBoxLayout()
        form_layout.addWidget(self._build_window_group())
        form_layout.addWidget(self._build_picture_group())
        form_layout.addWidget(self._build_text_and_texture_group())
        form_layout.addWidget(self._build_unlock_group())
        form_layout.addWidget(self._build_overlays_group())
        form_layout.addWidget(self._build_exe_values_group())
        # A field the game does not read on this page (or whose only known-good value is the retail one)
        # is shown greyed out, as in SolomonRing and the mmag2.bin tab; this box makes everything editable.
        self.unlock_check = QCheckBox("Unlock fields unused by the vanilla game")
        self.unlock_check.setToolTip(
            "Off (default): a field the game does not read on this page is shown - so you can see its value -\n"
            "but greyed out, so you cannot change something that does nothing:\n"
            "  - the weapon remodel list's position and spacing, while the page unlocks no weapon;\n"
            "  - the Duel combo's position, while the page teaches no Duel move;\n"
            "  - the paper tile E1 / E2: only the retail 0x00 / 0xC0 (the parchment) is known to work, other\n"
            "    values tile another part of VRAM in the wrong colours.\n"
            "On: every field becomes editable, for a mod that gave those bytes a purpose.\n"
            "This only changes what the form lets you edit; loading and saving are identical either way.")
        self.unlock_check.toggled.connect(self._update_field_states)
        # Cronos's BookLineSpacing.dll makes byte 0x19 the page's text line spacing too
        self.settings = QSettings("HobbitDur", "FF8UltimateEditor")
        self.cronos_check = QCheckBox("Cronos")
        self.cronos_check.setToolTip(
            "The Cronos mod's BookLineSpacing.dll: byte 0x19 of a page (vanilla: the weapon remodel list's line\n"
            "spacing, 16 on the Weapons Monthly pages, 0 elsewhere) is also the line spacing of its text overlays,\n"
            "0 = the game's 16. Ticked: that Line spacing is edited with the text overlays and the preview draws\n"
            "the text with it. Only where the field is shown changes: the values loaded and saved are the same.")
        self.cronos_check.setChecked(self.settings.value(self.CRONOS_KEY, defaultValue=False, type=bool))
        self.cronos_check.toggled.connect(self._set_cronos)
        switch_row = QHBoxLayout()
        switch_row.addWidget(self.unlock_check)
        switch_row.addWidget(self.cronos_check)
        switch_row.addStretch(1)
        form_layout.insertLayout(0, switch_row)
        form_layout.addStretch(1)
        form_widget.setLayout(form_layout)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(form_widget)

        self.editor_container = QWidget()
        editor_layout = QHBoxLayout()
        editor_layout.addWidget(self.entry_search.column)
        editor_layout.addWidget(scroll, 1)  # the form takes the spare width: the preview has a fixed size
        editor_layout.addWidget(self._build_preview_group())
        self.editor_container.setLayout(editor_layout)
        self.editor_container.setEnabled(False)

        main_layout = QVBoxLayout()
        main_layout.addWidget(self.editor_container)
        self.setLayout(main_layout)

        self._connect_live_preview()
        self._set_cronos(self.cronos_check.isChecked())  # places the line spacing, greys the unused fields
        self.weapon_combo.currentIndexChanged.connect(self._update_field_states)
        self.duel_combo.currentIndexChanged.connect(self._update_field_states)
        # Pick up anything another tool already opened: mmag.bin, or any of the shared companions
        # (e.g. mngrp.bin from Shiva, kernel.bin from SolomonRing).
        self.mmag_binding.load_opened_file()
        for binding in self.companion_bindings.values():
            binding.load_opened_file()

    def file_bindings(self):
        """The files the shared header toolbar drives for this tab: mmag.bin (edited) and the
        read-only complementary files it renders from (mngrp.bin's book text and pictures are
        edited here too)."""
        return [self.mmag_binding, *self.companion_bindings.values()]

    def _build_page_buttons(self):
        """"+ Add page" / "- Remove last page" under the page list: a new book's pages go at the end."""
        self.add_page_button = QPushButton("+ Add page (copy of this one)")
        self.remove_page_button = QPushButton("- Remove last page")
        self.page_count_label = QLabel()
        self.page_count_label.setStyleSheet("font-size: 9pt;")
        self.page_count_label.setWordWrap(True)
        tooltip = ("A new book is a range of pages at the end of mmag.bin: add them here, then point its\n"
                   "item at the first and last one (Kadowaki, item type \"Magazine\"). A page starts as a\n"
                   "copy of the selected one, so its layout, picture and texts are there to edit.\n"
                   f"Up to {ZoneManager.MAX_ENTRY_COUNT} pages (a page number is one byte). Only the pages "
                   f"added after the game's {ZoneManager.VANILLA_ENTRY_COUNT} can be removed, from the last one.")
        for widget in (self.add_page_button, self.remove_page_button, self.page_count_label):
            widget.setToolTip(tooltip)
        self.add_page_button.clicked.connect(self._add_page)
        self.remove_page_button.clicked.connect(self._remove_last_page)
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.add_page_button)
        layout.addWidget(self.remove_page_button)
        layout.addWidget(self.page_count_label)
        self._update_page_buttons()
        return box

    def _update_page_buttons(self):
        count = len(self.manager.entries)
        self.add_page_button.setEnabled(self.manager.can_add_entry())
        self.remove_page_button.setEnabled(self.manager.can_remove_entry())
        self.page_count_label.setText(f"{count} / {ZoneManager.MAX_ENTRY_COUNT} pages (0-{count - 1})"
                                      if count else "")

    def _add_page(self):
        self._apply_form_to_entry()
        source = self.current_entry_index
        index = self.manager.add_entry(copy_of=source)
        if index is None:
            return
        self._refresh_text_choices()  # the copy's text overlays have new lines
        if 0 <= source < len(self.manager.entries):
            old_ids = [overlay.id for overlay in self.manager.entries[source].text_overlays]
            new_ids = [overlay.id for overlay in self.manager.entries[index].text_overlays]
            kept = [slot + 1 for slot, (old, new) in enumerate(zip(old_ids, new_ids))
                    if old == new and old != UNUSED_ID]
            if kept:
                QMessageBox.warning(self, "Zone - book text",
                                    f"Text overlay slot {', '.join(map(str, kept))} of the new page still shows the "
                                    f"line of page {source}: " +
                                    ("open mngrp.bin to give the new page its own lines."
                                     if not self.manager.mngrp_loaded else
                                     "this book text has no room for another line.") +
                                    " Editing that line changes both pages.")
        self.entry_list.addItem(f"{index}: {self.manager.entry_name(index)}")
        fit_list_width(self.entry_list)
        self.entry_list.setCurrentRow(index)
        self._update_page_buttons()
        self._mark_edited()

    def _remove_last_page(self):
        self._apply_form_to_entry()
        if not self.manager.remove_last_entry():
            return
        last = self.entry_list.count() - 1
        if self.current_entry_index == last:
            self.current_entry_index = -1  # Its form must not be written into the page now gone
        self.entry_list.takeItem(last)
        self._update_page_buttons()
        self._mark_edited()

    def _mark_edited(self):
        dirty_state = getattr(self, "dirty_state", None)
        if dirty_state is not None:
            dirty_state.mark()

    def _build_preview_group(self):
        self.preview_label = QLabel()
        self.preview_label.setFixedSize(CANVAS_WIDTH * PREVIEW_SCALE, CANVAS_HEIGHT * PREVIEW_SCALE)
        self.preview_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_label.setText("Open mmag.bin to render a page")
        self.preview_label.setToolTip(
            "The page as the menu draws it, redrawn as you edit. The art, the paper mat and the "
            "text are the real thing; the window background is a flat stand-in "
            "(see Zone/zonerender.py).")

        # The engine picks the Duel button glyph through the player's key config, so
        # there is no single right answer here: let whoever is looking decide.
        self.button_icon_combo = QComboBox()
        self.button_icon_combo.addItem("PlayStation pad (icon.sp1)", BUTTON_STYLE_ICONS)
        self.button_icon_combo.addItem("Plain boxes", BUTTON_STYLE_BOXES)
        self.button_icon_combo.setToolTip(
            "<b>Which glyph to draw for Zell's Duel combo.</b><br><br>"
            "This is a setup from the game, not something mmag.bin decides: the engine looks the "
            "button icons up through the player's <b>key config</b>, so two players can see "
            "different glyphs on the same Combat King page.<br><br>"
            "<b>PlayStation pad</b> draws what icon.sp1 ships with (ids 128-143), which is the "
            "default.<br>"
            "<b>Plain boxes</b> claims nothing and just shows where the buttons land.")
        self.button_icon_combo.currentIndexChanged.connect(self._button_icon_style_changed)

        # A render is ~5 ms, so this only coalesces bursts (holding a spin box arrow,
        # typing a value): 40 ms is well under the threshold where a redraw stops
        # feeling immediate.
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(40)
        self._preview_timer.timeout.connect(self._refresh_preview)

        group = QGroupBox("Page preview")
        layout = QVBoxLayout()
        layout.addWidget(self.preview_label)
        # Says which font side file is missing (the text is boxes without them)
        self.font_notice = QLabel(self.font_source.notice())
        self.font_notice.setWordWrap(True)
        self.font_notice.setStyleSheet("color: #c07000;")
        self.font_notice.setMaximumWidth(CANVAS_WIDTH * PREVIEW_SCALE)
        layout.addWidget(self.font_notice)
        button_icon_layout = QHBoxLayout()
        button_icon_layout.addWidget(QLabel("Duel buttons:"))
        button_icon_layout.addWidget(self.button_icon_combo)
        button_icon_layout.addStretch(1)
        layout.addLayout(button_icon_layout)
        layout.addStretch(1)
        group.setLayout(layout)
        return group

    def _button_icon_style_changed(self):
        if self.renderer is not None:
            self.renderer.button_icon_style = self.button_icon_combo.currentData()
        self._refresh_preview()

    def _connect_live_preview(self):
        """Redraw the preview whenever any form value changes.

        _fill_form_from_entry blocks these signals while it repopulates the form,
        so switching entries redraws once (from _entry_changed) rather than once
        per field."""
        for widget in self._form_widgets():
            if isinstance(widget, QSpinBox):
                widget.valueChanged.connect(self._schedule_preview)
            elif isinstance(widget, ValueComboBox):
                # valueChanged, not currentIndexChanged: setValue (the sprite picker) changes the
                # current item with its signals blocked, and announces the new value only through it
                widget.valueChanged.connect(self._schedule_preview)
            elif isinstance(widget, QComboBox):
                widget.currentIndexChanged.connect(self._schedule_preview)
            elif isinstance(widget, QCheckBox):
                widget.toggled.connect(self._schedule_preview)

    def _schedule_preview(self):
        self._preview_timer.start()  # Restarts the countdown on every change

    @staticmethod
    def _spin16():
        spin = QSpinBox()
        spin.setRange(0, 0xFFFF)
        return spin

    @staticmethod
    def _spin8(hex_display=False):
        spin = QSpinBox()
        spin.setRange(0, 0xFF)
        if hex_display:
            spin.setDisplayIntegerBase(16)
            spin.setPrefix("0x")
        return spin

    EXE_VALUES_TIP = (
        "Values the game's code holds, not mmag.bin: they apply to every page. They are read from the\n"
        "FF8 exe (opened like the other files, shared with ShumiTranslator, Cid, Fujin...).\n"
        "The preview draws with them. Save .hext writes the ones edited from the exe's as a .hext patch\n"
        "(FFNx applies it at start; put it in the mod's hext folder). Open .hext applies one over the exe's.\n"
        "The addresses are the 2013 Steam English exe's (FF8_EN.exe): the patch does not fit the other languages.")
    EXE_NOTE_CLOSED = "Open the FF8 exe (FF8_EN.exe) to read and edit these values, which its code holds for every page."
    EXE_NOTE_OPEN = "Read from {}: edit them here, then Save .hext."

    def _build_exe_values_group(self):
        """The values the readers hardcode in FF8_EN.exe (Zone.zoneexevalues), edited as a .hext."""
        group = QGroupBox("Exe values (FF8_EN.exe, saved as a .hext)")
        group.setToolTip(self.EXE_VALUES_TIP)
        layout = QVBoxLayout()
        self.exe_source = ""  # file name of the exe the values were read from
        self.exe_note = QLabel(self.EXE_NOTE_CLOSED)
        self.exe_note.setWordWrap(True)
        layout.addWidget(self.exe_note)
        self.exe_fields = QWidget()
        fields_layout = QVBoxLayout()
        fields_layout.setContentsMargins(0, 0, 0, 0)
        self.exe_spins = {}
        for group_name in GROUPS:  # one box per set of values that work together
            box = QGroupBox(group_name)
            row = QGridLayout()
            specs = [spec for spec in EXE_VALUES if spec.group == group_name]
            position = 0
            for spec in specs:
                spin = QSpinBox()
                spin.setRange(spec.minimum, spec.maximum)
                spin.setValue(spec.vanilla)
                tip = f"{spec.tooltip}\nIn the vanilla game: {spec.vanilla}."
                spin.setToolTip(tip)
                label = QLabel(spec.label)
                label.setToolTip(tip)
                spin.valueChanged.connect(lambda value, key=spec.key: self._exe_value_changed(key, value))
                self.exe_spins[spec.key] = spin
                row.addWidget(label, position // 2, 2 * (position % 2))
                row.addWidget(spin, position // 2, 2 * (position % 2) + 1)
                position += 1
            row.setColumnStretch(4, 1)
            box.setLayout(row)
            fields_layout.addWidget(box)
        buttons = QHBoxLayout()
        open_button = QPushButton("Open .hext...")
        open_button.setToolTip("Apply the values a .hext made here sets over the exe's (its other lines are ignored).")
        open_button.clicked.connect(self._open_exe_hext)
        save_button = QPushButton("Save .hext...")
        save_button.setToolTip("Write the values edited from the exe's (only those) as a .hext patch for FF8_EN.exe.")
        save_button.clicked.connect(self._save_exe_hext)
        for button in (open_button, save_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        fields_layout.addLayout(buttons)
        self.exe_fields.setLayout(fields_layout)
        self.exe_fields.setEnabled(False)  # until an exe is read
        layout.addWidget(self.exe_fields)
        group.setLayout(layout)
        return group

    def _exe_value_changed(self, key, value):
        self.manager.exe_values.set(key, value)
        self._schedule_preview()

    def _show_exe_values(self):
        """The values in use, and whether they can be edited (an exe was read)."""
        loaded = self.manager.exe_values.exe_loaded
        self.exe_fields.setEnabled(loaded)
        self.exe_note.setText(self.EXE_NOTE_OPEN.format(self.exe_source) if loaded else self.EXE_NOTE_CLOSED)
        for key, spin in self.exe_spins.items():
            spin.blockSignals(True)
            spin.setValue(self.manager.exe_values[key])
            spin.blockSignals(False)
        self._schedule_preview()

    def _open_exe_hext(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "Open the exe values' .hext", "", "Hext (*.hext *.txt)")
        if not file_path:
            return
        try:
            with open(file_path, encoding="utf-8") as hext_file:
                found = self.manager.exe_values.load_hext(hext_file.read())
        except (OSError, UnicodeDecodeError, ValueError) as error:
            QMessageBox.warning(self, "Open .hext", f"Cannot read {file_path}:\n{error}")
            return
        self._sync_cronos_line_height()
        self._show_exe_values()
        if not found:
            QMessageBox.information(self, "Open .hext", "This .hext sets none of these values: they stay the exe's.")

    def _save_exe_hext(self):
        if not self.manager.exe_values.changed():
            QMessageBox.information(self, "Save .hext", "Every value is the exe's: there is nothing to patch.")
            return
        file_path, _ = QFileDialog.getSaveFileName(self, "Save the exe values as a .hext", "ZoneExeValues.hext",
                                                   "Hext (*.hext)")
        if not file_path:
            return
        try:
            with open(file_path, "w", encoding="utf-8", newline="\n") as hext_file:
                hext_file.write(self.manager.exe_values.hext_text())
        except OSError as error:
            QMessageBox.warning(self, "Save .hext", f"Cannot write {file_path}:\n{error}")

    def _sync_cronos_line_height(self):
        """Cronos's BookLineSpacing.dll replaces the line break instruction the line height is in: with
        Cronos that value stays the game's (a .hext on those bytes would stop the DLL from installing)."""
        spin = self.exe_spins["book_line_height"]
        cronos = self.cronos_check.isChecked()
        if cronos:
            self.manager.exe_values.reset_value("book_line_height")
            spin.blockSignals(True)
            spin.setValue(self.manager.exe_values["book_line_height"])
            spin.blockSignals(False)
        spin.setEnabled(not cronos)

    def _build_window_group(self):
        self.window_x = self._spin16()
        self.window_y = self._spin16()
        self.window_w = self._spin16()
        self.window_h = self._spin16()
        group = QGroupBox("Text window (retail: 24,8 336x184/208)")
        layout = QHBoxLayout()
        for label, spin in (("X", self.window_x), ("Y", self.window_y),
                            ("Width", self.window_w), ("Height", self.window_h)):
            layout.addWidget(QLabel(label))
            layout.addWidget(spin)
        layout.addStretch(1)
        group.setLayout(layout)
        return group

    def _build_picture_group(self):
        self.pic_x = self._spin16()
        self.pic_y = self._spin16()
        self.pic_w = self._spin16()
        self.pic_h = self._spin16()
        self.pic_tint_r = self._spin8()
        self.pic_tint_g = self._spin8()
        self.pic_tint_b = self._spin8()
        group = QGroupBox("Paper mat: the tinted rectangle drawn behind the page art "
                          "(width/height 0 = not drawn; the tint is /128, multiplied by the zoom)")
        layout = QHBoxLayout()
        for label, spin in (("X", self.pic_x), ("Y", self.pic_y),
                            ("Width", self.pic_w), ("Height", self.pic_h),
                            ("Tint R", self.pic_tint_r), ("Tint G", self.pic_tint_g),
                            ("Tint B", self.pic_tint_b)):
            layout.addWidget(QLabel(label))
            layout.addWidget(spin)
        layout.addStretch(1)
        group.setLayout(layout)
        return group

    def _build_text_and_texture_group(self):
        paper_tip = (
            "Where the paper the window is tiled with is read from in VRAM: a 32x32 tile, repeated.\n"
            "E1 (byte 0x13) is its X, E2 (byte 0x14) its Y; the game builds the GPU texture page (E1)\n"
            "and texture window (E2) of the paper sprites from them. Every retail page has 0x00 / 0xC0:\n"
            "VRAM (896,192), the parchment tile (mngrp.bin raw file 12).\n"
            "Another value reads another part of VRAM (e.g. E2 0x00-0xA0: a piece of the page picture,\n"
            "with the paper's palette, so in the wrong colours). The preview always draws the parchment.")
        self.paper_a = self._spin8(hex_display=True)
        self.paper_a.setToolTip(paper_tip)
        self.paper_b = self._spin8(hex_display=True)
        self.paper_b.setToolTip(paper_tip)
        self.paper_label = QLabel()

        self.text_file = ValueComboBox(fallback="another mngrp.bin string section")
        self.text_file.set_choices(BOOK_TEXT_FILES)
        self.text_file.valueChanged.connect(self._text_file_changed)
        self.text_file_label = QLabel()

        # The page picture is stored as two bytes: a group (texture category: each magazine has its own
        # run of mngrp slots) and a number in that group. The game adds the group's first slot.
        self.texture_category = QComboBox()
        for category, (name, base) in TEXTURE_CATEGORIES.items():
            self.texture_category.addItem(f"{category}: {name} (from slot {base})", category)
        # Any other category takes the number as the mngrp slot itself
        self.texture_category.addItem(f"{DIRECT_TEXTURE_CATEGORY}: Any slot (number = mngrp slot)",
                                      DIRECT_TEXTURE_CATEGORY)
        self.texture_category.setToolTip(
            "Picture group (the file's \"texture category\"): each magazine keeps its pictures in its own run of\n"
            "mngrp.bin slots, and the page's picture number counts from the group's first slot.\n"
            "\"Any slot\" takes the number as the slot itself: that is how a page reaches a picture added in\n"
            "Shiva > Magazine pictures (slots 206-255).")
        self.texture_category.currentIndexChanged.connect(self._texture_category_changed)
        fit_combo(self.texture_category, 18)
        self.texture_page = ValueComboBox(fallback="no picture on PC")
        self.texture_page.setToolTip(
            "The picture shown behind the page (the file's \"texture page\": not the book's page number).\n"
            "Listed: the pictures this group reaches, by number in the group and PC file. A value kept\n"
            "from the file but showing no picture on PC is marked so.")
        self.texture_page.valueChanged.connect(self._update_resolved_labels)
        self.texture_label = QLabel()
        self.texture_label.setWordWrap(True)
        self.picture_note = QLabel(
            "A page shows one 256x192 picture; the picture overlays below cut pieces out of it. To add a "
            "picture of your own, or replace or export one, use Shiva > Magazine pictures, save there, then "
            "reload mngrp.bin here: an added picture is listed under \"Any slot\".")
        self.picture_note.setWordWrap(True)
        self.picture_note.setStyleSheet("color: gray;")

        self.footer_flag = QCheckBox("Draw the footer line (the “to scroll” hint of the multi-page books)")

        group = QGroupBox("Paper, book text and page picture")
        layout = QFormLayout()
        paper_layout = QHBoxLayout()
        paper_layout.addWidget(QLabel("E1 (X)"))
        paper_layout.addWidget(self.paper_a)
        paper_layout.addWidget(QLabel("E2 (Y)"))
        paper_layout.addWidget(self.paper_b)
        paper_layout.addWidget(self.paper_label)
        paper_layout.addStretch(1)
        layout.addRow("Paper tile in VRAM:", paper_layout)
        self.paper_a.valueChanged.connect(self._update_paper_label)
        self.paper_b.valueChanged.connect(self._update_paper_label)
        self._update_paper_label()
        text_layout = QHBoxLayout()
        text_layout.addWidget(self.text_file)
        text_layout.addWidget(self.text_file_label)
        text_layout.addStretch(1)
        layout.addRow("Text file index:", text_layout)
        texture_layout = QHBoxLayout()
        texture_layout.addWidget(QLabel("Group"))
        texture_layout.addWidget(self.texture_category)
        texture_layout.addWidget(QLabel("Picture"))
        texture_layout.addWidget(self.texture_page)
        texture_layout.addStretch(1)
        layout.addRow("Page picture:", texture_layout)
        layout.addRow("", self.texture_label)
        layout.addRow("", self.picture_note)
        layout.addRow("", self.footer_flag)
        group.setLayout(layout)
        return group

    def _build_unlock_group(self):
        self.weapon_combo = QComboBox()
        self.weapon_notice = KernelNameSource.make_notice("weapon")

        self.duel_combo = QComboBox()
        self.duel_combo.addItem("None", UNUSED_ID)
        for move_id, name in enumerate(DUEL_MOVE_NAMES):
            self.duel_combo.addItem(f"{move_id}: {name}", move_id)

        self.angelo_combo = QComboBox()
        self.angelo_combo.addItem("None", UNUSED_ID)
        for move_id, name in enumerate(ANGELO_MOVE_NAMES):
            self.angelo_combo.addItem(f"{move_id}: {name}", move_id)
        fit_combo(self.weapon_combo, 18)  # the names in full (the weapon list is refilled later)
        fit_combo(self.duel_combo, 18)
        fit_combo(self.angelo_combo, 18)

        self.weapon_spacing = self._spin8()
        self.weapon_list_x = self._spin16()
        self.weapon_list_y = self._spin8()
        self.weapon_qty_x = self._spin8()
        self.duel_x = self._spin16()
        self.duel_y = self._spin8()

        group = QGroupBox("Unlocks (item-menu reader only: reading the page unlocks these)")
        layout = QVBoxLayout()
        # One box per unlock: each value in a box only works with that box's move or weapon
        weapon_box = QGroupBox("Weapon: unlocked, and its remodel list drawn (mwepon.bin, Weapons Monthly)")
        weapon_box_layout = QVBoxLayout()
        weapon_layout = QHBoxLayout()
        weapon_layout.addWidget(self.weapon_combo)
        weapon_layout.addWidget(QLabel("List X"))
        weapon_layout.addWidget(self.weapon_list_x)
        weapon_layout.addWidget(QLabel("Y"))
        weapon_layout.addWidget(self.weapon_list_y)
        weapon_layout.addWidget(QLabel("Qty column +X"))
        weapon_layout.addWidget(self.weapon_qty_x)
        # Byte 0x19: here, or with the text overlays when Cronos's BookLineSpacing.dll spaces the text with it
        self.spacing_label = QLabel("Line spacing")
        self.spacing_box = QWidget()
        spacing_layout = QHBoxLayout(self.spacing_box)
        spacing_layout.setContentsMargins(0, 0, 0, 0)
        spacing_layout.addWidget(self.spacing_label)
        spacing_layout.addWidget(self.weapon_spacing)
        self.weapon_spacing_slot = QHBoxLayout()
        self.weapon_spacing_slot.setContentsMargins(0, 0, 0, 0)
        weapon_layout.addLayout(self.weapon_spacing_slot)
        weapon_layout.addStretch(1)
        weapon_box_layout.addLayout(weapon_layout)
        weapon_box_layout.addWidget(self.weapon_notice)
        weapon_box.setLayout(weapon_box_layout)
        layout.addWidget(weapon_box)
        duel_box = QGroupBox("Zell Duel move: learnt, and its button combo drawn (kernel.bin, Combat King)")
        duel_layout = QHBoxLayout()
        duel_layout.addWidget(self.duel_combo)
        duel_layout.addWidget(QLabel("Combo X"))
        duel_layout.addWidget(self.duel_x)
        duel_layout.addWidget(QLabel("Y"))
        duel_layout.addWidget(self.duel_y)
        duel_layout.addStretch(1)
        duel_box.setLayout(duel_layout)
        layout.addWidget(duel_box)
        angelo_box = QGroupBox("Angelo move: learnt, nothing drawn (Pet Pals)")
        angelo_layout = QHBoxLayout()
        angelo_layout.addWidget(self.angelo_combo)
        angelo_layout.addStretch(1)
        angelo_box.setLayout(angelo_layout)
        layout.addWidget(angelo_box)
        group.setLayout(layout)
        # Only now: the notice is shown while no kernel.bin is open, and a label shown before it
        # has a parent pops up as its own little window for an instant at start-up
        self._fill_weapon_combo(UNUSED_ID)
        return group

    def _build_overlays_group(self):
        self.new_line_buttons = []
        self.sprite_pick_buttons = []
        group = QGroupBox("Overlays (id 255 = unused slot)")
        layout = QVBoxLayout()
        # One box per kind of overlay: the slots of a box are drawn together
        picture_box = QGroupBox("Picture overlays (SP2 sprite)")
        picture_layout = QVBoxLayout()
        self.pic_overlay_spins = self._build_overlay_rows(picture_layout)
        picture_box.setLayout(picture_layout)
        layout.addWidget(picture_box)
        text_box = QGroupBox("Text overlays (book-text line, edited in place)")
        text_layout = QVBoxLayout()
        self.text_spacing_slot = QHBoxLayout()  # the line spacing, with the Cronos box ticked
        self.text_spacing_slot.setContentsMargins(0, 0, 0, 0)
        spacing_row = QHBoxLayout()
        spacing_row.addLayout(self.text_spacing_slot)
        spacing_row.addStretch(1)
        text_layout.addLayout(spacing_row)
        self.text_overlay_spins = self._build_overlay_rows(text_layout, with_preview=True)
        text_box.setLayout(text_layout)
        layout.addWidget(text_box)
        group.setLayout(layout)
        return group

    def _build_overlay_rows(self, layout, with_preview=False):
        """One packed line per slot (fields at their natural width, then the spare space, as in
        the other groups); a text slot has its line's editor under it."""
        spins = []
        for slot in range(MagPageEntry.NB_OVERLAY_SLOTS):
            x_spin = self._spin16()
            y_spin = self._spin8()
            # The id picks a sprite of the picture (its size shown) or a book text line (its start)
            id_spin = ValueComboBox(fallback="no such line" if with_preview else "no such sprite",
                                    min_chars=30 if with_preview else 16)
            id_spin.set_choices([(UNUSED_ID, f"{UNUSED_ID}: unused")])
            id_spin.setToolTip("A book text line of the page's text file: its id and its start" if with_preview else
                               "A sprite of the SP2 table (Shiva, Sprites): a rectangle cropped out of the page's\n"
                               "picture, its id and its size. The size is the sprite's, not the page's: drawn 1:1.")
            # One box per slot: its position, what it shows and (text) the line itself
            slot_box = QGroupBox(f"Slot {slot + 1}")
            slot_layout = QVBoxLayout()
            row = QHBoxLayout()
            row.addWidget(QLabel("X"))
            row.addWidget(x_spin)
            row.addWidget(QLabel("Y"))
            row.addWidget(y_spin)
            row.addSpacing(8)
            row.addWidget(QLabel("ID"))
            row.addWidget(id_spin)
            preview = None
            if with_preview:
                new_line = QPushButton("New line")
                new_line.setToolTip("Add a line at the end of the book text (the next id) and show it here")
                new_line.clicked.connect(lambda _checked=False, s=slot: self._new_text_line(s))
                row.addWidget(new_line)
                self.new_line_buttons.append(new_line)
                id_spin.valueChanged.connect(self._update_resolved_labels)
            else:
                pick = QPushButton("Pick sprite...")
                pick.setToolTip("Choose the sprite on the page's whole picture, with every sprite's rectangle shown")
                pick.clicked.connect(lambda _checked=False, s=slot: self._pick_sprite(s))
                row.addWidget(pick)
                self.sprite_pick_buttons.append(pick)
            row.addStretch(1)
            slot_layout.addLayout(row)
            if with_preview:
                # The line itself, edited in place in mngrp.bin's book text, under its slot's fields
                preview = BookLineEdit(self._clean_paste)
                preview.setFixedHeight(56)
                preview.setFixedWidth(520)
                preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
                preview.setPlaceholderText("unused slot (id 255)")
                preview.setToolTip(BOOK_LINE_TOOLTIP)
                preview.textChanged.connect(lambda s=slot: self._text_edited(s))
                editor_row = QHBoxLayout()
                editor_row.addWidget(preview)
                editor_row.addStretch(1)
                slot_layout.addLayout(editor_row)
            slot_box.setLayout(slot_layout)
            layout.addWidget(slot_box)
            spins.append((x_spin, y_spin, id_spin, preview))
        return spins

    def _pick_sprite(self, slot):
        """Open the sprite picker on this page's picture and put the chosen sprite in the slot."""
        _x_spin, _y_spin, id_spin, _preview = self.pic_overlay_spins[slot]
        picture = None
        if self.renderer is not None and 0 <= self.current_entry_index < len(self.manager.entries):
            self._apply_form_to_entry()
            tim = self.renderer.page_texture(self.manager.entries[self.current_entry_index])
            picture = tim.image if tim is not None else None
        sprites = self.manager.get_sp2_sprites() if self.manager.mngrp_loaded else None
        dialog = SpritePickerDialog(picture, sprites, current_id=id_spin.value(), parent=self)
        if dialog.exec() and dialog.selected_id() != id_spin.value():
            id_spin.setValue(dialog.selected_id())  # -> valueChanged: the preview redraws
            self._mark_edited()  # the dirty tracking only hears the user's own clicks in the combo

    # --- the choice lists (filled from mngrp.bin: pictures, sprites, book text lines) ----------

    def _text_file_changed(self, _value):
        self._refresh_text_choices()
        self._update_resolved_labels()

    def _texture_category_changed(self, _index):
        self._refresh_page_choices()
        self._update_resolved_labels()

    def _refresh_choices(self):
        self._refresh_page_choices()
        self._refresh_sprite_choices()
        self._refresh_text_choices()

    def _refresh_page_choices(self):
        """The pages this category reaches that show a picture on PC: page = slot - its first slot."""
        category = self.texture_category.currentData()
        base = TEXTURE_CATEGORIES[category][1] if category in TEXTURE_CATEGORIES else 0
        choices = []
        for page in range(256):
            slot = base + page
            if slot > 255:
                break
            name = pc_picture_file_name(slot)
            if name is None or (is_added_slot(slot) and not self.manager.has_added_picture(slot)):
                continue
            added = " (added)" if is_added_slot(slot) else ""
            label = f"{page}: {name}{added}" if category in TEXTURE_CATEGORIES else f"{slot}: {name}{added}"
            choices.append((page, label))
        self.texture_page.set_choices(choices)

    def _refresh_sprite_choices(self):
        choices = [(UNUSED_ID, f"{UNUSED_ID}: unused")]
        sprites = self.manager.get_sp2_sprites() if self.manager.mngrp_loaded else None
        for sprite in sprites or []:
            if not sprite.used or not sprite.quads or sprite.sprite_id == UNUSED_ID:
                continue
            width = max(q.dx + q.width for q in sprite.quads) - min(q.dx for q in sprite.quads)
            height = max(q.dy + q.height for q in sprite.quads) - min(q.dy for q in sprite.quads)
            choices.append((sprite.sprite_id, f"{sprite.sprite_id}: {width}x{height}"))
        for _x_spin, _y_spin, id_spin, _preview in self.pic_overlay_spins:
            id_spin.set_choices(choices)

    @staticmethod
    def _line_label(text_id, text):
        text = " ".join(text.replace("\\n", " / ").split()) or "(empty)"  # the titles pad with spaces
        return f"{text_id}: {text[:36] + '...' if len(text) > 36 else text}"

    def _refresh_text_choices(self):
        texts = self.manager.get_book_texts(self.text_file.value()) if self.manager.mngrp_loaded else []
        choices = [(UNUSED_ID, f"{UNUSED_ID}: unused")]
        choices += [(text_id, self._line_label(text_id, text)) for text_id, text in enumerate(texts)
                    if text_id != UNUSED_ID]
        for _x_spin, _y_spin, id_spin, _preview in self.text_overlay_spins:
            id_spin.set_choices(choices)

    def _picture_slot(self):
        category = self.texture_category.currentData()
        if category in TEXTURE_CATEGORIES:
            return TEXTURE_CATEGORIES[category][1] + self.texture_page.value()
        return self.texture_page.value()

    def _pages_sharing_picture(self, raw_file):
        """The other pages (entry numbers) whose picture is that mngrp slot: an issue's pages share one."""
        return [index for index, entry in enumerate(self.manager.entries)
                if index != self.current_entry_index and self.manager.texture_raw_file(entry) == raw_file]

    @staticmethod
    def _page_ranges(numbers):
        """1, 2, 3, 7 -> "1-3, 7"."""
        ranges = []
        for number in sorted(numbers):
            if ranges and number == ranges[-1][1] + 1:
                ranges[-1][1] = number
            else:
                ranges.append([number, number])
        return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in ranges)

    def _text_edited(self, slot):
        """The user typed in a text overlay's line: write it into the book text and redraw."""
        _x_spin, _y_spin, id_spin, editor = self.text_overlay_spins[slot]
        text_id = id_spin.value()
        if text_id == UNUSED_ID or not self.manager.mngrp_loaded:
            return
        # A character the font cannot draw (or a {tag} being typed) cannot be written: keep the line
        # as it is and say why, until the text is writable again
        bad = self.manager.unwritable_chars(editor.toPlainText())
        editor.setStyleSheet("QPlainTextEdit { border: 1px solid #c00000; }" if bad else "")
        editor.setToolTip(("Not written: the game's font has no " + " ".join(bad) + "\n\n" if bad else "")
                          + BOOK_LINE_TOOLTIP)
        if bad:
            return
        if self.manager.set_book_text(text_id, editor.toPlainText(), self.text_file.value()):
            label = self._line_label(text_id, self.manager.to_game_text(editor.toPlainText()))
            for _x, _y, other_id_spin, _editor in self.text_overlay_spins:
                other_id_spin.set_label(text_id, label)
            self._mark_edited()
            self._schedule_preview()

    def _clean_paste(self, text):
        return self.manager.clean_pasted_text(text)

    def _new_text_line(self, slot):
        text_id = self.manager.add_book_text("", self.text_file.value())
        if text_id is None:
            QMessageBox.warning(self, "Zone - book text",
                                "No line can be added: open mngrp.bin, or this book text already holds the "
                                "256 lines the pages can point at.")
            return
        self._mark_edited()
        self._refresh_text_choices()  # the new line is one of them now
        _x_spin, _y_spin, id_spin, editor = self.text_overlay_spins[slot]
        id_spin.setValue(text_id)  # -> the labels and the preview follow
        editor.setFocus()

    def load_file(self, file_name):
        """Load mmag.bin, the file this editor edits (path from the shared file toolbar)."""
        try:
            self._load_mmag(file_name)
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, "Error", f"Could not load {os.path.basename(file_name)}:\n{e}")
            return
        self._refresh_preview()

    def _load_mmag(self, file_name):
        self.manager.load_file(file_name)
        self.editor_container.setEnabled(True)
        self.current_entry_index = -1
        self.entry_list.clear()
        for index in range(len(self.manager.entries)):
            self.entry_list.addItem(f"{index}: {self.manager.entry_name(index)}")
        fit_list_width(self.entry_list)  # every page name shown in full
        self._update_page_buttons()
        self.entry_search.select_first_match()  # Row 0, or the first match if a search is typed in
        self._autoload_complementary(file_name)

    def _autoload_complementary(self, main_path):
        """Share each complementary file that sits next to the opened mmag.bin, so a page renders
        straight away and the tool that edits each one picks it up too. One another tool already
        shared is kept (single source of truth)."""
        folder = os.path.dirname(main_path)
        for name, binding in self.companion_bindings.items():
            if binding.current_path:  # keep whatever another tool already shared
                continue
            candidate = os.path.join(folder, name)
            if os.path.exists(candidate):
                binding.open_path(candidate)  # publish -> load here and in the tool that edits it

    def _apply_mngrp(self, file_name):
        """Load a shared mngrp.bin (its binding's callback). The font is not taken from its
        folder: sysfnt.TEX / sysfnt.tdw are side files of their own (font_source)."""
        try:
            self.manager.load_mngrp(file_name)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Could not load mngrp.bin", str(e))
            return
        self.renderer = PageRenderer(self.manager, button_icon_style=self.button_icon_combo.currentData())
        self.renderer.line_spacing_from_page = self.cronos_check.isChecked()
        self.font_source.apply_to(self.renderer)
        self._refresh_choices()
        self._update_resolved_labels()
        self._refresh_preview()

    SPACING_TIP_VANILLA = ("Byte 0x19: pixels between two lines of the weapon remodel list (16 on the Weapons "
                           "Monthly pages).\nThe game reads it only on a page that unlocks a weapon.")
    SPACING_TIP_CRONOS = ("Byte 0x19: pixels between two lines of this page's text overlays, 0 = the game's 16 "
                          "(Cronos's BookLineSpacing.dll; without it the game always uses 16).\n"
                          "On a page that unlocks a weapon, the remodel list is spaced with it too.")

    def unused_widgets(self):
        """The fields the game does not read on this page, greyed until unlocked: the remodel list's
        while no weapon is unlocked (its spacing only without Cronos, which spaces the text with it),
        the Duel combo's while no Duel move is taught, and the paper tile bytes, whose only known-good
        value is the retail one (see paper_tile_vram)."""
        widgets = [self.paper_a, self.paper_b]
        if self.weapon_combo.currentData() in (None, UNUSED_ID):
            widgets += [self.weapon_list_x, self.weapon_list_y, self.weapon_qty_x]
            if not self.cronos_check.isChecked():
                widgets.append(self.weapon_spacing)
        if self.duel_combo.currentData() in (None, UNUSED_ID):
            widgets += [self.duel_x, self.duel_y]
        return widgets

    def _update_field_states(self, *_args):
        """Grey what the game does not read on this page, unless every field is unlocked."""
        unused = [] if self.unlock_check.isChecked() else self.unused_widgets()
        for widget in (self.paper_a, self.paper_b, self.weapon_list_x, self.weapon_list_y, self.weapon_qty_x,
                       self.weapon_spacing, self.duel_x, self.duel_y):
            widget.setEnabled(widget not in unused)
        self.spacing_label.setEnabled(self.weapon_spacing.isEnabled())

    def _set_cronos(self, checked):
        """Cronos's BookLineSpacing.dll: the line spacing (byte 0x19) is edited with the text overlays
        and spaces the preview's text; unticked it is the remodel list's, as in the vanilla game."""
        self.settings.setValue(self.CRONOS_KEY, bool(checked))
        old_slot, new_slot = ((self.weapon_spacing_slot, self.text_spacing_slot) if checked else
                              (self.text_spacing_slot, self.weapon_spacing_slot))
        old_slot.removeWidget(self.spacing_box)
        new_slot.addWidget(self.spacing_box)
        self.weapon_spacing.setSpecialValueText("0 (= 16)" if checked else "")
        # Wide enough for that text (the box is sized for its numbers)
        self.weapon_spacing.setMinimumWidth(self.weapon_spacing.fontMetrics().horizontalAdvance("0 (= 16)") + 60
                                            if checked else 0)
        tip = self.SPACING_TIP_CRONOS if checked else self.SPACING_TIP_VANILLA
        self.spacing_label.setToolTip(tip)
        self.weapon_spacing.setToolTip(tip)
        self._sync_cronos_line_height()
        self._update_field_states()
        if self.renderer is not None:
            self.renderer.line_spacing_from_page = bool(checked)
            self._schedule_preview()

    def _update_paper_label(self):
        """Say which 32x32 VRAM tile the paper bytes pick (paper_tile_vram)."""
        e1, e2 = self.paper_a.value(), self.paper_b.value()
        x, y = paper_tile_vram(e1, e2)
        if (e1, e2) == (VANILLA_PAPER_E1, VANILLA_PAPER_E2):
            self.paper_label.setText(f"= tile at ({x},{y}): the parchment (mngrp raw file 12)")
            self.paper_label.setStyleSheet("")
        else:
            self.paper_label.setText(f"= tile at ({x},{y}): not the parchment (retail: 0x00 / 0xC0); "
                                     "the preview still draws the parchment")
            self.paper_label.setStyleSheet("color: #c07000;")

    def _on_font_changed(self):
        """sysfnt.TEX or sysfnt.tdw was opened or removed: redraw the text with what is open."""
        self.font_source.apply_to(self.renderer)
        notice = self.font_source.notice()
        self.font_notice.setText(notice)
        self.font_notice.setVisible(bool(notice))
        self._refresh_preview()

    def _fill_weapon_combo(self, weapon_index):
        """The weapon choices: 'None' plus the kernel.bin's weapons. Without a kernel.bin there
        are no names - only the entry's own id is shown, greyed out, next to the notice."""
        names = self.kernel_names.weapons
        self.weapon_combo.blockSignals(True)
        self.weapon_combo.clear()
        self.weapon_combo.addItem("None", UNUSED_ID)
        if names:
            for index, name in enumerate(names):
                self.weapon_combo.addItem(f"{index}: {name or f'Weapon {index}'}", index)
        elif weapon_index != UNUSED_ID:
            self.weapon_combo.addItem(f"{weapon_index}: open kernel.bin to name it", weapon_index)
        self._set_combo_data(self.weapon_combo, weapon_index,
                             f"{weapon_index}: (not in kernel.bin)")
        self.weapon_combo.setEnabled(bool(names))
        fit_combo_popup(self.weapon_combo)
        self.weapon_combo.blockSignals(False)
        self.weapon_notice.setVisible(not names)

    def _on_kernel_names_changed(self):
        """A kernel.bin was opened or removed: re-label the weapons, keeping the value in the
        form (even an unsaved one)."""
        self.manager.set_weapon_names(self.kernel_names.weapons)
        current = self.weapon_combo.currentData()
        self._fill_weapon_combo(UNUSED_ID if current is None else current)
        self._update_field_states()

    def _apply_kernel(self, file_name):
        self._apply_companion(self.manager.load_kernel, "kernel.bin", file_name)

    def _apply_mwepon(self, file_name):
        self._apply_companion(self.manager.load_mwepon, "mwepon.bin", file_name)

    def _apply_icons(self, file_name):
        self._apply_companion(self.manager.load_icons, "icon.sp1", file_name)

    def _apply_mitem(self, file_name):
        self._apply_companion(self.manager.load_mitem, "mitem.bin", file_name)

    def _apply_exe(self, file_name):
        """Read the hardcoded values from the shared FF8 exe (its binding's callback)."""
        try:
            self.manager.load_exe(file_name)
        except (OSError, ValueError) as error:
            self.manager.exe_values.close_exe()
            QMessageBox.warning(self, "Could not read the FF8 exe", str(error))
        self.exe_source = os.path.basename(file_name) if self.manager.exe_values.exe_loaded else ""
        self._sync_cronos_line_height()
        self._show_exe_values()

    def _apply_companion(self, loader, label, file_name):
        """Load one non-mngrp complementary file and redraw (each read-only binding's callback)."""
        try:
            loader(file_name)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, f"Could not load {label}", str(e))
            return
        self._update_resolved_labels()
        self._refresh_preview()

    def save_file(self):
        if not self.manager.file_path:
            return
        self._apply_form_to_entry()
        self.manager.save_file()

    def save_files(self):
        """The shared Save: mmag.bin, then mngrp.bin (and the replaced pictures' .TEX) when its book
        text or pictures were edited here."""
        self.mmag_binding.save()
        self.companion_bindings["mngrp.bin"].save()
        return True

    def _save_mngrp(self):
        if not self.manager.mngrp_edited:
            return
        problems = self.manager.save_mngrp()
        if self.renderer is not None:
            self.renderer._tim_cache.clear()  # the pictures are read again from the saved file
        if problems:
            QMessageBox.warning(self, "Zone - mngrp.bin saved", "\n".join(problems))
        self._refresh_choices()
        self._refresh_other_mngrp_users()

    def _refresh_other_mngrp_users(self):
        """The other tools holding mngrp.bin still have the file as it was: the read-only ones
        (Moomba) read it again; an editor (Shiva, ShumiTranslator) would write its older copy back
        on its next save, so it is told to reload first."""
        mine = self.companion_bindings["mngrp.bin"]
        editors = []
        for binding in mine.registry.bindings:
            if binding is mine or binding.file_name != "mngrp.bin" or not binding.is_loaded:
                continue
            if binding.read_only:
                binding.reload_from_disk()
            else:
                editors.append(binding)
        if editors:
            QMessageBox.information(self, "Zone - mngrp.bin also open elsewhere",
                                    "mngrp.bin was saved with the book text and pictures edited here. Another "
                                    "tool has it open (Shiva or ShumiTranslator): use Reload there before saving "
                                    "in it, or it writes its older copy back.")

    def _refresh_preview(self):
        """Render the selected entry from the values currently in the form."""
        # The placeholder says what is actually missing: mngrp is shared, so it may already be
        # loaded (from the mmag2.bin tab or Shiva) and the tab only needs mmag.bin opened.
        if self.renderer is None:
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText("Open mngrp.bin (or the mmag2.bin tab / Shiva) to render "
                                       "the page")
            return
        if not 0 <= self.current_entry_index < len(self.manager.entries):
            self.preview_label.setPixmap(QPixmap())
            self.preview_label.setText("mngrp.bin ready — open mmag.bin to render a page")
            return
        self._apply_form_to_entry()
        image = self.renderer.render(self.manager.entries[self.current_entry_index])
        qt_image = QImage(image.tobytes("raw", "RGBA"), image.width, image.height,
                          QImage.Format.Format_RGBA8888)
        pixmap = QPixmap.fromImage(qt_image).scaled(
            image.width * PREVIEW_SCALE, image.height * PREVIEW_SCALE,
            Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.FastTransformation)
        self.preview_label.setPixmap(pixmap)

    def select_entry(self, index):
        """Select an mmag.bin entry by index, e.g. when jumping in from the Piet tool."""
        if 0 <= index < self.entry_list.count():
            self.entry_list.setCurrentRow(index)

    def _entry_changed(self, row):
        self._apply_form_to_entry()
        self.current_entry_index = row
        if row >= 0:
            self._fill_form_from_entry(self.manager.entries[row])
            self._refresh_preview()

    def _form_widgets(self):
        widgets = [self.window_x, self.window_y, self.window_w, self.window_h,
                   self.pic_x, self.pic_y, self.pic_w, self.pic_h,
                   self.pic_tint_r, self.pic_tint_g, self.pic_tint_b,
                   self.paper_a, self.paper_b, self.text_file,
                   self.texture_category, self.texture_page, self.footer_flag,
                   self.weapon_combo, self.duel_combo, self.angelo_combo,
                   self.weapon_spacing, self.weapon_list_x, self.weapon_list_y,
                   self.weapon_qty_x, self.duel_x, self.duel_y]
        widgets += [widget for spins in (self.pic_overlay_spins, self.text_overlay_spins)
                    for row in spins for widget in row[:3]]
        return widgets

    def _fill_form_from_entry(self, entry):
        for widget in self._form_widgets():
            widget.blockSignals(True)

        self.window_x.setValue(entry.window_x)
        self.window_y.setValue(entry.window_y)
        self.window_w.setValue(entry.window_width)
        self.window_h.setValue(entry.window_height)
        self.pic_x.setValue(entry.picture_x)
        self.pic_y.setValue(entry.picture_y)
        self.pic_w.setValue(entry.picture_width)
        self.pic_h.setValue(entry.picture_height)
        self.pic_tint_r.setValue(entry.picture_tint_r)
        self.pic_tint_g.setValue(entry.picture_tint_g)
        self.pic_tint_b.setValue(entry.picture_tint_b)
        self.paper_a.setValue(entry.paper_e1)
        self.paper_b.setValue(entry.paper_e2)
        self.text_file.setValue(entry.text_file_index)
        self._refresh_text_choices()  # the lines of this page's text file
        self._set_combo_data(self.texture_category, entry.texture_category,
                             f"{entry.texture_category}: Direct raw file")
        self._refresh_page_choices()  # the pictures of this page's category
        self.texture_page.setValue(entry.texture_page)
        self.footer_flag.setChecked(bool(entry.footer_flag))
        self._fill_weapon_combo(entry.weapon_index)
        self._set_combo_data(self.duel_combo, entry.duel_move_id,
                             f"{entry.duel_move_id}: Unknown duel move")
        self._set_combo_data(self.angelo_combo, entry.angelo_move_id,
                             f"{entry.angelo_move_id}: Unknown Angelo move")
        self.weapon_spacing.setValue(entry.weapon_line_spacing)
        self.weapon_list_x.setValue(entry.weapon_list_x)
        self.weapon_list_y.setValue(entry.weapon_list_y)
        self.weapon_qty_x.setValue(entry.weapon_quantity_column_x)
        self.duel_x.setValue(entry.duel_combo_x)
        self.duel_y.setValue(entry.duel_combo_y)
        for spins, overlays in ((self.pic_overlay_spins, entry.picture_overlays),
                                (self.text_overlay_spins, entry.text_overlays)):
            for (x_spin, y_spin, id_spin, _preview), overlay in zip(spins, overlays):
                x_spin.setValue(overlay.x)
                y_spin.setValue(overlay.y)
                id_spin.setValue(overlay.id)

        for widget in self._form_widgets():
            widget.blockSignals(False)
        self._update_resolved_labels()
        self._update_paper_label()  # its spin boxes changed with their signals blocked
        self._update_field_states()

    @staticmethod
    def _set_combo_data(combo, value, fallback_label):
        index = combo.findData(value)
        if index < 0:  # value outside the known list: keep it editable without losing it
            combo.addItem(fallback_label, value)
            index = combo.count() - 1
        combo.setCurrentIndex(index)

    def _apply_form_to_entry(self):
        if not 0 <= self.current_entry_index < len(self.manager.entries):
            return
        entry = self.manager.entries[self.current_entry_index]
        entry.window_x = self.window_x.value()
        entry.window_y = self.window_y.value()
        entry.window_width = self.window_w.value()
        entry.window_height = self.window_h.value()
        entry.picture_x = self.pic_x.value()
        entry.picture_y = self.pic_y.value()
        entry.picture_width = self.pic_w.value()
        entry.picture_height = self.pic_h.value()
        entry.picture_tint_r = self.pic_tint_r.value()
        entry.picture_tint_g = self.pic_tint_g.value()
        entry.picture_tint_b = self.pic_tint_b.value()
        entry.paper_e1 = self.paper_a.value()
        entry.paper_e2 = self.paper_b.value()
        entry.text_file_index = self.text_file.value()
        entry.texture_category = self.texture_category.currentData()
        entry.texture_page = self.texture_page.value()
        entry.footer_flag = 1 if self.footer_flag.isChecked() else 0
        entry.weapon_index = self.weapon_combo.currentData()
        entry.duel_move_id = self.duel_combo.currentData()
        entry.angelo_move_id = self.angelo_combo.currentData()
        entry.weapon_line_spacing = self.weapon_spacing.value()
        entry.weapon_list_x = self.weapon_list_x.value()
        entry.weapon_list_y = self.weapon_list_y.value()
        entry.weapon_quantity_column_x = self.weapon_qty_x.value()
        entry.duel_combo_x = self.duel_x.value()
        entry.duel_combo_y = self.duel_y.value()
        for spins, overlays in ((self.pic_overlay_spins, entry.picture_overlays),
                                (self.text_overlay_spins, entry.text_overlays)):
            for (x_spin, y_spin, id_spin, _preview), overlay in zip(spins, overlays):
                overlay.x = x_spin.value()
                overlay.y = y_spin.value()
                overlay.id = id_spin.value()

    def _update_resolved_labels(self):
        self.text_file_label.setText(
            f"= mngrp raw file {BOOK_TEXT_FIRST_RAW_FILE + self.text_file.value()} "
            f"(tutorial books; the Item menu always reads {BOOK_TEXT_FIRST_RAW_FILE})")
        category = self.texture_category.currentData()
        if category in TEXTURE_CATEGORIES:
            raw_file = TEXTURE_CATEGORIES[category][1] + self.texture_page.value()
        else:
            raw_file = self.texture_page.value()
        pc_file = pc_picture_file_name(raw_file)
        if pc_file and is_added_slot(raw_file) and not self.manager.has_added_picture(raw_file):
            text = (f"= mngrp slot {raw_file}: no picture there (empty, or the game's other data). Add one in "
                    f"Shiva > Magazine pictures.")
            warn = True
        elif pc_file and is_added_slot(raw_file):
            text = f"= mngrp slot {raw_file}, an added picture: menu/{pc_file} in game (needs FFNx's AddMorePictures)."
            warn = False
        elif pc_file:
            text = f"= mngrp slot {raw_file}, shown in game from menu/{pc_file}."
            warn = False
        else:
            text = f"= mngrp slot {raw_file}: no picture on PC (the PC game has no texture for this slot)."
            warn = True
        shared = self._pages_sharing_picture(raw_file)
        if shared:
            text += " Also behind page" + ("s " if len(shared) > 1 else " ") + self._page_ranges(shared) + "."
        self.texture_label.setText(text)
        self.texture_label.setStyleSheet("color: #c06000;" if warn else "")

        for button in self.new_line_buttons + self.sprite_pick_buttons:
            button.setEnabled(self.manager.mngrp_loaded)

        texts = self.manager.get_book_texts(self.text_file.value()) if self.manager.mngrp_loaded else []
        for _x_spin, _y_spin, id_spin, editor in self.text_overlay_spins:
            if editor is None:
                continue
            slot_id = id_spin.value()
            editable = slot_id != UNUSED_ID and 0 <= slot_id < len(texts)
            if slot_id == UNUSED_ID or not self.manager.mngrp_loaded:
                text = ""
            elif editable:
                text = self.manager.to_editor_text(texts[slot_id])
            else:
                text = f"(no line {slot_id} in the book text)"
            editor.setReadOnly(not editable)
            if editor.toPlainText() != text:  # never reset what is being typed
                editor.blockSignals(True)
                editor.setPlainText(text)
                editor.blockSignals(False)
                editor.setStyleSheet("")  # the stored line: nothing unwritable left in the box
                editor.setToolTip(BOOK_LINE_TOOLTIP)
