"""Giving a card game to an NPC that has none (jsmnpc.add_card_game) and the .msd texts, on the
real bghall_1 (has a cardgamemaster) and bggate_2 (none) fields, copied to tmp_path."""
import pathlib
import shutil
import struct

import pytest

from CCGroup import jsmedit, jsmnpc
from CCGroup.jsmcardgame import (CardGameFolderManager, PARAM_GAME_RULES, PARAM_TRADE_RULES,
                                 OPCODE_PSHM_B, OPCODE_PSHI_L)
from FF8GameData.field.msdfile import MsdFile

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
FIELD = PROJECT_ROOT / "extracted_files" / "field" / "mapdata" / "bg"
MAPS = ("bghall_1", "bggate_2")
EXTENSIONS = ("jsm", "sym", "msd")

pytestmark = pytest.mark.ff8data(*[f"extracted_files/field/mapdata/bg/{name}/{name}.{extension}"
                                   for name in MAPS for extension in EXTENSIONS],
                                 *[f"extracted_files/field/mapdata/bg/{name}/chara.one" for name in MAPS])


@pytest.fixture(scope="module")
def game_data():
    from FF8GameData.gamedata import GameData
    return GameData(str(PROJECT_ROOT / "FF8GameData"))


@pytest.fixture
def folders(tmp_path):
    vanilla = tmp_path / "vanilla" / "field"
    for name in MAPS:
        folder = vanilla / "mapdata" / "bg" / name
        folder.mkdir(parents=True)
        for extension in EXTENSIONS:
            shutil.copy(FIELD / name / f"{name}.{extension}", folder / f"{name}.{extension}")
        shutil.copy(FIELD / name / "chara.one", folder / "chara.one")
    modified = tmp_path / "modified" / "field"
    modified.mkdir(parents=True)
    return vanilla, modified


@pytest.fixture
def manager(folders, game_data):
    vanilla, modified = folders
    manager = CardGameFolderManager(game_data)
    manager.load_folder(str(vanilla), str(modified))
    return manager


def map_file(manager, name):
    return next(jsm_file for jsm_file in manager.all_files if jsm_file.map_name == name)


def npc(manager, map_name, entity_name):
    return next(entity for entity in manager.npcs(map_file(manager, map_name)) if entity.entity_name == entity_name)


def loaded_by_the_game(data):
    """The instructions of each script as the game loads them (FF8_EN.exe sub_52B3E0: copied from its
    entry up to the next entry of the table, at least one instruction), jumps as distances."""
    starts = jsmedit.script_starts(data) + [len(jsmedit.instruction_words(data))]
    words = jsmedit.instruction_words(data)
    return [words[start:max(end, start + 1)] for start, end in zip(starts, starts[1:])]


def assert_sound(data, before, talk_script):
    """The file loads in the game: scripts in order, no jump out of its script, the other scripts as they
    were (a script moved as a whole keeps its relative jumps, so its words do not change)."""
    assert jsmedit.out_of_order_scripts(data) == []
    loaded, loaded_before = loaded_by_the_game(data), loaded_by_the_game(before)
    assert len(loaded) == len(loaded_before)
    for script, (code, code_before) in enumerate(zip(loaded, loaded_before)):
        if script != talk_script:
            assert code == code_before, f"script {script} changed"
    talk = loaded[talk_script]
    assert all(0 <= target < len(talk) for _, target in jsmedit._jumps(talk))
    offset_section1, offset_script = struct.unpack_from("<HH", data, 4)
    nb_scripts = len(loaded)
    (end_entry,) = struct.unpack_from("<H", data, offset_section1 + 2 * nb_scripts)
    assert (end_entry & 0x7FFF) * 4 == len(data) - offset_script


