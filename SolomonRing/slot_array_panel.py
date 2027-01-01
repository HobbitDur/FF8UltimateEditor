"""The table of SolomonRing's Selphie's Slot page (slot_page.py): the Slot set ids by row and column.

Battle_RollSelphieSlotSpell (0x48CBB0) picks the row with one random number, and the column with another one:
    column = random % 5 + level / 10 + crisis level - 1        0 to 17
The vanilla array has 5 rows of 12 columns, one set a byte: past column 11 the game reads the start of the next row.
Cronos (SlotColumns.hext) keeps the 12 bytes a row but reads two columns in each (a set is 0 to 15): 18 columns, the even ones
in the high half of a byte, the odd ones in the low half. The editor's Cronos box picks which of the two the panel shows. The page
tells it which columns the chosen level can get, which sets hold the chosen spell and which cells were edited."""

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPen
from PyQt6.QtWidgets import QGridLayout, QLabel, QStyle, QStyleOptionComboBox, QStylePainter, QVBoxLayout, QWidget

from SmallWidget.nowheel import NoWheelComboBox
from SolomonRing.kernelentry import slot_array_is_packed
from SolomonRing.slot_odds import CRISIS_LEVELS, LEVEL_STEP, MAX_LEVEL, RANDOM_COLUMNS, ROW_WEIGHTS

REACHED = "#3b82f6"                     # the columns the chosen level can get
HOLDS_SPELL = "#e08a1e"                 # the sets with the chosen spell
VANILLA_COLUMNS = 12
CRONOS_COLUMNS = 18

VANILLA_NOTE = ("The vanilla game does not stop at column 11: when Level / 10 + Crisis level is 9 or more, the column can go up to 17 "
                "and the game reads the start of the next row, or after row 4 the bytes of the first Slot set. "
                "Cronos gives each row its 18 columns (tick the Cronos box).")
CRONOS_NOTE = ("Cronos's 18 columns: two in each byte of the table, read by SlotColumns.hext. This kernel.bin and that hext only work "
               "together. Columns 12 to 17 are for the high levels only.")
WARNING = '<span style="color: #d9822b;"><b>{}</b></span>'
PACKED_WITHOUT_BOX = WARNING.format("This kernel.bin holds Cronos's 18 columns, two in each byte: tick the Cronos box to read and edit them. "
                                    "The numbers below are its raw bytes.")
UNPACKED_WITH_BOX = WARNING.format("This kernel.bin holds the vanilla table, one set in each byte: untick the Cronos box to read and edit it. "
                                   "The 18 columns below are wrong, and SlotColumns.hext would read them like this.")


def levels_of_column(column, crisis):
    """(lowest, highest) level of Selphie that can give this column at this crisis level, None when none can."""
    most = column - (crisis - 1)                        # level / 10 when the random part is 0
    least = max(0, most - (RANDOM_COLUMNS - 1))
    if most < 0 or least * LEVEL_STEP > MAX_LEVEL:
        return None
    return max(1, least * LEVEL_STEP), min(MAX_LEVEL, most * LEVEL_STEP + LEVEL_STEP - 1)


def column_tooltip(column):
    lines = [f"Column {column}: Selphie's levels that can get it"]
    for crisis in CRISIS_LEVELS:
        levels = levels_of_column(column, crisis)
        lines.append(f"Crisis level {crisis}: " + ("never" if levels is None else f"level {levels[0]}" if levels[0] == levels[1]
                                                   else f"levels {levels[0]} to {levels[1]}"))
    return "\n".join(lines)


def tint(color, alpha=70):
    color = QColor(color)
    color.setAlpha(alpha)
    return color


class SlotSetCombo(NoWheelComboBox):
    """Closed, it shows the set's number only, without an arrow (18 fit side by side); its list and its tooltip give the spells.
    A tint: the chosen level can get this cell. A frame: its set holds the chosen spell. Bold and underlined: it was edited."""

    picked = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.reached = self.holds_spell = self.edited = False

    def mark(self, reached, holds_spell, edited):
        if (reached, holds_spell, edited) != (self.reached, self.holds_spell, self.edited):
            self.reached, self.holds_spell, self.edited = reached, holds_spell, edited
            self.update()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.picked.emit()

    def paintEvent(self, _event):
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.subControls = QStyle.SubControl.SC_ComboBoxFrame | QStyle.SubControl.SC_ComboBoxEditField
        option.currentText = ""
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        text = painter.pen()
        inside = self.rect().adjusted(2, 2, -3, -3)
        if self.reached:
            painter.fillRect(inside, tint(REACHED))
        if self.holds_spell:
            painter.setPen(QPen(QColor(HOLDS_SPELL), 2))
            painter.drawRect(inside)
            painter.setPen(text)
        if self.edited:
            font = painter.font()
            font.setBold(True)
            font.setUnderline(True)
            painter.setFont(font)
        if self.currentData() is not None:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, str(self.currentData()))

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            self.setToolTip(f"Set {self.currentText()}")
        return super().event(event)


