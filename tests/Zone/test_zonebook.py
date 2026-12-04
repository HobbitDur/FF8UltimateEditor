"""Zone edits a whole book: besides the pages (mmag.bin), the book text lines and the page pictures
of mngrp.bin, written by the shared Save only when they changed.

Needs the real game files, which are not in the repo (copyright), so it is skipped without them.
"""
import pathlib
import shutil
import sys

import pytest
from PIL import Image
from PyQt6.QtWidgets import QApplication

from FF8GameData.gamedata import GameData
from FF8GameData.menu.magpage import MagPageEntry, UNUSED_ID
from FF8GameData.menu.magpicture import tex_to_image
from FF8GameData.tex.texfile import TexFile
from FF8GameData.tim.timfile import decode_tim
from Zone.zonemanager import ZoneManager

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
MENU_DIR = PROJECT_ROOT / "extracted_files" / "menu"
FILES = ("mmag.bin", "mngrp.bin", "mngrphd.bin", "mag00.TEX", "sysfnt.TEX", "sysfnt.tdw")

pytestmark = pytest.mark.ff8data(*(f"extracted_files/menu/{name}" for name in FILES))


@pytest.fixture
def menu(tmp_path):
    for name in FILES:
        shutil.copy(MENU_DIR / name, tmp_path / name)
    return tmp_path


@pytest.fixture
def manager(menu):
    game_data = GameData(str(PROJECT_ROOT / "FF8GameData"))
    game_data.load_sysfnt_data()
    manager = ZoneManager(game_data)
    manager.load_file(str(menu / "mmag.bin"))
    manager.load_mngrp(str(menu / "mngrp.bin"))
    return manager


def _reloaded(manager, menu):
    other = ZoneManager(manager.game_data)
    other.load_mngrp(str(menu / "mngrp.bin"))
    return other


def test_lines_added_and_edited_keep_their_ids_across_saves(manager, menu):
    count = len(manager.get_book_texts(0))
    first = manager.add_book_text("A new book\nby Zone")
    assert first == count
    assert manager.set_book_text(1, "Edited title")
    assert manager.get_book_texts(0)[first] == "A new book\\nby Zone"  # the game's line break
    manager.save_mngrp()
    second = manager.add_book_text("Page 2")
    assert second == count + 1
    manager.save_mngrp()

    texts = _reloaded(manager, menu).get_book_texts(0)
    assert texts[1] == "Edited title"
    assert texts[first:] == ["A new book\\nby Zone", "Page 2"]


def test_replaced_picture_is_previewed_then_saved_to_both_copies(manager, menu):
    manager.replace_picture(28, Image.new("RGBA", (256, 192), (20, 180, 60, 255)))
    assert decode_tim(manager.get_raw_file(28)).image.getpixel((9, 9))[:3] == (16, 181, 58)  # 5-bit colour
    assert tex_to_image(TexFile.read(str(menu / "mag00.TEX"))).getpixel((9, 9)) != (20, 180, 60, 255)

    assert manager.save_mngrp() == []
    assert tex_to_image(TexFile.read(str(menu / "mag00.TEX"))).getpixel((9, 9)) == (20, 180, 60, 255)
    image, origin = _reloaded(manager, menu).picture(28)
    assert origin == "menu/mag00.TEX" and image.getpixel((9, 9)) == (20, 180, 60, 255)


def test_a_slot_the_pc_never_shows_is_refused(manager):
    with pytest.raises(ValueError):
        manager.replace_picture(206, Image.new("RGBA", (256, 192)))


def test_nothing_edited_writes_nothing(manager, menu):
    stamp = (menu / "mngrp.bin").stat().st_mtime_ns
    assert manager.save_mngrp() == []
    assert (menu / "mngrp.bin").stat().st_mtime_ns == stamp


