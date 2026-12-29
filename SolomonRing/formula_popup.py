"""Small live popup showing a field's formula with the current value + assumptions
substituted. Opened by the "f(x)" button next to a formula-tagged field."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPalette, QPixmap
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QGroupBox, QLabel, QSpinBox, QPushButton,
    QHBoxLayout, QWidget, QCheckBox, QComboBox,
)

from . import formula_specs as fs
from . import formula_latex as flx
from .battle_setup import SETUP, SETUP_FORMULAS, BONUS_STATS


class _LiveEntry:
    """``entry.get(name)`` that reflects the CURRENT widget values. Widget edits are only
    written back to the KernelEntry on row-change, so multi-input formulas that read sibling
    fields must read the live widgets; this falls back to the stored entry for any field that
    has no simple widget (flags, hex, ...)."""

    def __init__(self, tab, entry):
        self._tab = tab
        self._entry = entry

    def get(self, name):
        rec = self._tab._field_widgets.get(name)
        if rec is not None:
            widget = rec[2]
            if hasattr(widget, "value"):
                return widget.value()
            if hasattr(widget, "currentData"):
                data = widget.currentData()
                if data is not None:
                    return data
        if self._entry is not None:
            try:
                return self._entry.get(name)
            except Exception:
                pass
        return 0

    def has_field(self, name):
        if name in self._tab._field_widgets:
            return True
        if self._entry is not None:
            try:
                return self._entry.has_field(name)
            except Exception:
                return False
        return False

    @property
    def entry_index(self):
        """The entry's index in its section (None without an entry)."""
        return getattr(self._entry, "entry_index", None)


