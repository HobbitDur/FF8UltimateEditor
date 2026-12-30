"""
Tests for Siren (price.bin shop-price editor).

price.bin is a flat array of 4-byte entries indexed by item id:
    - uint16 buy_price / 10
    - byte   sell multiplier
    - byte   unused padding (preserved byte-perfect)

A small synthetic price.bin is built with known entries so the tests don't need
the original game files.
"""
import pathlib
import struct

import pytest

from FF8GameData.gamedata import GameData
from Siren.sirenmanager import PriceEntry, SirenManager


@pytest.fixture(scope="module")
def game_data():
    project_root = pathlib.Path(__file__).parent.parent.parent
    gd = GameData(str(project_root / "FF8GameData"))
    gd.load_item_data()
    return gd


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def manager(game_data):
    return SirenManager(game_data)


@pytest.fixture
def price_file(tmp_path):
    """price.bin with 3 known entries."""
    entries = [
        # item 0 (Nothing): dummy zero entry
        (0, 0, 0),
        # item 1 (Potion): buy 100 G -> stored 10, sell mult 5, padding preserved
        (10, 5, 0),
        # item 2: buy 2000 G -> stored 200, sell mult 2, non-zero padding to prove it survives
        (200, 2, 0x7F),
    ]
    data = bytearray()
    for price_div10, sell_mult, padding in entries:
        data += struct.pack("<HBB", price_div10, sell_mult, padding)
    file_path = tmp_path / "price.bin"
    file_path.write_bytes(data)
    return file_path, entries


class TestPriceEntry:
    def test_buy_price_is_stored_value_times_ten(self):
        entry = PriceEntry(1, "Potion", price_div10=10, sell_mult=5)
        assert entry.buy_price == 100

    def test_buy_price_setter_divides_by_ten(self):
        entry = PriceEntry(1, "Potion")
        entry.buy_price = 2500
        assert entry.price_div10 == 250
        assert entry.buy_price == 2500

    def test_sell_price_formula(self):
        # sell = (buy / 10) * sell_mult / 2 = 100 * 3 / 2 = 150
        entry = PriceEntry(1, "X", price_div10=100, sell_mult=3)
        assert entry.buy_price == 1000
        assert entry.sell_price == 150

    @pytest.mark.parametrize("price_div10, sell_mult, sell_price", [
        (23, 13, 149),  # 149.5: the game drops the decimals
        (15, 5, 37),    # 37.5
        (5, 5, 12),     # 12.5
        (0, 0, 1),      # the game never pays less than 1 G
        (1, 1, 1),      # 0.5
        (0xFFFF, 255, 8355712),
    ])
    def test_sell_price_is_rounded_down_like_the_game(self, price_div10, sell_mult, sell_price):
        assert PriceEntry(1, "X", price_div10, sell_mult).sell_price == sell_price

    def test_to_bytes_is_four_bytes_little_endian(self):
        entry = PriceEntry(1, "X", price_div10=0x1234, sell_mult=0x56, padding=0x78)
        assert entry.to_bytes() == bytes([0x34, 0x12, 0x56, 0x78])


class TestSirenManager:
    def test_load_file(self, manager, price_file):
        file_path, entries = price_file
        manager.load_file(str(file_path))
        assert len(manager.price_entries) == len(entries)

        potion = manager.price_entries[1]
        assert potion.item_id == 1
        assert potion.name == "Potion"
        assert potion.price_div10 == 10
        assert potion.buy_price == 100
        assert potion.sell_mult == 5

    def test_item_names_come_from_item_json(self, manager, price_file):
        file_path, _ = price_file
        manager.load_file(str(file_path))
        assert manager.price_entries[0].name == "Nothing"

    def test_save_without_modification_is_identical(self, manager, price_file, tmp_path):
        file_path, _ = price_file
        manager.load_file(str(file_path))
        saved = tmp_path / "saved_price.bin"
        manager.save_file(str(saved))
        assert saved.read_bytes() == file_path.read_bytes()

    def test_padding_preserved_byte_perfect(self, manager, price_file, tmp_path):
        file_path, _ = price_file
        manager.load_file(str(file_path))
        assert manager.price_entries[2].padding == 0x7F
        saved = tmp_path / "saved_price.bin"
        manager.save_file(str(saved))
        assert saved.read_bytes()[8:12] == bytes([200, 0, 2, 0x7F])

    def test_modify_and_save(self, manager, price_file, tmp_path):
        file_path, _ = price_file
        manager.load_file(str(file_path))
        manager.price_entries[1].buy_price = 3000  # stored as 300
        manager.price_entries[1].sell_mult = 4
        saved = tmp_path / "saved_price.bin"
        manager.save_file(str(saved))

        data = saved.read_bytes()
        assert data[4:8] == bytes([300 & 0xFF, 300 >> 8, 4, 0])
        # untouched neighbours survive
        assert data[0:4] == bytes([0, 0, 0, 0])
        assert data[8:12] == bytes([200, 0, 2, 0x7F])

    def test_save_defaults_to_loaded_path(self, manager, price_file):
        file_path, _ = price_file
        manager.load_file(str(file_path))
        manager.price_entries[0].sell_mult = 9
        manager.save_file()
        assert file_path.read_bytes()[2] == 9

    def test_reload_roundtrip(self, manager, game_data, price_file, tmp_path):
        file_path, _ = price_file
        manager.load_file(str(file_path))
        manager.price_entries[2].buy_price = 12340
        manager.save_file()

        reloaded = SirenManager(game_data)
        reloaded.load_file(str(file_path))
        assert reloaded.price_entries[2].buy_price == 12340
        assert reloaded.price_entries[2].padding == 0x7F


