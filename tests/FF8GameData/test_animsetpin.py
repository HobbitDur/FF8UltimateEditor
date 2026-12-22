"""Weapons in the hand and planted feet on the 30 fps battle anim sets (FF8GameData/dat/animsetpin.py):
the converted limit breaks kept the weapon off the hand on every in-between (Squall's Renzokuken up to
7 vertex units) and let planted feet dip or slide (0.2 to 0.7): both trembled at 30 Hz."""
import json
from pathlib import Path

import numpy as np
import pytest

from FF8GameData.dat import animsetpin as ap
from FF8GameData.dat import exeanimset as ea
from FF8GameData.dat import weapongrip as wg
from FF8GameData.gamedata import GameData

ROOT = Path(__file__).resolve().parents[2]
EXE = "extracted_files/FF8_EN.exe"
BATTLE = ROOT / "extracted_files" / "battle"
pytestmark = pytest.mark.ff8data(EXE, "extracted_files/battle/d0c000.dat", "extracted_files/battle/d3c007.dat")


@pytest.fixture(scope="module")
def game_data():
    data = GameData(str(ROOT / "FF8GameData"))
    data.load_anim_sequence_data()
    return data


@pytest.fixture(scope="module")
def models(game_data):
    return ap.CharacterModels(BATTLE, game_data)


@pytest.fixture(scope="module")
def converted(game_data):
    """{effect id: (plain 30 fps set, pinned 30 fps set, pin report)} for Squall's 4-hit Renzokuken and
    Lion Heart, Quistis's Laser Eye and Irvine's Normal Shot."""
    anim_sets = {info: anim_set for info, anim_set in ea.read_exe_anim_sets((ROOT / EXE).read_bytes()).items()
                 if info.effect_id in (160, 165, 71, 188) and not info.index}
    plain_files, _reports, errors = ea.build_export_files(anim_sets, True, game_data)
    assert not errors
    pinned_files, reports, errors = ea.build_export_files(anim_sets, True, game_data, BATTLE)
    assert not errors
    plain, pinned = dict(plain_files), dict(pinned_files)
    return {info.effect_id: (ea.AnimSet.parse(plain[info.file_name], info), ea.AnimSet.parse(pinned[info.file_name], info),
                             report['pin'])
            for info, report in reports}


def _frames(section, bone_section):
    return [ap._decode(block, bone_section).animations[0].frames for block in ea.split_animation_section(section)]


def test_feet_are_the_lowest_leaves_and_match_the_named_feet(models):
    names = json.loads((ROOT / "FF8GameData/Resources/json/bone_names.json").read_text(encoding="utf-8"))
    for character, model_file in (("Squall", "d0c000.dat"), ("Quistis", "d3c007.dat"), ("Irvine", "d2c006.dat")):
        feet = models.of(character)['feet']
        last = {}     # side -> (highest leg number, bone): the end of each leg
        for index, name in enumerate(names[model_file]):
            part = name.split()
            if len(part) == 3 and part[0] in "LR" and part[1] == "leg":
                last[part[0]] = max(last.get(part[0], (-1, None)), (int(part[2]), index))
        assert feet == sorted(bone for _number, bone in last.values()), character
    squall = models.of("Squall")['body'].bone_data.bones
    assert ap.leg_top(squall, 19) == 6 and ap.leg_top(squall, 20) == 7


def test_rotation_between_turns_one_direction_onto_the_other():
    a, b = np.array([1.0, 2.0, 0.5]), np.array([-0.3, 0.4, 2.0])
    turned = ap._rotation_between(a, b) @ a
    assert np.allclose(turned / np.linalg.norm(turned), b / np.linalg.norm(b))
    assert np.allclose(ap._rotation_between(a, a), np.eye(3))


