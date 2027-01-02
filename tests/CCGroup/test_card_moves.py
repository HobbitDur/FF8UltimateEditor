"""Moving cards: the logic (cardorder), cards.csv's new order (CardTable.set_order) and the Arrange cards window."""
import os
import random
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog

from CCGroup import cardorder
from CCGroup.arrangedialog import ArrangeDialog
from CCGroup.cronoscards import CardTable, NewCard, parse_side_byte, side_byte, side_byte_range, side_byte_text

ORDER = list(range(33))  # three levels


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


def test_a_swap_moves_two_cards_only():
    order = cardorder.swapped(ORDER, 3, 15)
    assert order[3] == 15 and order[15] == 3 and [a for a, b in zip(order, ORDER) if a != b] == [15, 3]
    assert cardorder.level_changes(ORDER, order) == [(15, 2, 1), (3, 1, 2)]


@pytest.mark.parametrize("card_id", [0, 10, 11, 16, 21, 32])
def test_a_card_always_lands_in_the_level_picked(card_id):
    for level in (1, 2, 3):
        slots = cardorder.level_slots(ORDER, level)
        for gap in range(len(slots) + 1):
            slot = cardorder.slot_for_gap(ORDER, card_id, level, gap)
            assert cardorder.level_of_slot(cardorder.moved(ORDER, card_id, slot).index(card_id)) == level
        places = cardorder.places(ORDER, card_id, level)
        assert len(places) == (10 if card_id in slots else 11)
        for slot, after in places:
            order = cardorder.moved(ORDER, card_id, slot)
            assert order[slot] == card_id and sorted(order) == ORDER
            assert after == (None if slot == slots.start else order[slot - 1])


def test_dropped_between_two_cards():
    assert cardorder.moved(ORDER, 8, cardorder.slot_for_gap(ORDER, 8, 2, 3))[11:15] == [12, 13, 8, 14]  # before 14
    assert cardorder.moved(ORDER, 20, cardorder.slot_for_gap(ORDER, 20, 1, 3))[2:5] == [2, 20, 3]
    assert cardorder.moved(ORDER, 8, cardorder.slot_for_gap(ORDER, 8, 2, 0))[10:13] == [11, 8, 12]  # first of level 2


CSV = ("# header\n"
       "# id ; after\n"
       "# --- Level 1\n"
       "0 ; start   # Geezard\n"
       "110 ; 0 ; 5-8 ; 3 ; 7 ; S ; thunder ; 84 ; normal ; monster ; 28 ; GIM52A   # mine\n"
       "# about 1\n"
       "1 ; 110\n")


def test_the_file_takes_any_order():
    dice = random.Random(7)
    table = CardTable.from_text(CSV)
    for _ in range(40):
        order = table.order[:]
        if dice.random() < .5:
            order = cardorder.swapped(order, *dice.sample(order, 2))
        else:
            order = cardorder.moved(order, dice.choice(order), dice.randrange(len(order)))
        table.set_order(order, {2: "Bite Bug"})
        text = table.to_text()
        read = CardTable.from_text(text)
        assert table.order == order and read.order == order and not read.errors
        assert read.to_text() == text
    assert sum(line.startswith("# --- Level ") for line in text.splitlines()) == 11  # 111 cards: ten levels and one card
    lines = text.splitlines()
    assert lines[:2] == ["# header", "# id ; after"] and sum(line.startswith("2 ;") and line.endswith("# Bite Bug") for line in lines) == 1
    titles = [index for index, line in enumerate(lines) if line.startswith("# --- Level ")]
    assert [lines[index] for index in titles] == [f"# --- Level {level}" for level in range(1, 12)]
    for level, index in enumerate(titles):  # each above its level's first card
        below = next(line for line in lines[index + 1:] if not line.startswith("#"))
        assert below.startswith(f"{order[level * 11]} ;")
    assert lines[lines.index("# about 1") + 1].startswith("1 ;")
    card = table.new_card(110)
    assert isinstance(card, NewCard) and (card.top, card.top_most, card.right) == (5, 8, 11) and any(line.endswith("# mine") for line in lines)


