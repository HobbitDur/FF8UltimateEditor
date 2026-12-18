"""The Duel tab's button sequence: one line per input of the move, its button and, in a second column
greyed until "Double button" is ticked, the one pressed together with it.

Each input is one 16-bit word of kernel.bin (see KernelEntry._slot_word): two buttons are two bits of
it. The 5 inputs register as "custom" fields, which KernelSectionTab loads and saves through
set_value()/value()."""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QLabel, QWidget

from SmallWidget.nowheel import NoWheelComboBox

NONE = 0xF0FF            # the lookup's "None (unused slot)"
DIRECTIONS = 0xF000
ESCAPE = 0x0003          # L2 + R2, held to run away from a battle

DOUBLE_HELP = ("Tick it to ask for two buttons pressed together: the second column gives the other button of each "
               "input (None = a single button).\n"
               "Not offered: twice the same button, two directions (the analog stick only gives one at a time) "
               "and L2 + R2 (running away).\n"
               "The status menu shows both buttons. In battle the vanilla Duel window only shows one of them, and both "
               "have to be pressed in the very same input poll (15 a second). Cronos's DuelDoubleButton DLL shows both "
               "in battle, and the second one may come up to 3 pad reads (0.05 s) after the first, still held.\n"
               "Avoid giving another move a single button that is the first half of a double one: it would win at once.\n"
               "The order of the two buttons does not matter: the game shows them in its own order.")


def buttons_of(value: int) -> list:
    """The single-button values a word holds, lowest bit first (the order the game shows them in)."""
    return [1 << bit for bit in range(16) if value >> bit & 1]


def can_pair(first: int, second: int) -> bool:
    """Whether two buttons make an input a player can do."""
    both = first | second
    return first != second and both != ESCAPE and not (first & DIRECTIONS and second & DIRECTIONS)


class DuelButtonEditor(QWidget):
    """One input: its button and the one pressed together with it. Never shown itself: the panel puts its
    two lists in the grid."""

    changed = pyqtSignal()
    loaded = pyqtSignal()

    def __init__(self, entries, parent):
        super().__init__(parent)
        self.hide()
        self._double = False
        self.first, self.second = NoWheelComboBox(), NoWheelComboBox()
        for combo in (self.first, self.second):
            for entry in entries:
                # "Circle - cfg "Select"": the ff8input.cfg name goes in the tooltips
                combo.addItem(entry["name"].split(" - ")[0].split(" (")[0], entry["value"])
            widest = max(combo.fontMetrics().horizontalAdvance(combo.itemText(i)) for i in range(combo.count()))
            combo.setFixedWidth(widest + 44)
        self._known = {entry["value"] for entry in entries}
        self.first.currentIndexChanged.connect(self._refresh)
        for combo in (self.first, self.second):
            combo.activated.connect(lambda _index: self.changed.emit())

    def concrete_widgets(self):
        return [self.first, self.second]

    def has_second(self):
        return self.second.currentData() != NONE

    def set_double(self, on):
        self._double = on
        self._refresh()

    def set_value(self, value):
        first, second = value, NONE
        if value not in self._known:
            buttons = buttons_of(value)
            if len(buttons) == 2 and can_pair(*buttons):
                first, second = buttons
            elif self.first.findData(value) < 0:
                self.first.addItem(f"0x{value:X} (raw)", value)   # kept as it is
        self.first.setCurrentIndex(self.first.findData(first))
        self.second.setCurrentIndex(self.second.findData(second))
        self._refresh()
        self.loaded.emit()

    def value(self):
        first = self.first.currentData()
        if not (self._double and self.second.isEnabled() and self.has_second()):
            return first
        return first | self.second.currentData()

    def _refresh(self, _index=None):
        """Grey the second list without a first button, and in it the buttons that cannot go with it."""
        first = self.first.currentData()
        single = first in self._known and first != NONE
        for index in range(self.second.count()):
            button = self.second.itemData(index)
            self.second.model().item(index).setEnabled(button == NONE or (single and can_pair(first, button)))
        if self.has_second() and not (single and can_pair(first, self.second.currentData())):
            self.second.setCurrentIndex(self.second.findData(NONE))
        self.second.setEnabled(self._double and single)


class DuelButtonsPanel(QWidget):
    """``button_fields`` = the 5 inputs in order, ``other_fields`` = what shares their box ("Ends the Duel")."""

    def __init__(self, tab, button_fields, other_fields, entries):
        super().__init__()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        self.double = QCheckBox("Double button")
        self.double.setToolTip(DOUBLE_HELP)
        grid.addWidget(QLabel("Button"), 0, 1)
        grid.addWidget(self.double, 0, 2)
        self.editors = []
        for line, field in enumerate(button_fields, start=1):
            grid.addWidget(QLabel(str(line)), line, 0)
            editor = DuelButtonEditor(entries, self)
            editor.first.setToolTip(tab._field_tooltip(field))
            editor.second.setToolTip(f"The button pressed together with button {line}.\n" + DOUBLE_HELP)
            grid.addWidget(editor.first, line, 1)
            grid.addWidget(editor.second, line, 2)
            editor.loaded.connect(self._on_loaded)
            tab._field_widgets[field["name"]] = ("custom", field, editor)
            self.editors.append(editor)
        self.note = QLabel("Both buttons pressed together. In battle, showing both needs Cronos's DuelDoubleButton DLL.")
        self.note.setStyleSheet("color: gray; font-size: 9pt;")
        # Beside the lists, so that ticking the box does not move anything.
        grid.addWidget(self.note, 1, 3)
        for row, field in enumerate(other_fields, start=len(button_fields) + 1):
            label, widget = tab._labeled_widget(field)
            line = QHBoxLayout()
            line.addWidget(label)
            line.addWidget(widget)
            line.addStretch(1)
            grid.addLayout(line, row, 0, 1, 4)
        grid.setColumnStretch(3, 1)
        self.double.toggled.connect(self._on_toggled)
        self._on_toggled(False)

    def _on_loaded(self):
        """An entry was loaded: the box is ticked when one of its inputs holds two buttons."""
        on = any(editor.has_second() for editor in self.editors)
        self.double.blockSignals(True)
        self.double.setChecked(on)
        self.double.blockSignals(False)
        self._on_toggled(on)

    def _on_toggled(self, on):
        self.note.setVisible(on)
        for editor in self.editors:
            editor.set_double(on)