def append_like_older_versions(data, talk_script, block, to_original):
    """What add_card_game did up to December 2026: LBL + block at the end of the file (then a jump back
    into the original talk, right after its LBL), and the talk entry on it."""
    data = bytearray(data)
    offset_section1, offset_script = struct.unpack_from("<HH", data, 4)
    entry = offset_section1 + talk_script * 2
    end_entry = offset_section1 + len(jsmedit.script_starts(data)) * 2
    (value,) = struct.unpack_from("<H", data, entry)
    start = (len(data) - offset_script) // 4
    code = [jsmedit.encode(jsmnpc.OPCODE_LBL, talk_script)] + jsmnpc._words(block)
    if to_original:
        code.append(jsmedit.encode(jsmnpc.OPCODE_JMP, (value & 0x7FFF) + 1 - (start + len(code))))
    data += struct.pack(f"<{len(code)}I", *code)
    struct.pack_into("<H", data, entry, (value & 0x8000) | start)
    struct.pack_into("<H", data, end_entry, start + len(code))
    return bytes(data)


def test_npcs_include_and_flag_main_characters(manager):
    npcs = {entity.entity_name: entity for entity in manager.npcs(map_file(manager, "bghall_1"))}
    assert npcs["seito6"].plays_cards() and not npcs["seito5"].plays_cards()
    assert not npcs["seito5"].is_main_character
    assert npcs["zell"].is_main_character and not npcs["zell"].plays_cards()


def test_msd_round_trip_and_append(game_data):
    data = (FIELD / "bghall_1" / "bghall_1.msd").read_bytes()
    msd_file = MsdFile(data, game_data)
    assert msd_file.to_bytes() == data and not msd_file.is_modified()
    assert msd_file.text(85) == "You need 5 or more\ncards to play."
    index = msd_file.add_text("Hello\nworld")
    assert index == len(msd_file) - 1 and msd_file.text(index) == "Hello\nworld"
    assert MsdFile(msd_file.to_bytes(), game_data).text(85) == msd_file.text(85)  # older indexes unchanged


def test_add_in_a_map_with_a_card_master(manager):
    jsm_file = map_file(manager, "bghall_1")
    before = bytes(jsm_file.data)
    calls = jsmnpc.card_master_calls(jsm_file)
    player = manager.add_card_game(jsm_file, npc(manager, "bghall_1", "seito5"), "Cards?\nYes\nNo", "Need 5 cards.")
    assert (player.entity_name, player.script_name) == ("seito5", "talk")
    # Rules from the card master (vars 292/293), its two calls copied from seito6's script
    assert player.params[PARAM_GAME_RULES].opcode == OPCODE_PSHM_B and player.params[PARAM_GAME_RULES].value == 292
    assert player.params[PARAM_TRADE_RULES].value == 293
    seito5 = npc(manager, "bghall_1", "seito5")
    start, end = jsmnpc.talk_bounds(jsm_file, seito5)
    talk = bytes(jsm_file.data)[jsm_file.offset_script + start * 4:jsm_file.offset_script + end * 4]
    assert calls["maeshori"] in talk and calls["shori"] in talk
    assert_sound(bytes(jsm_file.data), before, seito5.talk_script)
    messages = jsmnpc.player_messages(jsm_file, player)
    msd_file = manager.msd(jsm_file)
    assert [(use.role, msd_file.text(use.message_id)) for use in messages] == [
        (jsmnpc.ROLE_QUESTION, "Cards?\nYes\nNo"), (jsmnpc.ROLE_NOT_ENOUGH, "Need 5 cards.")]


def test_adding_keeps_the_unsaved_edits_of_the_map(manager):
    """Adding re-reads the map's code: an edit not saved yet on another player of the map stays."""
    from CCGroup.jsmcardgame import PARAM_RARE_CHANCE
    jsm_file = map_file(manager, "bghall_1")
    seito6 = next(player for player in jsm_file.players if player.entity_name == "seito6")
    seito6.params[PARAM_RARE_CHANCE].set_literal(99)
    seito6.set_clock(90, 3)
    manager.add_card_game(jsm_file, npc(manager, "bghall_1", "seito5"), "Cards?\nYes\nNo", "Need 5 cards.")
    seito6 = next(player for player in jsm_file.players if player.entity_name == "seito6")
    assert seito6.params[PARAM_RARE_CHANCE].value == 99 and seito6.params[PARAM_RARE_CHANCE].original_value == 80
    assert seito6.clock() == (90, 3) and seito6.is_modified()


