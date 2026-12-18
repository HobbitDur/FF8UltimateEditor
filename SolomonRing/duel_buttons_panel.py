"""The Duel tab's button sequence: one line per input of the move, its button and, in a second column
greyed until "Double button" is ticked, the one pressed together with it.

Each input is one 16-bit word of kernel.bin (see KernelEntry._slot_word): two buttons are two bits of
it. The 5 inputs register as "custom" fields, which KernelSectionTab loads and saves through
set_value()/value()."""

from PyQt6.QtCore import QEvent, QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QLabel, QWidget

from SmallWidget.nowheel import NoWheelComboBox
from SmallWidget.psxpad import GAME_ICONS, ICON_CANVAS, PsxPadView, button_icon

NONE = 0xF0FF            # the lookup's "None (unused slot)"
ORDER = 0x0400           # two buttons, the higher one first (read by Cronos's DuelDoubleButton / DuelPadButtons only)

DOUBLE_HELP = ("Tick it to ask for two buttons pressed together: the second column gives the other button of each "
               "input (None = a single button).\n"
               "Not offered: twice the same button. Two directions (a diagonal) need the D-pad: the analog stick gives one at a time.\n"
               "The status menu shows both buttons. In battle the vanilla Duel window only shows one of them, and both "
               "have to be pressed in the very same input poll (15 a second). Cronos's DuelDoubleButton DLL shows both "
               "in battle, and the second one may come up to 3 pad reads (0.05 s) after the first, still held.\n"
               "Avoid giving another move a single button that is the first half of a double one: it would win at once.\n"
               "The order of the two buttons does not matter to the game, which shows the lower one first (L2 R2 L1 R1 "
               "Triangle Circle Cross Square Up Right Down Left). With the Cronos box ticked, the order picked here is kept "
               "(bit 0x400 of the word: the higher one first) and Cronos's DLLs show the pair in it.")


def buttons_of(value: int) -> list:
    """The single-button values a word holds, lowest bit first (the order the game shows them in)."""
    return [1 << bit for bit in range(16) if value >> bit & 1]


def can_pair(first: int, second: int) -> bool:
    """Whether two buttons make an input a player can do."""
    return first != second


