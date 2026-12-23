"""Weapons in the hand and planted feet on the 30 fps battle anim sets of the exe (limit breaks, Blue
Magic, Shot...: FF8GameData/dat/exeanimset.py).

convert_to_real30 doubles a set's animations on a placeholder skeleton (a set has no skeleton of its
own), like dat30 does for a battle model, but without the steps the models and r0win.dat get once the
characters' skeletons are known:
- the weapon is not attached to a bone: its own root traces the hand (weapongrip). Blended on its own,
  it left the hand on every in-between (Squall's Renzokuken and finishers by up to 7 vertex units,
  Quistis's Blue Magic 2.0, Irvine's shots 1.1, Seifer's No Mercy 2.0): the weapon trembled at 30 Hz.
  weapongrip.pin_frames, smooth_in_betweens and carry_last_in_between put it back in the hand, and
  straighten_steady_weapon keeps a weapon that hardly moves from following a wrist that turns far;
- the root moves straight between two original frames while the leg bones turn: a foot that stands
  still on both frames around an in-between dipped or slid on it (0.2 to 0.7 vertex units on
  Squall's dashes and finishers), every other frame. pin_planted_feet bends that leg on the
  in-between so the foot stays where it stands. The root is left alone: moving it instead (Cronos
  06a9b4c9) held the foot but made the hips bob by as much (up to 0.8).

pin_anim_set runs both on one converted set with the character's own battle models (models_folder:
the vanilla dXc/dXw, as watts pin-grips takes). Only in-between (odd) frames change; the sequences
and every animation left as it was keep their bytes. Fixed by hand in Cronos 06a9b4c9 first.
"""
import pathlib
import struct

import numpy as np

from . import weapongrip
from .exeanimset import (BODY_BONE_EXCEPTIONS, CHARACTER_MODELS, AnimSet, AnimSetError,
                         join_animation_section, split_animation_section)

# A foot counts as planted over an in-between when it moves less than this between the two original
# frames around it (vertex units)...
FOOT_STILL = 0.1
# ... and the in-between is corrected when it puts the foot this far from that place or more.
FOOT_MIN_CORRECTION = 0.05
# The leg is turned (_reach) until the foot is this close, in at most this many passes up the leg.
LEG_DONE = 0.02
LEG_PASSES = 40


def foot_bones(body_model) -> list:
    """The feet of a character model: its two lowest bones without children (the end of each leg) in
    its first pose (the battle stance); y grows upward in the model's space. Matches the named feet
    of bone_names.json where it has them (Squall 19/20, Irvine 29/30...). [] when the model has
    fewer than two leaves."""
    bones = body_model.bone_data.bones
    animations = body_model.animation_data.animations
    if not animations or not animations[0].frames:
        return []
    joints = weapongrip._bone_frames(animations[0].frames[0], bones)[1]
    leaves = [index for index in range(len(bones)) if not any(bone.parent_id == index for bone in bones)]
    return sorted(sorted(leaves, key=lambda index: joints[index][1])[:2]) if len(leaves) >= 2 else []


def _world(frame, bones, index_list):
    frame.bone_matrices = None
    return weapongrip._bone_frames(frame, bones)[1][index_list] + weapongrip.ROOT_TO_VERTEX * weapongrip._root(frame)


def leg_top(bones, foot) -> int:
    """The first bone of the leg that ends at `foot`: up its parents to the one whose parent branches
    (the pelvis): Squall 19 -> 6."""
    index = foot
    while True:
        parent = bones[index].parent_id
        if parent == 0xFFFF or sum(bone.parent_id == parent for bone in bones) != 1:
            return index
        index = parent


def _rotation_between(vector_a, vector_b):
    """The smallest rotation (3x3) that turns vector_a's direction onto vector_b's."""
    a = vector_a / np.linalg.norm(vector_a)
    b = vector_b / np.linalg.norm(vector_b)
    axis = np.cross(a, b)
    sine, cosine = np.linalg.norm(axis), float(np.dot(a, b))
    if sine < 1e-9:
        return np.eye(3)
    k = axis / sine
    skew = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + sine * skew + (1 - cosine) * skew @ skew


