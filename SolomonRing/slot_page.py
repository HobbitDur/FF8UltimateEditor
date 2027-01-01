"""The Selphie's Slot page: the two kernel sections of her limit break together, with the chances they give.

Right, what is edited: which set comes up (section 27, slot_array_panel.py), then the 8 spells of each set (section 28, its own
tab). Left, the result at a level and a crisis level: the chance of each spell now and in the opened file, and the chance of the
chosen spell at every level. Everything follows each edit (slot_odds.py does the maths)."""

from PyQt6.QtCore import Qt, QSignalBlocker
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QAbstractItemView, QButtonGroup, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                             QScrollArea, QSlider, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from SmallWidget.listsearchbar import SEARCH_TEXT_ROLE
from SolomonRing import slot_odds
from SolomonRing.slot_array_panel import HOLDS_SPELL, REACHED, tint
from SolomonRing.slot_odds import CRISIS_LEVELS, OUTSIDE

MORE, LESS = "#2e9e4f", "#d9534f"
SAME = 0.005                    # two chances closer than this (in %) show as the same
OUTSIDE_NAME = "(reads past the 16 sets)"
CRISIS_HINT = "Crisis level: 1 comes as soon as her HP get low, 4 needs her almost KO."
SPELL, BEFORE, NOW, CHANGE, CASTS = range(5)


def percent(chance):
    return f"{chance:.1f}%" if chance >= 0.05 or not chance else "<0.1%"


class NumberItem(QTableWidgetItem):
    """A cell sorted by its number, not by its text."""

    def __init__(self, text, number):
        super().__init__(text)
        self.number = number
        self.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def __lt__(self, other):
        return self.number < other.number


