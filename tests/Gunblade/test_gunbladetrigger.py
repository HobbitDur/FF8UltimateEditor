"""Squall's gunblade trigger, read and moved through the AB lists (FF8GameData/dat/gunbladetrigger.py),
on the vanilla files: every Renzokuken of the exe and the weapon files' Attack."""
import pathlib

import pytest

from FF8GameData.dat import exeanimset
from FF8GameData.dat.gunbladetrigger import (GunbladeError, GunbladeTiming, UNITS_PER_FRAME, find_trigger_lists,
                                             list_bytes, parse_trigger_list, replace_trigger_list, swing_range,
                                             window_closes)
from FF8GameData.dat.sequencebake import bake_sequence, renzokuken_list_end

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXE = ROOT / "extracted_files" / "FF8_EN.exe"
WEAPON = ROOT / "extracted_files" / "battle" / "d0w000.dat"
RENZOKUKEN = (141, 159, 160, 161, 259, 332, 333, 334, 335, 336, 337, 339, 340, 341, 342, 343)

needs_exe = pytest.mark.skipif(not EXE.exists(), reason="extracted_files/FF8_EN.exe is missing")
needs_weapon = pytest.mark.skipif(not WEAPON.exists(), reason="extracted_files/battle/d0w000.dat is missing")


@pytest.fixture(scope="module")
def game_data():
    from FF8GameData.gamedata import GameData
    data = GameData(str(ROOT / "FF8GameData"))
    data.load_all()
    return data


@pytest.fixture(scope="module")
def vm(game_data):
    from FF8GameData.dat.sequencevm import entity_sequence_vm
    return entity_sequence_vm(game_data)


@pytest.fixture(scope="module")
def anim_sets():
    if not EXE.exists():
        pytest.skip("extracted_files/FF8_EN.exe is missing")
    return exeanimset.read_exe_anim_sets(EXE.read_bytes())


def set_timing(vm, anim_sets, effect_id, **kwargs):
    anim_set = anim_sets[exeanimset.anim_set_info(effect_id)]
    counts = [data[0] if data else 0 for data in exeanimset.split_animation_section(anim_set.body)]
    sequences = {index + 1: data for index, data in enumerate(anim_set.sequence_list())}
    return GunbladeTiming(vm, sequences, counts, 1, effect_id=effect_id, related_seq_ids=[2], **kwargs)


def test_ab_list_is_read_not_played(vm):
    """AB 01, then ids up to A1: the list is skipped, the op code after it runs on the same frame."""
    sequence = bytes([0xAB, 0x01, 0x00, 0x01, 0xA0, 0x02, 0xA1, 0x00, 0xA2])
    assert renzokuken_list_end(sequence, 0) == 7
    trigger_list = parse_trigger_list(sequence, 0)
    assert trigger_list.show_bar and trigger_list.groups == [[0, 1], [2]]
    assert trigger_list.to_bytes() == sequence[:7]
    result = bake_sequence(vm, {1: sequence}, 1, [3, 4, 5], follow_chain=False)
    assert result.frame_list[0].anim_id == 0       # animation 0 starts on the AB's frame


def test_window_closes_follow_the_game_formula():
    counts = [10, 4, 4, 8, 8]
    # group 0 = 18 frames (+3: AB counts from 1, the build adds 2), group 1 = 8: close at 4 * 21 and 4 * 29
    assert window_closes([[0, 1, 2], [3], [4]], counts.__getitem__) == [84, 116]
    # FF8Battle30 counts (2n + 1) / 2 frames of a 30 fps set
    assert window_closes([[0], [1]], [21, 8].__getitem__, real30=True) == [4 * (3 + 11)]


def test_attack_window_opens_where_the_game_put_it():
    """Vanilla Squall's Attack from far (14 + 4 + 5 + 2 frames): AutoTest read HitWindowEnd = 85 in game."""
    counts = {32: 14, 34: 4, 39: 5, 40: 2, 41: 4, 36: 5, 37: 4, 38: 5}
    assert window_closes([[32, 34, 39, 40], [41, 36, 37, 38]], counts.__getitem__)[0] - 27 == 85