def _turn_leg(frame, bones, top, turn):
    """Turn bone `top` (and so its whole leg) by `turn` in the model's space, written back as the
    angles the file stores (the nearest to the current ones)."""
    from . import rotation3d
    from ..monsterdata import Animation
    parents = [None if bone.parent_id == 0xFFFF else bone.parent_id for bone in bones]
    model = Animation._model_rotation_list(frame, parents)
    new_model = turn @ np.array(model[top])
    local = new_model if parents[top] is None else np.array(model[parents[top]]).T @ new_model
    current = [value.get_rotate_raw() for value in frame.rotation_vector_data[top]]
    raw = rotation3d.matrix_to_euler_raw(local.tolist(), near=tuple(current))
    for value, angle in zip(frame.rotation_vector_data[top], raw):
        value.rotate_raw(int(round(angle)))
    frame.bone_matrices = None


def _model_rotation(frame, bones, index):
    from ..monsterdata import Animation
    parents = [None if bone.parent_id == 0xFFFF else bone.parent_id for bone in bones]
    return np.array(Animation._model_rotation_list(frame, parents)[index])


def pin_planted_feet(body_model, frames, feet) -> int:
    """Keep the planted feet planted on each in-between (odd frame): a foot standing still on the two
    original frames around it is put back there by bending its own leg (_reach), and the foot bone is
    then turned back so the sole keeps its angle. The root never moves, so the hips, the upper body and
    the weapon stay on their path. Feet that hang on one chain are left alone. Returns how many
    in-betweens changed."""
    if len(feet) == 0:
        return 0
    bones = body_model.bone_data.bones
    tops = [leg_top(bones, foot) for foot in feet]
    if len(set(tops)) != len(tops):
        return 0
    changed = 0
    for index in range(1, len(frames) - 1, 2):
        before, now, after = (_world(frames[i], bones, feet) for i in (index - 1, index, index + 1))
        target = (before + after) / 2
        off = np.linalg.norm(target - now, axis=1)
        planted = np.linalg.norm(after - before, axis=1) < FOOT_STILL
        slots = [slot for slot in range(len(feet)) if planted[slot] and off[slot] >= FOOT_MIN_CORRECTION]
        for slot in slots:
            foot = feet[slot]
            sole = _model_rotation(frames[index], bones, foot)
            _reach(frames[index], bones, foot, tops[slot], target[slot])
            _turn_leg(frames[index], bones, foot, sole @ _model_rotation(frames[index], bones, foot).T)
        changed += bool(slots)
    return changed


def _reach(frame, bones, foot, top, target, passes=LEG_PASSES):
    """Put the foot back on `target` by turning the bones of its leg, from the one above the foot up
    to the hip, each by the smallest turn that points the foot at the target, over a few passes
    (cyclic coordinate descent: the knee may bend or unbend a little, which a turn of the whole
    leg cannot)."""
    chain = []
    index = bones[foot].parent_id
    while index != 0xFFFF:
        chain.append(index)
        if index == top:
            break
        index = bones[index].parent_id
    for _pass in range(passes):
        for bone in chain:
            frame.bone_matrices = None
            joints = weapongrip._bone_frames(frame, bones)[1]
            root = weapongrip.ROOT_TO_VERTEX * weapongrip._root(frame)
            foot_now, pivot = joints[foot] + root, joints[bone] + root
            if np.linalg.norm(target - foot_now) < LEG_DONE:
                return
            if min(np.linalg.norm(foot_now - pivot), np.linalg.norm(target - pivot)) < 1e-6:
                continue
            _turn_leg(frame, bones, bone, _rotation_between(foot_now - pivot, target - pivot))


