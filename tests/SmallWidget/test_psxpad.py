"""PsxPadView and button_icon: PlayStation buttons for any tool, drawn or from the game's icon.sp1."""
import pathlib
import sys

import pytest
from PyQt6.QtWidgets import QApplication

from SmallWidget.psxpad import BUTTONS, CIRCLE, GAME_ICONS, L1, UP, PsxPadView, button_icon

ICON_SP1 = pathlib.Path(__file__).parent.parent.parent / "extracted_files" / "menu" / "icon.sp1"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


def test_lit_buttons(qapp):
    view = PsxPadView()
    assert view._lit == 0
    view.set_lit(L1 | CIRCLE)                   # several at once
    assert view._lit == L1 | CIRCLE
    for unused in (None, 0xFFFF, 0xF0FF):       # nothing, and the two "unused slot" values
        view.set_lit(UP)
        view.set_lit(unused)
        assert view._lit == 0
    view.set_lit(UP)
    assert not view.grab().isNull()             # paints with drawn icons


def test_drawn_icons(qapp):
    assert all(not button_icon(button).pixmap(32, 24).isNull() for button in BUTTONS)
    assert not button_icon(0xF0FF).isNull()     # an empty one, to keep texts lined up


@pytest.mark.ff8data("extracted_files/menu/icon.sp1")
def test_game_icons(qapp):
    """With icon.sp1 loaded, the icons and the controller use the game's own button sprites."""
    drawn = button_icon(CIRCLE).pixmap(32, 24).toImage()
    changes = []
    GAME_ICONS.changed.connect(lambda: changes.append(1))
    GAME_ICONS.load(str(ICON_SP1))
    try:
        assert set(GAME_ICONS.images) == set(BUTTONS)
        circle = GAME_ICONS.images[CIRCLE]
        assert (circle.width(), circle.height()) == (9, 10)      # cropped to the button
        assert button_icon(CIRCLE).pixmap(32, 24).toImage() != drawn
        view = PsxPadView()
        view.set_lit(CIRCLE)
        assert not view.grab().isNull()
    finally:
        GAME_ICONS.clear()
    assert changes == [1, 1] and GAME_ICONS.images == {}