@needs_exe
@pytest.mark.parametrize("effect_id", RENZOKUKEN)
def test_vanilla_windows_close_two_frames_into_each_hit(vm, anim_sets, effect_id):
    timing = set_timing(vm, anim_sets, effect_id)
    assert not timing.problem
    assert timing.hits
    # 340 (Ultimecia final) and 341 (Jumbo Cactuar) play their 7th hit off its window in vanilla too
    special = {340: {6}, 341: {6}}.get(effect_id, set())
    for hit in timing.hits:
        if hit.anim_start is None or hit.index in special:
            continue
        assert hit.close - hit.anim_start == 2 * UNITS_PER_FRAME   # elapsed 19 of 27, as traced in game
        assert hit.apply > hit.close                               # the number shows after the hit is applied
        assert hit.damage_sites


@needs_exe
def test_follow_rule_gives_back_vanilla_damage_bytes(vm, anim_sets):
    timing = set_timing(vm, anim_sets, 160)
    for hit in timing.hits:
        assert timing.follow_damage_value(hit.index) == hit.damage_sites[0].value == 5


@needs_exe
def test_moving_one_window_keeps_the_others_and_both_sequences(vm, anim_sets):
    timing = set_timing(vm, anim_sets, 160)
    before = [hit.close for hit in timing.hits]
    timing.move_window(0, 2 * UNITS_PER_FRAME)
    assert [hit.close for hit in timing.hits] == [before[0] + 8] + before[1:]
    assert [hit.anim_start for hit in timing.hits] == [hit.anim_start for hit in set_timing(vm, anim_sets, 160).hits]
    lists = timing.trigger_lists()
    assert len(lists) == 2 and lists[0].groups == lists[1].groups   # sequences 1 and 2 alike
    timing.follow_damage(0)
    assert timing.hits[0].apply >= timing.hits[0].close + 7


@needs_exe
def test_a_position_the_counts_cannot_reach_asks_for_a_timing_animation(vm, anim_sets):
    timing = set_timing(vm, anim_sets, 160)
    with pytest.raises(GunbladeError, match="timing animation"):
        timing.move_window(0, UNITS_PER_FRAME)      # group 1 would need 7 frames: no animation set adds up to it
    timing.frame_count_list.append(1)               # the tool adds a 1-frame animation
    timing.move_window(0, UNITS_PER_FRAME)
    assert timing.hits[0].close - timing.hits[0].anim_start == 3 * UNITS_PER_FRAME


@needs_exe
def test_damage_byte_is_written_in_every_sequence(vm, anim_sets):
    timing = set_timing(vm, anim_sets, 160)
    timing.set_damage_value(2, 8)
    for site in timing.hits[2].damage_sites:
        assert timing.sequence_by_id[site.seq_id][site.offset] == 8
    assert {site.seq_id for site in timing.hits[2].damage_sites} == {1, 2}
    with pytest.raises(GunbladeError, match="8 frames"):       # frame 9 of an 8-frame animation never comes
        timing.set_damage_value(2, 9)


@needs_exe
@pytest.mark.parametrize("effect_id", RENZOKUKEN)
def test_a_followed_window_never_loses_a_damage(vm, anim_sets, effect_id):
    """Every hit moved as late as its damage can follow: each hit keeps its animation and shows its damage
    after its window closes (a byte past the animation's frames would hand it to the next hit)."""
    vanilla = set_timing(vm, anim_sets, effect_id)
    kept = [(hit.anim_id, hit.anim_start) for hit in vanilla.hits]
    for index in range(len(vanilla.hits)):
        timing = set_timing(vm, anim_sets, effect_id)
        timing.frame_count_list.append(1)
        if not timing.hits[index].damage_sites:
            assert (effect_id, index) == (340, 6)      # the only damage not timed by a byte the tool knows
            continue
        closes = [hit.close for hit in timing.hits]
        latest = timing.latest_following_close(index)
        if latest is None:      # timed by a pause (B9): no limit, the action gets longer when it has to
            assert timing.hits[index].damage_sites[0].kind == 'wait'
            room = [close - UNITS_PER_FRAME - closes[index] for close in closes[index + 1:]] or [6 * UNITS_PER_FRAME]
            timing.move_window(index, min(room[0], 6 * UNITS_PER_FRAME))
            timing.follow_damage(index, timing.hits[index].damage_sites[0].value)
            assert [hit.anim_id for hit in timing.hits] == [hit.anim_id for hit in vanilla.hits]
            assert timing.hits[index].apply > timing.hits[index].close
            continue
        latest = min([latest] + [close - UNITS_PER_FRAME for close in closes[index + 1:]])
        timing.move_window(index, latest - closes[index])
        timing.follow_damage(index)
        assert [(hit.anim_id, hit.anim_start) for hit in timing.hits] == kept
        assert timing.hits[index].apply > timing.hits[index].close
        assert all(hit.apply == before.apply for hit, before in zip(timing.hits, vanilla.hits) if hit.index != index)