class DuelButtonEditor(QWidget):
    """One input: its button and the one pressed together with it. Never shown itself: the panel puts its
    two lists in the grid."""

    changed = pyqtSignal()
    loaded = pyqtSignal()
    looked_at = pyqtSignal(int)          # the buttons of the line under the mouse or browsed in it (0: none)

    def __init__(self, entries, parent):
        super().__init__(parent)
        self.hide()
        self._double = False
        self._cronos = False            # the order of a pair is shown and kept (bit 0x400)
        self._loaded_order = False      # without the Cronos box: the pair's order bit, kept as it was loaded
        self.first, self.second = NoWheelComboBox(), NoWheelComboBox()
        for combo in (self.first, self.second):
            combo.setIconSize(QSize(*ICON_CANVAS))
            for entry in entries:
                # The PlayStation controller's button: what a pad player presses in Cronos's PAD mode
                combo.addItem(button_icon(entry["value"]), entry["name"], entry["value"])
            widest = max(combo.fontMetrics().horizontalAdvance(combo.itemText(i)) for i in range(combo.count()))
            combo.setFixedWidth(widest + ICON_CANVAS[0] + 64)   # the icon, its gap, the arrow, the frame
            combo.installEventFilter(self)
            combo.view().installEventFilter(self)
            combo.highlighted.connect(self._browsed)
        GAME_ICONS.changed.connect(self._set_icons)
        self._known = {entry["value"] for entry in entries}
        self.first.currentIndexChanged.connect(self._refresh)
        for combo in (self.first, self.second):
            combo.activated.connect(self._picked)
            combo.currentIndexChanged.connect(lambda _index: self.changed.emit())

    def _picked(self, _index):
        """A button picked by hand. Without the Cronos box the order kept from loading no longer means anything."""
        if not self._cronos:
            self._loaded_order = False
        self.changed.emit()

    def _line(self, first=None, second=None):
        """The buttons of this line, with `first` or `second` in place of the list's own (an item browsed)."""
        first = self.first.currentData() if first is None else first
        second = self.second.currentData() if second is None else second
        buttons = 0 if first in (None, NONE) else first
        if self._double and self.second.isEnabled() and second not in (None, NONE):
            buttons |= second
        return buttons

    def _browsed(self, index):
        """An item highlighted in an open list (setting a value highlights one too: that is not looking at it)."""
        combo = self.sender()
        if combo.view().isVisible():
            item = combo.itemData(index)
            self.looked_at.emit(self._line(first=item) if combo is self.first else self._line(second=item))

    def _set_icons(self):
        """The game's sprites were opened or closed: every item takes its new icon."""
        for combo in (self.first, self.second):
            for index in range(combo.count()):
                combo.setItemIcon(index, button_icon(combo.itemData(index)))

    def eventFilter(self, watched, event):
        """The mouse over a list, or a list's popup closing: the controller lights the buttons of its line."""
        kind = event.type()
        combos = (self.first, self.second)
        if kind == QEvent.Type.Enter and watched in combos:
            self.looked_at.emit(self._line())
        elif kind == QEvent.Type.Leave and watched in combos and not watched.view().isVisible():
            self.looked_at.emit(0)
        elif kind == QEvent.Type.Hide:
            for combo in combos:
                if watched is combo.view():
                    self.looked_at.emit(self._line() if combo.underMouse() else 0)
        return False

    def concrete_widgets(self):
        return [self.first, self.second]

    def has_second(self):
        return self.second.currentData() != NONE

    def set_double(self, on):
        self._double = on
        self._refresh()

    def set_cronos(self, on):
        """The Cronos box: a pair is shown in its kept order (on) or in the game's (off), the same word either way."""
        value = self.value()
        self._cronos = on
        for combo in (self.first, self.second):
            combo.blockSignals(True)
        self.set_value(value)
        for combo in (self.first, self.second):
            combo.blockSignals(False)
        self._refresh()

    def set_value(self, value):
        order = bool(value & ORDER) and value != 0xFFFF and value != NONE
        if order:
            value &= ~ORDER
        first, second = value, NONE
        self._loaded_order = False
        if value not in self._known:
            buttons = buttons_of(value)
            if len(buttons) == 2 and can_pair(*buttons):
                first, second = buttons
                self._loaded_order = order
                if order and self._cronos:
                    first, second = second, first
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
        second = self.second.currentData()
        higher_first = second < first if self._cronos else self._loaded_order
        return first | second | (ORDER if higher_first else 0)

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
        # Its room is kept while hidden, so that ticking the box does not move anything.
        policy = self.note.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.note.setSizePolicy(policy)
        grid.addWidget(self.note, len(button_fields) + 1, 0, 1, 5)
        # The controller beside the lists: the buttons of the line under the mouse.
        self.pad = PsxPadView(self)
        self.pad.setToolTip("Put the mouse over a button list (or browse an open one): the buttons of its line light up here.")
        grid.addWidget(self.pad, 0, 3, len(button_fields) + 1, 1, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        for row, field in enumerate(other_fields, start=len(button_fields) + 2):
            label, widget = tab._labeled_widget(field)
            line = QHBoxLayout()
            line.addWidget(label)
            line.addWidget(widget)
            line.addStretch(1)
            grid.addLayout(line, row, 0, 1, 5)
        # The numbers, the lists and the controller packed on the left, the room left over on the right.
        grid.setColumnStretch(4, 1)
        self.double.toggled.connect(self._on_toggled)
        self._on_toggled(False)
        for editor in self.editors:
            editor.looked_at.connect(self.pad.set_lit)

    def set_cronos(self, on):
        for editor in self.editors:
            editor.set_cronos(on)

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

