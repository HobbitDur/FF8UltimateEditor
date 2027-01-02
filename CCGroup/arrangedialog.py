"""
Arrange cards: every card of the Cards menu's order (Cronos's cards.csv) as small pictures, one row per level, moved by
drag and drop. Dropped on a card, the two swap; dropped between two, it is inserted there. Nothing changes in the table
before OK: arranged_order() is then the new order.
"""
from PyQt6.QtCore import QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from CCGroup import cardorder

MOVED_COLOR = QColor(217, 72, 15)    # the card being moved, and where it goes
LEVEL_COLOR = QColor(28, 109, 208)   # a card whose level is not the saved one
GAP = 4
TITLE_WIDTH = 42
COLUMN_GAP = 14
SMALLEST, LARGEST = 32, 128


class CardBoard(QWidget):
    """The cards, as large as the widget allows, the levels in one or two columns. order_changed after a drop; hint_changed
    with what a drop here would do, while a card is dragged."""
    order_changed = pyqtSignal(list)
    hint_changed = pyqtSignal(str)

    def __init__(self, order, names, pictures, parent=None):
        super().__init__(parent)
        self.order = list(order)
        self.reference = list(order)  # the order the blue frames compare to
        self.names, self.pictures = names, pictures  # id -> text, id -> QPixmap
        self.dragged = None           # card id
        self.drop = None              # ("swap", card id) or ("insert", slot, level, gap)
        self.__press = self.__mouse = QPoint()
        self.__scaled = {}
        self.setMouseTracking(True)
        self.setMinimumSize(900, 370)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    # --- places ---------------------------------------------------------------------------------

    def levels(self) -> int:
        return (len(self.order) + cardorder.CARDS_PER_LEVEL - 1) // cardorder.CARDS_PER_LEVEL

    def __grid(self):
        """(columns, rows in a column, card size): what gives the largest cards."""
        best = None
        for columns in (1, 2):
            rows = (self.levels() + columns - 1) // columns
            width = (self.width() - (columns - 1) * COLUMN_GAP) // columns - TITLE_WIDTH
            size = min(width // cardorder.CARDS_PER_LEVEL, self.height() // max(rows, 1) - self.__name_height()) - GAP
            if best is None or size > best[2]:
                best = columns, rows, size
        return best[0], best[1], min(max(best[2], SMALLEST), LARGEST)

    def __name_height(self):
        return self.fontMetrics().height()

    def slot_rect(self, slot: int) -> QRect:
        """Where the card of a place is drawn."""
        columns, rows, size = self.__grid()
        level, place = divmod(slot, cardorder.CARDS_PER_LEVEL)
        column, row = divmod(level, rows)
        left = column * (TITLE_WIDTH + cardorder.CARDS_PER_LEVEL * (size + GAP) + COLUMN_GAP) + TITLE_WIDTH
        return QRect(left + place * (size + GAP), row * (size + GAP + self.__name_height()), size, size)

    def card_at(self, point: QPoint):
        return next((card_id for slot, card_id in enumerate(self.order) if self.slot_rect(slot).contains(point)), None)

    def drop_at(self, point: QPoint):
        """What dropping the dragged card here does: on the middle of a card, a swap; nearer its edge or between two, the
        card goes there. None: nothing."""
        for level in range(1, self.levels() + 1):
            slots = cardorder.level_slots(self.order, level)
            row = self.slot_rect(slots.start).united(self.slot_rect(slots.stop - 1))
            if not row.adjusted(-GAP * 3, 0, GAP * 3, self.__name_height()).contains(point):
                continue
            for gap, slot in enumerate(slots):
                rect = self.slot_rect(slot)
                edge = rect.width() // 4
                if point.x() >= rect.right() - edge:
                    continue
                if point.x() > rect.left() + edge:
                    return None if self.order[slot] == self.dragged else ("swap", self.order[slot])
                break
            else:
                gap = len(slots)
            slot = cardorder.slot_for_gap(self.order, self.dragged, level, gap)
            return None if self.order[slot] == self.dragged else ("insert", slot, level, gap)
        return None

    def dropped_order(self, drop) -> list:
        if drop is None:
            return self.order
        if drop[0] == "swap":
            return cardorder.swapped(self.order, self.dragged, drop[1])
        return cardorder.moved(self.order, self.dragged, drop[1])

    def hint(self, drop) -> str:
        if drop is None:
            return ""
        name = self.names[self.dragged]
        after = self.dropped_order(drop)
        if drop[0] == "swap":
            text = f"Swap {name} and {self.names[drop[1]]}"
        else:
            slot, level = drop[1], drop[2]
            first = slot == cardorder.level_slots(after, level).start
            text = f"Put {name} first of level {level}" if first else f"Put {name} after {self.names[after[slot - 1]]} (level {level})"
        others = [f"{self.names[card_id]} {old} → {new}" for card_id, old, new in cardorder.level_changes(self.order, after)
                  if card_id != self.dragged]
        return text + (f". Changes level: {', '.join(others)}" if others else "")

    # --- the mouse ------------------------------------------------------------------------------

    def set_order(self, order):
        self.order = list(order)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.__press = self.__mouse = event.position().toPoint()
            self.dragged = self.card_at(self.__press)
            self.drop = None
            self.update()

    def mouseMoveEvent(self, event):
        self.__mouse = event.position().toPoint()
        if self.dragged is None:
            card_id = self.card_at(self.__mouse)
            self.setCursor(Qt.CursorShape.ArrowCursor if card_id is None else Qt.CursorShape.OpenHandCursor)
            self.setToolTip("" if card_id is None else self.names[card_id])
            return
        drop = self.drop_at(self.__mouse) if self.__moving() else None
        if drop != self.drop:
            self.drop = drop
            self.hint_changed.emit(self.hint(drop))
        self.update()

    def __moving(self) -> bool:
        return (self.__mouse - self.__press).manhattanLength() > 6

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.dragged is None:
            return
        self.__mouse = event.position().toPoint()
        drop = self.drop_at(self.__mouse) if self.__moving() else None
        order = self.dropped_order(drop)
        self.__stop()
        if order != self.order:
            self.set_order(order)
            self.order_changed.emit(self.order)

    def cancel_drag(self) -> bool:
        """Escape while a card is dragged: it stays where it was."""
        if self.dragged is None:
            return False
        self.__stop()
        return True

    def __stop(self):
        self.dragged = self.drop = None
        self.hint_changed.emit("")
        self.update()

    # --- drawing --------------------------------------------------------------------------------

    def __picture(self, card_id, size):
        ratio = self.devicePixelRatioF()
        key = card_id, size, ratio
        if key not in self.__scaled:
            pixels = round(size * ratio)
            scaled = self.pictures[card_id].scaled(pixels, pixels, Qt.AspectRatioMode.IgnoreAspectRatio,
                                                   Qt.TransformationMode.SmoothTransformation)
            scaled.setDevicePixelRatio(ratio)
            self.__scaled[key] = scaled
        return self.__scaled[key]

    def paintEvent(self, event):
        painter = QPainter(self)
        text = self.palette().windowText().color()
        changed = {card_id for card_id, _old, _new in cardorder.level_changes(self.reference, self.order)}
        for slot, card_id in enumerate(self.order):
            rect = self.slot_rect(slot)
            if slot % cardorder.CARDS_PER_LEVEL == 0:
                painter.setPen(text)
                painter.drawText(QRect(rect.left() - TITLE_WIDTH, rect.top(), TITLE_WIDTH - 6, rect.height()),
                                 Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                                 f"Level\n{cardorder.level_of_slot(slot)}")
            painter.setOpacity(0.35 if card_id == self.dragged and self.__moving() else 1)
            painter.drawPixmap(rect.topLeft(), self.__picture(card_id, rect.width()))
            painter.setOpacity(1)
            color = (MOVED_COLOR if card_id == self.dragged or self.drop == ("swap", card_id)
                     else LEVEL_COLOR if card_id in changed else None)
            if color is not None:
                painter.setPen(QPen(color, 3))
                painter.drawRect(rect.adjusted(0, 0, -1, -1))
            painter.setPen(color or text)
            name = self.fontMetrics().elidedText(self.names[card_id], Qt.TextElideMode.ElideRight, rect.width() + GAP)
            painter.drawText(QRect(rect.left() - GAP // 2, rect.bottom() + 1, rect.width() + GAP, self.__name_height()),
                             Qt.AlignmentFlag.AlignHCenter, name)
        if self.drop is not None and self.drop[0] == "insert":  # a bar where it goes
            _insert, _slot, level, gap = self.drop
            slots = cardorder.level_slots(self.order, level)
            rect = self.slot_rect(slots.start + min(gap, len(slots) - 1))
            x = rect.left() - GAP // 2 if gap < len(slots) else rect.right() + 1 + GAP // 2
            painter.fillRect(QRect(x - 2, rect.top() - 1, 5, rect.height() + 2), MOVED_COLOR)
        if self.dragged is not None and self.__moving():
            size = self.slot_rect(0).width()
            painter.setOpacity(0.85)
            painter.drawPixmap(self.__mouse - QPoint(size // 2, size // 2), self.__picture(self.dragged, size))


class ArrangeDialog(QDialog):
    """The board, the cards that change level, Undo and Back to the saved order."""

    SIZE = QSize(1480, 720)  # well inside a 1080p screen; the cards follow the window's size

    HELP = ("Drag a card onto another one to swap them, or between two cards to put it there (the cards in between move one place)."
            " Blue: a card that changes level.")

    def __init__(self, order, saved_order, names, pictures, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Arrange cards")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
        self.names = names
        self.saved_order = list(saved_order)
        self.__undo = []
        self.board = CardBoard(order, names, pictures)
        self.board.reference = list(self.saved_order if sorted(self.saved_order) == sorted(order) else order)
        self.board.hint_changed.connect(self.__show_hint)
        self.__last = list(order)
        self.board.order_changed.connect(self.__moved)
        self.help_label = QLabel(self.HELP)
        self.help_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.changes_label = QLabel()
        self.changes_label.setWordWrap(True)
        self.changes_label.setMinimumHeight(2 * self.fontMetrics().height())
        self.changes_label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.undo_button = QPushButton("Undo")
        self.undo_button.setShortcut("Ctrl+Z")
        self.undo_button.setToolTip("Take back the last move (Ctrl+Z)")
        self.undo_button.clicked.connect(self.undo)
        self.saved_button = QPushButton("Back to the saved order")
        self.saved_button.setToolTip("The order of cards.csv, as it was opened or last saved")
        self.saved_button.clicked.connect(self.back_to_saved)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        for button in buttons.buttons() + [self.undo_button, self.saved_button]:
            button.setAutoDefault(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.undo_button)
        bottom.addWidget(self.saved_button)
        bottom.addStretch(1)
        bottom.addWidget(buttons)
        layout = QVBoxLayout(self)
        layout.addWidget(self.help_label)
        layout.addWidget(self.board, 1)
        layout.addWidget(self.changes_label)
        layout.addLayout(bottom)
        self.resize_to_screen()
        self.__refresh()

    def resize_to_screen(self):
        screen = self.parentWidget().screen() if self.parentWidget() is not None else self.screen()
        if screen is not None:
            room = screen.availableGeometry()
            self.resize(min(self.SIZE.width(), room.width() - 60), min(self.SIZE.height(), room.height() - 80))

    def arranged_order(self) -> list:
        return list(self.board.order)

    def __show_hint(self, text):
        self.help_label.setText(text or self.HELP)

    def __moved(self, order):
        self.__undo.append(self.__last)
        self.__last = list(order)
        self.__refresh()

    def undo(self):
        if self.__undo:
            self.__last = self.__undo.pop()
            self.board.set_order(self.__last)
            self.__refresh()

    def back_to_saved(self):
        if self.board.order != self.saved_order:
            self.board.set_order(self.saved_order)
            self.__moved(self.saved_order)

    def __refresh(self):
        self.undo_button.setEnabled(bool(self.__undo))
        self.saved_button.setEnabled(sorted(self.saved_order) == sorted(self.board.order) and self.board.order != self.saved_order)
        changes = [f"{self.names[card_id]} {old} → {new}"
                   for card_id, old, new in cardorder.level_changes(self.board.reference, self.board.order)]
        self.changes_label.setText("Changes level: " + ", ".join(changes) if changes else "No card changes level.")

    def reject(self):
        if not self.board.cancel_drag():  # Escape during a drag only stops it
            super().reject()