def test_resized_list_keeps_jumps(vm):
    """A list that grows: the jump over it still lands on its command."""
    sequence = bytes([0xE6, 0x08, 0xAB, 0x00, 0x00, 0xA0, 0x01, 0xA1, 0x02, 0xA2])
    trigger_list = find_trigger_lists(vm, sequence)[0]
    new = replace_trigger_list(vm, sequence, trigger_list, [[0, 0, 1], [1]])
    assert new == bytes([0xE6, 0x0A]) + list_bytes(False, [[0, 0, 1], [1]]) + bytes([0x02, 0xA2])


@needs_weapon
def test_attack_lists_move_together(vm, game_data):
    from FF8GameData.dat.monsteranalyser import MonsterAnalyser
    from FF8GameData.dat.sequencebake import sequence_dict_from_section
    weapon = MonsterAnalyser(game_data)
    weapon.load_file_data(str(WEAPON), game_data)
    weapon.analyse_loaded_data(game_data)
    counts = [len(animation.frames) for animation in weapon.animation_data.animations]
    timing = GunbladeTiming(vm, sequence_dict_from_section(weapon.seq_animation_data), counts, 13)
    assert len(timing.hits) == 1 and timing.hits[0].damage_sites[0].kind == 'wait'
    lists = timing.trigger_lists()
    assert len(lists) == 2                           # the near and far branches
    closes = [window_closes(item.groups, timing.frame_count)[0] for item in lists]
    timing.move_window(0, -UNITS_PER_FRAME)
    assert [window_closes(item.groups, timing.frame_count)[0] for item in timing.trigger_lists()] == \
        [close - UNITS_PER_FRAME for close in closes]


def test_swing_range():
    assert swing_range([1, 2, 30, 50, 25, 3]) == (2, 5)
    assert swing_range([0, 0]) is None
    assert swing_range([12, 20, 9], min_peak=30) is None        # the blade hardly turns
    assert swing_range([0, 143, 0, 0, 143, 0]) == (1, 2)        # as fast twice: the first one


@needs_weapon
def test_weapon_file_keeps_everything_but_the_changed_sequence():
    import struct
    from FF8GameData.dat.exeanimset import split_sequence_section
    from FF8GameData.dat.gunbladetrigger import replace_dat_sequences
    data = WEAPON.read_bytes()
    assert replace_dat_sequences(data, {}) == data
    count = struct.unpack_from("<I", data, 0)[0]
    offsets = struct.unpack_from(f"<{count + 1}I", data, 4)
    sequences = split_sequence_section(data[offsets[3]:offsets[4]])
    new = replace_dat_sequences(data, {13: sequences[12] + bytes([0xA2, 0xA2])})
    new_offsets = struct.unpack_from(f"<{count + 1}I", new, 4)
    assert new[new_offsets[4]:] == data[offsets[4]:]          # the sections after it, moved
    assert new[4 * (count + 2):new_offsets[3]] == data[4 * (count + 2):offsets[3]]
    new_sequences = split_sequence_section(new[new_offsets[3]:new_offsets[4]])
    assert new_sequences[12] == sequences[12] + bytes([0xA2, 0xA2])
    for index, sequence in enumerate(sequences):
        if index != 12:
            assert new_sequences[index].rstrip(b"\0") == sequence.rstrip(b"\0")   # padding aside
