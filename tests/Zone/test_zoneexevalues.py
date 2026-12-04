"""Tests for the magazine values FF8_EN.exe hardcodes (Zone/zoneexevalues.py): their addresses, the
.hext they are saved as, and the Zone preview and form that use them."""
import pathlib
import sys

import pytest

from Zone.zoneexevalues import EXE_VALUES, IMAGE_BASE, ZoneExeValues

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
MENU_DIR = PROJECT_ROOT / "extracted_files" / "menu"

MENU_FILES = ("extracted_files/menu/mmag.bin", "extracted_files/menu/mngrp.bin", "extracted_files/menu/mngrphd.bin",
              "extracted_files/menu/mwepon.bin", "extracted_files/menu/mitem.bin", "extracted_files/menu/icon.sp1",
              "extracted_files/menu/icon.TEX", "extracted_files/main/kernel.bin", "extracted_files/menu/sysfnt.TEX",
              "extracted_files/menu/sysfnt.tdw")


@pytest.mark.ff8data("extracted_files/FF8_EN.exe")
def test_every_operand_holds_its_vanilla_value_in_ff8_en_exe():
    """Each address is the operand of the instruction that uses the value, in the 2013 Steam English exe."""
    exe = (PROJECT_ROOT / "extracted_files" / "FF8_EN.exe").read_bytes()
    assert ZoneExeValues.read_exe(exe) == {spec.key: spec.vanilla for spec in EXE_VALUES}


def test_the_hext_holds_only_the_edited_values_and_reads_back():
    values = ZoneExeValues()
    assert values.changed() == []
    values.set("footer_y", 190)
    values.set("duel_separator_dx", -20)
    values.set("footer_width", 300)
    text = values.hext_text()
    assert f"+{IMAGE_BASE:X}" in text
    assert "C9554 = BE 00" in text and "FCB56 = BE 00" in text  # both readers' window Y
    assert "FD802 = EC" in text  # -20 as a signed byte
    assert "C9517 = 2C 01 00 00" in text  # the centring width follows the window width
    assert "4A14E5" not in text  # an untouched value is not patched

    read = ZoneExeValues()
    assert sorted(read.load_hext(text)) == sorted(["Window Y", "Separator X", "Window width"])
    assert read.values == values.values


def test_values_stay_in_what_their_operand_can_hold():
    values = ZoneExeValues()
    with pytest.raises(ValueError):
        values.set("footer_x", 200)  # an imm8 the CPU sign-extends: 127 at most
    with pytest.raises(ValueError):
        values.set("remodel_icon_dy", -129)
    for spec in EXE_VALUES:
        assert spec.minimum <= spec.vanilla <= spec.maximum


@pytest.fixture(scope="module")
def manager():
    from FF8GameData.gamedata import GameData
    from Zone.zonemanager import ZoneManager
    game_data = GameData(str(PROJECT_ROOT / "FF8GameData"))
    game_data.load_all()
    zone = ZoneManager(game_data)
    zone.load_file(str(MENU_DIR / "mmag.bin"))
    zone.load_mngrp(str(MENU_DIR / "mngrp.bin"))
    zone.load_kernel(str(PROJECT_ROOT / "extracted_files" / "main" / "kernel.bin"))
    zone.load_mwepon(str(MENU_DIR / "mwepon.bin"))
    zone.load_icons(str(MENU_DIR / "icon.sp1"))
    zone.load_mitem(str(MENU_DIR / "mitem.bin"))
    return zone