class FormulaPopup(QDialog):
    """Non-modal tool window: formula + editable assumptions + live result. One per tab
    (opening a new one for another field re-targets this same window)."""

    def __init__(self, parent, tab):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.setMinimumWidth(500)
        self.setSizeGripEnabled(True)     # draggable resize handle
        self._tab = tab
        self._field = None
        self._formula_key = None
        self._param_spins = {}
        self._conns = []

        root = QVBoxLayout(self)
        root.setSpacing(6)

        self._title = QLabel()
        self._title.setStyleSheet("font-weight: bold; font-size: 11pt;")
        self._title.setWordWrap(True)
        root.addWidget(self._title)

        self._symbolic = self._boxed("Formula", root)
        self._substituted = self._boxed("With the current value", root)

        cap = QLabel("Result")
        cap.setStyleSheet("color: gray; font-size: 8pt; font-weight: bold;")
        root.addWidget(cap)
        self._result = QLabel()
        self._result.setStyleSheet("font-weight: bold; font-size: 12pt; color: palette(highlight);")
        self._result.setWordWrap(True)
        self._result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(self._result)

        # Curve chart (doomtrain-style): shown only for a formula that declares a "plot",
        # i.e. one whose result is a curve over a single parameter (level).
        self._chart = QLabel()
        self._chart.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._chart.setVisible(False)
        root.addWidget(self._chart)

        self._note = QLabel()
        self._note.setStyleSheet("color: gray; font-size: 8pt;")
        self._note.setWordWrap(True)
        root.addWidget(self._note)

        self._setup_group = self._build_setup_group()
        root.addWidget(self._setup_group)

        self._params_group = QGroupBox("Assumptions — edit these; they are NOT saved to kernel")
        self._params_form = QFormLayout(self._params_group)
        self._params_form.setContentsMargins(8, 8, 8, 8)
        self._params_form.setSpacing(6)
        root.addWidget(self._params_group)

        btn_row = QHBoxLayout()
        reset = QPushButton("Reset assumptions")
        reset.setToolTip("Restore every assumed parameter to its default value.")
        reset.clicked.connect(self._reset)
        btn_row.addWidget(reset)
        btn_row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        btn_row.addWidget(close)
        root.addLayout(btn_row)

    # -------------------------------------------------- battle setup
    def _build_setup_group(self):
        """Cronos formula switch, and a real character / monster whose stats replace the typed
        assumptions they cover (battle_setup.py). Shown for the damage, hit and crit formulas."""
        group = QGroupBox("Battle setup — a real character and monster instead of typed stats")
        form = QFormLayout(group)
        form.setContentsMargins(8, 8, 8, 8)
        form.setSpacing(6)

        self._cronos_check = QCheckBox("Cronos damage formula (DamageFormulaUpdate)")
        self._cronos_check.setToolTip(fs.PARAM_DEFS["cronos_formula"][4])
        self._cronos_check.toggled.connect(self._on_cronos)
        form.addRow(self._cronos_check)

        self._char_combo = QComboBox()
        self._char_combo.setToolTip("A character of the loaded kernel.bin: its STR/VIT/MAG/SPR/LUCK/HP "
                                    "come from its stat curves at the level beside it, plus the bonuses "
                                    "below. \"Typed stats\" uses the assumptions instead.")
        self._char_combo.currentIndexChanged.connect(self._on_setup_changed)
        self._char_level = self._setup_spin(1, 100, SETUP.character_level, "Character level")
        row = QHBoxLayout()
        row.addWidget(self._char_combo, 1)
        row.addWidget(QLabel("Lv"))
        row.addWidget(self._char_level)
        form.addRow("Character", row)

        self._bonus_spins = {}
        bonus_row = QHBoxLayout()
        for stat in BONUS_STATS:
            spin = self._setup_spin(0, 255, SETUP.bonus[stat],
                                    f"{stat.upper()} added to the curve's value: junctioned magic, the "
                                    "weapon, stat % abilities... (the total is capped at 255).")
            bonus_row.addWidget(QLabel(f"+{stat.upper()}"))
            bonus_row.addWidget(spin)
            self._bonus_spins[stat] = spin
        bonus_row.addStretch(1)
        form.addRow("Bonus", bonus_row)

        self._monster_combo = QComboBox()
        self._monster_combo.setToolTip("A monster opened in Ifrit: its stats come from its .dat stat "
                                       "curves at the level beside it. Open monsters in Ifrit to list "
                                       "them here.")
        self._monster_combo.currentIndexChanged.connect(self._on_setup_changed)
        self._monster_level = self._setup_spin(1, 100, SETUP.monster_level, "Monster level")
        refresh = QPushButton("Refresh")
        refresh.setToolTip("Reload the list of monsters opened in Ifrit.")
        refresh.clicked.connect(self._fill_setup_combos)
        row = QHBoxLayout()
        row.addWidget(self._monster_combo, 1)
        row.addWidget(QLabel("Lv"))
        row.addWidget(self._monster_level)
        row.addWidget(refresh)
        form.addRow("Monster", row)

        self._setup_summary = QLabel()
        self._setup_summary.setStyleSheet("font-size: 8pt;")
        self._setup_summary.setWordWrap(True)
        form.addRow(self._setup_summary)
        return group

    def _setup_spin(self, lo, hi, value, tooltip):
        spin = QSpinBox()
        spin.setRange(lo, hi)
        spin.setValue(value)
        spin.setToolTip(tooltip)
        spin.valueChanged.connect(self._on_setup_changed)
        return spin

    def _fill_setup_combos(self):
        """(Re)list the characters and the monsters opened in Ifrit, keeping the choice."""
        for combo, items, current in ((self._char_combo, [n for n, _ in SETUP.characters()], SETUP.character),
                                      (self._monster_combo, [m["name"] for m in SETUP.monsters()], SETUP.monster)):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("Typed stats", None)
            for index, name in enumerate(items):
                combo.addItem(name, index)
            pos = combo.findData(current) if current is not None else 0
            combo.setCurrentIndex(max(pos, 0))
            combo.blockSignals(False)
        if not SETUP.monsters():
            self._monster_combo.setItemText(0, "Typed stats (open monsters in Ifrit to pick one)")
        self._on_setup_changed()

    def _on_cronos(self, checked):
        fs.PARAM_VALUES["cronos_formula"] = int(checked)
        self._recompute()

    def _on_setup_changed(self, *_):
        SETUP.character = self._char_combo.currentData()
        SETUP.monster = self._monster_combo.currentData()
        SETUP.character_level = self._char_level.value()
        SETUP.monster_level = self._monster_level.value()
        for stat, spin in self._bonus_spins.items():
            SETUP.bonus[stat] = spin.value()
        char, mon = SETUP.character_stats(), SETUP.monster_stats()
        lines = []
        if char:
            lines.append(f"{char['name']} Lv {char['level']}: HP {char['hp']}  STR {char['str']}  "
                         f"VIT {char['vit']}  MAG {char['mag']}  SPR {char['spr']}  LUCK {char['luck']}"
                         "  (with bonuses)")
        if mon:
            lines.append(f"{mon['name']} Lv {mon['level']}: HP {mon['hp']}  STR {mon['str']}  "
                         f"VIT {mon['vit']}  MAG {mon['mag']}  SPR {mon['spr']}  EVA {mon['eva']}")
        self._setup_summary.setText("\n".join(lines))
        self._setup_summary.setVisible(bool(lines))
        self._apply_overrides()
        self._recompute()

    def _apply_overrides(self):
        """Show the setup's values in the assumption editors they replace, greyed out."""
        values, sources = SETUP.overrides(self._formula_key)
        for pk, spin in self._param_spins.items():
            spin.blockSignals(True)
            if pk in values:
                spin.setValue(values[pk])
                spin.setEnabled(False)
                spin.setToolTip(f"From the battle setup ({sources[pk]}).")
            else:
                spin.setValue(fs.PARAM_VALUES[pk])
                spin.setEnabled(True)
                spin.setToolTip(fs.PARAM_DEFS[pk][4])
            spin.blockSignals(False)

    def _boxed(self, caption, root):
        """A small gray caption above a bordered, word-wrapping monospace line."""
        cap = QLabel(caption)
        cap.setStyleSheet("color: gray; font-size: 8pt; font-weight: bold;")
        root.addWidget(cap)
        lbl = QLabel()
        lbl.setStyleSheet(
            "font-family: monospace; font-size: 9pt; padding: 5px;"
            "background: palette(base); border: 1px solid palette(mid); border-radius: 3px;")
        lbl.setWordWrap(True)
        lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(lbl)
        return lbl

    @staticmethod
    def _field_title(field):
        """Name for the title bar: the sub-box the field sits in, or the field itself.

        Where a formula is fed by several bytes, those bytes share a named sub-box and only
        one of them carries the "formula" key - so the f(x) button hangs off an arbitrary
        member. Titling the window after that member ("GF HP modifier 3") names a parameter
        rather than the thing on screen; the sub-box ("GF HP curve") names the formula. When
        a field has no sub-box it is a value in its own right (each GF's compatibility, each
        status timer) and its own label is what identifies it."""
        return field.get("subgroup") or field.get("label", field["name"])

    # -------------------------------------------------- targeting a field
    def show_for(self, field):
        """(Re)point this popup at ``field`` of the current tab and show it."""
        self._disconnect_field()
        self._field = field
        self._formula_key = field.get("formula")
        self.setWindowTitle("f(x)  " + self._field_title(field))
        # Rebuild param editors for exactly the params this formula uses.
        out = fs.compute(self._formula_key, self._current_value(), self._current_entry())
        self._build_param_editors(out["params"] if out else ())
        self._setup_group.setVisible(self._formula_key in SETUP_FORMULAS)
        self._cronos_check.blockSignals(True)
        self._cronos_check.setChecked(bool(fs.PARAM_VALUES["cronos_formula"]))
        self._cronos_check.blockSignals(False)
        if self._formula_key in SETUP_FORMULAS:
            self._fill_setup_combos()
        # Recompute live when ANY editor on the tab changes: a formula may read sibling fields
        # (stat coefficients, the two EXP bytes, attack type, ...), so listening only to this
        # field's own widget would leave the preview stale after editing a sibling.
        self._connect_widgets()
        self._recompute()
        self.show()
        # Grow to fit the (variable) content height so the assumptions box is never clipped.
        self.adjustSize()
        self.resize(max(self.width(), 500), self.sizeHint().height())
        self.raise_()
        self.activateWindow()

    def _build_param_editors(self, param_keys):
        while self._params_form.rowCount():
            self._params_form.removeRow(0)
        self._param_spins = {}
        if not param_keys:
            self._params_group.setVisible(False)
            return
        self._params_group.setVisible(True)
        for pk in param_keys:
            label, default, lo, hi, help_text = fs.PARAM_DEFS[pk]
            spin = QSpinBox()
            spin.setRange(lo, hi)
            spin.setValue(fs.PARAM_VALUES[pk])
            spin.setToolTip(help_text)
            spin.setMinimumWidth(90)
            spin.valueChanged.connect(lambda v, k=pk: self._on_param(k, v))
            lab = QLabel(label)
            lab.setToolTip(help_text)
            self._params_form.addRow(lab, spin)
            self._param_spins[pk] = spin

    # -------------------------------------------------- live update
    def _on_param(self, key, value):
        fs.PARAM_VALUES[key] = value
        self._recompute()

    def _reset(self):
        fs.reset_params()
        self._cronos_check.blockSignals(True)
        self._cronos_check.setChecked(bool(fs.PARAM_VALUES["cronos_formula"]))    # as SolomonRing's Cronos box
        self._cronos_check.blockSignals(False)
        self._apply_overrides()
        self._recompute()

    def refresh(self):
        """Show the field again after the Cronos box changed what the game does with it."""
        if self.isVisible() and self._field is not None:
            self.show_for(self._field)

    def _current_entry(self):
        row = getattr(self._tab, "_current_index", -1)
        visible = getattr(self._tab, "_visible_indices", None)
        entries = getattr(self._tab, "_entries", [])
        if visible is not None:
            if 0 <= row < len(visible):
                return entries[visible[row]]
            return None
        if 0 <= row < len(entries):
            return entries[row]
        return None

    def _field_spin(self):
        rec = self._tab._field_widgets.get(self._field["name"]) if self._field else None
        return rec[2] if rec else None

    def _current_value(self):
        spin = self._field_spin()
        if spin is not None and hasattr(spin, "value"):
            return spin.value()
        entry = self._current_entry()
        if entry is not None:
            try:
                return entry.get(self._field["name"])
            except Exception:
                pass
        return 0

    def _recompute(self, *_):
        live = _LiveEntry(self._tab, self._current_entry())
        out = fs.compute(self._formula_key, self._current_value(), live)
        if not out:
            return
        self._title.setText(out["title"])
        self._set_math(self._symbolic, out.get("latex"), out["symbolic"])
        self._set_math(self._substituted, out.get("latex_sub"), out["substituted"])
        self._result.setText(out["result"])
        self._update_chart(out, live)
        note = out.get("note")
        self._note.setText(note or "")
        self._note.setVisible(bool(note))

    def _update_chart(self, out, live):
        """Draw the whole curve for a formula that declares a "plot": sweep its parameter over
        the full range PARAM_DEFS allows (level 1-100) and evaluate the formula at each step,
        marking where the current assumption sits. The swept parameter is restored afterwards,
        so charting never changes what the assumptions box shows."""
        spec = out.get("plot")
        if not spec or not flx.AVAILABLE:
            self._chart.setVisible(False)
            return
        key = spec["param"]
        _, _, lo, hi, _ = fs.PARAM_DEFS[key]
        saved = fs.PARAM_VALUES[key]
        points = []
        try:
            for x in range(lo, hi + 1):
                fs.PARAM_VALUES[key] = x
                step = fs.compute(self._formula_key, self._current_value(), live)
                y = step.get("value") if step else None
                if y is not None:
                    points.append((x, y))
        finally:
            fs.PARAM_VALUES[key] = saved
        current = out.get("value")
        marker = (saved, current) if current is not None else None
        color = self.palette().color(QPalette.ColorRole.WindowText).name()
        pix = flx.plot(points, x_label=spec.get("x_label", ""), y_label=spec.get("y_label", ""),
                       marker=marker, fg=color)
        if pix is None:
            self._chart.setVisible(False)
            return
        self._chart.setPixmap(pix)
        self._chart.setToolTip(
            f"{spec.get('y_label', 'value')} across the whole {spec.get('x_label', 'range').lower()} "
            "range, from this entry's current coefficients. The dot is the level in the "
            "assumptions box below.")
        self._chart.setVisible(True)

    def _set_math(self, label, latex, text_fallback):
        """Show ``latex`` as a typeset image if matplotlib is available and it parses; otherwise
        fall back to the plain-text formula. Keeps the plain text as the tooltip either way."""
        pix = None
        if latex:
            color = self.palette().color(QPalette.ColorRole.WindowText).name()
            pix = flx.render(latex, color=color, pt=13)
        if pix is not None:
            label.setPixmap(pix)
            label.setToolTip(text_fallback)
        else:
            label.setPixmap(QPixmap())          # clear any stale image
            label.setText(text_fallback)
            label.setToolTip("")

    # -------------------------------------------------- cleanup
    def _connect_widgets(self):
        """Wire _recompute to every spinbox/combo editor on the tab so the preview stays live."""
        self._disconnect_field()
        for rec in self._tab._field_widgets.values():
            widget = rec[2]
            sig = None
            if hasattr(widget, "valueChanged"):
                sig = widget.valueChanged
            elif hasattr(widget, "currentIndexChanged"):
                sig = widget.currentIndexChanged
            if sig is not None:
                try:
                    sig.connect(self._recompute)
                    self._conns.append(sig)
                except (TypeError, RuntimeError):
                    pass

    def _disconnect_field(self):
        for sig in self._conns:
            try:
                sig.disconnect(self._recompute)
            except (TypeError, RuntimeError):
                pass
        self._conns = []

    def closeEvent(self, event):
        self._disconnect_field()
        super().closeEvent(event)
