"""
Tests for TonberryShop (shop file editor).

The shop file is a flat array of NB_SHOP (20) shops, each holding
NB_ITEM_PER_SHOP (16) two-byte entries:
    - byte 0: item id (named through Resources/item.txt, or an opened kernel.bin)
    - byte 1: 0xFF => normal item, 0x00 => rare item

A small synthetic shop file is built with known entries so the tests don't need
the original game files.
"""
import pathlib

import pytest

from TonberryShop.tonberrymanager import Shop, TonberryManager

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
RESOURCE_FOLDER = str(PROJECT_ROOT / "Resources")

NB_SHOP = TonberryManager.NB_SHOP
NB_ITEM = Shop.NB_ITEM_PER_SHOP
SHOP_FILE_SIZE = NB_SHOP * NB_ITEM * TonberryManager.NB_BYTE_PER_ITEM


@pytest.fixture
def manager():
    return TonberryManager(resource_folder=RESOURCE_FOLDER)


@pytest.fixture
def shop_file(tmp_path):
    """A full-size shop file, all slots = item 0 / normal, with a few known overrides."""
    data = bytearray(SHOP_FILE_SIZE)
    # Every second byte is the rarity flag; default 0x00 in a zeroed buffer would mean
    # "rare", so initialise the whole file to normal (0xFF) first.
    for i in range(1, SHOP_FILE_SIZE, 2):
        data[i] = 0xFF
    # Shop 0, item 0: Potion (id 1), normal
    data[0] = 0x01
    data[1] = 0xFF
    # Shop 0, item 1: Phoenix Down (id 7), rare
    data[2] = 0x07
    data[3] = 0x00
    file_path = tmp_path / "shop.bin"
    file_path.write_bytes(data)
    return file_path


class TestTonberryManager:
    def test_item_data_loaded(self, manager):
        assert manager.item_values[0x00] == "Nothing"
        assert manager.item_values[0x01] == "Potion"
        assert manager.item_values[0x07] == "Phoenix Down"

    def test_shop_names_count_matches(self, manager):
        assert len(manager.SHOP_NAME_LIST) == NB_SHOP

    def test_read_and_analyze(self, manager, shop_file):
        manager.read_shop_file(str(shop_file))
        manager.analyze_shop_file()

        assert len(manager.shop_info) == NB_SHOP
        shop0 = manager.shop_info[0]
        assert shop0.item_id[0] == 0x01
        assert shop0.rare[0] is False
        assert shop0.item_id[1] == 0x07
        assert shop0.rare[1] is True
        # untouched slot
        assert shop0.item_id[2] == 0x00
        assert shop0.rare[2] is False

    def test_write_without_modification_is_identical(self, manager, shop_file, tmp_path):
        manager.read_shop_file(str(shop_file))
        manager.analyze_shop_file()
        saved = tmp_path / "saved_shop.bin"
        manager.write_shop_file(str(saved))
        assert saved.read_bytes() == shop_file.read_bytes()

    def test_modify_item_and_rarity(self, manager, shop_file, tmp_path):
        manager.read_shop_file(str(shop_file))
        manager.analyze_shop_file()
        manager.shop_info[0].item_id[0] = 0x03  # Hi-Potion
        manager.shop_info[0].rare[0] = True
        saved = tmp_path / "saved_shop.bin"
        manager.write_shop_file(str(saved))

        data = saved.read_bytes()
        assert data[0] == 0x03
        assert data[1] == 0x00  # now rare
        # neighbouring entry untouched (Phoenix Down, rare)
        assert data[2] == 0x07
        assert data[3] == 0x00

    def test_write_defaults_to_loaded_path(self, manager, shop_file):
        manager.read_shop_file(str(shop_file))
        manager.analyze_shop_file()
        manager.shop_info[0].item_id[0] = 0x00
        manager.write_shop_file()
        assert shop_file.read_bytes()[0] == 0x00

    def test_reload_roundtrip(self, manager, shop_file):
        manager.read_shop_file(str(shop_file))
        manager.analyze_shop_file()
        manager.shop_info[NB_SHOP - 1].item_id[NB_ITEM - 1] = 0x03
        manager.shop_info[NB_SHOP - 1].rare[NB_ITEM - 1] = True
        manager.write_shop_file()

        reloaded = TonberryManager(resource_folder=RESOURCE_FOLDER)
        reloaded.read_shop_file(str(shop_file))
        reloaded.analyze_shop_file()
        last = reloaded.shop_info[NB_SHOP - 1]
        assert last.item_id[NB_ITEM - 1] == 0x03
        assert last.rare[NB_ITEM - 1] is True