def test_widget_edits_a_line_in_place_and_saves_both_files(menu):
    QApplication.instance() or QApplication(sys.argv)
    from Zone.zonewidget import ZoneWidget
    zone = ZoneWidget()
    zone._load_mmag(str(menu / "mmag.bin"))
    zone._apply_mngrp(str(menu / "mngrp.bin"))
    zone.select_entry(0)
    zone.add_page_button.click()

    _x, _y, id_spin, editor = zone.text_overlay_spins[0]
    old_id = id_spin.value()
    zone.new_line_buttons[0].click()
    new_id = id_spin.value()
    assert new_id != old_id and editor.toPlainText() == "" and not editor.isReadOnly()
    editor.setPlainText("My own magazine\nIssue 1")
    assert zone.manager.get_book_texts(0)[new_id] == "My own magazine\\nIssue 1"

    zone.save_files()
    reloaded = ZoneManager(zone.manager.game_data)
    reloaded.load_file(str(menu / "mmag.bin"))
    reloaded.load_mngrp(str(menu / "mngrp.bin"))
    assert reloaded.entries[ZoneManager.VANILLA_ENTRY_COUNT].text_overlays[0].id == new_id
    assert reloaded.get_book_texts(0)[new_id] == "My own magazine\\nIssue 1"


def test_a_copied_page_gets_its_own_lines(menu):
    """Its used text overlays point at new empty lines, one each; editing the copy leaves the page it
    came from alone. The unused slots stay unused."""
    QApplication.instance() or QApplication(sys.argv)
    from Zone.zonewidget import ZoneWidget
    zone = ZoneWidget()
    zone._load_mmag(str(menu / "mmag.bin"))
    zone._apply_mngrp(str(menu / "mngrp.bin"))
    source = zone.manager.entries[0]
    used = [slot for slot, overlay in enumerate(source.text_overlays) if overlay.id != UNUSED_ID]
    assert used and len(used) < MagPageEntry.NB_OVERLAY_SLOTS  # the test needs both kinds of slot
    texts = zone.manager.get_book_texts(source.text_file_index)
    count = len(texts)
    zone.select_entry(0)
    zone.add_page_button.click()

    copy = zone.manager.entries[ZoneManager.VANILLA_ENTRY_COUNT]
    new_texts = zone.manager.get_book_texts(copy.text_file_index)
    for slot, (old, new) in enumerate(zip(source.text_overlays, copy.text_overlays)):
        if slot in used:
            assert new.id >= count and new_texts[new.id] == ""
        else:
            assert new.id == UNUSED_ID
    assert len({copy.text_overlays[slot].id for slot in used}) == len(used)
    _x, _y, id_spin, editor = zone.text_overlay_spins[used[0]]
    assert id_spin.value() == copy.text_overlays[used[0]].id and editor.toPlainText() == ""
    editor.setPlainText("Only the copy")
    assert zone.manager.get_book_texts(0)[source.text_overlays[used[0]].id] == texts[source.text_overlays[used[0]].id]


def test_text_pasted_from_word_is_plain_text_the_font_writes(manager):
    pasted = "“Hello” world’s – end…\r\nNext­line\tok last☺\\\r\n"
    text, dropped = manager.clean_pasted_text(pasted)
    assert text == "“Hello” world's - end…\nNextline ok\nlast"
    assert dropped == ["\\", "☺"]


def test_the_tool_save_writes_the_book_edits(menu):
    """The shared Save goes through ZoneTabsWidget: mngrp.bin, a complementary file, must not be
    skipped there."""
    QApplication.instance() or QApplication(sys.argv)
    from Zone.zonetabswidget import ZoneTabsWidget
    tabs = ZoneTabsWidget()
    zone = tabs.mmag_widget
    zone._load_mmag(str(menu / "mmag.bin"))
    zone._apply_mngrp(str(menu / "mngrp.bin"))
    text_id = zone.manager.add_book_text("Saved through the tool")

    assert tabs.save_files() is True
    assert _reloaded(zone.manager, menu).get_book_texts(0)[text_id] == "Saved through the tool"


