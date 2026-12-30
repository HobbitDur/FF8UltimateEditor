"""TutorialManager tests against the real mngrp.bin/mngrphd.bin (migrated from Trepies).

The tutorial editor now works on the shared MngrpManager: it writes the sections no editor
touched byte for byte, and the tutorial slots round-trip exactly,
so a no-edit save reproduces both files and a same-size edit touches only its own slots.

Needs the real files, skipped otherwise (ff8data marker).
"""
import pathlib
import struct

import pytest

from FF8GameData.gamedata import GameData, SectionType
from FF8GameData.menu.mngrp.mngrpmanager import MngrpManager
from Shiva.ShivaTutorial.tutorialmanager import (TutorialManager, SCRIPT_SLOTS, MOCK_CHAR_SLOTS,
                                                 MOCK_GF_SLOTS, NB_CHARACTER_RECORDS, NB_GF_RECORDS)

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
MENU_DIR = PROJECT_ROOT / "extracted_files" / "menu"
MNGRP = MENU_DIR / "mngrp.bin"
MNGRPHD = MENU_DIR / "mngrphd.bin"
MNGRP_REL = "extracted_files/menu/mngrp.bin"
MNGRPHD_REL = "extracted_files/menu/mngrphd.bin"

pytestmark = pytest.mark.ff8data(MNGRP_REL, MNGRPHD_REL)


@pytest.fixture(scope="module")
def game_data():
    gd = GameData(str(PROJECT_ROOT / "FF8GameData"))
    gd.load_all()
    return gd


def _load(game_data):
    mngrp_manager = MngrpManager(game_data)
    mngrp_manager.load_file(str(MNGRPHD), str(MNGRP))
    return mngrp_manager, TutorialManager.from_mngrp(game_data, mngrp_manager.mngrp)


def _save(mngrp_manager, tutorial, out_mngrp, out_mngrphd):
    """Save like Shiva does: write the tutorial slots into the shared model, write once."""
    tutorial.save_to_mngrp(mngrp_manager.mngrp)
    mngrp_manager.save_file(str(out_mngrp), str(out_mngrphd))