@pytest.mark.ff8data(*MENU_FILES)
def test_the_preview_draws_with_the_edited_values(manager):
    from Zone.zonerender import PageRenderer
    renderer = PageRenderer(manager, menu_folder=str(MENU_DIR))
    entry = manager.entries[17]  # Weapons Monthly: a footer and a remodel list
    vanilla = renderer.render(entry)
    try:
        manager.exe_values.set("footer_y", 180)
        assert renderer.render(entry).tobytes() != vanilla.tobytes()
        manager.exe_values.reset()
        manager.exe_values.set("remodel_name_dx", 30)
        assert renderer.render(entry).tobytes() != vanilla.tobytes()
        manager.exe_values.reset()
        assert renderer.render(entry).tobytes() == vanilla.tobytes()

        # The hint is another menu string: the Tutorial one, read from the Item menu's reader
        manager.exe_values.set("item_footer_section", 13)
        manager.exe_values.set("item_footer_index", 28)
        assert manager.footer_text(entry).endswith("to go to Tutorial")
    finally:
        manager.exe_values.reset()


@pytest.fixture(scope="module")
def qapp():
    from PyQt6.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)


@pytest.mark.ff8data("extracted_files/FF8_EN.exe", "extracted_files/FF8_JP_NV.exe")
def test_the_values_are_read_from_the_exe_and_another_exe_is_refused():
    exe = (PROJECT_ROOT / "extracted_files" / "FF8_EN.exe").read_bytes()
    values = ZoneExeValues()
    values.load_exe(exe)
    assert values.exe_loaded and values.base == {spec.key: spec.vanilla for spec in EXE_VALUES}

    # A patched exe: its value is the base, and the .hext only holds what differs from it
    patched = bytearray(exe)
    from Zone.zoneexevalues import virtual_to_file_offset
    for address in (0x4C9554, 0x4FCB56):  # both readers' footer window Y
        patched[virtual_to_file_offset(exe, address)] = 190
    values.load_exe(bytes(patched))
    assert values["footer_y"] == 190 and values.changed() == []
    values.set("footer_y", 196)
    assert "#Footer window (scroll hint of the multi-page books, both readers) - Window Y: 190 -> 196" in values.hext_text()

    # Both readers must agree: one value cannot be two
    patched[virtual_to_file_offset(exe, 0x4FCB56)] = 180
    with pytest.raises(ValueError, match="different values"):
        values.load_exe(bytes(patched))

    with pytest.raises(ValueError, match="FF8_EN.exe"):
        values.load_exe((PROJECT_ROOT / "extracted_files" / "FF8_JP_NV.exe").read_bytes())


@pytest.mark.ff8data(*MENU_FILES, "extracted_files/FF8_EN.exe")
def test_the_form_edits_the_values_and_cronos_keeps_the_line_height(qapp, tmp_path):
    from PyQt6.QtCore import QSettings
    from Zone.zonewidget import ZoneWidget
    zone = ZoneWidget()
    zone.settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    zone.cronos_check.setChecked(False)
    assert not zone.exe_fields.isEnabledTo(zone.editor_container)  # nothing to edit without the exe
    zone.companion_bindings["FF8 exe"].open_path(str(PROJECT_ROOT / "extracted_files" / "FF8_EN.exe"))
    assert zone.exe_fields.isEnabledTo(zone.editor_container)
    assert "FF8_EN.exe" in zone.exe_note.text()
    zone.exe_spins["footer_y"].setValue(150)
    assert zone.manager.exe_values["footer_y"] == 150
    zone.exe_spins["book_line_height"].setValue(12)
    assert zone.manager.exe_values["book_line_height"] == 12

    # Cronos's BookLineSpacing.dll replaces that instruction: its value goes back to the game's
    zone.cronos_check.setChecked(True)
    assert not zone.exe_spins["book_line_height"].isEnabledTo(zone.editor_container)
    assert zone.manager.exe_values["book_line_height"] == 16
    assert "4A14E5" not in zone.manager.exe_values.hext_text()
    zone.cronos_check.setChecked(False)
    assert zone.exe_spins["book_line_height"].isEnabledTo(zone.editor_container)

    # Reading the exe again drops the edits: its values are the base
    zone.companion_bindings["FF8 exe"].open_path(str(PROJECT_ROOT / "extracted_files" / "FF8_EN.exe"))
    assert zone.manager.exe_values.changed() == []
    assert zone.exe_spins["footer_y"].value() == 196