def test_new_pictures_take_the_slots_after_the_last_used_one(manager, menu):
    """Add new picture: slot 206 then 207 (after mngrp.bin's last section, so nothing moves), the
    TIM in mngrp.bin and menu/magNNN.TEX written with the default header when no vanilla .TEX
    sits in the folder."""
    (menu / "mag00.TEX").unlink()  # like a mod's menu folder: no vanilla picture to copy
    first = manager.add_picture(Image.new("RGBA", (256, 192), (250, 10, 120, 255)))
    second = manager.add_picture(Image.new("RGBA", (256, 192), (0, 0, 255, 255)))
    assert (first, second) == (206, 207)
    assert decode_tim(manager.get_raw_file(first)).image_x == 896  # previewed before the save

    assert manager.save_mngrp() == []
    reloaded = _reloaded(manager, menu)
    assert reloaded.has_slot(206) and reloaded.has_slot(207) and not reloaded.has_slot(208)
    image, origin = reloaded.picture(206)
    assert origin == "menu/mag206.TEX" and image.getpixel((3, 3)) == (250, 10, 120, 255)
    assert reloaded.get_book_texts(0) == manager.get_book_texts(0)  # the sections before did not move


def test_a_file_with_added_slots_loads_in_every_mngrp_tool(manager, menu):
    from FF8GameData.menu.mngrp.mngrpmanager import MngrpManager
    manager.add_picture(Image.new("RGBA", (256, 192), (1, 2, 3, 255)))
    manager.save_mngrp()
    game_data = GameData(str(PROJECT_ROOT / "FF8GameData"))
    game_data.load_all()
    model = MngrpManager(game_data)
    model.load_file(str(menu / "mngrphd.bin"), str(menu / "mngrp.bin"))
    assert model.last_used_slot() == 206
    with pytest.raises(ValueError):
        model.add_raw_section(185, b"\x00")  # before the last used slot: it would move the others


def test_a_picture_added_in_shiva_is_offered_under_any_slot(manager, menu):
    """Zone adds no picture itself (Shiva > Magazine pictures does): one saved there is listed under
    "Any slot" once mngrp.bin is reloaded, and the page points at it by its slot."""
    QApplication.instance() or QApplication(sys.argv)
    from Zone.zonewidget import ZoneWidget, DIRECT_TEXTURE_CATEGORY
    manager.add_picture(Image.new("RGBA", (256, 192), (40, 200, 90, 255)))  # as Shiva would
    assert manager.save_mngrp() == []
    zone = ZoneWidget()
    zone._load_mmag(str(menu / "mmag.bin"))
    zone._apply_mngrp(str(menu / "mngrp.bin"))
    zone.select_entry(0)
    assert not hasattr(zone, "add_picture_button") and "Shiva > Magazine pictures" in zone.picture_note.text()

    zone._set_combo_data(zone.texture_category, DIRECT_TEXTURE_CATEGORY, "")
    pages = [zone.texture_page.itemText(i) for i in range(zone.texture_page.count())]
    assert "206: mag206.TEX (added)" in pages
    zone.texture_page.setValue(206)
    assert "an added picture: menu/mag206.TEX" in zone.texture_label.text()


def test_the_picture_label_names_the_pages_sharing_it(menu):
    QApplication.instance() or QApplication(sys.argv)
    from Zone.zonewidget import ZoneWidget
    zone = ZoneWidget()
    zone._load_mmag(str(menu / "mmag.bin"))
    zone._apply_mngrp(str(menu / "mngrp.bin"))
    zone.select_entry(0)  # Weapons Monthly 1st issue, page 1/4: its 4 pages share mag00
    assert "menu/mag00.TEX" in zone.texture_label.text()
    assert "Also behind pages 1-3" in zone.texture_label.text()
    assert ZoneWidget._page_ranges([7, 1, 2, 3]) == "1-3, 7"


