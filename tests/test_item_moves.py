"""Moving items up / down (FF8GameData.itemids): SolomonRing on kernel.bin, Kadowaki on mitem.bin,
Siren on price.bin, and SolomonRing's "Apply item order" carrying the kernel.bin moves into the two
row files.

An item's id is its row, so a move swaps two ids. Moves stay inside 1-32 (battle items), 33-198 and
199+ (added items), where both rows have the same shape in kernel.bin; 0 never moves.
"""
import pathlib

import pytest
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

from Common.fileregistry import FileRegistry
from FF8GameData import itemids
from Kadowaki.kadowakiwidget import KadowakiWidget
from Siren.sirenwidget import SirenWidget
from SolomonRing import itemorderapply
from SolomonRing.solomonringwidget import SolomonRingWidget
from tests.addmoreitems_fixture import extended_kernel, extended_menu_file
from tests.test_solomonring_items import _item_contents

PROJECT_ROOT = pathlib.Path(__file__).parent.parent
GAME_DATA_FOLDER = str(PROJECT_ROOT / "FF8GameData")
KERNEL = PROJECT_ROOT / "extracted_files" / "main" / "kernel.bin"
MENU = PROJECT_ROOT / "extracted_files" / "menu"


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(autouse=True)
def _close_windows():
    yield
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, (SolomonRingWidget, KadowakiWidget, SirenWidget)):
            widget.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    QApplication.processEvents()


def test_moves_stay_inside_their_block():
    count = 256
    assert itemids.move_target(0, 1, count) is None          # "no item"
    assert itemids.move_target(1, -1, count) is None         # would become 0
    assert itemids.move_target(1, 1, count) == 2
    assert itemids.move_target(32, 1, count) is None         # battle items stop at 32
    assert itemids.move_target(33, -1, count) is None
    assert itemids.move_target(198, 1, count) is None        # the game's items stop at 198
    assert itemids.move_target(199, -1, count) is None
    assert itemids.move_target(254, 1, count) == 255
    assert itemids.move_target(255, 1, count) is None
    assert itemids.move_target(200, 1, 201) is None          # past the last row


def test_item_order_composes_moves_and_applies_them_to_rows():
    order = itemids.ItemOrder()
    assert not order
    order.swap(5, 6)                 # 5 down
    order.swap(6, 7)                 # and down again: 5 -> 7, 6 -> 5, 7 -> 6
    assert order.moved_ids() == [5, 6, 7]
    assert [order.source(i) for i in (5, 6, 7)] == [6, 7, 5]
    rows = b"".join(bytes([i, 0, 0, 0]) for i in range(10))
    moved = order.apply_to_rows(rows)
    assert [moved[i * 4] for i in range(10)] == [0, 1, 2, 3, 4, 6, 7, 5, 8, 9]
    order.swap(6, 7)
    order.swap(5, 6)                 # back up twice: nothing left to apply
    assert not order and order.apply_to_rows(rows) == rows
    order.swap(250, 251)
    with pytest.raises(ValueError, match="no row for item 250, 251"):
        order.apply_to_rows(rows)


ROW_TOOLS = [
    pytest.param(KadowakiWidget, "mitem.bin", "menu_items", id="kadowaki"),
    pytest.param(SirenWidget, "price.bin", "price_entries", id="siren"),
]


