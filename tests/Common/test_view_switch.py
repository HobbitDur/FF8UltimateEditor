"""The 3D | Game switch: both names shown, the current one lit, any click goes to the other."""
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QPalette
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from Common.viewswitch import ViewSwitch


def _lit_side(switch):
    """0 or 1: the half painted in the highlight colour."""
    image = switch.grab().toImage()
    lit = switch.palette().color(QPalette.ColorRole.Highlight).name()
    y = 4                                      # above the text
    sides = [image.pixelColor(int(image.width() * at), int(y * image.devicePixelRatio())).name() == lit
             for at in (.25, .75)]
    assert sides.count(True) == 1
    return sides.index(True)


def test_a_click_anywhere_changes_the_state_and_what_is_lit():
    QApplication.instance() or QApplication([])
    switch = ViewSwitch("3D", "Game")
    switch.resize(switch.sizeHint())
    seen = []
    switch.toggled.connect(seen.append)
    assert switch.current_label() == "3D" and _lit_side(switch) == 0
    width = switch.width()
    for x, label, side in ((width - 8, "Game", 1), (width - 8, "3D", 0), (8, "Game", 1)):   # either half
        QTest.mouseClick(switch, Qt.MouseButton.LeftButton, pos=QPoint(x, switch.height() // 2))
        assert switch.current_label() == label and _lit_side(switch) == side
        assert label in switch.accessibleName().split(": ")[1]
    assert seen == [True, False, True] and switch.sizeHint().width() == width
