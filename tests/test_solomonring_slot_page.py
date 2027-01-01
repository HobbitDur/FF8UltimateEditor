"""SolomonRing > Selphie's Slot: the chances of each spell, and how the page follows the edits."""
import itertools
import pathlib
import shutil

import pytest
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QApplication

from Common.dirtytracking import install_dirty_tracking
from SolomonRing import slot_odds
from SolomonRing.slot_page import CHANGE, NOW, SPELL
from SolomonRing.solomonringwidget import SolomonRingWidget

PROJECT_ROOT = pathlib.Path(__file__).parent.parent
KERNEL = PROJECT_ROOT / "extracted_files" / "main" / "kernel.bin"
SETS = [[((7 * index + place) % 50 + 1, place % 3 + 1) for place in range(8)] for index in range(16)]


def _row(second):
    return 0 if second < 39 else 1 if second < 159 else 2 if second < 209 else 3 if second < 249 else 4


@pytest.mark.parametrize("columns, true_random", [(12, False), (18, True), (12, True)])
def test_the_chances_are_those_of_every_roll(columns, true_random):
    """Against the roll done number by number, with the same table in memory as the game's."""
    cells = [(3 * index) % 16 for index in range(5 * columns)]
    memory = bytes(cells) + bytes(byte for spells in SETS for spell in spells for byte in spell)
    numbers = slot_odds.RANDOM_NUMBER_LIST
    if true_random:
        rolls = [(first, second, third, 1 / (256 * 256 * 8)) for first, second, third in
                 itertools.product(range(256), range(256), range(8))]
    else:
        rolls = [(numbers[at], numbers[(at + 1) % 256], numbers[(at + 2) % 256], 1 / 256) for at in range(256)]
    for level, crisis in ((9, 1), (55, 3), (100, 4)):
        expected, most = {}, {}
        for first, second, third, chance in rolls:
            chosen = memory[_row(second) * columns + first % 5 + level // 10 + crisis - 1]
            spell, count = SETS[chosen][third % 8] if chosen < 16 else (slot_odds.OUTSIDE, 0)
            expected[spell] = expected.get(spell, 0) + 100 * chance
            most[spell] = max(most.get(spell, 0), count)
        spells, by_set = slot_odds.chances(cells, columns, SETS, level, crisis, true_random)
        assert {spell: chance for spell, (chance, _) in spells.items()} == pytest.approx(expected)
        assert {spell: count for spell, (_, count) in spells.items()} == most
        assert sum(by_set) + spells.get(slot_odds.OUTSIDE, (0, 0))[0] == pytest.approx(100)


def test_the_level_bands_cover_every_level_once():
    assert [level for low, high in slot_odds.level_bands() for level in range(low, high + 1)] == list(range(1, 101))


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


@pytest.fixture
def widget(qapp, tmp_path):
    path = tmp_path / "kernel.bin"
    shutil.copy(KERNEL, path)
    opened = SolomonRingWidget(icon_path="Resources", game_data_folder=str(PROJECT_ROOT / "FF8GameData"))
    install_dirty_tracking(opened)
    opened._set_cronos(False)
    opened.load_file(str(path))
    opened.dirty_state.clear()
    yield opened
    opened.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


def _shown(page, column):
    return {page.spells.item(row, SPELL).data(Qt.ItemDataRole.UserRole): page.spells.item(row, column).number
            for row in range(page.spells.rowCount())}


needs_kernel = pytest.mark.ff8data("extracted_files/main/kernel.bin")


@needs_kernel
def test_looking_around_is_not_an_edit(widget):
    page = widget.slot_page
    page.level.setValue(77)
    page.crisis.button(3).click()
    page._go_to(10, 3)
    page._show_set(5)
    page._show_set(2)
    page.spells.selectRow(3)
    assert not widget.dirty_state.dirty
    assert page.level.value() == 100 and page.crisis.checkedId() == 4
    assert page._sets_tab.list_widget.item(5).text().startswith("Set 5: ")
    assert page.impact.text() == "No change since the file was opened."


@needs_kernel
def test_a_cell_edit_shows_its_impact_at_once(widget):
    page = widget.slot_page
    page._go_to(1, 0)                                           # level 10, crisis level 1: columns 1 to 5
    before = _shown(page, NOW)
    assert sum(before.values()) == pytest.approx(100) and not any(_shown(page, CHANGE).values())
    combo = page.panel.vanilla.combos[12 + 3]
    combo.setCurrentIndex(combo.findData(15 if combo.currentData() != 15 else 14))
    changes = _shown(page, CHANGE)
    assert any(changes.values()) and sum(changes.values()) == pytest.approx(0, abs=0.2)
    assert combo.edited and combo.reached and not page.panel.vanilla.combos[12 + 6].reached
    assert page._sets_tab.list_widget.currentRow() == combo.currentData()       # its spells show below
    assert page.impact.text().startswith("<b>Your edits change:</b> crisis 1: level 1–")
    widget.load_file(widget.loaded_filename)                    # the file again: nothing is left of the edit
    assert page.impact.text() == "No change since the file was opened." and not combo.edited


@needs_kernel
def test_a_set_edit_shows_its_impact_and_is_saved(widget):
    page = widget.slot_page
    page._go_to(0, 0)
    chosen = max(range(16), key=lambda index: page._by_set[0, 1][index])
    page._show_set(chosen)
    combo = page._sets_tab._field_widgets["magic_3"][2]
    new = next(combo.itemData(index) for index in range(combo.count())
               if combo.itemData(index) not in {spell for spells in page._sets() for spell, _count in spells})
    combo.setCurrentIndex(combo.findData(new))
    assert _shown(page, CHANGE)[new] > 0 and page._sets()[chosen][2][0] == new
    assert page.panel.vanilla.combos[0].itemText(chosen).count(combo.currentText()) == 1
    widget._save_kernel()
    widget.load_file(widget.loaded_filename)
    assert page._sets()[chosen][2][0] == new and _shown(page, NOW)[new] > 0


@needs_kernel
def test_past_the_last_column_the_cells_of_the_next_row_are_marked(widget):
    page = widget.slot_page
    page._go_to(10, 3)                                          # level 100, crisis level 4: columns 13 to 17
    reached = {index for index, combo in enumerate(page.panel.vanilla.combos) if combo.reached}
    assert reached == {12 * row + column for row in range(1, 5) for column in range(1, 6)}
    assert "100% of the rolls go past column 11" in page.array_hint.text()
    widget._set_cronos(True)
    assert {index for index, combo in enumerate(page.panel.cronos.combos) if combo.reached} == \
        {18 * row + column for row in range(5) for column in range(13, 18)}