def test_add_in_a_map_without_card_master_uses_the_region_rules(manager):
    jsm_file = map_file(manager, "bggate_2")
    assert not jsmnpc.has_card_master(jsm_file)
    s1 = npc(manager, "bggate_2", "s1")
    before = bytes(jsm_file.data)
    start, end = jsmnpc.talk_bounds(jsm_file, s1)
    original_talk = jsm_file.instructions()[start + 1:end]
    player = manager.add_card_game(jsm_file, s1, "Q\nYes\nNo", "N", region=4, on_no=jsmnpc.ON_NO_ORIGINAL)
    assert player.params[PARAM_GAME_RULES].value == 272 + 4  # Dollet rules
    assert player.params[PARAM_TRADE_RULES].value == 280 + 4
    # "No" goes on with the original talk, which follows the card game in the same script
    new_start, new_end = jsmnpc.talk_bounds(jsm_file, s1)
    talk = jsm_file.instructions()[new_start:new_end]
    assert new_start == start and talk[-len(original_talk):] == original_talk
    assert talk[-len(original_talk) - 1][0] == jsmnpc.OPCODE_UCON
    assert_sound(bytes(jsm_file.data), before, s1.talk_script)
    with pytest.raises(ValueError):
        jsmnpc.add_card_game(jsm_file, npc(manager, "bggate_2", "s1"), 0, 0)  # already plays cards


def test_saved_into_the_modified_folder_and_reloaded(manager, folders, game_data):
    vanilla, modified = folders
    manager.add_card_game(map_file(manager, "bggate_2"), npc(manager, "bggate_2", "s1"), "Play?\nYes\nNo", "5 cards!")
    msd_file = manager.msd(map_file(manager, "bghall_1"))
    msd_file.set_text(59, "Cards?\nYes\nNo")  # a vanilla card player's question, edited
    report = manager.save_all_report()
    assert [jsm_file.map_name for jsm_file in report.written] == ["bggate_2"]
    assert sorted(pathlib.Path(path).name for path in report.written_texts) == ["bggate_2.msd", "bghall_1.msd"]
    assert (vanilla / "mapdata" / "bg" / "bghall_1" / "bghall_1.msd").read_bytes() == \
        (FIELD / "bghall_1" / "bghall_1.msd").read_bytes()  # vanilla untouched

    reloaded = CardGameFolderManager(game_data)
    reloaded.load_folder(str(vanilla), str(modified))
    gate = map_file(reloaded, "bggate_2")
    assert [(player.entity_name, player.script_name) for player in gate.players] == [("s1", "talk")]
    texts = [reloaded.msd(gate).text(use.message_id) for use in jsmnpc.player_messages(gate, gate.players[0])]
    assert texts == ["Play?\nYes\nNo", "5 cards!"]
    assert reloaded.msd(map_file(reloaded, "bghall_1")).text(59) == "Cards?\nYes\nNo"
    assert not reloaded.has_modifications()


def test_added_npcs_get_their_own_deck_id(manager):
    from CCGroup import cardlocation
    from CCGroup.jsmcardgame import PARAM_DECK_ID
    gate = map_file(manager, "bggate_2")
    first = manager.add_card_game(gate, npc(manager, "bggate_2", "s1"), "Q\nYes\nNo", "N")
    second = manager.add_card_game(gate, npc(manager, "bggate_2", "s2"), "Q\nYes\nNo", "N")
    deck_ids = [first.params[PARAM_DECK_ID].value, second.params[PARAM_DECK_ID].value]
    assert deck_ids[0] != deck_ids[1]
    for deck_id in deck_ids:
        assert not cardlocation.is_reserved_location(deck_id)
        assert len(manager.deck_id_users(deck_id)) == 1  # only the NPC itself
    chosen = manager.add_card_game(map_file(manager, "bghall_1"), npc(manager, "bghall_1", "seito5"), "Q", "N",
                                   deck_id=31)
    assert chosen.params[PARAM_DECK_ID].value == 31  # an explicit Deck ID is kept (shared with seito6)


