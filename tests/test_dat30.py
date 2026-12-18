"""Tests for the real 30 fps conversion of a battle .dat (FF8GameData/dat/dat30.py, wired into
IfritManager.convert_file_list_to_fps at 30 fps and Ifrit3D's "Convert ALL animations").

A converted file is played by FFNx True30FPS with the animation reader and the sequence VM on
every 30 Hz host frame: every animation must have exactly 2n frames, every sequence must be
rewritten (seqrewrite30), and a character body and its weapons must stay in lockstep.
"""
import pathlib
import shutil

import pytest

from FF8GameData.dat import dat30
from FF8GameData.dat.animsplitter import rewrite_sequence_list_for_split
from FF8GameData.dat.monsteranalyser import MonsterAnalyser
from FF8GameData.dat.seqrewrite30 import rewrite_sequence_dict
from FF8GameData.dat.sequencevm import entity_sequence_vm
from FF8GameData.monsterdata import Animation, AnimationSection
from Ifrit.ifritmanager import IfritManager
from tests.dat30_verifier import read_sequence_dict, read_frame_count_list, verify_sequence

PROJECT_ROOT = pathlib.Path(__file__).parent.parent
BATTLE_PATH = PROJECT_ROOT / "extracted_files" / "battle"
pytestmark = pytest.mark.skipif(not (BATTLE_PATH / "c0m001.dat").exists(),
                                reason="extracted battle files not available")


@pytest.fixture(scope="module")
def manager():
    return IfritManager(str(PROJECT_ROOT / "FF8GameData"))


@pytest.fixture(scope="module")
def vm(manager):
    return entity_sequence_vm(manager.game_data)


def _copy(tmp_path, *name_list):
    """Never convert the real extracted files: work on copies."""
    path_list = []
    for name in name_list:
        shutil.copy(BATTLE_PATH / name, tmp_path / name)
        path_list.append(str(tmp_path / name))
    return path_list


def _load(manager, path):
    monster = MonsterAnalyser(manager.game_data)
    monster.load_file_data(str(path), manager.game_data)
    monster.analyse_loaded_data(manager.game_data)
    return monster


def _verify_file(vm, original_path, converted_path, frames=None, anim_alias=None):
    """{seq id: problems} of every sequence of a converted file against the vanilla one."""
    original, converted = original_path.read_bytes(), pathlib.Path(converted_path).read_bytes()
    sequence_15, sequence_30 = read_sequence_dict(original), read_sequence_dict(converted)
    frame_15 = frames[0] if frames else read_frame_count_list(original)
    frame_30 = frames[1] if frames else read_frame_count_list(converted)
    problem = {}
    for seq_id, data in sequence_15.items():
        if data:
            problem_list = verify_sequence(vm, sequence_15, sequence_30, seq_id, frame_15, frame_30,
                                           anim_alias=anim_alias, drift_per_tick=1)
            if problem_list:
                problem[seq_id] = problem_list
    return problem


class TestSplitAndRewriteCompose:
    """The sequences are rewritten first, then a too-long animation is split (the splitter
    inserts the part ids). Both orders give the same bytes on the three vanilla animations
    that need a split, and the result plays like the original."""

    @pytest.mark.parametrize("name, anim_id", [("c0m091.dat", 27), ("c0m131.dat", 27),
                                               ("c0m114.dat", 32)])
    def test_the_two_orders_give_the_same_sequences(self, manager, vm, name, anim_id):
        data = (BATTLE_PATH / name).read_bytes()
        sequence = read_sequence_dict(data)
        new_id = len(read_frame_count_list(data))

        def as_section(by_id):
            return {'seq_animation_data': [{'id': k, 'data': bytearray(v)} for k, v in by_id.items()]}

        rewritten, _ = rewrite_sequence_dict(vm, sequence)            # rewrite, then split
        section = as_section(rewritten)
        rewrite_sequence_list_for_split(manager.game_data, section, anim_id, [new_id])
        rewrite_then_split = {s['id']: bytes(s['data']) for s in section['seq_animation_data']}

        section = as_section(sequence)                                # split, then rewrite
        rewrite_sequence_list_for_split(manager.game_data, section, anim_id, [new_id])
        split_then_rewrite, _ = rewrite_sequence_dict(
            vm, {s['id']: bytes(s['data']) for s in section['seq_animation_data']})
        assert rewrite_then_split == split_then_rewrite

    def test_the_split_and_rewritten_file_plays_like_the_original(self, manager, vm, tmp_path):
        path = _copy(tmp_path, "c0m091.dat")[0]   # Elvoret: animation 27 is 140 frames
        report = manager.convert_file_list_to_fps([path], 30)[0]
        assert report['error'] == "" and report['skipped_list'] == []
        anim_id, nb_frame, nb_part, new_id_list = report['split_list'][0]
        assert (anim_id, nb_frame, nb_part) == (27, 140, 2)
        frames = read_frame_count_list(pathlib.Path(path).read_bytes())
        assert frames[27] + frames[new_id_list[0]] == 280
        problem = _verify_file(vm, BATTLE_PATH / "c0m091.dat", path,
                               anim_alias={new_id: 27 for new_id in new_id_list})
        assert problem == {}


