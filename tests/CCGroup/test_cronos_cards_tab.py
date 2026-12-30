"""Card values tab with the Cronos options and a Cronos cards.csv (MoreCards.dll's new cards): the new cards in
their levels, in the game's order; edits, a new card, a move and Remove written back by Save; the NPC tab's
levels following the table (level 8, its cards in the deck preview)."""
import pathlib
import sys

import pytest
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
EXE = PROJECT_ROOT / "extracted_files" / "FF8_EN.exe"

pytestmark = pytest.mark.ff8data("extracted_files/FF8_EN.exe")

CSV = ("# header\n"
       "110 ; 76 ; 8 ; 3 ; 7 ; 6 ; thunder ; 84 ; normal ; monster ; 28 ; GIM52A\n"
       "111 ; 110 ; 5 ; 7 ; 6 ; 6 ; none ; 84 ; normal ; monster ; 64 ; Garden Faculty\n"
       "112 ; 111 ; 6 ; 5 ; 8 ; 5 ; none ; 85 ; rare ; ; 48 ; Esthar Soldier\n")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def cards_csv(tmp_path):
    path = tmp_path / "cronos" / "cards.csv"
    path.parent.mkdir()
    path.write_text(CSV, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def vanilla_after():
    yield
    from CCGroup import cardlocation
    cardlocation.set_cronos(None, False)  # module state: leave it vanilla for the other tests


def make_widget(settings, cards_csv):
    from CCGroup.ccgroup import CCGroupWidget
    from Common.fileregistry import FileRegistry
    registry = FileRegistry()
    registry.cronos_mode.set_enabled(True)
    widget = CCGroupWidget(settings=settings, file_registry=registry)
    widget.load_file(str(EXE))
    widget.load_card_table(str(cards_csv))
    return widget



def level_ids(widget, level_index):
    return [card_widget.card.get_id() for card_widget in widget._CCGroupWidget__level_cards(level_index)]


def test_new_cards_shown_in_their_level(qapp, settings, cards_csv):
    widget = make_widget(settings, cards_csv)
    assert level_ids(widget, 6)[-1] == 76
    assert level_ids(widget, 7)[:4] == [110, 111, 112, 77]
    assert len(widget.level_sections) >= 11
    assert widget.level_title(7).startswith("Level 8: GIM52A")
    assert widget.add_card_button.isEnabled()
    widget.deleteLater()


def test_without_cronos_options_vanilla_order(qapp, settings, cards_csv):
    widget = make_widget(settings, cards_csv)
    widget.cronos_mode.set_enabled(False)
    assert level_ids(widget, 7) == list(range(77, 88))
    assert not widget.npc_card_game_widget.cronos_mode.enabled and widget.add_card_button.isHidden()
    widget.cronos_mode.set_enabled(True)
    assert level_ids(widget, 7)[0] == 110
    widget.deleteLater()


def test_edits_saved_to_cards_csv(qapp, settings, cards_csv):
    from CCGroup import cronoscards
    widget = make_widget(settings, cards_csv)
    gim = widget._CCGroupWidget__new_widgets[110]
    gim.side_widgets["top"].setValue(10)
    gim.rarity_widget.setCurrentIndex(1)
    gim.category_widget.setCurrentIndex(3)  # GF
    assert widget.card_table_edited
    widget.card_table.move(112, 43)  # Esthar Soldier to level 5
    widget._CCGroupWidget__placement_changed()
    assert level_ids(widget, 4)[0] == 112 and level_ids(widget, 7)[:2] == [76, 110]
    widget._CCGroupWidget__new_widgets[111].table.remove_new_card(111)
    widget._CCGroupWidget__placement_changed()
    assert 111 not in widget._CCGroupWidget__new_widgets
    widget.save_files()  # no vanilla card changed: cards.csv only, no .hext dialog
    assert not widget.card_table_edited
    saved = cronoscards.CardTable.read(str(cards_csv))
    assert not saved.errors
    assert saved.new_card(110).top == 10 and saved.new_card(110).rarity == "rare"
    assert saved.category_of(110) == "gf" and saved.new_card(111) is None
    assert saved.order == widget.card_table.order
    assert saved.to_text().startswith("# header\n")
    widget.deleteLater()


def test_npc_tab_levels_follow_the_table(qapp, settings, cards_csv):
    from CCGroup import cardlocation
    widget = make_widget(settings, cards_csv)
    assert cardlocation.nb_levels() == 8
    assert cardlocation.level_cards(7)[:3] == [110, 111, 112]
    assert 110 in cardlocation.normal_card_pool(0x80) and 112 not in cardlocation.normal_card_pool(0x80)
    names = widget.npc_card_game_widget.card_images.names
    assert names[110] == "GIM52A"
    assert widget.npc_card_game_widget.card_images.pixmap(111, 32).width() == 32
    widget.cronos_mode.set_enabled(False)
    assert cardlocation.nb_levels() == 7 and cardlocation.level_cards(7) == list(range(77, 88))
    widget.deleteLater()