def _read_raw_sections(mngrphd_bytes, mngrp_bytes):
    """raw slot -> section bytes, read like the exe (independent of the manager)."""
    sections = {}
    for raw_slot in range(len(mngrphd_bytes) // 8):
        seek, size = struct.unpack_from("<II", mngrphd_bytes, raw_slot * 8)
        if size == 0 or seek in (0, 0xFFFFFFFF):
            continue
        sections[raw_slot] = mngrp_bytes[seek - 1:seek - 1 + size]
    return sections


def test_load_parses_known_vanilla_values(game_data):
    _, tutorial = _load(game_data)
    assert sorted(tutorial.scripts) == sorted(SCRIPT_SLOTS)
    junction_ops = tutorial.scripts[168].ops
    assert [str(op) for op in junction_ops[:6]] == \
        ["SET_TEXT_X 192", "SET_TEXT_Y 104", "SET_TEXT_INDEX 0", "WAIT 60", "SHOW_TEXT", "WAIT_WINDOW_READY"]
    assert junction_ops[-1].opcode == 0xF  # END
    for slot in SCRIPT_SLOTS:
        assert tutorial.scripts[slot].ops[-1].opcode == 0xF
        assert not any(tutorial.scripts[slot].tail), "tail after END should be zero padding"

    for slot in MOCK_CHAR_SLOTS:
        records = tutorial.mock_char_files[slot].records
        assert len(records) == NB_CHARACTER_RECORDS
        squall = records[0]
        assert squall.name == "Squall"
        assert squall.current_hp == 9999
        assert squall.exists == 1

    for slot in MOCK_GF_SLOTS:
        records = tutorial.mock_gf_files[slot].records
        assert len(records) == NB_GF_RECORDS
        assert records[0].hp == 9999
    assert tutorial.mock_gf_files[177].records[0].name == "Quetcoatl"

    captions = tutorial.get_captions(168)
    assert captions and captions[0] == "Junction Tutorial"


def test_unmodified_save_is_byte_exact(game_data, tmp_path):
    mngrp_manager, tutorial = _load(game_data)
    out_mngrp = tmp_path / "mngrp.bin"
    out_mngrphd = tmp_path / "mngrphd.bin"
    _save(mngrp_manager, tutorial, out_mngrp, out_mngrphd)
    assert out_mngrp.read_bytes() == MNGRP.read_bytes()
    assert out_mngrphd.read_bytes() == MNGRPHD.read_bytes()


def test_script_text_roundtrip_is_byte_exact(game_data):
    _, tutorial = _load(game_data)
    for slot in SCRIPT_SLOTS:
        script = tutorial.scripts[slot]
        before = script.to_bytes()
        script.set_ops_from_text(script.to_text(tutorial.get_captions(slot)))
        assert script.to_bytes() == before, f"script raw {slot} changed through text round-trip"


def test_json_roundtrip_is_byte_exact(game_data, tmp_path):
    _, source = _load(game_data)
    exported = source.to_dict()
    mngrp_manager, other = _load(game_data)
    other.from_dict(exported)
    out_mngrp = tmp_path / "mngrp.bin"
    out_mngrphd = tmp_path / "mngrphd.bin"
    _save(mngrp_manager, other, out_mngrp, out_mngrphd)
    assert out_mngrp.read_bytes() == MNGRP.read_bytes()
    assert out_mngrphd.read_bytes() == MNGRPHD.read_bytes()


def test_same_size_edit_only_touches_its_slot(game_data, tmp_path):
    mngrp_manager, tutorial = _load(game_data)
    script = tutorial.scripts[173]
    wait_op = next(op for op in script.ops if op.name == "WAIT")
    wait_op.operand = 120
    tutorial.mock_char_files[176].records[0].stat_str = 99
    tutorial.mock_gf_files[177].records[2].exp = 123456

    out_mngrp = tmp_path / "mngrp.bin"
    out_mngrphd = tmp_path / "mngrphd.bin"
    _save(mngrp_manager, tutorial, out_mngrp, out_mngrphd)

    assert out_mngrphd.read_bytes() == MNGRPHD.read_bytes()  # header untouched (same-size edit)
    original_sections = _read_raw_sections(MNGRPHD.read_bytes(), MNGRP.read_bytes())
    new_sections = _read_raw_sections(out_mngrphd.read_bytes(), out_mngrp.read_bytes())
    changed = [slot for slot in original_sections if original_sections[slot] != new_sections[slot]]
    assert sorted(changed) == [173, 176, 177]

    _, reloaded = _load_from(game_data, out_mngrphd, out_mngrp)
    assert next(op for op in reloaded.scripts[173].ops if op.name == "WAIT").operand == 120
    assert reloaded.mock_char_files[176].records[0].stat_str == 99
    assert reloaded.mock_gf_files[177].records[2].exp == 123456


def _load_from(game_data, mngrphd_path, mngrp_path):
    mngrp_manager = MngrpManager(game_data)
    mngrp_manager.load_file(str(mngrphd_path), str(mngrp_path))
    return mngrp_manager, TutorialManager.from_mngrp(game_data, mngrp_manager.mngrp)


# ---- a tutorial added by a mod (Cronos's DllCreator/MoreTutorials: texts in slot 240, script in slot 241) ----

def _with_added_tutorial(game_data, folder, texts_data=None):
    encoded = [bytes(game_data.translate_str_to_hex(text)).rstrip(b"\x00") + b"\x00" for text in ("Title", "A line")]
    texts = struct.pack("<3H", 2, 6, 6 + len(encoded[0])) + b"".join(encoded)
    script = struct.pack("<4H", 0x5000, 0x3000, 0x9000 | 30, 0xF000)
    manager = MngrpManager(game_data)
    manager.load_file(str(MNGRPHD), str(MNGRP))
    manager.add_raw_section(240, (texts_data or texts).ljust(0x800, b"\x00"))
    manager.add_raw_section(241, script.ljust(0x800, b"\x00"))
    paths = folder / "mngrphd.bin", folder / "mngrp.bin"
    manager.save_file(str(paths[1]), str(paths[0]))
    return paths


def test_added_tutorial_is_shown_and_edited(game_data, tmp_path):
    mngrphd, mngrp = _with_added_tutorial(game_data, tmp_path)
    before = _read_raw_sections(mngrphd.read_bytes(), mngrp.read_bytes())
    manager, tutorial = _load_from(game_data, mngrphd, mngrp)
    assert list(tutorial.scripts) == list(SCRIPT_SLOTS) + [241]
    assert tutorial.get_captions(241) == ["Title", "A line"]
    assert "Character EXP and GF elements demo" in tutorial.scripts[241].to_text(tutorial.get_captions(241))
    _save(manager, tutorial, mngrp, mngrphd)
    assert _read_raw_sections(mngrphd.read_bytes(), mngrp.read_bytes()) == before   # nothing edited

    # The text as ShumiTranslator edits it, the script as Shiva does
    manager, tutorial = _load_from(game_data, mngrphd, mngrp)
    section = manager.mngrp.get_section_list()[240]
    assert section.type == SectionType.MNGRP_STRING
    section.get_text_section().get_text_list()[1].set_str("A much longer line")
    tutorial.scripts[241].ops[2].operand = 90
    _save(manager, tutorial, mngrp, mngrphd)
    after = _read_raw_sections(mngrphd.read_bytes(), mngrp.read_bytes())
    assert sorted(slot for slot in after if after[slot] != before[slot]) == [240, 241]
    _, reloaded = _load_from(game_data, mngrphd, mngrp)
    assert reloaded.get_captions(241) == ["Title", "A much longer line"]
    assert reloaded.scripts[241].ops[2].operand == 90


def test_added_tutorials_own_sample_save(game_data, tmp_path):
    mngrphd, mngrp = _with_added_tutorial(game_data, tmp_path)
    _, tutorial = _load_from(game_data, mngrphd, mngrp)
    assert list(tutorial.mock_char_files) == [176, 178] and list(tutorial.mock_gf_files) == [177, 179]   # none
    manager = MngrpManager(game_data)
    manager.load_file(str(mngrphd), str(mngrp))
    sections = _read_raw_sections(mngrphd.read_bytes(), mngrp.read_bytes())
    manager.add_raw_section(244, bytes(sections[176]))
    manager.add_raw_section(245, bytes(sections[177]))
    manager.save_file(str(mngrp), str(mngrphd))
    before = _read_raw_sections(mngrphd.read_bytes(), mngrp.read_bytes())
    manager, tutorial = _load_from(game_data, mngrphd, mngrp)
    tutorial.mock_char_files[244].records[0].exp += 1
    tutorial.mock_gf_files[245].records[1].exp += 1
    _save(manager, tutorial, mngrp, mngrphd)
    after = _read_raw_sections(mngrphd.read_bytes(), mngrp.read_bytes())
    assert sorted(slot for slot in after if after[slot] != before[slot]) == [244, 245]


def test_another_mods_picture_in_that_slot_stays_data(game_data, tmp_path):
    picture = bytes((0x10, 0, 0, 0, 9, 0, 0, 0)) + bytes(range(256))   # a TIM's first bytes
    mngrphd, mngrp = _with_added_tutorial(game_data, tmp_path, picture)
    manager, tutorial = _load_from(game_data, mngrphd, mngrp)
    assert list(tutorial.scripts) == list(SCRIPT_SLOTS)
    assert manager.mngrp.get_section_list()[240].type != SectionType.MNGRP_STRING