class TestMonster:

    def test_every_animation_gets_2n_frames_and_the_sequences_are_rewritten(self, manager, vm,
                                                                            tmp_path):
        path = _copy(tmp_path, "c0m000.dat")[0]
        report = manager.convert_file_list_to_fps([path], 30)[0]
        assert report['error'] == ""
        assert report['real30']
        before = read_frame_count_list((BATTLE_PATH / "c0m000.dat").read_bytes())
        after = read_frame_count_list(pathlib.Path(path).read_bytes())
        assert after == [2 * n for n in before]
        assert report['sequence_report'].count().get('rewritten')
        assert _verify_file(vm, BATTLE_PATH / "c0m000.dat", path) == {}

    def test_the_other_sections_are_untouched(self, manager, tmp_path):
        path = _copy(tmp_path, "c0m001.dat")[0]
        manager.convert_file_list_to_fps([path], 30)
        original, converted = _load(manager, BATTLE_PATH / "c0m001.dat"), _load(manager, path)
        for index in (1, 2, 4, 7, 8, 9, 10, 11):   # skeleton ... textures (not the camera)
            assert bytes(converted.section_raw_data[index]) == bytes(original.section_raw_data[index]), index

    def test_the_camera_durations_double(self, manager, tmp_path):
        from FF8GameData.dat.cameracollection import parse_camera_collection
        path = _copy(tmp_path, "c0m001.dat")[0]
        report = manager.convert_file_list_to_fps([path], 30)[0]
        assert report['camera_report'] is not None and report['camera_report'].nb_keyframe
        original, converted = _load(manager, BATTLE_PATH / "c0m001.dat"), _load(manager, path)

        def durations(monster):
            collection = parse_camera_collection(bytes(monster.section_raw_data[6]))
            return [frame.duration.get() for camera_set in collection.sets
                    for animation in camera_set.animations for block in animation.blocks
                    for frame in block.frames]
        assert durations(converted) == [2 * d for d in durations(original)]
        assert len(converted.section_raw_data[6]) == len(original.section_raw_data[6])

    def test_the_slow_limit_no_longer_applies(self, manager, tmp_path):
        """c0m083 animation 20 (116 frames) is played by the idle: Slow-limited to 128 frames
        for an interpolation-only file, but on a converted model FFNx emulates Slow by a hold:
        only the byte limit counts, so it gets 232 frames, unsplit."""
        path = _copy(tmp_path, "c0m083.dat")[0]
        report = manager.convert_file_list_to_fps([path], 30)[0]
        assert report['skipped_list'] == [] and report['split_list'] == []
        assert read_frame_count_list(pathlib.Path(path).read_bytes())[20] == 232

    def test_a_single_pose_animation_gets_two_frames(self, manager):
        monster = _load(manager, BATTLE_PATH / "c0m001.dat")
        animation = monster.animation_data.animations[0]
        animation.frames = animation.frames[:1]
        dat30._double_animation(animation, monster.bone_data.bones, False, None)
        assert len(animation.frames) == 2

    def test_converting_twice_is_warned_not_blocked(self, manager, tmp_path):
        """Nothing in the file marks it as converted (FFNx expects every file converted): a
        second conversion is only warned about, by a heuristic, never refused."""
        path = _copy(tmp_path, "c0m001.dat")[0]
        first = manager.convert_file_list_to_fps([path], 30)[0]
        assert first['warning_list'] == []
        second = manager.convert_file_list_to_fps([path], 30)[0]
        assert any("already converted" in warning for warning in second['warning_list'])

    def test_no_vanilla_file_looks_converted(self, manager):
        for name in ("c0m001.dat", "c0m125.dat", "c0m091.dat", "d0c000.dat"):
            monster = _load(manager, BATTLE_PATH / name)
            from FF8GameData.dat.animloopdetector import analyse_animation_usage
            kind_dict = analyse_animation_usage(manager.game_data, monster)['kind_dict']
            assert not dat30.looks_already_converted(monster, kind_dict), name

    def test_the_offset_tables_stay_vanilla_shaped(self, manager, tmp_path):
        """No marker: the first animation / sequence starts right after its offset table."""
        path = _copy(tmp_path, "c0m001.dat")[0]
        manager.convert_file_list_to_fps([path], 30)
        converted = _load(manager, path)
        animation = bytes(converted.section_raw_data[3])
        nb = int.from_bytes(animation[:4], "little")
        assert int.from_bytes(animation[4:8], "little") == 4 + 4 * nb
        sequence = bytes(converted.section_raw_data[5])
        nb = int.from_bytes(sequence[:2], "little")
        offset_list = [int.from_bytes(sequence[2 + 2 * i:4 + 2 * i], "little") for i in range(nb)]
        assert min(o for o in offset_list if o) == 2 + 2 * nb