class CharacterModels:
    """The characters' battle models of one folder, read once: per character its first dXc with the
    set's body bone count, and the dXw with the set's weapon bone count whose grip is the steadiest."""

    def __init__(self, models_folder, game_data):
        self.folder = pathlib.Path(models_folder)
        self.game_data = game_data
        self._cache = {}

    @staticmethod
    def _bone_count(path) -> int:
        try:
            data = pathlib.Path(path).read_bytes()[:64]
            return data[struct.unpack_from("<I", data, 4)[0]]
        except (OSError, IndexError, struct.error):
            return 0

    def _load(self, path):
        from .monsteranalyser import MonsterAnalyser
        model = MonsterAnalyser(self.game_data)
        model.load_file_data(str(path), self.game_data)
        model.analyse_loaded_data(self.game_data)
        return model

    def of(self, character: str) -> dict:
        """{'body', 'feet', 'weapon', 'grip' (weapongrip.Grip or None), 'skipped' (why a model is
        missing, or None)}."""
        if character in self._cache:
            return self._cache[character]
        result = {'body': None, 'feet': [], 'weapon': None, 'grip': None, 'skipped': None}
        prefix, body_bones, weapon_bones = CHARACTER_MODELS[character]
        bodies = [path for path in sorted(self.folder.glob(f"{prefix}*.dat")) if self._bone_count(path) == body_bones]
        if not bodies:
            result['skipped'] = f"no {prefix} model with {body_bones} bones in {self.folder}"
        else:
            result['body'] = self._load(bodies[0])
            result['feet'] = foot_bones(result['body'])
            if weapon_bones:
                weapon_prefix = prefix[:2] + "w"
                for path in sorted(self.folder.glob(f"{weapon_prefix}*.dat")):
                    if self._bone_count(path) != weapon_bones:
                        continue
                    weapon = self._load(path)
                    grip = weapongrip.vanilla_grip(result['body'], weapon)
                    if grip is not None and (result['grip'] is None or grip.spread < result['grip'].spread):
                        result['weapon'], result['grip'] = weapon, grip
        self._cache[character] = result
        return result


def _decode(block: bytes, bone_section):
    from ..monsterdata import AnimationSection
    section = AnimationSection()
    section.analyze(struct.pack("<2I", 1, 8) + bytes(block), bone_section)
    return section


def _encode(section) -> bytes:
    section.animations[0]._recompute_frame_storage_types()
    data = bytes(section.to_binary())
    return data[8:]


def _same_pose(frame_a, frame_b) -> bool:
    """Two decoded frames are the same pose (angles taken modulo one turn: a re-encoded frame
    after a changed in-between may store the same angle a full turn away)."""
    if [p.get_pos_raw() for p in frame_a.position] != [p.get_pos_raw() for p in frame_b.position]:
        return False
    for bone_a, bone_b in zip(frame_a.rotation_vector_data, frame_b.rotation_vector_data):
        if [v.get_rotate_raw() % 4096 for v in bone_a] != [v.get_rotate_raw() % 4096 for v in bone_b]:
            return False
    supp_a, supp_b = frame_a.rotation_vector_data_supp or [], frame_b.rotation_vector_data_supp or []
    return frame_a.mode_bit == frame_b.mode_bit and all(
        [s.get_scale_raw(axis) for axis in range(3)] == [t.get_scale_raw(axis) for axis in range(3)]
        for s, t in zip(supp_a, supp_b))


