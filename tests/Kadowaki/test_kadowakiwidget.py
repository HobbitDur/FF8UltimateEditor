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


PHOENIX_DOWN, G_RETURNER, POTION = 7, 39, 1


def test_the_cronos_box_makes_revive_param1_a_percent(qapp, tmp_path):
    """Cronos's RevivePercent.dll reads param1 of "Revive character" (1) and "Revive GF" (4) as the HP % the revive
    gives back. Kadowaki's own Cronos box (remembered, apart from SolomonRing's) shows it as a 0-100 value; unticked,
    the vanilla "unused" param, its byte kept as stored."""
    from PyQt6.QtCore import QSettings
    QSettings("HobbitDur", "FF8UltimateEditor").remove(KadowakiWidget.CRONOS_KEY)
    data = bytearray(bytes([0, 0x03, 4, 0]) * 199)
    data[PHOENIX_DOWN * 4:PHOENIX_DOWN * 4 + 4] = bytes([1, 0x23, 0, 1])
    data[G_RETURNER * 4:G_RETURNER * 4 + 4] = bytes([4, 0x25, 0, 0])
    work = tmp_path / "mitem.bin"
    work.write_bytes(bytes(data))
    tool = KadowakiWidget(game_data_folder=GAME_DATA_FOLDER)
    tool.load_file(str(work))
    assert not tool.cronos_check.isChecked()

    tool.item_list.setCurrentRow(G_RETURNER)
    param1 = tool.param1_widget
    assert param1.title() == "Param 1: unused" and not param1._int_spinbox.isVisibleTo(param1)
    assert "1/8 of max HP" in tool.type_combo.itemData(4, 3)          # 3 = Qt.ItemDataRole.ToolTipRole

    tool.cronos_check.setChecked(True)
    assert QSettings("HobbitDur", "FF8UltimateEditor").value(KadowakiWidget.CRONOS_KEY, type=bool)
    assert param1.title() == "Param 1: revive_percent" and param1._int_spinbox.isVisibleTo(param1)
    assert param1._int_spinbox.maximum() == 100 and "RevivePercent" in param1.toolTip()
    assert "RevivePercent" in tool.type_combo.itemData(4, 3) and "RevivePercent" in tool.type_combo.itemData(1, 3)
    param1._int_spinbox.setValue(60)
    tool.item_list.setCurrentRow(PHOENIX_DOWN)                     # type 1 too
    assert param1.title() == "Param 1: revive_percent" and param1.get_value() == 0
    tool.item_list.setCurrentRow(POTION)                           # other types are untouched
    assert param1.title() == "Param 1: heal_amount" and param1._int_spinbox.maximum() == 255
    tool.save_file()
    assert work.read_bytes()[G_RETURNER * 4:G_RETURNER * 4 + 4] == bytes([4, 0x25, 60, 0])

    tool.cronos_check.setChecked(False)                            # vanilla look again, the byte kept
    tool.item_list.setCurrentRow(G_RETURNER)
    assert param1.title() == "Param 1: unused" and param1.get_value() == 60
    tool.save_file()
    assert work.read_bytes()[G_RETURNER * 4 + 2] == 60

    again = KadowakiWidget(game_data_folder=GAME_DATA_FOLDER)      # remembered, unticked
    assert not again.cronos_check.isChecked()
    tool.cronos_check.setChecked(True)
    assert KadowakiWidget(game_data_folder=GAME_DATA_FOLDER).cronos_check.isChecked()
    QSettings("HobbitDur", "FF8UltimateEditor").remove(KadowakiWidget.CRONOS_KEY)
