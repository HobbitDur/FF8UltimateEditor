"""NPC card players tab: Deck ID picker, rare card panel and deck preview on the real bghall_1
field script (Balamb Garden hall, 4 card players)."""
import pathlib
import shutil
import sys

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from CCGroup.jsmcardgame import PARAM_DECK_ID, PARAM_LEVEL_MASK

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
BGHALL_DIR = PROJECT_ROOT / "extracted_files" / "field" / "mapdata" / "bg" / "bghall_1"

pytestmark = pytest.mark.ff8data("extracted_files/field/mapdata/bg/bghall_1/bghall_1.jsm",
                                 "extracted_files/field/mapdata/bg/bghall_1/bghall_1.sym")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture(autouse=True)
def vanilla_after():
    yield
    from CCGroup import cardlocation
    cardlocation.set_cronos(None, False)  # module state: leave it vanilla for the other tests


@pytest.fixture
def npc_tab(qapp, tmp_path):
    from PyQt6.QtCore import QSettings
    from CCGroup.npccardgamewidget import NpcCardGameWidget
    shutil.copy(BGHALL_DIR / "bghall_1.jsm", tmp_path / "bghall_1.jsm")
    shutil.copy(BGHALL_DIR / "bghall_1.sym", tmp_path / "bghall_1.sym")
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    widget = NpcCardGameWidget(settings=settings)
    widget.set_working_folder(str(tmp_path))
    yield widget
    widget.close_folder()
    widget.deleteLater()


def players_by_name(widget):
    return {player.entity_name: player for player in widget.manager.jsm_files[0].players}


def current_editor(widget):
    from CCGroup.npccardgamewidget import CardPlayerWidget
    return widget.findChild(CardPlayerWidget)


def test_deck_id_picker_follows_the_value_and_updates_the_tree(npc_tab):
    seito6 = players_by_name(npc_tab)["seito6"]
    npc_tab.select_player(seito6)
    deck_row = current_editor(npc_tab).rows[0]
    assert deck_row.spinbox.value() == 31
    assert "no rare card" in deck_row.picker.currentText()

    deck_row.spinbox.setValue(213)
    assert seito6.params[PARAM_DECK_ID].value == 213
    assert deck_row.picker.currentText().startswith("213 - Leviathan")
    assert npc_tab.player_label(seito6).endswith("Leviathan")


def test_shared_deck_id_links_select_the_other_player(npc_tab):
    players = players_by_name(npc_tab)
    npc_tab.select_player(players["seito8"])  # seito8 and seito10 share Deck ID 131
    rare_group = current_editor(npc_tab).rare_cards_group
    assert [other.entity_name for _, other in rare_group.shared_players] == ["seito10"]
    rare_group._RareCardsGroup__link_activated("0")
    assert current_editor(npc_tab).player is players["seito10"]


def test_preview_of_a_script_rolled_level_mask(npc_tab):
    seito8 = players_by_name(npc_tab)["seito8"]
    assert seito8.params[PARAM_LEVEL_MASK].is_variable()
    npc_tab.select_player(seito8)
    preview = current_editor(npc_tab).deck_preview_group
    assert [option.always_bits for option in preview.level_options] == [7, 11, 13, 14, 15]
    # 'Any' + the 5 masks; every dealt card comes from Lv1-4
    assert preview.level_option_combobox.count() == 6
    for _ in range(20):
        preview.deal()
        assert len(preview.hand) == 5 and all(card_id < 44 for card_id in preview.hand)


def test_deck_id_picker_has_no_duplicate_entry(npc_tab):
    seito6 = players_by_name(npc_tab)["seito6"]
    npc_tab.select_player(seito6)
    deck_row = current_editor(npc_tab).rows[0]
    deck_row.spinbox.setValue(0)
    texts = [deck_row.picker.itemText(index) for index in range(deck_row.picker.count())]
    assert deck_row.picker.currentText() == "0 - No rare cards"
    assert sum(text.lower().startswith("0 - no rare") for text in texts) == 1


def test_deck_id_picker_gives_a_free_pocket(npc_tab):
    """'Free pocket' sets the next Deck ID that no card player uses and the game does not reserve: the
    way to take a starting rare card away from an NPC without Deck ID 0 swallowing the cards lost to it."""
    from CCGroup import cardlocation
    from CCGroup.npccardgamewidget import FREE_POCKET
    seito6 = players_by_name(npc_tab)["seito6"]
    npc_tab.select_player(seito6)
    deck_row = current_editor(npc_tab).rows[0]
    deck_row.spinbox.setValue(0)
    free = npc_tab.manager.free_deck_id()
    assert free is not None and not cardlocation.is_reserved_location(free)
    deck_row._DeckIdParamRow__picked(deck_row.picker_values.index(FREE_POCKET))
    assert seito6.params[PARAM_DECK_ID].value == free
    assert npc_tab.manager.deck_id_users(free) == ["bghall_1 seito6"]


