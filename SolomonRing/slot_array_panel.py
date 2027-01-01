"""The Slot Array tab: the Slot set ids of Selphie's Slot by row and column.

Battle_RollSelphieSlotSpell (0x48CBB0) picks the row with one random number, and the column with another one:
    column = random % 5 + level / 10 + crisis level - 1        0 to 17
The vanilla array has 5 rows of 12 columns, one set a byte: past column 11 the game reads the start of the next row.
Cronos (SlotColumns.hext) keeps the 12 bytes a row but reads two columns in each (a set is 0 to 15): 18 columns, the even ones
in the high half of a byte, the odd ones in the low half. The editor's Cronos box picks which of the two the panel shows; above
the sets, it gives the levels that reach each column at each crisis level."""

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import (QFrame, QGridLayout, QLabel, QStyle, QStyleOptionComboBox, QStylePainter, QVBoxLayout,
                             QWidget)

from SmallWidget.nowheel import NoWheelComboBox
from SolomonRing.kernelentry import slot_array_is_packed

ROW_WEIGHTS = (39, 120, 50, 40, 7)      # out of 256: the second random number under 39, 159, 209, 249, or above
CRISIS_LEVELS = (1, 2, 3, 4)
MAX_LEVEL = 100
RANDOM_COLUMNS = 5                      # random % 5
LEVEL_STEP = 10                         # level / 10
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


class SlotSetCombo(NoWheelComboBox):
    """Closed, it shows the set's number only, without an arrow (18 fit side by side); its list and its tooltip give the spells."""

    def paintEvent(self, _event):
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.subControls = QStyle.SubControl.SC_ComboBoxFrame | QStyle.SubControl.SC_ComboBoxEditField
        option.currentText = ""
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        if self.currentData() is not None:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, str(self.currentData()))

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            self.setToolTip(f"Set {self.currentText()}")
        return super().event(event)


class SlotGrid(QWidget):
    """One version of the table. ``fields`` = its cells, row after row."""

    def __init__(self, tab, fields, columns):
        super().__init__()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(3)
        grid.setVerticalSpacing(4)
        grid.addWidget(QLabel("<b>Column</b>"), 0, 0)
        for column in range(columns):
            grid.addWidget(self._text(f"<b>{column}</b>"), 0, column + 1)
        self.levels = {}                                # (crisis level, column) -> its label
        for line, crisis in enumerate(CRISIS_LEVELS, start=1):
            title = QLabel(f"Levels at crisis {crisis}")
            title.setToolTip("Selphie's levels that can give each column at this crisis level.")
            grid.addWidget(title, line, 0)
            for column in range(columns):
                levels = levels_of_column(column, crisis)
                text = "–" if levels is None else str(levels[0]) if levels[0] == levels[1] else f"{levels[0]}–{levels[1]}"
                self.levels[crisis, column] = self._text(text)
                grid.addWidget(self.levels[crisis, column], line, column + 1)
        rule = QFrame()
        rule.setFrameShape(QFrame.Shape.HLine)
        grid.addWidget(rule, len(CRISIS_LEVELS) + 1, 0, 1, columns + 1)

        entries = tab.registry.resolve("slot_set_summary")["entries"]
        self.combos = []
        for index, field in enumerate(fields):
            row, column = divmod(index, columns)
            line = len(CRISIS_LEVELS) + 2 + row
            if column == 0:
                title = QLabel(f"Row {row}: {ROW_WEIGHTS[row] / 2.56:.1f}% of the rolls")
                title.setToolTip("The row is a second random number: the same chances at every level and crisis level.")
                grid.addWidget(title, line, 0)
            combo = SlotSetCombo()
            for entry in entries:
                combo.addItem(entry["name"], entry["value"])
            tab._field_widgets[field["name"]] = ("enum", field, combo)
            # The cells of the version that is not shown are not saved either: they are the same bytes.
            tab._cronos_gated[field["name"]] = (bool(field.get("cronos_only")), combo, combo)
            self.combos.append(combo)
            grid.addWidget(combo, line, column + 1, Qt.AlignmentFlag.AlignHCenter)
        grid.setColumnStretch(columns + 1, 1)

    @staticmethod
    def _text(text):
        label = QLabel(text)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet("font-size: 8pt;")
        return label


class SlotArrayPanel(QWidget):
    """``fields`` = the vanilla table's 60 cells ("hidden_with_cronos") then the 90 of Cronos's ("cronos_only"). Each one
    registers as an "enum" field of the tab, which loads it and saves those of the version shown."""

    def __init__(self, tab, fields):
        super().__init__()
        self._tab = tab
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(QLabel("Column = Random % 5 + Level / 10 + Crisis level − 1"))
        self.warning = QLabel()
        self.warning.setWordWrap(True)
        layout.addWidget(self.warning)
        self.vanilla = SlotGrid(tab, [f for f in fields if not f.get("cronos_only")], VANILLA_COLUMNS)
        self.cronos = SlotGrid(tab, [f for f in fields if f.get("cronos_only")], CRONOS_COLUMNS)
        layout.addWidget(self.vanilla)
        layout.addWidget(self.cronos)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color: gray; font-size: 9pt;")
        layout.addWidget(self.note)
        self.fit()
        self.set_cronos(False)

    def fit(self):
        """The closed lists only need room for a number; the open ones, for the spells of the longest set."""
        for combo in self.vanilla.combos + self.cronos.combos:
            metrics = combo.fontMetrics()
            combo.setFixedWidth(metrics.horizontalAdvance("00") + 26)
            widest = max((metrics.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())), default=60)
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
