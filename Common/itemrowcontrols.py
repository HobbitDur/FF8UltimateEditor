from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel

from FF8GameData import itemids


class ItemRowControls(QWidget):
    """"Move up / Move down", "+ Add item" / "- Remove last item" under a list of item-id rows
    (mitem.bin, price.bin).

    Those files hold one row per item id, 0-198 in the game. FFNx's AddMoreItems reads them up to
    id 255 (FF8GameData/itemids.py), so a mod adding items extends them to the same id as its
    kernel.bin. Rows go and come only at the end: a row's position is its item id, and the game
    never had rows 199+, so only those can be removed again.

    A move swaps the selected row with the one above / below (itemids.move_target): both items
    change id, as SolomonRing's own Move up / down does on kernel.bin.

    The owner connects add_requested / remove_requested / move_requested (step -1 up, +1 down),
    changes its rows, then calls set_row_count, and set_selected_id when the selection changes."""

    add_requested = pyqtSignal()
    remove_requested = pyqtSignal()
    move_requested = pyqtSignal(int)

    TOOLTIP = ("FFNx's AddMoreItems reads this file up to item 255. Give every item a mod adds to its\n"
               "kernel.bin (SolomonRing, Item Names) a row here too: a missing row is an item with no\n"
               "{what}. Only the items the game never had (199+) can be removed, from the last one.")

    def __init__(self, what="field use", parent=None):
        QWidget.__init__(self, parent)
        self.up_button = QPushButton("Move up")
        self.down_button = QPushButton("Move down")
        move_tooltip = itemids.MOVE_TOOLTIP.format(
            where=f"its {what} moves with it; the names come from kernel.bin, by id. "
                  "SolomonRing's \"Apply item order\" makes the same moves here after reordering kernel.bin")
        for step, button in ((-1, self.up_button), (1, self.down_button)):
            button.setToolTip(move_tooltip)
            button.clicked.connect(lambda _checked=False, s=step: self.move_requested.emit(s))
        self.add_button = QPushButton("+ Add item")
        self.remove_button = QPushButton("- Remove last item")
        self.count_label = QLabel()
        self.count_label.setStyleSheet("font-size: 9pt;")
        self.count_label.setWordWrap(True)
        tooltip = self.TOOLTIP.format(what=what)
        for widget in (self.add_button, self.remove_button, self.count_label):
            widget.setToolTip(tooltip)
        self.add_button.clicked.connect(lambda _checked=False: self.add_requested.emit())
        self.remove_button.clicked.connect(lambda _checked=False: self.remove_requested.emit())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        move_row = QHBoxLayout()
        move_row.addWidget(self.up_button)
        move_row.addWidget(self.down_button)
        layout.addLayout(move_row)
        layout.addWidget(self.add_button)
        layout.addWidget(self.remove_button)
        layout.addWidget(self.count_label)
        self._rows = 0
        self._selected_id = -1
        self.set_row_count(0)

    def set_selected_id(self, item_id):
        """The selected row (= item id), -1 for none: enables the moves it can make."""
        self._selected_id = item_id
        self._refresh_moves()

    def _refresh_moves(self):
        self.up_button.setEnabled(itemids.move_target(self._selected_id, -1, self._rows) is not None)
        self.down_button.setEnabled(itemids.move_target(self._selected_id, 1, self._rows) is not None)

    def set_row_count(self, rows):
        self._rows = rows
        self._refresh_moves()
        self.add_button.setEnabled(0 < rows < itemids.ITEM_ID_COUNT)
        self.remove_button.setEnabled(rows > itemids.VANILLA_ITEM_COUNT)
        self.count_label.setText(f"{rows} / {itemids.ITEM_ID_COUNT} items (ids 0-{rows - 1})" if rows else "")