def test_rare_chance_greyed_while_the_deck_id_is_0(npc_tab):
    """Deck ID 0: the game never looks for rare cards, so the rare chance does nothing (greyed, with a
    note, in the editor and the table) - any other Deck ID may hold rare cards later."""
    from CCGroup.jsmcardgame import PARAM_RARE_CHANCE
    from CCGroup.npccardtablewidget import RARE_CHANCE_COLUMN, UNUSED_COLOR
    seito6 = players_by_name(npc_tab)["seito6"]
    npc_tab.select_player(seito6)
    deck_row, rare_row = current_editor(npc_tab).rows[0], current_editor(npc_tab).rows[PARAM_RARE_CHANCE]
    assert rare_row.spinbox.isEnabled() and rare_row.unused_label.isHidden()  # Deck ID 31: a pocket
    deck_row.spinbox.setValue(0)
    assert not rare_row.spinbox.isEnabled() and not rare_row.label.isEnabled()
    assert not rare_row.unused_label.isHidden()
    table = npc_tab.table_widget
    table.refresh()
    row = next(row for row in range(table.table.rowCount())
               if table.table.item(row, 0).data(Qt.ItemDataRole.UserRole) is seito6)
    cell = table.table.item(row, RARE_CHANCE_COLUMN)
    assert "Deck ID 0" in cell.toolTip()
    deck_row.spinbox.setValue(213)
    assert rare_row.spinbox.isEnabled() and rare_row.unused_label.isHidden()


def test_cronos_options_show_the_turn_clock_and_save_it(npc_tab, tmp_path):
    from CCGroup.jsmcardgame import JsmCardGameFile
    from CCGroup.npccardtablewidget import CLOCK_COLUMN, CLOCK_PARAMETER
    seito6 = players_by_name(npc_tab)["seito6"]
    npc_tab.select_player(seito6)
    assert current_editor(npc_tab).clock_group is None  # Cronos options off: nothing Cronos-only
    assert npc_tab.table_widget.table.isColumnHidden(CLOCK_COLUMN)
    assert npc_tab.table_widget.parameter_combobox.findText(CLOCK_PARAMETER) < 0

    npc_tab.cronos_mode.set_enabled(True)
    assert not npc_tab.table_widget.table.isColumnHidden(CLOCK_COLUMN)
    assert npc_tab.table_widget.parameter_combobox.findText(CLOCK_PARAMETER) >= 0
    clock_group = current_editor(npc_tab).clock_group
    assert not clock_group.increment_spinbox.isEnabled()  # no clock: no increment
    clock_group.seconds_spinbox.setValue(90)
    clock_group.increment_spinbox.setValue(5)
    assert seito6.clock() == (90, 5) and seito6.is_modified()
    assert npc_tab.player_label(seito6).endswith("clock 1:30 +5s")

    assert npc_tab.manager.save_all() == 1
    reloaded = JsmCardGameFile(str(tmp_path / "bghall_1.jsm"))
    assert [player.clock() for player in reloaded.players] == [(90, 5), (0, 0), (0, 0), (0, 0)]


def test_table_bulk_sets_the_clock(npc_tab):
    from CCGroup.npccardtablewidget import CLOCK_PARAMETER
    npc_tab.cronos_mode.set_enabled(True)
    table = npc_tab.table_widget
    table.set_manager(npc_tab.manager)
    table.parameter_combobox.setCurrentText(CLOCK_PARAMETER)
    table.operation_combobox.setCurrentIndex(0)  # Set starting time to
    table.value_editor.spinbox.setValue(45)
    table.apply_bulk()
    table.operation_combobox.setCurrentIndex(1)  # Set increment to
    table.value_editor.spinbox.setValue(3)
    table.apply_bulk()
    assert [player.clock() for player in npc_tab.manager.jsm_files[0].players] == [(45, 3)] * 4
    table.operation_combobox.setCurrentIndex(2)  # Remove the clock
    table.apply_bulk()
    assert all(not player.is_modified() for player in npc_tab.manager.jsm_files[0].players)