@pytest.mark.ff8data("extracted_files/menu/mitem.bin", "extracted_files/menu/price.bin")
@pytest.mark.parametrize("tool_class, file_name, rows_attr", ROW_TOOLS)
def test_row_tools_move_the_selected_row(qapp, tmp_path, tool_class, file_name, rows_attr):
    original = (MENU / file_name).read_bytes()
    work = tmp_path / file_name
    work.write_bytes(extended_menu_file(original, rows=201))
    tool = tool_class(game_data_folder=GAME_DATA_FOLDER)
    tool.load_file(str(work))
    controls = tool.item_rows

    tool.item_list.setCurrentRow(0)
    assert not controls.up_button.isEnabled() and not controls.down_button.isEnabled()
    tool.item_list.setCurrentRow(32)
    assert controls.up_button.isEnabled() and not controls.down_button.isEnabled()
    tool.item_list.setCurrentRow(199)
    assert not controls.up_button.isEnabled() and controls.down_button.isEnabled()

    tool.item_list.setCurrentRow(5)
    controls.down_button.click()
    assert tool.item_list.currentRow() == 6
    rows = getattr(tool.manager, rows_attr)
    assert [row.item_id for row in rows[5:7]] == [5, 6]
    controls.down_button.click()
    controls.up_button.click()                       # 5 -> 7 -> 6
    assert tool.item_list.currentRow() == 6
    tool.save_file()
    data = work.read_bytes()
    row = lambda raw, i: raw[i * 4:(i + 1) * 4]
    assert row(data, 6) == row(original, 5) and row(data, 5) == row(original, 6)
    assert data[7 * 4:199 * 4] == original[7 * 4:]


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_solomonring_moves_an_item_on_both_tabs(qapp, tmp_path):
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    battle, names = widget._section_tabs[8], widget._section_tabs[9]
    up, down, apply_button = widget._item_order_buttons[8]
    before_battle, before_names = _item_contents(work)

    battle.list_widget.setCurrentRow(1)              # Potion
    assert not up.isEnabled() and down.isEnabled() and not apply_button.isEnabled()
    down.click()
    assert battle.current_entry_index() == 2 and battle.list_widget.item(2).text() == "2: Potion"
    assert apply_button.isEnabled()

    names_up, names_down, _ = widget._item_order_buttons[9]
    names.list_widget.setCurrentRow(10)              # item 43
    names_up.click()
    assert names.current_entry_index() == 9
    widget._save_kernel()
    battle_after, names_after = _item_contents(work)
    assert battle_after[2] == before_battle[1] and battle_after[1] == before_battle[2]
    assert names_after[9] == before_names[10] and names_after[10] == before_names[9]
    assert battle_after[3:] == before_battle[3:] and names_after[11:] == before_names[11:]
    assert [widget._item_order.source(i) for i in widget._item_order.moved_ids()] == [2, 1, 43, 42]


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_added_items_move_with_their_battle_record(qapp, tmp_path, monkeypatch):
    work = tmp_path / "kernel.bin"
    work.write_bytes(extended_kernel(KERNEL.read_bytes(), added_names=4, added_battle=4))
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    names = widget._section_tabs[9]
    names._entries[167].set_text(0, "Mega Tonic")    # item 200
    widget.set_item_battle_use(201, False)           # 199, 200, 202 keep the Potion's battle data
    payload = lambda item_id: bytes(widget._section_entries(8)[itemids.item_id_to_battle_row(item_id)]._payload)
    potion = payload(200)

    assert widget.move_item(200, 1) == 201
    assert widget.item_name(201) == "Mega Tonic" and widget.item_has_battle_use(201)
    assert not widget.item_has_battle_use(200) and payload(201) == potion
    widget._save_kernel()
    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    assert reloaded.item_name(201) == "Mega Tonic"
    assert [reloaded.item_has_battle_use(i) for i in (199, 200, 201, 202)] == [True, False, True, True]


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_item_255_takes_no_battle_item(qapp, tmp_path, monkeypatch):
    work = tmp_path / "kernel.bin"
    work.write_bytes(extended_kernel(KERNEL.read_bytes()))
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    told = []
    monkeypatch.setattr(QMessageBox, "information", lambda *args: told.append(args[2]))
    assert widget.move_item(254, 1) is None and "255" in told[0]
    widget.set_item_battle_use(254, False)
    assert widget.move_item(254, 1) == 255 and not widget.item_has_battle_use(254)


@pytest.mark.ff8data("extracted_files/main/kernel.bin", "extracted_files/menu/mitem.bin",
                     "extracted_files/menu/price.bin")
def test_apply_item_order_reorders_the_opened_row_files(qapp, tmp_path, monkeypatch):
    registry = FileRegistry()
    work_kernel = tmp_path / "kernel.bin"
    work_kernel.write_bytes(KERNEL.read_bytes())
    paths = {}
    for file_name in ("mitem.bin", "price.bin"):
        paths[file_name] = tmp_path / file_name
        paths[file_name].write_bytes((MENU / file_name).read_bytes())
    kadowaki = KadowakiWidget(game_data_folder=GAME_DATA_FOLDER, file_registry=registry)
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER, file_registry=registry)
    registry.open_file("kernel.bin", str(work_kernel))
    registry.open_file("mitem.bin", str(paths["mitem.bin"]))
    assert widget.move_item(1, 1) == 2 and widget.move_item(2, 1) == 3     # Potion -> 3

    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(QMessageBox, "information", lambda *args: None)
    # price.bin is not opened in the app: it is picked
    monkeypatch.setattr(itemorderapply.QFileDialog, "getOpenFileName",
                        lambda *args: (str(paths["price.bin"]), ""))
    _, _, apply_button = widget._item_order_buttons[8]
    apply_button.click()
    assert not widget._item_order and not apply_button.isEnabled()
    for file_name in ("mitem.bin", "price.bin"):
        original, data = (MENU / file_name).read_bytes(), paths[file_name].read_bytes()
        row = lambda raw, i: raw[i * 4:(i + 1) * 4]
        assert [row(data, i) for i in (1, 2, 3)] == [row(original, i) for i in (2, 3, 1)]
        assert data[16:] == original[16:]
    # Kadowaki had mitem.bin open: it shows the new order
    original = (MENU / "mitem.bin").read_bytes()
    assert kadowaki.manager.menu_items[3].to_bytes() == original[4:8]


@pytest.mark.ff8data("extracted_files/main/kernel.bin", "extracted_files/menu/mitem.bin")
def test_apply_item_order_writes_nothing_when_a_file_lacks_a_row(qapp, tmp_path, monkeypatch):
    registry = FileRegistry()
    work_kernel = tmp_path / "kernel.bin"
    work_kernel.write_bytes(extended_kernel(KERNEL.read_bytes(), added_names=3, added_battle=3))
    mitem = tmp_path / "mitem.bin"
    mitem.write_bytes(extended_menu_file((MENU / "mitem.bin").read_bytes(), rows=201))   # no row 201
    price = tmp_path / "price.bin"
    price.write_bytes(extended_menu_file((MENU / "price.bin").read_bytes(), rows=202))
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER, file_registry=registry)
    registry.open_file("kernel.bin", str(work_kernel))
    registry.open_file("mitem.bin", str(mitem))
    registry.open_file("price.bin", str(price))
    before = mitem.read_bytes(), price.read_bytes()
    widget.move_item(200, 1)

    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warned.append(args[2]))
    widget._on_apply_item_order()
    assert "mitem.bin" in warned[0] and "201" in warned[0]
    assert (mitem.read_bytes(), price.read_bytes()) == before
    assert widget._item_order                         # still to apply