def test_weapons_stay_in_the_hand(converted, models):
    for effect_id, (plain, pinned, report) in converted.items():
        character = models.of(ea.anim_set_info(effect_id).character)
        body, weapon, grip = character['body'], character['weapon'], character['grip']
        gaps = {}
        for tag, anim_set in (("plain", plain), ("pinned", pinned)):
            worst = 0.0
            for body_frames, weapon_frames in zip(_frames(anim_set.body, body.bone_data), _frames(anim_set.weapon, weapon.bone_data)):
                count = min(len(body_frames), len(weapon_frames))
                gap = [float(np.linalg.norm(grip.offset(body, weapon, body_frames[k], weapon_frames[k]))) for k in range(count)]
                for k in range(1, count, 2):     # an in-between held on both sides (the last one: on its side)
                    if gap[k - 1] <= wg.HELD_DISTANCE and (k + 1 >= count or gap[k + 1] <= wg.HELD_DISTANCE):
                        worst = max(worst, gap[k])
            gaps[tag] = worst
        assert gaps["plain"] > 1.0, effect_id          # the fault is there without the models
        assert gaps["pinned"] <= 0.05, (effect_id, gaps)
        assert report['weapon'] > 0 and report['grip_worst_after'] <= 0.05


def test_planted_feet_stay_planted(converted, models):
    for effect_id, (plain, pinned, report) in converted.items():
        character = models.of(ea.anim_set_info(effect_id).character)
        body, feet = character['body'], character['feet']
        dips = {}
        for tag, anim_set in (("plain", plain), ("pinned", pinned)):
            worst = 0.0
            for frames in _frames(anim_set.body, body.bone_data):
                for k in range(1, len(frames) - 1, 2):
                    before, now, after = (ap._world(frames[i], body.bone_data.bones, feet) for i in (k - 1, k, k + 1))
                    planted = np.linalg.norm(after - before, axis=1) < ap.FOOT_STILL
                    if planted.any():
                        worst = max(worst, float(np.linalg.norm(now - (before + after) / 2, axis=1)[planted].max()))
            dips[tag] = worst
        assert dips["plain"] > 0.25, effect_id
        assert dips["pinned"] <= 0.1, (effect_id, dips)
        assert report['feet'] > 0


def test_holding_the_feet_moves_neither_the_hips_nor_the_soles(converted, models):
    for effect_id, (plain, pinned, _report) in converted.items():
        character = models.of(ea.anim_set_info(effect_id).character)
        body, feet = character['body'], character['feet']
        for old_frames, new_frames in zip(_frames(plain.body, body.bone_data), _frames(pinned.body, body.bone_data)):
            for old, new in zip(old_frames, new_frames):
                assert [p.get_pos_raw() for p in old.position] == [p.get_pos_raw() for p in new.position], effect_id
                for foot in feet:
                    turn = ap._model_rotation(old, body.bone_data.bones, foot).T @ ap._model_rotation(new, body.bone_data.bones, foot)
                    angle = np.degrees(np.arccos(np.clip((np.trace(turn) - 1) / 2, -1, 1)))
                    assert angle < 1.0, (effect_id, foot, angle)


def test_only_the_in_betweens_change(converted, models):
    for effect_id, (plain, pinned, _report) in converted.items():
        assert pinned.sequences == plain.sequences
        character = models.of(ea.anim_set_info(effect_id).character)
        for section, skeleton in ((lambda s: s.body, character['body'].bone_data), (lambda s: s.weapon, character['weapon'].bone_data)):
            old, new = _frames(section(plain), skeleton), _frames(section(pinned), skeleton)
            assert [len(frames) for frames in old] == [len(frames) for frames in new]
            for old_frames, new_frames in zip(old, new):
                assert all(ap._same_pose(a, b) for a, b in zip(old_frames[0::2], new_frames[0::2])), effect_id


def test_boss_sets_and_unknown_sets_are_left_as_they_are(models):
    info = ea.anim_set_info(161, 1)
    anim_set = ea.AnimSet(b"\x00" * 8, b"\x00" * 4, None, info)
    same, report = ap.pin_anim_set(anim_set, models)
    assert same is anim_set and report['skipped']


def test_cli_anim_sets_models(tmp_path, capsys):
    from Cli.fujin import FujinCliTool
    tool = FujinCliTool()
    args = tool.build_parser().parse_args(["anim-sets", "--exe", str(ROOT / EXE), "--fps", "30", "--effect", "160",
                                           "--models", str(BATTLE), "-o", str(tmp_path)])
    assert tool.execute(args) == 0
    out = capsys.readouterr().out
    assert "feet kept planted on" in out and "weapon fixed on" in out
    assert ea.anim_set_error((tmp_path / "effect_160.animset").read_bytes(), 3) is None