def test_add_after_the_npc_talk(manager):
    """The question goes right before the final RET of the NPC's own talk: the talk entry and its code
    stay, every way through it then asks, and the unsaved edits of the map follow the moved code."""
    from CCGroup.jsmcardgame import PARAM_RARE_CHANCE
    jsm_file = map_file(manager, "bghall_1")
    seito5 = npc(manager, "bghall_1", "seito5")
    assert jsmnpc.after_talk_problem(jsm_file, seito5) == "" and not jsmnpc.is_empty_talk(jsm_file, seito5)
    start, end = jsmnpc.talk_bounds(jsm_file, seito5)
    talk_code = jsm_file.instructions()[start:end]
    seito6 = next(player for player in jsm_file.players if player.entity_name == "seito6")
    seito6.params[PARAM_RARE_CHANCE].set_literal(99)
    seito6.set_clock(90, 3)
    player = manager.add_card_game(jsm_file, seito5, "Cards?\nYes\nNo", "Need 5 cards.",
                                   placement=jsmnpc.PLACEMENT_AFTER_TALK)
    assert jsmnpc.talk_bounds(jsm_file, seito5)[0] == start  # same talk entry
    instructions = jsm_file.instructions()
    new_end = jsmnpc.talk_bounds(jsm_file, seito5)[1]
    assert instructions[start:end - 1] == talk_code[:-1]  # its own code untouched...
    assert instructions[new_end - 1] == talk_code[-1] and instructions[new_end - 2][0] == jsmnpc.OPCODE_UCON
    assert start < (player.cardgame_file_offset - jsm_file.offset_script) // 4 < new_end  # ...then the question
    assert jsmnpc.OPCODE_PCTURN not in [opcode for opcode, _ in instructions[end - 1:new_end]]  # no extra turn
    assert player.params[PARAM_GAME_RULES].value == 292
    roles = [use.role for use in jsmnpc.player_messages(jsm_file, player)]
    assert roles[-2:] == [jsmnpc.ROLE_QUESTION, jsmnpc.ROLE_NOT_ENOUGH] and jsmnpc.ROLE_DIALOGUE in roles
    seito6 = next(player for player in jsm_file.players if player.entity_name == "seito6")
    assert seito6.params[PARAM_RARE_CHANCE].value == 99 and seito6.clock() == (90, 3)