class TestChainedCut:
    """An animation the sequences always cut to another one ends toward that one's first frame
    (FF8GameData/dat/animchain.py), not back toward its own start nor on a held pose."""

    def test_the_followers_are_read_from_the_sequences(self, manager):
        from FF8GameData.dat.animchain import analyse_animation_chain
        ward = _load(manager, BATTLE_PATH / "daw039.dat")
        ward.origin_path = str(BATTLE_PATH / "daw039.dat")
        chain = analyse_animation_chain(manager.game_data, ward)
        assert chain[29] == 30          # the attack: 29 (A0, back from the target) -> 30 (landing)
        assert 0 not in chain           # the idle loops
        assert 30 not in chain          # the attack ends (A2): the next sequence is the battle's
        selphie = _load(manager, BATTLE_PATH / "d5w028.dat")
        selphie.origin_path = str(BATTLE_PATH / "d5w028.dat")
        # her wind-up 8 leads to 9, 23 and 29 (same first pose) but also to 18
        assert 8 not in analyse_animation_chain(manager.game_data, selphie)
        # a body reads its weapon's sequences and takes the same decisions (single followers only:
        # Ward's 10 is followed by 1 or by others starting like it in the weapon, not in the body)
        assert 10 not in chain
        body = _load(manager, BATTLE_PATH / "dac021.dat")
        body.origin_path = str(BATTLE_PATH / "dac021.dat")
        assert analyse_animation_chain(manager.game_data, body) == chain

    def test_a_charge_pose_waiting_for_the_spell_is_a_loop(self, manager, tmp_path):
        """Bomb's magic: `05 A0 05` repeats anim 5 until the spell is ready (flag 0x10), then the throw
        (6). Blended toward 6, the last frame drew his body 40 degrees away on every loop."""
        from FF8GameData.dat.animchain import analyse_animation_chain
        bomb = _load(manager, BATTLE_PATH / "c0m043.dat")
        chain = analyse_animation_chain(manager.game_data, bomb)
        assert not {5, 13, 18} & set(chain)     # magic, physical attack and Suicide, Bomb Expand
        assert chain[4] == 5 and chain[6] == 7  # the animations around the wait keep their follower
        copy, = _copy(tmp_path, "c0m043.dat")
        assert [r['error'] for r in manager.convert_file_list_to_fps([copy], 30)] == [""]
        body = lambda frame: frame.rotation_vector_data[0][0].get_rotate_deg()
        vanilla = [body(f) for f in bomb.animation_data.animations[5].frames]
        frames = _load(manager, copy).animation_data.animations[5].frames
        assert len(frames) == 2 * len(vanilla)
        assert abs(body(frames[-1]) - (vanilla[-1] + vanilla[0]) / 2) < 0.2

    def test_a_pose_waiting_for_the_spell_is_a_loop_for_a_body_and_its_weapon(self, manager):
        """Squall's 24 (sequence 15) waits too: his body and his weapons take the same decision."""
        from FF8GameData.dat.animchain import analyse_animation_chain
        for name in ("d0c000.dat", "d0w000.dat"):
            model = _load(manager, BATTLE_PATH / name)
            model.origin_path = str(BATTLE_PATH / name)
            assert 24 not in analyse_animation_chain(manager.game_data, model)

    def test_ward_lands_without_swinging_back(self, manager, tmp_path):
        vanilla = _load(manager, BATTLE_PATH / "dac021.dat").animation_data.animations
        body, weapon = _copy(tmp_path, "dac021.dat", "daw039.dat")
        report_list = manager.convert_file_list_to_fps([body, weapon], 30)
        assert [r['error'] for r in report_list] == ["", ""]
        converted = _load(manager, body).animation_data.animations
        root = lambda frame: [p.get_pos_raw() for p in frame.position]
        frames = converted[29].frames
        assert len(frames) == 2 * len(vanilla[29].frames)
        assert root(frames[-2]) == root(vanilla[29].frames[-1])
        # half-way to the landing's first frame: [-143, -835, -1900] -> [-191, -757, -210]
        middle = [(a + b) / 2 for a, b in zip(root(vanilla[29].frames[-1]), root(vanilla[30].frames[0]))]
        assert all(abs(a - b) <= 1 for a, b in zip(root(frames[-1]), middle))
        # a one-shot the sequence ends on still holds its last pose
        assert root(converted[30].frames[-1]) == root(vanilla[30].frames[-1])

    def test_ward_way_back_keeps_its_vanilla_divisor(self, manager, tmp_path):
        """The way back is `start * (1 - current_frame / total_frames)` over anim 29's frames. The game
        counts current_frame from 1 to total_frames on those ticks, so it already ends on his spot: the
        converted sequence still divides by total_frames (D3 0A), as vanilla does."""
        body, weapon = _copy(tmp_path, "dac021.dat", "daw039.dat")
        report_list = manager.convert_file_list_to_fps([body, weapon], 30)
        assert [r['error'] for r in report_list] == ["", ""]
        from FF8GameData.dat.sequencebake import sequence_dict_from_section
        sequence = sequence_dict_from_section(_load(manager, weapon).seq_animation_data)[13]
        assert bytes.fromhex("CF 09 E5 FE C3 FE D3 0A") in sequence

    def test_a_cut_that_moves_the_entity_is_recorded_with_its_move(self, manager, vm):
        """Squall's attack: the run (anim 32) carries him 2078 forward in its root, then anim 34
        starts at root -286 while the sequence puts the entity 1692 forward on that same tick
        (E5 0F). The cut moves the entity: a root blended toward 34's first frame drew him 896
        back for one tick as he reached the target. The slash 36 -> 37 runs through a movement
        loop (one more step of it, not a jump) and Ward's landing does not move him."""
        from FF8GameData.dat.animchain import analyse_animation_chain, get_animation_chain_dict
        from FF8GameData.dat.sequencebake import (BattleContext, bake_sequence,
                                                  sequence_dict_from_section)
        body = _load(manager, BATTLE_PATH / "d0c000.dat")
        body.origin_path = str(BATTLE_PATH / "d0c000.dat")
        chain = analyse_animation_chain(manager.game_data, body)
        assert chain[32] == 34 and chain[36] == 37
        assert 32 in chain.moved_set and 36 not in chain.moved_set
        # 1692, not 1756: the run counts its frames read (C3 09 = shown + 1), so its last tick is one step further
        assert chain.moved_dict[32] == (0, 0, -1692)
        weapon = _load(manager, BATTLE_PATH / "d0w000.dat")
        weapon.origin_path = str(BATTLE_PATH / "d0w000.dat")
        assert analyse_animation_chain(manager.game_data, weapon).moved_set == chain.moved_set
        ward = _load(manager, BATTLE_PATH / "daw039.dat")
        ward.origin_path = str(BATTLE_PATH / "daw039.dat")
        assert 29 not in analyse_animation_chain(manager.game_data, ward).moved_set
        # a plain dict still works: no cut is known to move
        assert dat30.chain_frame_dict(body.animation_data.animations, {32: 34})[32].position[2].get_pos_raw() == -286
        # the move, in the skeleton's units (scale 175): 34's first root seen from the run's place
        frame = dat30.chain_frame_dict(body.animation_data.animations, chain, body.bone_data.unknown00)[32]
        assert body.bone_data.unknown00 == 175
        assert frame.position[2].get_pos_raw() == -286 + round(-1692 * 256 / 175)
        # scale unknown: the run's own last root is kept, never a step back
        frame = dat30.chain_frame_dict(body.animation_data.animations, chain)[32]
        assert frame.position[2].get_pos_raw() == -2078

    def test_squall_reaches_the_target_without_a_step_back(self, manager, tmp_path):
        """Where Squall stands (E5 0F forward offset + body root z * 175 / 256, negative = toward
        the target) on every 30 Hz tick of his attack: as the run ends he goes on toward the
        target, the in-between after the run's last frame half-way through the 531-unit jump
        vanilla makes in one 1/15 s step (no step back, no standstill before the whole jump)."""
        from FF8GameData.dat.sequencebake import BattleContext, bake_sequence, sequence_dict_from_section
        vanilla = _load(manager, BATTLE_PATH / "d0c000.dat").animation_data.animations
        body, weapon = _copy(tmp_path, "d0c000.dat", "d0w000.dat")
        report_list = manager.convert_file_list_to_fps([body, weapon], 30)
        assert [r['error'] for r in report_list] == ["", ""]
        root = lambda frame: [p.get_pos_raw() for p in frame.position]
        for path, model in ((body, "d0c000.dat"), (weapon, "d0w000.dat")):
            vanilla_run = _load(manager, BATTLE_PATH / model).animation_data.animations[32].frames
            run = _load(manager, path).animation_data.animations[32].frames
            assert root(run[-2]) == root(vanilla_run[-1])
            angles = lambda frame: [r.get_rotate_raw() for bone in frame.rotation_vector_data for r in bone]
            assert angles(run[-1]) != angles(run[-2])  # the bones still turn toward 34
        animations = _load(manager, body).animation_data.animations
        sequences = sequence_dict_from_section(_load(manager, weapon).seq_animation_data)
        result = bake_sequence(manager.game_data, sequences, 13, [len(a.frames) for a in animations],
                               BattleContext(is_monster=False), follow_chain=False)
        forward = [frame.position[2] + animations[frame.anim_id].frames[frame.anim_frame].position[2].get_pos_raw()
                   * 175 / 256 for frame in result.frame_list]
        arrival = next(i for i, frame in enumerate(result.frame_list) if frame.anim_id == 34
                       and result.frame_list[i - 1].anim_id == 32)
        run_end, between, landed = forward[arrival - 2:arrival + 1]
        assert round(run_end) == -1421 and round(landed) == -1920
        # within 16 units (3% of the jump): the vanilla run measures the cut move one 30 fps step shorter
        # than the converted run lands it, since the frame counter reads the frames read (C3 09)
        assert abs(between - (run_end + landed) / 2) < 0.04 * abs(landed - run_end)
        assert root(vanilla[34].frames[0])[2] == -286

    def test_a_teleport_cut_snaps_instead_of_a_ghost_half_way(self, manager):
        """c0m106 anim 26 -> 27: the sequence moves the entity 2800 forward on the cut tick after a
        last root step of 8 (a teleport, far more than TELEPORT_RATIO times the step): the
        in-between keeps 26's own last root, the jump all on the next tick as at 15 fps, instead
        of drawing the monster half-way where it never is. Squall's leap (2.8x) still blends."""
        from FF8GameData.dat.animchain import analyse_animation_chain
        monster = _load(manager, BATTLE_PATH / "c0m106.dat")
        monster.origin_path = str(BATTLE_PATH / "c0m106.dat")
        chain = analyse_animation_chain(manager.game_data, monster)
        assert chain[26] == 27 and chain.moved_dict.get(26) is not None
        animations = monster.animation_data.animations
        frame = dat30.chain_frame_dict(animations, chain, monster.bone_data.unknown00)[26]
        root = lambda f: [p.get_pos_raw() for p in f.position]
        assert root(frame) == root(animations[26].frames[-1])
        body = _load(manager, BATTLE_PATH / "d0c000.dat")
        body.origin_path = str(BATTLE_PATH / "d0c000.dat")
        squall = dat30.chain_frame_dict(body.animation_data.animations,
                                        analyse_animation_chain(manager.game_data, body), 175)[32]
        assert squall.position[2].get_pos_raw() == -286 + round(-1692 * 256 / 175)