class SlotGrid(QWidget):
    """One version of the table. ``fields`` = its cells, row after row; ``changed`` and ``picked`` are called with the list."""

    def __init__(self, tab, fields, columns, changed, picked):
        super().__init__()
        self.columns = columns
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(3)
        grid.setVerticalSpacing(4)
        grid.addWidget(QLabel("<b>Column</b>"), 0, 0)
        grid.addWidget(QLabel("Chance at this level"), 1, 0)
        self.chances = []                               # the chance of each column at the chosen level
        for column in range(columns):
            for line, text in enumerate((f"<b>{column}</b>", "")):
                label = self._text(text)
                label.setToolTip(column_tooltip(column))
                grid.addWidget(label, line, column + 1)
            self.chances.append(label)

        entries = tab.registry.resolve("slot_set_summary")["entries"]
        self.combos = []
        for index, field in enumerate(fields):
            row, column = divmod(index, columns)
            if column == 0:
                title = QLabel(f"Row {row}: {ROW_WEIGHTS[row] / 2.56:.1f}%")
                title.setToolTip("The row is luck alone: the same chances at every level and crisis level.")
                grid.addWidget(title, 2 + row, 0)
            combo = SlotSetCombo()
            for entry in entries:
                combo.addItem(entry["name"], entry["value"])
            combo.currentIndexChanged.connect(lambda _index, chosen=combo: changed(chosen))
            combo.picked.connect(lambda chosen=combo: picked(chosen))
            tab._field_widgets[field["name"]] = ("enum", field, combo)
            # The cells of the version that is not shown are not saved either: they are the same bytes.
            tab._cronos_gated[field["name"]] = (bool(field.get("cronos_only")), combo, combo)
            self.combos.append(combo)
            grid.addWidget(combo, 2 + row, column + 1, Qt.AlignmentFlag.AlignHCenter)
        grid.setColumnStretch(columns + 1, 1)

    def cells(self):
        return [combo.currentData() for combo in self.combos]

    def mark(self, column_chances, holding, opened):
        """``column_chances`` = {column: %} at the chosen level, ``holding`` = the sets with the chosen spell, ``opened`` = the
        cells of the opened file."""
        for column, label in enumerate(self.chances):
            label.setText(f"{column_chances[column]:.0f}%" if column in column_chances else "")
        # Past the end of its row, the game reads on: the cell is in the next one.
        reached = {self.columns * row + column for row in range(len(ROW_WEIGHTS)) for column in column_chances}
        for index, combo in enumerate(self.combos):
            combo.mark(index in reached, combo.currentData() in holding,
                       bool(opened) and combo.currentData() != opened[index])

    @staticmethod
    def _text(text):
        label = QLabel(text)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet("font-size: 8pt;")
        return label


class SlotArrayPanel(QWidget):
    """``fields`` = the vanilla table's 60 cells ("hidden_with_cronos") then the 90 of Cronos's ("cronos_only"). Each one
    registers as an "enum" field of the tab, which loads it and saves those of the version shown."""

    changed = pyqtSignal()                  # a cell was given another set
    picked = pyqtSignal(int)                # the set of the cell clicked or edited

    def __init__(self, tab, fields):
        super().__init__()
        self._tab = tab
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.warning = QLabel()
        self.warning.setWordWrap(True)
        layout.addWidget(self.warning)
        self.vanilla = SlotGrid(tab, [f for f in fields if not f.get("cronos_only")], VANILLA_COLUMNS,
                                self._changed, self._picked)
        self.cronos = SlotGrid(tab, [f for f in fields if f.get("cronos_only")], CRONOS_COLUMNS,
                               self._changed, self._picked)
        layout.addWidget(self.vanilla)
        layout.addWidget(self.cronos)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color: gray; font-size: 9pt;")
        layout.addWidget(self.note)
        self.fit()
        self.set_cronos(False)

    @property
    def shown(self):
        return self.cronos if self._enabled else self.vanilla

    def _changed(self, combo):
        self._picked(combo)
        self.changed.emit()

    def _picked(self, combo):
        if combo.currentData() is not None:
            self.picked.emit(combo.currentData())

    def fit(self):
        """The closed lists only need room for a number; the open ones, for the spells of the longest set."""
        metrics = self.vanilla.combos[0].fontMetrics()
        names = {combo.itemText(index) for combo in self.vanilla.combos + self.cronos.combos for index in range(combo.count())}
        widest = max(map(metrics.horizontalAdvance, names), default=60)
        for combo in self.vanilla.combos + self.cronos.combos:
            combo.setFixedWidth(metrics.horizontalAdvance("00") + 26)
            combo.view().setMinimumWidth(widest + 40)

    def set_cronos(self, enabled):
        self._enabled = bool(enabled)
        self.vanilla.setVisible(not enabled)
        self.cronos.setVisible(bool(enabled))
        self.note.setText(CRONOS_NOTE if enabled else VANILLA_NOTE)
        self.refresh()

    def refresh(self):
        """Say so when the table loaded is not the one the Cronos box shows."""
        entry = self._tab._current_entry()
        packed = None if entry is None else slot_array_is_packed(entry)
        text = "" if packed is None or packed == self._enabled else PACKED_WITHOUT_BOX if packed else UNPACKED_WITH_BOX
        self.warning.setText(text)
        self.warning.setVisible(bool(text))