def test_add_on_the_card_button(manager):
    """The vanilla card players' way: the NPC's talk script plays cards when the card button started it
    (I[0] == 1) and otherwise goes on with the untouched original talk."""
    jsm_file = map_file(manager, "bghall_1")
    seito5 = npc(manager, "bghall_1", "seito5")
    before = bytes(jsm_file.data)
    start, end = jsmnpc.talk_bounds(jsm_file, seito5)
    original_talk = jsm_file.instructions()[start + 1:end]
    player = manager.add_card_game(jsm_file, seito5, "Cards?\nYes\nNo", "Need 5 cards.",
                                   placement=jsmnpc.PLACEMENT_CARD_BUTTON)
    new_start, new_end = jsmnpc.talk_bounds(jsm_file, seito5)
    talk = jsm_file.instructions()[new_start:new_end]
    assert new_start == start
    assert [opcode for opcode, _ in talk[:6]] == [jsmnpc.OPCODE_LBL, OPCODE_PSHI_L, jsmnpc.OPCODE_PSHN_L,
                                                 jsmnpc.OPCODE_CAL, jsmnpc.OPCODE_JPF, jsmnpc.OPCODE_UCOFF]
    assert talk[1][1] == 0 and talk[2][1] == jsmnpc.CARD_BUTTON_TEMP
    other_button = 4 + talk[4][1]  # where the talk button goes: its own talk
    assert talk[other_button:] == original_talk
    assert talk[other_button - 1][0] == jsmnpc.OPCODE_RET  # the card game ends on its own
    assert jsmnpc.OPCODE_PCTURN in [opcode for opcode, _ in talk[:other_button]]
    assert new_start < (player.cardgame_file_offset - jsm_file.offset_script) // 4 < new_start + other_button
    assert_sound(bytes(jsm_file.data), before, seito5.talk_script)
    roles = [use.role for use in jsmnpc.player_messages(jsm_file, player)]
    assert [role for role in roles if role != jsmnpc.ROLE_DIALOGUE] == [jsmnpc.ROLE_QUESTION, jsmnpc.ROLE_NOT_ENOUGH]
    assert jsmnpc.ROLE_DIALOGUE in roles  # the lines of the talk button, as for the vanilla card players


PLACEMENTS = [(jsmnpc.PLACEMENT_CARD_BUTTON, jsmnpc.ON_NO_NOTHING), (jsmnpc.PLACEMENT_REPLACE, jsmnpc.ON_NO_NOTHING),
              (jsmnpc.PLACEMENT_REPLACE, jsmnpc.ON_NO_ORIGINAL), (jsmnpc.PLACEMENT_AFTER_TALK, jsmnpc.ON_NO_NOTHING)]


@pytest.mark.parametrize("placement, on_no", PLACEMENTS)
@pytest.mark.parametrize("map_name", MAPS)
def test_every_npc_of_a_map_loads_in_the_game(manager, map_name, placement, on_no):
    """One after the other, in the same file: each card game is added to an already modified script."""
    jsm_file = map_file(manager, map_name)
    added = 0
    for name in [entity.entity_name for entity in manager.npcs(jsm_file) if not entity.plays_cards()]:
        entity = npc(manager, map_name, name)
        if placement == jsmnpc.PLACEMENT_AFTER_TALK and jsmnpc.after_talk_problem(jsm_file, entity):
            continue
        before = bytes(jsm_file.data)
        manager.add_card_game(jsm_file, entity, "Q\nYes\nNo", "N", on_no=on_no, placement=placement)
        assert_sound(bytes(jsm_file.data), before, entity.talk_script)
        added += 1
    assert added > 1


def test_a_loop_of_the_original_talk_does_not_ask_again():
    """A jump back to the beginning of the talk stays in the talk: I[0] can be 1 again there (an answer)."""
    push, label, ret = jsmnpc.OPCODE_PSHN_L, jsmnpc.OPCODE_LBL, jsmnpc.OPCODE_RET
    code = [jsmedit.encode(label, 0), jsmedit.encode(push, 7), jsmedit.encode(jsmnpc.OPCODE_JMP, -1),
            jsmedit.encode(ret, 8)]
    data = bytes([0, 0, 0, 1]) + struct.pack("<HHHHH", 10, 14, 0, 0, len(code)) + struct.pack("<4I", *code)
    new = [jsmedit.encode(push, 1), jsmedit.encode(push, 2)]
    stays = jsmedit.instruction_words(bytes(jsmedit.insert_instructions(data, 1, new, jumps_run_them=False)))
    assert stays[4] == jsmedit.encode(jsmnpc.OPCODE_JMP, -1)
    again = jsmedit.instruction_words(bytes(jsmedit.insert_instructions(data, 1, new)))
    assert again[4] == jsmedit.encode(jsmnpc.OPCODE_JMP, -3)