class TestCharacterFamily:

    def test_body_and_weapon_stay_in_lockstep(self, manager, vm, tmp_path):
        body, weapon = _copy(tmp_path, "d0c000.dat", "d0w000.dat")
        report_list = manager.convert_file_list_to_fps([body, weapon], 30)
        assert [r['error'] for r in report_list] == ["", ""]
        body_frames = read_frame_count_list(pathlib.Path(body).read_bytes())
        assert body_frames == read_frame_count_list(pathlib.Path(weapon).read_bytes())
        vanilla = read_frame_count_list((BATTLE_PATH / "d0c000.dat").read_bytes())
        assert body_frames == [2 * n for n in vanilla]
        # only the weapon carries the sequences
        assert report_list[0]['sequence_report'] is None
        assert report_list[1]['sequence_report'] is not None
        assert _verify_file(vm, BATTLE_PATH / "d0w000.dat", weapon) == {}
        # the body's camera (section 5) is converted, the weapon has none
        assert report_list[0]['camera_report'].nb_keyframe and report_list[1]['camera_report'] is None
        # a converted pair no longer fits the vanilla 64 KB party slot: the user is told
        assert any("party slot" in warning for warning in report_list[0]['warning_list'])

    def test_the_battle_entry_blocks_are_doubled(self, manager, tmp_path):
        body, weapon = _copy(tmp_path, "d0c000.dat", "d0w000.dat")
        manager.convert_file_list_to_fps([body, weapon], 30)
        for path, index in ((body, 7), (weapon, 8)):
            monster = _load(manager, path)
            section = AnimationSection()
            section.analyze(bytes(monster.section_raw_data[index]), monster.bone_data)
            assert [len(a.frames) for a in section.animations] == [80], path   # 40 -> 80

    def test_a_reduced_weapon_is_converted_with_its_body(self, manager, vm, tmp_path):
        """Zell's d1w (no animation section) carries the pair's sequences."""
        body, weapon = _copy(tmp_path, "d1c003.dat", "d1w008.dat")
        report_list = manager.convert_file_list_to_fps([body, weapon], 30)
        assert [r['error'] for r in report_list] == ["", ""]
        frames = read_frame_count_list((BATTLE_PATH / "d1c003.dat").read_bytes())
        assert _verify_file(vm, BATTLE_PATH / "d1w008.dat", weapon,
                            frames=(frames, [2 * n for n in frames])) == {}

    def test_a_refused_member_leaves_the_whole_family_untouched(self, manager, tmp_path,
                                                                monkeypatch):
        body, weapon = _copy(tmp_path, "d0c000.dat", "d0w000.dat")
        before = {path: pathlib.Path(path).read_bytes() for path in (body, weapon)}
        original = manager.convert_loaded_monster_to_real30

        def refuse_the_weapon(monster, *args, **kwargs):
            if monster.origin_path.endswith("d0w000.dat"):
                return "refused for the test"
            return original(monster, *args, **kwargs)

        monkeypatch.setattr(manager, "convert_loaded_monster_to_real30", refuse_the_weapon)
        report_list = manager.convert_file_list_to_fps([body, weapon], 30)
        assert all(report['error'] for report in report_list)
        for path, data in before.items():
            assert pathlib.Path(path).read_bytes() == data, "the family must stay untouched"

    def test_an_empty_placeholder_does_not_block_its_family(self, manager, tmp_path):
        """d0w007.dat is Squall's unused, empty weapon slot."""
        body, weapon, placeholder = _copy(tmp_path, "d0c000.dat", "d0w000.dat", "d0w007.dat")
        report_list = manager.convert_file_list_to_fps([body, weapon, placeholder], 30)
        assert report_list[0]['error'] == "" and report_list[1]['error'] == ""
        assert report_list[2]['error']
        assert pathlib.Path(body).read_bytes() != (BATTLE_PATH / "d0c000.dat").read_bytes()


    @staticmethod
    def _model_rotations(model):
        """{anim id: [[rotation in the model's space of each bone] per frame]} and the bones' parents."""
        from FF8GameData.monsterdata import Animation
        parent_list = [None if bone.parent_id == 0xFFFF else bone.parent_id for bone in model.bone_data.bones]
        return {anim_id: [Animation._model_rotation_list(frame, parent_list) for frame in animation.frames]
                for anim_id, animation in enumerate(model.animation_data.animations)}

    def test_selphie_nunchaku_stay_on_their_path(self, manager, tmp_path):
        """Selphie's nunchaku bones undo each other's turns (d5w028 anim 14: bone 1 turns 176 deg,
        its child bone 3 turns 178 deg back, the stick does not move): blended each on its own,
        the stick went round for 1/30 s and the chain stretched ("teleports in her hand"). Blended
        in the model's space, no in-between leaves the way from one pose to the next by more than
        30 deg, except a fast spin carried on the long way round (a turn of 120 deg or more)."""
        import math
        from FF8GameData.dat import rotation3d
        paths = _copy(tmp_path, "d5c011.dat", "d5w028.dat")
        report_list = manager.convert_file_list_to_fps(list(paths), 30)
        assert [r['error'] for r in report_list] == ["", ""]
        vanilla = _load(manager, BATTLE_PATH / "d5w028.dat").animation_data.animations
        angle = lambda a, b: math.degrees(rotation3d._axis_angle(rotation3d.multiply(rotation3d.transpose(a), b))[1])
        off_path = []
        for anim_id, frame_list in self._model_rotations(_load(manager, paths[1])).items():
            for index in range(len(vanilla[anim_id].frames) - 1):
                a, mid, b = frame_list[2 * index], frame_list[2 * index + 1], frame_list[2 * index + 2]
                for bone, (rot_a, rot_mid, rot_b) in enumerate(zip(a, mid, b)):
                    turn = angle(rot_a, rot_b)
                    if turn < 120 and angle(rot_a, rot_mid) + angle(rot_mid, rot_b) - turn > 30:
                        off_path.append((anim_id, index, bone))
        assert off_path == []

    def test_selphie_catch_snaps_like_vanilla(self, manager, tmp_path):
        """d5w028 anim 29: the whirl slows to 24 deg a step, then the whole chain folds back into her
        hand in one step (frame 15 -> 16: 160, 174, 134 deg). No in-between of that is right (the
        launched stick went round the far side): the chain keeps frame 15's place, then jumps."""
        import math
        from FF8GameData.dat import rotation3d
        paths = _copy(tmp_path, "d5c011.dat", "d5w028.dat")
        manager.convert_file_list_to_fps(list(paths), 30)
        converted = self._model_rotations(_load(manager, paths[1]))[29]
        vanilla = self._model_rotations(_load(manager, BATTLE_PATH / "d5w028.dat"))[29]
        angle = lambda a, b: math.degrees(rotation3d._axis_angle(rotation3d.multiply(rotation3d.transpose(a), b))[1])
        # the chain and the launched stick (bones 1, 3-6); the stick in her hand (2) spins on
        assert all(angle(converted[31][bone], vanilla[15][bone]) < 1 for bone in (1, 3, 4, 5, 6))

    def test_selphie_weapons_hold_the_family_snaps(self, manager, tmp_path):
        """Selphie's nunchaku draw on her body's frame and hang from her hand: at the launch
        (anim 29, frames 15 -> 16 -> 17) the chain folds back and the free stick flips 158 deg,
        and an in-between of either showed the stick folded flat or round the far side. Every
        weapon holds those steps whole (its pose shown again, its grip pinned in her hand); her
        body blends on: held too, the whole character froze on every snap of the nunchaku (6 of
        the 15 in-betweens of her attack, anim 5: filmed as a shaking weapon)."""
        paths = _copy(tmp_path, "d5c011.dat", "d5w028.dat", "d5w029.dat")
        assert [r['error'] for r in manager.convert_file_list_to_fps(list(paths), 30)] == ["", "", ""]
        rotation = lambda frame: [[r.get_rotate_raw() for r in bone] for bone in frame.rotation_vector_data]
        for weapon in paths[1:]:
            frames = _load(manager, weapon).animation_data.animations[29].frames
            assert rotation(frames[31]) == rotation(frames[30]) and rotation(frames[33]) == rotation(frames[32])
        body = _load(manager, paths[0]).animation_data
        frames = body.animations[29].frames
        assert rotation(frames[31]) != rotation(frames[30]) and rotation(frames[33]) != rotation(frames[32])
        attack = body.animations[5].frames
        assert all(rotation(attack[index]) != rotation(attack[index - 1]) for index in range(1, 28, 2))

    def test_bite_bug_wings_keep_their_strokes(self, manager, tmp_path):
        """Bite Bug's wings (c0m028 bones 13 and 15) swing 90 deg up then down on every frame: the
        in-between was the middle, the wing level, half the time - they looked fixed. A bone that
        flaps at the frame rate keeps its pose for the in-between: up, up, down, down."""
        from FF8GameData.dat import rotation3d
        path = _copy(tmp_path, "c0m028.dat")[0]
        assert manager.convert_file_list_to_fps([path], 30)[0]['error'] == ""
        vanilla = _load(manager, BATTLE_PATH / "c0m028.dat").animation_data.animations[0].frames
        converted = _load(manager, path).animation_data.animations[0].frames
        pose = lambda frame, bone: [frame.rotation_vector_data[bone][axis].get_rotate_raw() for axis in range(3)]
        for index in range(len(vanilla) - 1):
            for bone in (13, 15):
                assert rotation3d.angle_between_raw(pose(vanilla[index], bone), pose(vanilla[index + 1], bone)) > 80
                assert pose(converted[2 * index + 1], bone) == pose(vanilla[index], bone)

    @pytest.mark.parametrize("name, anim_id, frame", [
        ("c0m065.dat", 13, 1), ("c0m017.dat", 1, 61), ("c0m064.dat", 1, 1)])
    def test_one_swing_at_an_end_is_no_flap(self, manager, tmp_path, name, anim_id, frame):
        """Cerberus's neck, Caterchipillar's head and a soldier's leg swing back once at the first or the
        last step: taken for a flap, the bone was held while its parents moved, and the limb was out of
        place for one frame. Every bone that turns less than 90 degrees in the model stays near the
        straight turn between the two poses."""
        import math
        from FF8GameData.dat import rotation3d
        path = _copy(tmp_path, name)[0]
        assert manager.convert_file_list_to_fps([path], 30)[0]['error'] == ""
        model = _load(manager, path)
        frames = model.animation_data.animations[anim_id].frames
        parent_list = [None if bone.parent_id == 0xFFFF else bone.parent_id for bone in model.bone_data.bones]
        before, middle, after = (Animation._model_rotation_list(frames[index], parent_list)
                                 for index in (frame - 1, frame, frame + 1))
        size = lambda vector: math.dist(vector, (0, 0, 0))
        for bone in range(len(parent_list)):
            if size(rotation3d.turn_vector(before[bone], after[bone])) < 90:
                straight = rotation3d.slerp_matrix(before[bone], after[bone], 0.5)
                assert size(rotation3d.turn_vector(middle[bone], straight)) < 3, bone

    def test_fastitocalon_f_stays_out_of_the_ground(self, manager, tmp_path):
        """Fastitocalon-F's reveal (c0m021 anim 17, started by A0) ends in the pose it starts in, but
        3068 units higher: its last in-between was blended half-way back into the ground (-1261), a
        one-frame drop before its idle. It holds the last pose."""
        path = _copy(tmp_path, "c0m021.dat")[0]
        assert manager.convert_file_list_to_fps([path], 30)[0]['error'] == ""
        vanilla = _load(manager, BATTLE_PATH / "c0m021.dat").animation_data.animations[17].frames
        converted = _load(manager, path).animation_data.animations[17].frames
        root = lambda frame: [position.get_pos_raw() for position in frame.position]
        assert len(converted) == 2 * len(vanilla)
        assert root(vanilla[0])[1] == 273 and root(vanilla[-1])[1] == -2795
        assert root(converted[-1]) == root(converted[-2]) == root(vanilla[-1])

    def test_laguna_and_his_gun_end_together(self, manager, tmp_path):
        """Laguna's attack (d8c017 anim 30): his body ends near enough to its start to pass for a loop,
        his machine gun (d8w035) does not. Decided apart, he ducked half-way back to his first pose for
        one frame with his gun still up. Both hold their last pose."""
        path_list = _copy(tmp_path, "d8c017.dat", "d8w035.dat")
        assert all(report['error'] == "" for report in manager.convert_file_list_to_fps(path_list, 30))
        for path in path_list:
            frames = _load(manager, path).animation_data.animations[30].frames
            vanilla = _load(manager, BATTLE_PATH / pathlib.Path(path).name).animation_data.animations[30].frames
            assert len(frames) == 2 * len(vanilla)
            root = lambda frame: [position.get_pos_raw() for position in frame.position]
            assert root(frames[-1]) == root(frames[-2]) == root(vanilla[-1])

    def test_squalls_feet_stay_in_the_plane_he_runs_in(self, manager, tmp_path):
        """Squall's escape run (d0c000 anim 31): thigh, shin and foot blended one by one, his right foot
        (bone 20) swung 6.5 degrees aside on the in-between that closes the loop, then back. Every leg
        bone of every in-between stays on the straight turn between the two frames around it."""
        import math
        from FF8GameData.dat import rotation3d
        path = _copy(tmp_path, "d0c000.dat", "d0w000.dat")[0]
        assert manager.convert_file_list_to_fps([path], 30)[0]['error'] == ""
        model = _load(manager, path)
        frames = model.animation_data.animations[31].frames
        vanilla = _load(manager, BATTLE_PATH / "d0c000.dat").animation_data.animations[31].frames
        parent_list = [None if bone.parent_id == 0xFFFF else bone.parent_id for bone in model.bone_data.bones]
        rotation_list = [Animation._model_rotation_list(frame, parent_list) for frame in frames]
        pose = lambda frame: [Animation._bone_pose_raw(frame, bone) for bone in range(len(parent_list))]
        assert all(pose(frames[2 * index]) == pose(frame) for index, frame in enumerate(vanilla))
        for index in range(1, len(frames), 2):
            before, after = rotation_list[index - 1], rotation_list[(index + 1) % len(frames)]
            for bone in (11, 12, 15, 16, 19, 20):
                off = rotation3d.turn_vector(rotation_list[index][bone],
                                             rotation3d.slerp_matrix(before[bone], after[bone], 0.5))
                assert math.dist(off, (0, 0, 0)) < 2.1, (index, bone)