def test_items_past_the_game_ones_are_kept_and_named(manager, shop_file, tmp_path):
    """FFNx's AddMoreItems adds items 199-255, named only by a kernel.bin: a shop holding one
    keeps it (it used to be a KeyError), and the kernel names offer it."""
    data = bytearray(shop_file.read_bytes())
    data[4] = 230
    shop_file.write_bytes(data)
    manager.read_shop_file(str(shop_file))
    manager.analyze_shop_file()
    assert manager.shop_info[0].item_id[2] == 230
    assert manager.item_name(230) == "Item 230"
    manager.kernel_item_names = {230: "Mega Tonic", 1: "Potion"}
    assert (230, "Mega Tonic") in manager.item_choices()
    assert manager.item_id_from_name("Mega Tonic") == 230
    manager.shop_info[0].item_id[3] = 231
    saved = tmp_path / "saved.bin"
    manager.write_shop_file(str(saved))
    assert saved.read_bytes()[4] == 230 and saved.read_bytes()[6] == 231


@pytest.fixture
def other_shop_file(tmp_path):
    """A second shop file, with nothing in common with shop_file: every slot = item 5, rare."""
    file_path = tmp_path / "other_shop.bin"
    file_path.write_bytes(bytes([0x05, 0x00]) * (SHOP_FILE_SIZE // 2))
    return file_path


class TestOpeningAnotherFile:
    """Opening a file replaces the one loaded before (it used to be added after it)."""

    def test_same_file_opened_twice_saves_back_identical(self, manager, shop_file):
        original = shop_file.read_bytes()
        for _ in range(2):
            manager.read_shop_file(str(shop_file))
            manager.analyze_shop_file()
        manager.write_shop_file()
        assert shop_file.read_bytes() == original

    def test_second_file_is_the_one_shown_and_saved(self, manager, shop_file, other_shop_file):
        first, second = shop_file.read_bytes(), other_shop_file.read_bytes()
        manager.read_shop_file(str(shop_file))
        manager.analyze_shop_file()
        manager.read_shop_file(str(other_shop_file))
        manager.analyze_shop_file()
        assert all(shop.item_id == [0x05] * NB_ITEM for shop in manager.shop_info)
        assert all(shop.rare == [True] * NB_ITEM for shop in manager.shop_info)
        manager.write_shop_file()
        assert other_shop_file.read_bytes() == second
        assert shop_file.read_bytes() == first

    def test_failed_read_keeps_the_loaded_file(self, manager, shop_file, tmp_path):
        original = shop_file.read_bytes()
        manager.read_shop_file(str(shop_file))
        manager.analyze_shop_file()
        missing = tmp_path / "missing.bin"
        with pytest.raises(FileNotFoundError):
            manager.read_shop_file(str(missing))
        assert manager.file_path == str(shop_file)
        assert manager.shop_file_data == original
        manager.write_shop_file()
        assert not missing.exists()
        assert shop_file.read_bytes() == original

    def test_file_already_doubled_keeps_its_bytes(self, manager, shop_file, other_shop_file):
        """The files the old bug doubled are neither trimmed nor resized."""
        doubled = shop_file.read_bytes() + other_shop_file.read_bytes()
        shop_file.write_bytes(doubled)
        manager.read_shop_file(str(shop_file))
        manager.analyze_shop_file()
        manager.write_shop_file()
        assert shop_file.read_bytes() == doubled


@pytest.fixture
def widget():
    from TonberryShop.tonberryshop import TonberryShop
    return TonberryShop(resource_folder=RESOURCE_FOLDER,
                        game_data_folder=str(PROJECT_ROOT / "FF8GameData"))


class TestOpeningAnotherFileInTheWidget:
    def test_second_file_is_the_one_shown_and_saved(self, widget, shop_file, other_shop_file):
        first, second = shop_file.read_bytes(), other_shop_file.read_bytes()
        widget.load_file(str(shop_file))
        widget.load_file(str(other_shop_file))
        assert [combo.currentData() for combo in widget.item_combo] == [0x05] * NB_ITEM
        assert all(rare.isChecked() for rare in widget.item_rare)
        widget.save_file()
        assert other_shop_file.read_bytes() == second
        assert shop_file.read_bytes() == first

    def test_failed_open_does_not_redirect_the_save(self, widget, shop_file, tmp_path):
        """The next save used to write the file still shown over the path that failed to open."""
        original = shop_file.read_bytes()
        widget.load_file(str(shop_file))
        missing = tmp_path / "missing.bin"
        with pytest.raises(FileNotFoundError):
            widget.load_file(str(missing))
        widget.save_file()
        assert not missing.exists()
        assert shop_file.read_bytes() == original