def test_raw_numbers_are_offered_as_named_choices(menu):
    """The text file, the page picture and the overlay ids are picked by name, not typed."""
    QApplication.instance() or QApplication(sys.argv)
    from Zone.zonewidget import ZoneWidget
    zone = ZoneWidget()
    zone._load_mmag(str(menu / "mmag.bin"))
    zone._apply_mngrp(str(menu / "mngrp.bin"))
    zone.select_entry(2)  # Weapons Monthly 1st Issue 3/4

    assert zone.text_file.currentText().startswith("0: Book text")
    pages = [zone.texture_page.itemText(i) for i in range(zone.texture_page.count())]
    assert "2: mag02.TEX" in pages  # the category's other issues
    assert zone.texture_page.currentText() == "0: mag00.TEX"  # the 4 pages of the 1st issue share mag00
    _x, _y, sprite_id, _none = zone.pic_overlay_spins[0]
    assert sprite_id.currentText().split(":")[0] == str(sprite_id.value())
    assert "x" in sprite_id.currentText()  # the sprite's size
    _x, _y, line_id, editor = zone.text_overlay_spins[0]
    assert line_id.currentText().startswith(f"{line_id.value()}: Weapons Monthly")

    # Picking another line by its name shows it in the editor
    line_id.setCurrentIndex(line_id.findData(2))
    assert editor.toPlainText().startswith("Of all gunblades")
    # Editing a line renames it in every overlay's list
    editor.setPlainText("Renamed line")
    _x, _y, other_line_id, _editor = zone.text_overlay_spins[1]
    assert other_line_id.itemText(other_line_id.findData(2)) == "2: Renamed line"


def test_the_games_other_data_past_185_is_no_added_picture():
    """has_added_picture: the game's 188-205 are not pictures, so Zone neither lists nor replaces them."""
    import pathlib
    import pytest
    from FF8GameData.gamedata import GameData
    from Zone.zonemanager import ZoneManager
    menu = pathlib.Path(__file__).parent.parent.parent / "extracted_files" / "menu"
    if not (menu / "mngrp.bin").exists():
        pytest.skip("needs extracted_files/menu")
    manager = ZoneManager(GameData(str(pathlib.Path(__file__).parent.parent.parent / "FF8GameData")))
    manager.load_mngrp(str(menu / "mngrp.bin"))
    assert manager.has_slot(188) and not manager.has_added_picture(188)
    assert not manager.can_replace_picture(200)
    assert manager.can_replace_picture(28)


def test_book_text_lines_are_16_apart_as_in_game(manager, menu):
    """The page text goes through sub_4A1200, which adds 16 per line break (menu_draw_text adds 13):
    with 13 the preview fitted text that runs off the page in game."""
    from FF8GameData.menu import pagerender
    from Zone.zonerender import PageRenderer

    entry = manager.entries[43]
    slot = next(slot for slot in entry.text_overlays if not slot.unused)
    manager.set_book_text(slot.id, "First line\nSecond line", entry.text_file_index)
    heights = []
    real = pagerender.layout_text

    def spy(text, *args, **kwargs):
        heights.append((text, kwargs.get("line_height")))
        return real(text, *args, **kwargs)

    pagerender.layout_text = spy
    try:
        PageRenderer(manager, str(menu)).render(entry)
    finally:
        pagerender.layout_text = real
    assert (r"First line\nSecond line", 16) in heights  # the book text writes a line break as \n


def test_a_character_the_font_lacks_is_flagged_not_written(menu):
    """Typing a character the font cannot draw (or a {tag} not closed yet) used to raise on every
    keystroke; the line now keeps its last writable text and the box says what is missing."""
    QApplication.instance() or QApplication(sys.argv)
    from Zone.zonewidget import ZoneWidget
    zone = ZoneWidget()
    zone._load_mmag(str(menu / "mmag.bin"))
    zone._apply_mngrp(str(menu / "mngrp.bin"))
    zone.select_entry(0)
    _x, _y, id_spin, editor = zone.text_overlay_spins[0]
    text_id = id_spin.value()

    editor.setPlainText("Fine")
    assert zone.manager.get_book_texts(0)[text_id] == "Fine"
    editor.setPlainText("Fine ☃ {Cro")
    assert zone.manager.get_book_texts(0)[text_id] == "Fine"
    assert "☃" in editor.toolTip() and "{" in editor.toolTip() and editor.styleSheet()
    editor.setPlainText("Fine {Circle}")
    assert zone.manager.get_book_texts(0)[text_id] == "Fine {Circle}"
    assert not editor.styleSheet() and "Not written" not in editor.toolTip()