class TestCronosPrices:
    """Cronos's ShopPriceStep5.hext: buy = value * 5, sell = value * multiplier / 40."""

    @pytest.mark.parametrize("stored, sell_mult, buy_price, sell_price", [
        (1500, 8, 7500, 300),    # 4 % of the buy price
        (17, 100, 85, 42),       # a buy price vanilla cannot store; 42.5 without its decimals
        (200, 50, 1000, 250),
        (0, 0, 0, 1),            # never less than 1 G
        (0xFFFF, 255, 327675, 417785),
    ])
    def test_formulas(self, stored, sell_mult, buy_price, sell_price):
        entry = PriceEntry(1, "X", stored, sell_mult)
        entry.cronos = True
        assert (entry.buy_price, entry.sell_price) == (buy_price, sell_price)

    def test_a_vanilla_record_keeps_its_prices_once_converted(self):
        for stored, sell_mult in [(8, 10), (60, 3), (5000, 1), (100, 5), (25, 14), (23, 13), (10000, 1), (1, 0)]:
            vanilla = PriceEntry(1, "X", stored, sell_mult)
            cronos = PriceEntry(1, "X", stored * 2, sell_mult * 10)
            cronos.cronos = True
            assert (cronos.buy_price, cronos.sell_price) == (vanilla.buy_price, vanilla.sell_price)

    def test_the_mode_changes_the_reading_not_the_bytes(self, manager, price_file, tmp_path):
        file_path, _ = price_file
        manager.load_file(str(file_path))
        manager.set_cronos(True)
        assert manager.price_entries[1].buy_price == 50  # 100 G in vanilla
        saved = tmp_path / "saved_price.bin"
        manager.save_file(str(saved))
        assert saved.read_bytes() == file_path.read_bytes()

    def test_the_mode_applies_to_a_later_load_and_to_added_items(self, manager, price_file):
        file_path, _ = price_file
        manager.set_cronos(True)
        manager.load_file(str(file_path))
        assert all(entry.cronos for entry in manager.price_entries)
        assert manager.append_item().cronos

    def test_buy_price_is_stored_divided_by_5(self, manager, price_file):
        file_path, _ = price_file
        manager.set_cronos(True)
        manager.load_file(str(file_path))
        manager.price_entries[1].buy_price = 85
        manager.save_file()
        assert struct.unpack_from("<H", file_path.read_bytes(), 4)[0] == 17


def test_the_cronos_checkbox_switches_the_price_steps(qapp, price_file):
    from PyQt6.QtCore import QSettings
    from Siren.sirenwidget import SirenWidget
    data_folder = str(pathlib.Path(__file__).parent.parent.parent / "FF8GameData")
    settings = QSettings("HobbitDur", "FF8UltimateEditor")
    settings.remove("siren/cronos_checkbox")
    path, _ = price_file
    path.write_bytes(struct.pack("<HBB", 0, 0, 0) + struct.pack("<HBB", 60000, 8, 0))
    before = path.read_bytes()
    widget = SirenWidget(game_data_folder=data_folder)
    assert not widget.cronos_checkbox.isChecked()
    widget.load_file(str(path))
    widget.item_list.setCurrentRow(1)
    assert (widget.buy_spinbox.maximum(), widget.buy_spinbox.singleStep()) == (655350, 10)
    assert (widget.buy_spinbox.value(), widget.sell_price_label.text()) == (600000, "240000 G")
    assert "/ 2," in widget.sell_formula_label.text()

    # The narrower range must not write a clamped price into the record
    widget.cronos_checkbox.setChecked(True)
    assert (widget.buy_spinbox.maximum(), widget.buy_spinbox.singleStep()) == (327675, 5)
    assert (widget.buy_spinbox.value(), widget.sell_price_label.text()) == (300000, "12000 G")
    assert "/ 40," in widget.sell_formula_label.text()
    widget.save_file()
    assert path.read_bytes() == before

    widget.buy_spinbox.setValue(7500)
    assert widget.sell_price_label.text() == "300 G"
    widget.save_file()
    assert path.read_bytes()[4:] == struct.pack("<HBB", 1500, 8, 0)

    assert SirenWidget(game_data_folder=data_folder).cronos_checkbox.isChecked()  # remembered
    widget.cronos_checkbox.setChecked(False)
    assert widget.buy_spinbox.value() == 15000
    settings.remove("siren/cronos_checkbox")


def test_the_cli_reads_and_writes_cronos_prices(price_file, tmp_path):
    from Cli.siren import SirenCliTool
    path, _ = price_file
    tool = SirenCliTool()

    def run(*arguments):
        return tool.execute(tool.build_parser().parse_args(list(arguments)))
    assert run("set-price", "-i", str(path), "--item-id", "1", "--buy-price", "7500", "--sell-mult", "8", "--cronos") == 0
    assert path.read_bytes()[4:7] == struct.pack("<HB", 1500, 8)
    csv_path = tmp_path / "price.csv"
    assert run("export-csv", "-i", str(path), "-o", str(csv_path), "--cronos") == 0
    text = csv_path.read_text(encoding="utf-8-sig")
    assert "|7500|8|300" in text
    csv_path.write_text(text.replace("|7500|8|300", "|85|100|0"), encoding="utf-8")
    assert run("import-csv", "-i", str(path), "-c", str(csv_path), "--cronos") == 0
    assert path.read_bytes()[4:7] == struct.pack("<HB", 17, 100)