class TestIfrit3DMenu:
    """The Ifrit3D 'Convert ALL animations' entry at 30 fps runs the same conversion on the
    open file (a monster), and sends a character to the batch conversion."""

    @pytest.fixture
    def viewer(self, monkeypatch):
        from PyQt6.QtWidgets import QMessageBox
        from Ifrit.Ifrit3D.ifrit3dwidget import Ifrit3DWidget
        message_list = []
        for name in ("information", "warning"):
            monkeypatch.setattr(QMessageBox, name,
                                staticmethod(lambda *a, **k: message_list.append(a[2])))

        def build(name):
            manager = IfritManager(str(PROJECT_ROOT / "FF8GameData"))
            path = str(BATTLE_PATH / name)
            enemy = manager.parse_file(path)
            manager.set_active_enemy(enemy, path, textures=([], True))
            widget = Ifrit3DWidget(manager, show_controls=False)
            return widget, manager, message_list
        return build

    def test_a_monster_is_converted_in_memory(self, viewer):
        widget, manager, message_list = viewer("c0m001.dat")
        before = [len(a.frames) for a in manager.enemy.animation_data.animations]
        widget._convert_loaded_file_to_real30("All to 30/60 FPS", None)
        after = [len(a.frames) for a in manager.enemy.animation_data.animations]
        assert after == [2 * n for n in before]
        assert "Sequences:" in message_list[-1]

    def test_a_character_is_sent_to_the_batch(self, viewer):
        widget, manager, message_list = viewer("d0w000.dat")
        before = [len(a.frames) for a in manager.enemy.animation_data.animations]
        widget._convert_loaded_file_to_real30("All to 30/60 FPS", None)
        assert [len(a.frames) for a in manager.enemy.animation_data.animations] == before
        assert "converted together" in message_list[-1]