class SlotPage(QWidget):
    """``array_tab`` and ``sets_tab`` = the KernelSectionTab of sections 27 and 28. ``sets_changed`` is called after a set was
    edited: it refreshes the sets named in the table's lists."""

    def __init__(self, array_tab, sets_tab, registry, sets_changed):
        super().__init__()
        self._array_tab, self._sets_tab, self._registry, self._sets_changed = array_tab, sets_tab, registry, sets_changed
        self.panel = array_tab._slot_panel
        self._opened = None                 # (vanilla cells, Cronos cells, sets) of the opened file
        self._spell = None                  # the chosen spell's id
        self._results = {}                  # (level, crisis level) -> (spells now, spells of the opened file)
        array_tab.setParent(self)           # its table is shown here; the tab itself (a list of one entry) never is
        array_tab.hide()
        sets_tab.entry_label = self._set_label
        layout = QHBoxLayout(self)
        layout.addWidget(self._build_result())
        layout.addWidget(self._build_editors(), 1)
        self.panel.changed.connect(self.refresh)
        self.panel.picked.connect(self._show_set)
        sets_tab.list_widget.currentRowChanged.connect(self._name_shown_set)
        sets_tab.edited.connect(self._set_edited)           # a pasted set
        for kind, _field, widget in sets_tab._field_widgets.values():
            (widget.currentIndexChanged if kind == "enum" else widget.valueChanged).connect(self._set_edited)

    # ------------------------------------------------------------------ build
    def _build_result(self):
        box = QGroupBox("Result: the chance of each spell")
        box.setProperty("read_only_preview", True)          # the level slider is not an edit of kernel.bin
        box.setFixedWidth(450)
        layout = QVBoxLayout(box)
        row = QHBoxLayout()
        self.level_label = QLabel()
        self.level_label.setToolTip("The chances only change every 10 levels.")
        self.level_label.setMinimumWidth(self.level_label.fontMetrics().horizontalAdvance("Selphie's level: 100 ") + 6)
        self.level = QSlider(Qt.Orientation.Horizontal)
        self.level.setRange(1, slot_odds.MAX_LEVEL)
        self.level.setPageStep(slot_odds.LEVEL_STEP)
        self.level.setValue(30)
        self.level.valueChanged.connect(self._show_level)
        row.addWidget(self.level_label)
        row.addWidget(self.level, 1)
        layout.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Crisis level:"))
        self.crisis = QButtonGroup(self)
        for crisis in CRISIS_LEVELS:
            button = QPushButton(str(crisis))
            button.setCheckable(True)
            button.setToolTip(CRISIS_HINT)
            button.setFixedWidth(44)
            button.setStyleSheet(f"QPushButton:checked {{ background: {REACHED}; color: white; font-weight: bold; }}")
            self.crisis.addButton(button, crisis)
            row.addWidget(button)
        self.crisis.button(1).setChecked(True)
        self.crisis.idToggled.connect(lambda _id, checked: checked and self._show_level())
        row.addStretch(1)
        layout.addLayout(row)

        self.spells = self._table(["Spell", "Opened file", "Now", "Change", "Casts"])
        self.spells.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.spells.setToolTip("Click a spell: the sets that hold it get an orange frame, and its chance at every level shows below.")
        self.spells.horizontalHeader().setSectionResizeMode(SPELL, QHeaderView.ResizeMode.Stretch)
        self.spells.sortByColumn(NOW, Qt.SortOrder.DescendingOrder)
        self.spells.itemSelectionChanged.connect(self._spell_chosen)
        layout.addWidget(self.spells, 1)

        self.everywhere_title = QLabel()
        layout.addWidget(self.everywhere_title)
        bands = slot_odds.level_bands()
        self.everywhere = self._table([f"Crisis {crisis}" for crisis in CRISIS_LEVELS])
        self.everywhere.setRowCount(len(bands))
        self.everywhere.setVerticalHeaderLabels([f"Level {low}" if low == high else f"Level {low}–{high}" for low, high in bands])
        self.everywhere.verticalHeader().show()
        self.everywhere.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.everywhere.setToolTip("Click a cell to show this level and crisis level.")
        self.everywhere.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.everywhere.cellClicked.connect(self._go_to)
        height = self.everywhere.verticalHeader().defaultSectionSize() * len(bands)
        self.everywhere.setFixedHeight(height + self.everywhere.horizontalHeader().sizeHint().height() + 4)
        layout.addWidget(self.everywhere)
        self.impact = QLabel()
        self.impact.setWordWrap(True)
        layout.addWidget(self.impact)
        return box

    @staticmethod
    def _table(titles):
        table = QTableWidget(0, len(titles))
        table.setHorizontalHeaderLabels(titles)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setStyleSheet("font-size: 9pt;")
        table.verticalHeader().setDefaultSectionSize(21)
        table.verticalHeader().setMinimumSectionSize(18)
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        table.verticalHeader().hide()
        table.horizontalHeader().setHighlightSections(False)
        return table

    def _build_editors(self):
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        box = QGroupBox("1. Which set comes up")
        inner = QVBoxLayout(box)
        self.array_hint = QLabel()
        self.array_hint.setWordWrap(True)
        inner.addWidget(self.array_hint)
        inner.addWidget(self.panel)
        layout.addWidget(box)
        box = QGroupBox("2. The 8 spells of each set")
        inner = QVBoxLayout(box)
        self.set_hint = QLabel()
        self.set_hint.setWordWrap(True)
        inner.addWidget(self.set_hint)
        self._sets_tab.setMinimumHeight(330)
        self._sets_tab.layout().setContentsMargins(0, 0, 0, 0)
        inner.addWidget(self._sets_tab, 1)
        layout.addWidget(box, 1)
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        return scroll

    # ------------------------------------------------------------------ data
    def _sets(self):
        return [[(entry.get(f"magic_{place}"), entry.get(f"magic_{place}_count")) for place in range(1, slot_odds.SPELLS + 1)]
                for entry in self._sets_tab._entries]

    def file_opened(self):
        """Call once the sections of a kernel.bin are shown: its chances are the ones the edits are compared with."""
        self._opened = (self.panel.vanilla.cells(), self.panel.cronos.cells(), self._sets())
        self.refresh()

    def _set_edited(self, *_):
        self._sets_tab.commit()
        self._sets_changed()

    def refresh(self):
        """An edit, another file or the Cronos box: every chance again."""
        if self._opened is None:
            return
        grid, sets = self.panel.shown, self._sets()
        cronos = grid is self.panel.cronos
        opened_cells = self._opened[1 if cronos else 0]
        opened = opened_cells, self._opened[2]
        same = (grid.cells(), sets) == opened
        self._results, self._by_set = {}, {}
        for low, _high in slot_odds.level_bands():
            for crisis in CRISIS_LEVELS:
                key = low // slot_odds.LEVEL_STEP, crisis
                now, self._by_set[key] = slot_odds.chances(grid.cells(), grid.columns, sets, low, crisis, cronos)
                before = now if same else slot_odds.chances(opened[0], grid.columns, opened[1], low, crisis, cronos)[0]
                self._results[key] = now, before
        self._show_impact(same)
        self._show_level()

    def _chosen(self):
        return self.level.value() // slot_odds.LEVEL_STEP, self.crisis.checkedId()

    # ------------------------------------------------------------------ show
    def _show_level(self, *_):
        self.level_label.setText(f"Selphie's level: <b>{self.level.value()}</b>")
        if not self._results:
            return
        now, before = self._results[self._chosen()]
        names = {entry["value"]: entry["name"] for entry in self._registry.resolve("magic")["entries"]}
        known = {spell for spells in self._sets() for spell, _count in spells} | set(now) | set(before)
        with QSignalBlocker(self.spells):
            self.spells.setSortingEnabled(False)
            self.spells.setRowCount(len(known))
            for row, spell in enumerate(sorted(known, key=lambda spell: (spell is OUTSIDE, spell or 0))):
                (chance, most), (old, _) = now.get(spell, (0.0, 0)), before.get(spell, (0.0, 0))
                name = QTableWidgetItem(OUTSIDE_NAME if spell is OUTSIDE else names.get(spell, f"0x{spell:X}"))
                name.setData(Qt.ItemDataRole.UserRole, spell)
                change = chance - old if abs(chance - old) >= SAME else 0.0
                items = [name, NumberItem(percent(old), old), NumberItem(percent(chance), chance),
                         NumberItem(f"{change:+.1f}" if change else "", change),
                         NumberItem("" if not most else "1" if most == 1 else f"1–{most}", most)]
                for column, item in enumerate(items):
                    if not chance and not old:
                        item.setForeground(self.palette().brush(self.palette().ColorGroup.Disabled, self.palette().ColorRole.Text))
                    elif change and column in (NOW, CHANGE):
                        item.setForeground(QColor(MORE if change > 0 else LESS))
                    self.spells.setItem(row, column, item)
            self.spells.setSortingEnabled(True)
            for column in (BEFORE, NOW, CHANGE, CASTS):
                self.spells.resizeColumnToContents(column)
            self._select_spell(known, now)
        self._name_sets()
        self._show_spell()

    def _select_spell(self, known, now):
        if self._spell not in known or self._spell is OUTSIDE:
            self._spell = max((spell for spell in now if spell is not OUTSIDE), key=lambda spell: now[spell][0], default=None)
        for row in range(self.spells.rowCount()):
            if self.spells.item(row, SPELL).data(Qt.ItemDataRole.UserRole) == self._spell:
                self.spells.selectRow(row)
                return

    def _spell_chosen(self):
        rows = self.spells.selectionModel().selectedRows()
        if rows:
            self._spell = self.spells.item(rows[0].row(), SPELL).data(Qt.ItemDataRole.UserRole)
            self._show_spell()

    def _show_spell(self):
        """The chosen spell: its chance at every level, and the sets that hold it."""
        level, crisis = self._chosen()
        name = next((self.spells.item(row, SPELL).text() for row in range(self.spells.rowCount())
                     if self.spells.item(row, SPELL).data(Qt.ItemDataRole.UserRole) == self._spell), "")
        self.everywhere_title.setText(f"<b>{name}</b> at every level (in brackets: in the opened file)")
        for (row, column), (now, before) in self._results.items():
            chance, old = (spells.get(self._spell, (0.0, 0))[0] for spells in (now, before))
            changed = abs(chance - old) >= SAME
            item = QTableWidgetItem(percent(chance) + (f" ({percent(old)})" if changed else ""))
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if changed:
                item.setForeground(QColor(MORE if chance > old else LESS))
            if (row, column) == (level, crisis):
                item.setBackground(tint(REACHED))
            self.everywhere.setItem(row, column - 1, item)
        holding = {index for index, spells in enumerate(self._sets()) if self._spell in [spell for spell, _count in spells]}
        grid = self.panel.shown
        grid.mark(slot_odds.column_chances(self.level.value(), crisis), holding,
                  self._opened[1 if grid is self.panel.cronos else 0])
        with QSignalBlocker(self._sets_tab.list_widget):        # a name or a colour is not an edit of the file
            for index in range(self._sets_tab.list_widget.count()):
                self._sets_tab.list_widget.item(index).setData(
                    Qt.ItemDataRole.ForegroundRole, QColor(HOLDS_SPELL) if index in holding else None)
        start = slot_odds.first_column(self.level.value(), crisis)
        text = (f"Luck picks the row. Selphie's level and crisis level, plus a little luck, pick the column: <b>{start} to {start + slot_odds.RANDOM_COLUMNS - 1}</b> "
                f"at level {self.level.value()} with crisis level {crisis} (in blue). Each number is a set: click one to change it "
                f"and to see its spells below. Orange frame: the set holds <b>{name}</b>, the spell selected in the list on the left. Underlined: you changed it.")
        past = sum(chance for column, chance in slot_odds.column_chances(self.level.value(), crisis).items() if column >= grid.columns)
        if past:
            text += f" <b>{past:.0f}% of the rolls go past column {grid.columns - 1}</b>, so the game reads on, into the next row."
        self.array_hint.setText(text)

    def _name_sets(self):
        """The list of sets gives the chance of each one at the chosen level, and is searched by spell."""
        entries = self._registry.resolve("slot_set_summary")["entries"]
        list_widget = self._sets_tab.list_widget
        with QSignalBlocker(list_widget):
            for index in range(list_widget.count()):
                item = list_widget.item(index)
                item.setText(self._set_label(index))
                item.setToolTip(entries[index]["name"])
                item.setData(SEARCH_TEXT_ROLE, entries[index]["name"])
        self._name_shown_set()

    def _set_label(self, index):
        return f"Set {index}: {percent(self._by_set[self._chosen()][index])}" if self._results else f"Set {index}"

    def _name_shown_set(self, *_):
        index = self._sets_tab.list_widget.currentRow()
        if index < 0 or not self._results:
            return
        chance = self._by_set[self._chosen()][index]
        self.set_hint.setText(
            f"<b>Set {index}</b> comes up in {percent(chance)} of the rolls at this level. The game then picks one of its 8 spells "
            f"with equal chances ({percent(chance / slot_odds.SPELLS)} each; a spell there twice counts twice), and casts it 1 to "
            f"\"count\" times. An edit here counts everywhere the table uses set {index}.")

    def _show_impact(self, same):
        if same:
            self.impact.setText("No change since the file was opened.")
            return
        bands = slot_odds.level_bands()
        lines = []
        for crisis in CRISIS_LEVELS:
            changed = [row for row in range(len(bands)) if self._differs(*self._results[row, crisis])]
            runs = []
            for row in changed:
                if runs and runs[-1][1] == row - 1:
                    runs[-1][1] = row
                else:
                    runs.append([row, row])
            if runs:
                lines.append(f"crisis {crisis}: level " + ", ".join(
                    "100" if bands[a][0] == bands[b][1] else f"{bands[a][0]}–{bands[b][1]}" for a, b in runs))
        self.impact.setText("<b>Your edits change:</b> " + "; ".join(lines) + "." if lines else
                            "<b>Your edits change no chance</b> (at most the number of casts).")

    @staticmethod
    def _differs(now, before):
        return any(abs(now.get(spell, (0.0,))[0] - before.get(spell, (0.0,))[0]) >= SAME for spell in set(now) | set(before))

    # ------------------------------------------------------------------ clicks
    def _show_set(self, index):
        if 0 <= index < self._sets_tab.list_widget.count():
            self._sets_tab.list_widget.setCurrentRow(index)

    def _go_to(self, row, column):
        with QSignalBlocker(self.level), QSignalBlocker(self.crisis):
            self.level.setValue(slot_odds.level_bands()[row][0])
            self.crisis.button(column + 1).setChecked(True)
        self._show_level()