def test_the_same_order_changes_nothing_and_other_cards_are_refused():
    table = CardTable.from_text(CSV)
    table.set_order(table.order)
    assert table.to_text() == CardTable.from_text(CSV).to_text()
    with pytest.raises(ValueError):
        table.set_order(table.order[1:])


def test_a_drawn_side_of_an_original_card():
    """One byte: the centre in the low half, the spread in the high one, kept within 1 and S."""
    assert [side_byte_range(byte) for byte in (7, 11, 0x27, 0x22, 0x1A, 0xFF)] == [(7, 7), (11, 11), (5, 9), (1, 4), (9, 11), (1, 11)]
    assert parse_side_byte("5-9") == 0x27 and parse_side_byte("?") == 0xFF and parse_side_byte("s") == 11
    assert parse_side_byte("5-8") is None and parse_side_byte("0-3") is None  # no value in the middle; no 0 in a range
    assert [side_byte_text(byte) for byte in (0x27, 0xFF, 10, 0x1A)] == ["5-9", "?", "A", "9-S"]
    for low in range(1, 12):
        for high in range(low + 1, 12):
            byte = side_byte(low, high)
            assert (byte is None) == (bool((high - low) % 2) and low != 1 and high != 11)
            assert byte is None or side_byte_range(byte) == (low, high)


@pytest.fixture
def dialog(qapp):
    picture = QPixmap(64, 64)
    picture.fill(Qt.GlobalColor.gray)
    dialog = ArrangeDialog(ORDER, ORDER, {card: f"Card {card}" for card in ORDER}, {card: picture for card in ORDER})
    dialog.resize(1880, 900)
    dialog.show()
    yield dialog
    dialog.deleteLater()


def drag(board, card_id, target, release=True):
    start = board.slot_rect(board.order.index(card_id)).center()
    QTest.mousePress(board, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(board, (start + target) / 2)
    QTest.mouseMove(board, target)
    if release:
        QTest.mouseRelease(board, Qt.MouseButton.LeftButton, pos=target)


def test_drag_onto_a_card_swaps_and_between_two_inserts(dialog):
    board = dialog.board
    assert not dialog.undo_button.isEnabled() and not dialog.saved_button.isEnabled()
    drag(board, 8, board.slot_rect(14).center(), release=False)
    assert board.drop == ("swap", 14) and dialog.help_label.text() == "Swap Card 8 and Card 14. Changes level: Card 14 2 → 1"
    QTest.mouseRelease(board, Qt.MouseButton.LeftButton, pos=board.slot_rect(14).center())
    swap = cardorder.swapped(ORDER, 8, 14)
    assert dialog.arranged_order() == swap and dialog.help_label.text() == dialog.HELP
    assert dialog.changes_label.text() == "Changes level: Card 14 2 → 1, Card 8 1 → 2"
    drag(board, 20, board.slot_rect(3).topLeft() + QPoint(1, 20))
    assert dialog.arranged_order() == cardorder.moved(swap, 20, 3)
    dialog.undo()
    assert dialog.arranged_order() == swap
    dialog.back_to_saved()
    assert dialog.arranged_order() == ORDER and not dialog.saved_button.isEnabled()
    dialog.undo()
    dialog.undo()
    assert dialog.arranged_order() == ORDER and not dialog.undo_button.isEnabled()


def test_a_drop_nowhere_and_escape_move_nothing(dialog):
    board = dialog.board
    drag(board, 8, QPoint(board.width() - 2, board.height() - 2))
    assert dialog.arranged_order() == ORDER
    drag(board, 8, board.slot_rect(14).center(), release=False)
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert dialog.isVisible() and board.dragged is None and dialog.arranged_order() == ORDER
    QTest.mouseRelease(board, Qt.MouseButton.LeftButton, pos=board.slot_rect(14).center())
    assert dialog.arranged_order() == ORDER
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert not dialog.isVisible() and dialog.result() == QDialog.DialogCode.Rejected