def pin_anim_set(anim_set: AnimSet, models: CharacterModels) -> tuple:
    """(AnimSet, report) for one converted set of a character: its planted feet kept planted, then its
    weapon pinned in the hand (pin_frames, smooth_in_betweens, straighten_steady_weapon,
    carry_last_in_between) when the
    character's weapon holds a steady grip. The boss sets of the Renzokuken packs, and the animations
    of another skeleton (BODY_BONE_EXCEPTIONS), are left as they are. Only odd frames change, checked
    once re-encoded: AnimSetError otherwise. report = {'feet': in-betweens moved, 'weapon':
    in-between frames changed, 'grip_worst_before', 'grip_worst_after', 'skipped'}."""
    info = anim_set.info
    report = {'feet': 0, 'weapon': 0, 'grip_worst_before': 0.0, 'grip_worst_after': 0.0, 'skipped': None}
    if info is None or info.index or info.character not in CHARACTER_MODELS:
        report['skipped'] = "not a character's set"
        return anim_set, report
    character = models.of(info.character)
    if character['body'] is None:
        report['skipped'] = character['skipped']
        return anim_set, report
    body_model, weapon_model, grip = character['body'], character['weapon'], character['grip']
    steady = grip is not None and grip.spread <= weapongrip.MAX_GRIP_SPREAD and anim_set.weapon is not None
    body_blocks = split_animation_section(anim_set.body)
    weapon_blocks = split_animation_section(anim_set.weapon) if anim_set.weapon is not None else []
    exceptions = BODY_BONE_EXCEPTIONS.get((info.effect_id, info.index), {})
    first_foreign = min(exceptions) if exceptions else len(body_blocks)
    new_body, new_weapon = list(body_blocks), list(weapon_blocks)
    for anim_id in range(min(len(body_blocks), first_foreign)):
        body_section = _decode(body_blocks[anim_id], body_model.bone_data)
        body_frames = body_section.animations[0].frames
        moved = pin_planted_feet(body_model, body_frames, character['feet'])
        report['feet'] += moved
        weapon_changed = 0
        if steady and anim_id < len(weapon_blocks):
            weapon_section = _decode(weapon_blocks[anim_id], weapon_model.bone_data)
            weapon_frames = weapon_section.animations[0].frames
            reference = _decode(weapon_blocks[anim_id], weapon_model.bone_data).animations[0].frames
            pinned = weapongrip.pin_frames(grip, body_model, weapon_model, body_frames, weapon_frames)
            report['grip_worst_before'] = max(report['grip_worst_before'], pinned['worst_before'])
            weapongrip.smooth_in_betweens(grip, body_model, weapon_model, body_frames, weapon_frames)
            weapongrip.straighten_steady_weapon(grip, body_model, weapon_model, body_frames, weapon_frames)
            weapongrip.carry_last_in_between(grip, body_model, weapon_model, body_frames, weapon_frames)
            weapon_changed = sum(not _same_pose(a, b) for a, b in zip(reference, weapon_frames))
            if weapon_changed:
                new_weapon[anim_id] = _encode(weapon_section)
                report['weapon'] += weapon_changed
            count = min(len(body_frames), len(weapon_frames))
            for index in range(1, count, 2):
                if np.linalg.norm(grip.offset(body_model, weapon_model, body_frames[index - 1], weapon_frames[index - 1])) \
                        > weapongrip.HELD_DISTANCE:
                    continue
                report['grip_worst_after'] = max(report['grip_worst_after'], float(np.linalg.norm(
                    grip.offset(body_model, weapon_model, body_frames[index], weapon_frames[index]))))
        if moved:
            new_body[anim_id] = _encode(body_section)
        # the original frames must come back unchanged once re-encoded
        for blocks, old_blocks, skeleton in ((new_body, body_blocks, body_model.bone_data),
                                             (new_weapon, weapon_blocks, weapon_model.bone_data if weapon_model else None)):
            if anim_id >= len(blocks) or blocks[anim_id] is old_blocks[anim_id]:
                continue
            old = _decode(old_blocks[anim_id], skeleton).animations[0].frames
            new = _decode(blocks[anim_id], skeleton).animations[0].frames
            if len(old) != len(new) or any(not _same_pose(a, b) for a, b in zip(old[0::2], new[0::2])):
                raise AnimSetError(f"{info.file_name} animation {anim_id}: an original frame changed")
    if not report['feet'] and not report['weapon']:
        return anim_set, report
    pinned_set = AnimSet(join_animation_section(new_body), anim_set.sequences,
                         join_animation_section(new_weapon) if anim_set.weapon is not None else None, info)
    pinned_set.to_bytes()   # validated
    return pinned_set, report