@pytest.mark.parametrize("placement, on_no", PLACEMENTS[:3])
def test_a_card_game_appended_by_an_older_version_is_repaired(manager, folders, game_data, placement, on_no):
    """Older versions put the talk at the end of the file, which the game cannot load (the silent bcgate_1
    mechanic and the blue models): read again, the file is what the current version makes, to be saved."""
    vanilla, modified = folders
    jsm_file = map_file(manager, "bghall_1")
    vanilla_data = bytes(jsm_file.data)
    card_game, calls = jsmnpc.DEFAULT_CARD_GAME, jsmnpc.card_master_calls(jsm_file)
    if placement == jsmnpc.PLACEMENT_CARD_BUTTON:
        block = jsmnpc.build_card_button_block(1, 2, card_game, calls)
    else:
        block = jsmnpc.build_card_game_block(1, 2, card_game, calls, then_original=on_no == jsmnpc.ON_NO_ORIGINAL)
    to_original = placement == jsmnpc.PLACEMENT_CARD_BUTTON or on_no == jsmnpc.ON_NO_ORIGINAL
    broken = vanilla_data
    names = [entity.entity_name for entity in manager.npcs(jsm_file) if not entity.plays_cards()][:3]
    for name in reversed(names):  # several in one file, not in the order of the table
        broken = append_like_older_versions(broken, npc(manager, "bghall_1", name).talk_script, block, to_original)
    talks = sorted(npc(manager, "bghall_1", name).talk_script for name in names)
    assert jsmedit.out_of_order_scripts(broken) == talks
    assert all(len(loaded_by_the_game(broken)[talk]) == 1 for talk in talks)  # what the game made of them
    for name in names:
        jsmnpc.add_card_game(jsm_file, npc(manager, "bghall_1", name), 1, 2, placement=placement, on_no=on_no)
    assert jsmedit.put_scripts_in_order(broken) == bytes(jsm_file.data)

    target = modified / "mapdata" / "bg" / "bghall_1" / "bghall_1.jsm"
    target.parent.mkdir(parents=True)
    target.write_bytes(broken)
    reloaded = CardGameFolderManager(game_data)
    reloaded.load_folder(str(vanilla), str(modified))
    assert [repaired.map_name for repaired in reloaded.repaired_files()] == ["bghall_1"]
    assert reloaded.has_modifications() and target.read_bytes() == broken  # written by Save only
    reloaded.save_all()
    assert target.read_bytes() == bytes(jsm_file.data)
    assert reloaded.repaired_files() == [] and not reloaded.has_modifications()


def test_sound_files_are_left_alone(manager):
    for jsm_file in manager.all_files:
        assert jsm_file.nb_repaired_scripts == 0 and not jsm_file.is_modified()
        assert jsmedit.put_scripts_in_order(bytes(jsm_file.data)) == bytes(jsm_file.data)


def test_card_button_without_turning(manager):
    jsm_file = map_file(manager, "bghall_1")
    seito5 = npc(manager, "bghall_1", "seito5")
    manager.add_card_game(jsm_file, seito5, "Q\nYes\nNo", "N", placement=jsmnpc.PLACEMENT_CARD_BUTTON, turn=False)
    start, _ = jsmnpc.talk_bounds(jsm_file, seito5)
    own_talk = start + 4 + jsm_file.instructions()[start + 4][1]  # after the card game
    assert jsmnpc.OPCODE_PCTURN not in [opcode for opcode, _ in jsm_file.instructions()[start:own_talk]]


def test_after_talk_refused_when_the_talk_leaves_the_field(manager):
    jsm_file = map_file(manager, "bggate_2")
    jimin = npc(manager, "bggate_2", "jimin01")
    assert "leave the field" in jsmnpc.after_talk_problem(jsm_file, jimin)
    with pytest.raises(ValueError):
        manager.add_card_game(jsm_file, jimin, "Q\nYes\nNo", "N", placement=jsmnpc.PLACEMENT_AFTER_TALK)
    assert not manager.msd(jsm_file).is_modified()  # its two texts are taken back
