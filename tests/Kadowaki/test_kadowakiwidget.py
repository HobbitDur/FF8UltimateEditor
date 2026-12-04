"""Kadowaki's Flags box: greyed out for the item types whose flags byte the game never reads."""
import pathlib

import pytest
from PyQt6.QtWidgets import QApplication

from Kadowaki.kadowakiwidget import KadowakiWidget

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
GAME_DATA_FOLDER = str(PROJECT_ROOT / "FF8GameData")
MAGAZINE = 9
COMBAT_KING_002 = 185


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_the_flags_of_a_magazine_are_greyed_out_and_kept(qapp, tmp_path):
    data = bytearray(bytes([0, 0x03, 4, 0]) * 199)  # a Potion-like item everywhere
    # Combat King 002 as in the game: its flags byte holds a series number, 2 ("Target chara")
    data[COMBAT_KING_002 * 4:COMBAT_KING_002 * 4 + 4] = bytes([MAGAZINE, 0x02, 29, 29])
    work = tmp_path / "mitem.bin"
    work.write_bytes(bytes(data))
    tool = KadowakiWidget(game_data_folder=GAME_DATA_FOLDER)
    tool.load_file(str(work))

    tool.item_list.setCurrentRow(COMBAT_KING_002)
    assert not tool.flag_group.isEnabled()
    assert "not read by the game" in tool.flag_group.title()
    assert tool.flag_checkboxes[1].isChecked()  # the byte is still shown as stored

    tool.item_list.setCurrentRow(0)
    assert tool.flag_group.isEnabled() and tool.flag_group.title() == "Flags"

    # A Quistis limit's flags are read (bit 0 cleared when Quistis cannot learn it): editable
    tool.type_combo.setCurrentIndex(19)
    tool.type_combo.activated.emit(19)
    assert tool.flag_group.isEnabled()

    # Turning an item into a magazine greys its flags out too
    tool.type_combo.setCurrentIndex(MAGAZINE)
    tool.type_combo.activated.emit(MAGAZINE)
    assert not tool.flag_group.isEnabled()

    tool.save_file()
    saved = work.read_bytes()
    assert saved[COMBAT_KING_002 * 4:COMBAT_KING_002 * 4 + 4] == bytes([MAGAZINE, 0x02, 29, 29])
    assert saved[0:2] == bytes([MAGAZINE, 0x03])

    # The unlock box makes them editable anyway
    tool.unlock_check.setChecked(True)
    assert tool.flag_group.isEnabled()
    tool.item_list.setCurrentRow(COMBAT_KING_002)
    assert tool.flag_group.isEnabled()
    tool.flag_checkboxes[1].setChecked(False)
    tool.flag_checkboxes[0].setChecked(True)
    tool.unlock_check.setChecked(False)
    assert not tool.flag_group.isEnabled()
    tool.save_file()
    assert work.read_bytes()[COMBAT_KING_002 * 4 + 1] == 0x01
