"""Squall's gunblade trigger (R1): when a press gives a critical hit, for his Attack
and every Renzokuken, read from the files and moved by rewriting them. The Gunblade tool's model, no Qt.

How the vanilla game times it (FF8_EN.exe, all data, no code change needed to move a window):

- The sequence that attacks runs AB (AnimSeq_DispatchActionOpcode @0x504E5B): ``AB <bar> <ids...> A1``.
  <bar> = 1 shows the trigger bar (Renzokuken), 0 not (Attack). The ids are animation ids, ``A0``
  between the hits' groups; the list is only READ for its frame counts, never played, and the A1 that
  ends it is consumed (the next op code runs on the same frame). Group k's frame count is the sum of
  its animations' (getAnimationFrameCount, the entity's own animation section: the anim set's body
  pool during a limit break, Squall's body file for the Attack), a signed byte.
- Renzokuken_BuildHitWindowsFromFrameCounts (@0x4BA4C0): one R1 window per A0. Window k OPENS at clock
  4 * (3 + frames of groups 0..k) - 27: group 0 gets 3 frames more (AB starts its count at 1, @0x504E6F,
  and the build adds 2). The clock runs 4 units per animation frame (1/60 s units, the 15 fps
  animations' frames) and is one frame ahead of the AB's frame: on the frame the AB runs it is already
  at 4. The last group is the tail after the last window (counted at most 10 frames for the bar's end).
  Checked in game (AutoTest, vanilla, Squall's Attack from far: list 14 + 4 + 5 + 2 frames): HitWindowEnd
  (0x1D76752) = 4 * (25 + 3) - 27 = 85.
- Renzokuken_UpdateTrigger (@0x4BA6C0): a window lasts 27 units; R1 in it is critical from elapsed 15
  (attackIsCrit(elapsed + 5), >= 20), weak before; the hit is applied when it CLOSES (elapsed 27).
  So every window is critical for the 12 units (200 ms) before its close, the same for every hit.

The groups are written so that each window closes 2 frames into the first animation of the next group
(the hit's own animation): critical from 1 frame before that animation starts to 2 frames into it. The
list needs not name the animations that play: any ids whose frame counts give the wanted sums do. That
is how a window moves here (whole frames), the sequence that plays staying untouched.

The damage number shows when the sequence applies the hit (B7 / AA / B2), after a wait the hit's block
sets: ``C1 nn CB 7E EA 05`` before it (until the animation's frame nn - 1) or ``B9 nn`` (nn frames).
If the hit is applied before its window closed, the number shown is 0 or the previous hit's.

A set converted to 30 fps (FFNx True30FPS) has 2n frames per animation: FF8Battle30 counts (2n + 1) / 2
of them for the windows (its getAnimationFrameCount hook) and keeps the clock at its native pace, so
one 30 fps frame is 2 units there.
"""
import math
from dataclasses import dataclass, field

from .sequencebake import bake_sequence, renzokuken_list_end
from .sequencecommand import iter_command
from .sequencerelink import parse_node_list, assemble_node_list

TRIGGER_OP = 0xAB
GROUP_SEPARATOR = 0xA0
LIST_END = 0xA1
APPLY_OPS = (0xB7, 0xAA, 0xB2)       # the sequence applies the hit (damage number) on these
WAIT_FRAMES_OP = 0xB9

UNITS_PER_FRAME = 4                  # clock units (1/60 s) per vanilla (15 fps) animation frame
WINDOW_UNITS = 27                    # a window lasts 27 units, the hit is applied at its close
CRITICAL_FROM = 15                   # R1 is critical from this elapsed unit of the window to its close
CRITICAL_UNITS = WINDOW_UNITS - CRITICAL_FROM
FIRST_GROUP_EXTRA = 3                # frames the game adds to group 0 (AB's count starts at 1, the build adds 2)
CLOCK_LEAD_FRAMES = 1                # the clock is this many frames ahead of the AB's frame
TAIL_MAX_FRAMES = 10                 # the last group counts at most this many frames
MAX_GROUP_FRAMES = 127               # a group's count is a signed byte
DAMAGE_MARGIN_UNITS = 7              # the damage shows this long after the window closes (follow rule)
# A B9 nn damage site is a pause of the sequence: changing it makes the whole action longer or shorter, so the
# follow rule moves it only when the number would show less than a frame after the window closes (the hit is
# sent at the close), and only as far as that needs: moving a window then leaves the action as it is.
WAIT_DAMAGE_MARGIN_UNITS = UNITS_PER_FRAME
ALIGN_AFTER_SWING_UNITS = 8          # "Align to swing": the window closes this long after the blade stops
CUT_LIT_UNITS = 8                    # the Renzokuken cut stays lit about 133 ms
UNIT_MS = 1000.0 / 60.0

# effect id -> HitLeadTicks of its MAGnnn (FF8_EN.exe .data, the same in every release): the effect
# draws hit k's cut 4 * lead units before window k closes (effect ticks are 15 Hz).
HIT_LEAD_TICKS = {
    160: (1, 1, 1, 0), 141: (1, 2, 3, 2, 3), 259: (2, 2, 2, 3, 2, 3), 332: (2, 3, 2, 3, 2, 3, 1),
    333: (2, 2, 2, 2, 2, 3, 2, 1), 159: (1, 1, 2, 1), 161: (3, 3, 3, 3, 4, 4), 334: (1, 2, 2, 2, 1, 2),
    335: (3, 2, 2, 2, 2), 336: (2, 2, 2, 3, 3, 2, 3), 337: (2, 2, 2, 2, 2, 2), 339: (0, 0, 0, 1, 0, 1),
    340: (1, 1, 1, 1, 1, 1, 1, 1),
}

# The versions the tool lists: (key, label, effect id or None for a weapon-file sequence)
RENZOKUKEN_VERSIONS = (
    (160, "Renzokuken, 4 hits"), (141, "Renzokuken, 5 hits"), (259, "Renzokuken, 6 hits"),
    (332, "Renzokuken, 7 hits"), (333, "Renzokuken, 8 hits"), (159, "Renzokuken vs X-ATM092"),
    (161, "Renzokuken vs Elnoyle/Elvoret"), (334, "Renzokuken vs Bahamut"), (335, "Renzokuken vs NORG"),
    (336, "Renzokuken vs Ultima Weapon"), (337, "Renzokuken vs Sorceress"), (339, "Renzokuken vs Adel"),
    (340, "Renzokuken vs Ultimecia (final)"), (341, "Renzokuken vs Jumbo Cactuar"),
    (342, "Renzokuken vs Ultimecia (Griever)"), (343, "Renzokuken vs Ultimecia (Griever + Junction)"),
)
ATTACK_SEQUENCE_ID = 13              # Squall's weapon files (d0w000-006): Attack (ids from 1)


class GunbladeError(ValueError):
    """An edit the files cannot hold (a window the frame counts cannot reach...)."""


# ----------------------------------------------------------------------------- the AB lists
@dataclass
class TriggerList:
    """One AB of a sequence: bytes [address, end), the groups of animation ids (one per window, the
    last one the tail)."""
    seq_id: int
    address: int
    end: int
    show_bar: bool
    groups: list

    @property
    def hit_count(self) -> int:
        return max(len(self.groups) - 1, 0)

    def to_bytes(self) -> bytes:
        return list_bytes(self.show_bar, self.groups)


def list_bytes(show_bar: bool, groups) -> bytes:
    body = []
    for index, group in enumerate(groups):
        if index:
            body.append(GROUP_SEPARATOR)
        body.extend(group)
    return bytes([TRIGGER_OP, 1 if show_bar else 0] + body + [LIST_END])


def parse_trigger_list(sequence: bytes, address: int, seq_id: int = 0) -> TriggerList:
    """The AB at `address` (its op code), read as the engine does."""
    end = renzokuken_list_end(sequence, address)
    groups = [[]]
    for value in sequence[address + 2:end - 1]:
        if value == GROUP_SEPARATOR:
            groups.append([])
        elif value < 0x80:
            groups[-1].append(value)
        # other op codes >= 0x80 are skipped by the engine
    return TriggerList(seq_id, address, end, bool(sequence[address + 1]) if address + 1 < len(sequence) else False,
                       groups)


def find_trigger_lists(vm, sequence: bytes, seq_id: int = 0) -> list:
    """Every AB of `sequence` (where an op code starts, never a parameter byte)."""
    result = []
    skip_until = -1
    for address, op_code, _parameters in iter_command(vm, bytes(sequence)):
        if address < skip_until:
            continue        # iter_command reads the list as op codes: it is data
        if op_code == TRIGGER_OP:
            trigger_list = parse_trigger_list(sequence, address, seq_id)
            result.append(trigger_list)
            skip_until = trigger_list.end
    return result


# ----------------------------------------------------------------------------- timing
def counted_frames(nb_frame: int, real30: bool) -> int:
    """The frames the game counts for an animation of `nb_frame` frames (FF8Battle30 on a 30 fps set)."""
    return (nb_frame + 1) // 2 if real30 else nb_frame


def units_per_frame(real30: bool) -> int:
    """Clock units per frame of the files' animations (a 30 fps frame is half a vanilla one)."""
    return UNITS_PER_FRAME // 2 if real30 else UNITS_PER_FRAME


def group_frames(groups, frame_count, real30=False) -> list:
    """Each group's count as the game makes it (group 0 without its 2 extra frames)."""
    return [sum(counted_frames(frame_count(anim_id), real30) for anim_id in group) for group in groups]


def window_closes(groups, frame_count, real30=False) -> list:
    """The clock (units from the AB) each window closes at: the hit is applied then."""
    closes, total = [], FIRST_GROUP_EXTRA
    for frames in group_frames(groups, frame_count, real30)[:-1]:
        total += frames
        closes.append(UNITS_PER_FRAME * total)
    return closes


def ms(units) -> float:
    return units * UNIT_MS


# ----------------------------------------------------------------------------- the hits
@dataclass
class DamageSite:
    """The byte that times a hit's damage number: ``kind`` 'frame' (C1 nn ... B7: on the animation's frame
    nn - 1) or 'wait' (B9 nn B7: nn frames later). ``offset`` = the nn byte in sequence ``seq_id``."""
    seq_id: int
    offset: int
    kind: str
    value: int


@dataclass
class Hit:
    """One window and what plays around it. Clocks are units from the AB; ``*_frame`` bake frames."""
    index: int
    close: int                         # the window closes (hit applied) at this clock
    anim_id: int = None                # the animation playing when the hit is applied
    anim_start: int = None             # clock it started at
    anim_frames: int = 0
    apply: int = None                  # clock the damage shows at (None: not found)
    damage_sites: list = field(default_factory=list)   # one per sequence holding this hit
    lead: int = None                   # HitLeadTicks (Renzokuken)

    @property
    def open(self) -> int:
        return self.close - WINDOW_UNITS

    @property
    def critical_from(self) -> int:
        return self.close - CRITICAL_UNITS

    @property
    def cut(self):
        """(start, end) clocks of the cut the Renzokuken effect draws, or None."""
        if self.lead is None:
            return None
        start = self.close - UNITS_PER_FRAME * self.lead
        return start, start + CUT_LIT_UNITS

    def offset_from_anim(self, clock):
        """`clock` relative to this hit's animation start (None when not known)."""
        return None if self.anim_start is None or clock is None else clock - self.anim_start


def damage_site_at(sequence: bytes, apply_address: int, seq_id: int = 0):
    """The DamageSite timing the apply op code at `apply_address`, or None."""
    if apply_address >= 2 and sequence[apply_address - 2] == WAIT_FRAMES_OP:
        return DamageSite(seq_id, apply_address - 1, 'wait', sequence[apply_address - 1])
    if apply_address >= 6 and bytes(sequence[apply_address - 6:apply_address]) == bytes(
            [0xC1, sequence[apply_address - 5], 0xCB, 0x7E, 0xEA, 0x05]):
        return DamageSite(seq_id, apply_address - 5, 'frame', sequence[apply_address - 5])
    return None


def apply_addresses(vm, sequence: bytes, start: int = 0) -> list:
    """Addresses of the apply op codes after `start` (in the byte order)."""
    result = []
    skip_until = -1
    for address, op_code, _parameters in iter_command(vm, bytes(sequence)):
        if address < max(start, skip_until):
            continue
        if op_code == TRIGGER_OP:
            skip_until = renzokuken_list_end(sequence, address)
            continue
        if op_code in APPLY_OPS:
            result.append(address)
    return result


class GunbladeTiming:
    """One version (a Renzokuken set or a weapon file's Attack): its AB lists, sequences and frame counts,
    the hits as the game plays them, and the edits (moved windows, damage frames)."""

    def __init__(self, vm, sequence_by_id: dict, frame_count, seq_id: int, real30=False, effect_id=None,
                 related_seq_ids=(), context=None):
        """sequence_by_id: {id: bytes} of the file (every sequence: chains). seq_id: the sequence whose
        bake gives the timeline (the one the action runs). related_seq_ids: other sequences holding the
        same AB lists and hits (a set's two sequences), edited alike."""
        self.vm = vm
        self.sequence_by_id = {key: bytearray(value) for key, value in sequence_by_id.items()}
        self.frame_count_list = list(frame_count) if not callable(frame_count) else None
        self._frame_count = frame_count if callable(frame_count) else (
            lambda anim_id: self.frame_count_list[anim_id] if 0 <= anim_id < len(self.frame_count_list) else 0)
        self.seq_id = seq_id
        self.real30 = real30
        self.effect_id = effect_id
        self.seq_ids = [seq_id] + [other for other in related_seq_ids if other != seq_id and other in sequence_by_id]
        self.context = context
        self.problem = ""
        self.hits = []
        self.bake = None
        self.ab_frame = None
        self.refresh()

    # ------------------------------------------------------------------ reading
    def frame_count(self, anim_id) -> int:
        return self._frame_count(anim_id)

    def trigger_lists(self, seq_id=None) -> list:
        seq_ids = self.seq_ids if seq_id is None else [seq_id]
        result = []
        for one in seq_ids:
            result += find_trigger_lists(self.vm, self.sequence_by_id[one], one)
        return result

    def clock_of_frame(self, frame_index) -> int:
        """The trigger clock on a frame of the bake (the AB runs on ab_frame; the clock leads by a frame)."""
        return (frame_index - (self.ab_frame or 0)) * units_per_frame(self.real30) + UNITS_PER_FRAME * CLOCK_LEAD_FRAMES

    def frame_of_clock(self, clock) -> int:
        """The bake frame (index in bake.frame_list) the trigger clock is at (clock_of_frame's inverse)."""
        return (self.ab_frame or 0) + (clock - UNITS_PER_FRAME * CLOCK_LEAD_FRAMES) // units_per_frame(self.real30)

    def refresh(self):
        """Read the hits again from the (edited) sequences."""
        self.problem = ""
        self.bake = bake_sequence(self.vm, {key: bytes(value) for key, value in self.sequence_by_id.items()},
                                  self.seq_id, self._frame_count, context=self.context, follow_chain=False)
        frames = self.bake.frame_list
        self.ab_frame = None
        apply_events = []
        for frame in frames:
            for command in frame.command_list:
                if command.op_code == TRIGGER_OP and self.ab_frame is None:
                    self.ab_frame = frame.index
                elif command.op_code in APPLY_OPS and self.ab_frame is not None:
                    apply_events.append((frame, command))
        trigger_list = None
        if self.ab_frame is not None:
            for frame in frames[self.ab_frame:self.ab_frame + 1]:
                for command in frame.command_list:
                    if command.op_code == TRIGGER_OP:
                        trigger_list = parse_trigger_list(self.sequence_by_id[self.seq_id], command.address, self.seq_id)
                        break
        if trigger_list is None:
            lists = self.trigger_lists(self.seq_id)
            trigger_list = lists[0] if lists else None
            if trigger_list is None:
                self.problem = f"sequence {self.seq_id} has no gunblade trigger (AB)"
                self.hits = []
                return
            self.problem = "the sequence never reaches its trigger (AB) in the preview: the timeline is a guess"
            self.ab_frame = 0
        self.current_list = trigger_list
        closes = window_closes(trigger_list.groups, self._frame_count, self.real30)
        leads = HIT_LEAD_TICKS.get(self.effect_id, ())
        self.hits = []
        for index, close in enumerate(closes):
            hit = Hit(index, close, lead=leads[index] if index < len(leads) else None)
            if index < len(apply_events):
                frame, command = apply_events[index]
                hit.apply = self.clock_of_frame(frame.index)
                hit.anim_id = frame.anim_id
                start = frame.index - frame.anim_frame if frame.anim_frame is not None else frame.index
                hit.anim_start = self.clock_of_frame(start)
                hit.anim_frames = frame.anim_total
            self.hits.append(hit)
        # the bytes that time each hit's damage, in every sequence holding the hits
        for seq_id in self.seq_ids:
            sequence = self.sequence_by_id[seq_id]
            lists = find_trigger_lists(self.vm, sequence, seq_id)
            if not lists:
                continue
            addresses = apply_addresses(self.vm, sequence, lists[0].end)
            for hit, address in zip(self.hits, addresses):
                site = damage_site_at(sequence, address, seq_id)
                if site is not None:
                    hit.damage_sites.append(site)

    # ------------------------------------------------------------------ editing: the windows
    def group_targets_for(self, closes) -> list:
        """Group frame counts (game counts, group 0 without its extra) that close the windows at `closes`
        (clock units, multiples of 4), the tail left as it is."""
        current = group_frames(self.current_list.groups, self._frame_count, self.real30)
        result, previous = [], FIRST_GROUP_EXTRA
        for index, close in enumerate(closes):
            if close % UNITS_PER_FRAME:
                raise GunbladeError(f"hit {index + 1}: a window moves by whole frames ({UNITS_PER_FRAME} units)")
            total = close // UNITS_PER_FRAME
            frames = total - previous
            if frames < 1:
                raise GunbladeError(f"hit {index + 1}: its window must close after the previous one")
            if frames > MAX_GROUP_FRAMES:
                raise GunbladeError(f"hit {index + 1}: more than {MAX_GROUP_FRAMES} frames since the previous "
                                    f"window (the game counts a signed byte)")
            result.append(frames)
            previous = total
        result.append(current[-1] if current else 0)
        return result

    def available_counts(self) -> dict:
        """{counted frames: [anim ids]} of the animations the lists can name."""
        result = {}
        count = len(self.frame_count_list) if self.frame_count_list is not None else 0
        for anim_id in range(min(count, 0x80)):
            frames = counted_frames(self._frame_count(anim_id), self.real30)
            if frames > 0:
                result.setdefault(frames, []).append(anim_id)
        return result

    def _fewest_counts(self, frames: int, counts: dict):
        """The fewest counts (with repetition) of `counts` adding up to `frames`, or None."""
        best = [None] * (frames + 1)
        best[0] = []
        for total in range(1, frames + 1):
            for value in sorted(counts):
                if value <= total and best[total - value] is not None:
                    candidate = best[total - value] + [value]
                    if best[total] is None or len(candidate) < len(best[total]):
                        best[total] = candidate
        return best[frames]

    def solve_group(self, frames: int, preferred=()) -> list:
        """Animation ids whose counts sum to `frames`. As many of `preferred` (the group's ids now, in
        their order) as can stay, then as few other ids as possible. GunbladeError when none can."""
        preferred = list(preferred)
        count_of = [counted_frames(self._frame_count(anim_id), self.real30) for anim_id in preferred]
        if sum(count_of) == frames:
            return preferred
        counts = self.available_counts()
        if not counts:
            raise GunbladeError("no animation to count frames with")
        best = None
        for mask in range((1 << len(preferred)) - 1, -1, -1):   # subsets of the ids now, the largest first
            kept = [index for index in range(len(preferred)) if mask >> index & 1]
            rest = frames - sum(count_of[index] for index in kept)
            if rest < 0:
                continue
            extra = self._fewest_counts(rest, counts)
            if extra is None:
                continue
            key = (-len(kept), len(extra))
            if best is None or key < best[0]:
                best = (key, [preferred[index] for index in kept], extra)
        if best is None:
            smallest = min(counts)
            raise GunbladeError(f"no animations of this set add up to {frames} frames (the shortest has "
                                f"{smallest}): add a timing animation, or move the window another frame")
        _key, kept_ids, extra = best
        result = list(kept_ids)
        for value in sorted(extra, reverse=True):
            result.append(counts[value][-1])   # the last id of that length: a timing animation when added
        return result

    def set_window_closes(self, closes):
        """Rewrite every AB list of this version so that its windows close at `closes` (clock units from
        the AB, one per hit). Lists of other sequences move by the same amounts."""
        main = self.current_list
        old_closes = window_closes(main.groups, self._frame_count, self.real30)
        if len(closes) != len(old_closes):
            raise GunbladeError(f"{len(old_closes)} windows, {len(closes)} given")
        shifts = [new - old for new, old in zip(closes, old_closes)]
        new_sequences = {}
        for seq_id in self.seq_ids:
            sequence = bytes(self.sequence_by_id[seq_id])
            for trigger_list in reversed(find_trigger_lists(self.vm, sequence, seq_id)):
                if trigger_list.hit_count != len(closes):
                    continue
                own = window_closes(trigger_list.groups, self._frame_count, self.real30)
                targets = self.group_targets_for([close + shift for close, shift in zip(own, shifts)])
                groups = [self.solve_group(frames, group) for frames, group in zip(targets[:-1], trigger_list.groups)]
                groups.append(list(trigger_list.groups[-1]))
                sequence = replace_trigger_list(self.vm, sequence, trigger_list, groups)
            new_sequences[seq_id] = sequence
        for seq_id, sequence in new_sequences.items():
            self.sequence_by_id[seq_id] = bytearray(sequence)
        self.refresh()

    def move_window(self, index: int, units: int):
        """Move window `index` by `units` (whole frames), the others staying where they are."""
        closes = [hit.close for hit in self.hits]
        closes[index] += units
        self.set_window_closes(closes)

    # ------------------------------------------------------------------ editing: the damage numbers
    def set_damage_value(self, index: int, value: int):
        """Set the byte that times hit `index`'s damage (in every sequence holding it)."""
        hit = self.hits[index]
        if not hit.damage_sites:
            raise GunbladeError(f"hit {index + 1}: its damage is not timed by a byte this tool knows")
        last = self.last_damage_value(index)
        if not 1 <= value <= last:
            raise GunbladeError(f"hit {index + 1}: its damage byte is from 1 to {last}" + (
                "" if last == 0x7F else f" (animation {hit.anim_id} has {last} frames: past them the damage would "
                "never show, and the next hits would take its place)"))
        for site in hit.damage_sites:
            self.sequence_by_id[site.seq_id][site.offset] = value
        self.refresh()

    def last_damage_value(self, index: int) -> int:
        """The highest damage byte hit `index` can have. A 'frame' site (C1 nn) is compared with the frame of the
        hit's animation: past its last frame the B7 never runs, that damage is lost and the later hits shift."""
        hit = self.hits[index]
        if hit.damage_sites and hit.damage_sites[0].kind == 'frame' and hit.anim_frames:
            return min(0x7F, hit.anim_frames)
        return 0x7F

    def critical_start(self, index: int) -> int:
        """The clock from which R1 can really make hit `index` critical: its critical part, or the previous
        window's close when that one closes inside it (the game waits for one hit at a time)."""
        hit = self.hits[index]
        return max(hit.critical_from, self.hits[index - 1].close) if index else hit.critical_from

    def critical_units_left(self, index: int) -> int:
        """How long R1 is critical for hit `index` (CRITICAL_UNITS unless the previous window eats into it)."""
        return max(0, self.hits[index].close - self.critical_start(index))

    def closes_of(self, sequence_by_id: dict):
        """The windows' closes these sequences (the file's, before the edits) give to the shown list, or None."""
        lists = self.trigger_lists(self.seq_id)
        position = next((position for position, item in enumerate(lists)
                         if self.current_list is not None and item.address == self.current_list.address), 0)
        sequence = sequence_by_id.get(self.seq_id)
        others = find_trigger_lists(self.vm, bytes(sequence), self.seq_id) if sequence is not None else []
        if position >= len(others) or others[position].hit_count != len(self.hits):
            return None
        return window_closes(others[position].groups, self._frame_count, self.real30)

    def close_limits(self, index: int, follow=True):
        """(earliest, latest) clocks window `index` can close at with the other windows where they are: after
        the previous close and before the next one, a group counting 1 to MAX_GROUP_FRAMES frames in every list
        of the action, and - `follow` - its damage still showing after it."""
        low, high = -(1 << 30), 1 << 30
        close = self.hits[index].close
        for seq_id in self.seq_ids:
            for item in find_trigger_lists(self.vm, bytes(self.sequence_by_id[seq_id]), seq_id):
                if item.hit_count != len(self.hits):
                    continue
                own = window_closes(item.groups, self._frame_count, self.real30)
                before = own[index - 1] if index else FIRST_GROUP_EXTRA * UNITS_PER_FRAME
                span = MAX_GROUP_FRAMES * UNITS_PER_FRAME
                low = max(low, before + UNITS_PER_FRAME - own[index])
                high = min(high, before + span - own[index])
                if index + 1 < len(own):
                    low = max(low, own[index + 1] - span - own[index])
                    high = min(high, own[index + 1] - UNITS_PER_FRAME - own[index])
        latest = self.latest_following_close(index) if follow else None
        if latest is not None:
            high = min(high, (latest - close) // UNITS_PER_FRAME * UNITS_PER_FRAME)
        return close + min(low, 0), close + max(high, 0)

    def aligned_closes(self, swings, indexes=None, follow=lambda index: True) -> list:
        """The windows' closes with the critical part of hits `indexes` (None: all) on the gunblade's swing:
        it starts a frame before the blade stops, as vanilla does on the first Renzokuken's last hit. A hit
        with no swing stays; no window loses critical time to the one before, nor goes past its damage."""
        indexes = range(len(self.hits)) if indexes is None else indexes
        closes = [hit.close for hit in self.hits]
        for index in indexes:
            swing = swings[index] if index < len(swings) else None
            if swing is None:
                continue
            wanted = int(math.ceil(swing[1] / UNITS_PER_FRAME)) * UNITS_PER_FRAME + ALIGN_AFTER_SWING_UNITS
            latest = self.latest_following_close(index) if follow(index) else None
            if latest is not None:
                wanted = min(wanted, latest // UNITS_PER_FRAME * UNITS_PER_FRAME)
            room = CRITICAL_UNITS if self.critical_units_left(index) >= CRITICAL_UNITS else UNITS_PER_FRAME
            low = closes[index - 1] + room if index else (FIRST_GROUP_EXTRA + 1) * UNITS_PER_FRAME
            high = closes[index + 1] - CRITICAL_UNITS if index + 1 < len(closes) and index + 1 not in indexes else wanted
            closes[index] = max(low, min(wanted, max(high, low)))
        return closes

    def latest_following_close(self, index: int):
        """The latest clock window `index` can close at with its damage still showing after it, or None (no
        limit: a 'wait' site makes the action longer instead)."""
        hit = self.hits[index]
        if not hit.damage_sites and hit.apply is not None:
            return max(hit.close, hit.apply - WAIT_DAMAGE_MARGIN_UNITS)      # its damage cannot be moved
        if not hit.damage_sites or hit.damage_sites[0].kind != 'frame' or hit.anim_start is None or not hit.anim_frames:
            return None
        last_apply = hit.anim_start + (self.last_damage_value(index) - 1) * units_per_frame(self.real30)
        return last_apply - WAIT_DAMAGE_MARGIN_UNITS

    def follow_damage_value(self, index: int, base=None):
        """The damage byte hit `index` follows its window with (None when its damage cannot be timed here):
        a 'frame' site (C1 nn: a frame of the playing animation, the action keeps its length) the smallest
        that shows the number DAMAGE_MARGIN_UNITS after the close, at most the animation's last frame; a 'wait' site (B9 nn: a pause, the
        action's length) `base` (the file's own value; None: the current one) unless the number would then
        show less than WAIT_DAMAGE_MARGIN_UNITS after the close, then just enough later."""
        hit = self.hits[index]
        if not hit.damage_sites or hit.anim_start is None:
            return None
        site = hit.damage_sites[0]
        wanted = hit.close + DAMAGE_MARGIN_UNITS
        unit = units_per_frame(self.real30)
        if site.kind == 'frame':
            # applied on the animation's frame nn - 1
            frame_index = -(-(wanted - hit.anim_start) // unit)
            return max(1, min(self.last_damage_value(index), frame_index + 1))
        # B9 nn: nn frames after the B9 ran (the apply moves with nn, and the rest of the action with it)
        current = hit.apply
        if current is None:
            return None
        wanted = hit.close + WAIT_DAMAGE_MARGIN_UNITS
        needed = site.value + -(-(wanted - current) // unit)      # the smallest value showing it late enough
        return max(1, min(0x7F, max(site.value if base is None else base, needed)))

    def follow_damage(self, index: int, base=None) -> bool:
        """Apply follow_damage_value to hit `index`. False when there is nothing to change."""
        value = self.follow_damage_value(index, base)
        if value is None or value == self.hits[index].damage_sites[0].value:
            return False
        self.set_damage_value(index, value)
        return True

    def sequences(self) -> dict:
        return {key: bytes(value) for key, value in self.sequence_by_id.items()}


def replace_trigger_list(vm, sequence: bytes, trigger_list: TriggerList, groups) -> bytes:
    """`sequence` with the AB `trigger_list` holding `groups`, every jump still landing where it did."""
    new_list = list_bytes(trigger_list.show_bar, groups)
    old_list = bytes(sequence[trigger_list.address:trigger_list.end])
    if len(new_list) == len(old_list):
        return bytes(sequence[:trigger_list.address]) + new_list + bytes(sequence[trigger_list.end:])
    # different length: re-lay the commands so that the jumps across the list still land on their command
    node_list, end = parse_node_list(vm, bytes(sequence))
    first = next(index for index, node in enumerate(node_list) if node.origin == trigger_list.address)
    last = first
    while last < len(node_list) and (node_list[last].origin or 0) < trigger_list.end:
        last += 1
    inner_targets = [node for node in node_list[:first] + node_list[last:]
                     if node.target is not None and node.target in node_list[first + 1:last]]
    if inner_targets:
        raise GunbladeError("a jump lands inside the trigger list: it cannot be resized")
    new_nodes, _new_end = parse_node_list(vm, new_list)
    for node in new_nodes:
        node.origin = None
    lead = new_nodes[0]
    for node in node_list:
        if node.target is node_list[first]:
            node.target = lead
    node_list[first:last] = new_nodes
    return bytes(assemble_node_list(node_list, end))


# ----------------------------------------------------------------------------- the swing
SWING_THRESHOLD = 0.4                # the swing: the frames turning the blade at 40 % of its peak or more
SWING_SAME_PEAK = 0.95               # frames turning it that close to the fastest one count as fast: the first wins
SWING_LOOKBACK_UNITS = 24            # a hit's swing is searched from 400 ms before its animation starts
SWING_LOOKAHEAD_UNITS = 12           # to 200 ms into it (vanilla applies the hit 133 ms into it)
SWING_MIN_DEGREES = 30               # a blade turning slower than that per 15 fps frame does not swing


def blade_directions(frames, bones) -> list:
    """The blade's direction (unit vector, model space) on each frame of a weapon animation: the
    length axis of the weapon's last bone (the blade), as Ifrit's 3D view poses it."""
    import numpy as np
    from .weapongrip import _bone_frames
    result = []
    for frame in frames:
        rotation, _translation = _bone_frames(frame, bones)
        axis = rotation[-1][:, 2]
        norm = float(np.linalg.norm(axis))
        result.append(axis / norm if norm else axis)
    return result


def blade_speeds(directions) -> list:
    """Degrees the blade turns from each frame to the next (len - 1 values)."""
    import numpy as np
    result = []
    for before, after in zip(directions, directions[1:]):
        result.append(float(np.degrees(np.arccos(np.clip(float(before @ after), -1.0, 1.0)))))
    return result


def swing_range(speeds, threshold=SWING_THRESHOLD, min_peak=0.5):
    """(first frame, end frame) of the swing: the run of frame steps around the fastest one (the first of
    equally fast ones) turning the blade at `threshold` of its peak or more. Frame step i is from frame i to
    i + 1, so the swing goes from frame `first` to frame `end`. None when the blade turns `min_peak` degrees
    a step or less."""
    if not speeds:
        return None
    peak = max(speeds)
    if peak <= min_peak:
        return None
    peak_index = next(index for index, speed in enumerate(speeds) if speed >= SWING_SAME_PEAK * peak)
    first = last = peak_index
    while first > 0 and speeds[first - 1] >= threshold * peak:
        first -= 1
    while last + 1 < len(speeds) and speeds[last + 1] >= threshold * peak:
        last += 1
    return first, last + 1


def swing_clocks(timing: "GunbladeTiming", direction_of, threshold=SWING_THRESHOLD) -> list:
    """Per hit of `timing`, (start, end) clocks of the gunblade's swing into it, or None. The blade is
    followed across the animations as they play (a downswing often starts at the end of the previous
    one): direction_of(anim_id, frame) -> its direction on that frame (None: unknown). Hit k's swing is
    searched from SWING_LOOKBACK_UNITS before its animation (not in the previous hit's own search) to
    SWING_LOOKAHEAD_UNITS into it: the end of the animation is already the swing into the next hit. Only the
    animations count, not the windows or the damage bytes, so an edit does not change the swings."""
    frames = timing.bake.frame_list if timing.bake is not None else []
    start = timing.ab_frame or 0
    directions = []
    for frame in frames[start:]:
        if frame.anim_id is None or not frame.anim_total:
            directions.append(None)
            continue
        directions.append(direction_of(frame.anim_id, min(frame.anim_frame or 0, frame.anim_total - 1)))
    unit = units_per_frame(timing.real30)
    speeds = []
    for before, after in zip(directions, directions[1:]):
        speeds.append(0.0 if before is None or after is None else blade_speeds([before, after])[0])
    result = []
    previous = 0
    lookback = SWING_LOOKBACK_UNITS // unit
    lookahead = SWING_LOOKAHEAD_UNITS // unit
    min_peak = SWING_MIN_DEGREES * unit / UNITS_PER_FRAME
    for hit in timing.hits:
        if hit.anim_start is None:
            result.append(None)
            continue
        start_frame = timing.frame_of_clock(hit.anim_start) - start
        first = max(previous, start_frame - lookback, 0)
        end = start_frame + min(lookahead, max(hit.anim_frames, 1) - 1)
        window = speeds[first:max(end, first)]
        found = swing_range(window, threshold, min_peak)
        result.append(None if found is None else (timing.clock_of_frame(start + first + found[0]),
                                                  timing.clock_of_frame(start + first + found[1])))
        previous = end
    return result


# ----------------------------------------------------------------------------- weapon files
WEAPON_SEQUENCE_SECTION = 3          # a character weapon file (dXwNNN.dat): its sequences


def replace_sequences_in_section(section: bytes, changes: dict) -> bytes:
    """A sequence section (u16 count, u16 offsets, byte code) with sequences {id (from 1): bytes} replaced
    where they are stored (the game does not store them in id order): a sequence of another length moves
    what is stored after it, and the offsets past it follow. Padded to 4 bytes when it grows at the end."""
    import struct
    section = bytearray(section)
    for seq_id, sequence in sorted(changes.items()):
        count = struct.unpack_from("<H", section, 0)[0]
        offsets = list(struct.unpack_from(f"<{count}H", section, 2))
        if not 1 <= seq_id <= count or not offsets[seq_id - 1]:
            raise GunbladeError(f"the file has no sequence {seq_id}")
        start = offsets[seq_id - 1]
        higher = [offset for offset in offsets if offset > start]
        end = min(higher) if higher else len(section)
        sequence = bytes(sequence)
        if not higher and len(sequence) < end - start:
            sequence += bytes(section[start + len(sequence):end])   # the last one keeps the section's padding
        delta = len(sequence) - (end - start)
        section[start:end] = sequence
        if delta:
            offsets = [offset + delta if offset > start else offset for offset in offsets]
            if max(offsets) + 1 > 0xFFFF or len(section) > 0xFFFF:
                raise GunbladeError("the sequences would be over 64 KB")
            struct.pack_into(f"<{count}H", section, 2, *offsets)
    while len(section) % 4:
        section.append(0)
    return bytes(section)


def read_sequences_in_section(section: bytes) -> dict:
    """{id (from 1): bytes} of a sequence section as it stores them (each up to the next one stored, so with
    its padding); an empty slot (offset 0) is left out."""
    import struct
    count = struct.unpack_from("<H", section, 0)[0]
    offsets = list(struct.unpack_from(f"<{count}H", section, 2))
    result = {}
    for index, start in enumerate(offsets):
        if not start:
            continue
        higher = [offset for offset in offsets if offset > start]
        result[index + 1] = bytes(section[start:min(higher) if higher else len(section)])
    return result


def dat_section(data: bytes, section_index: int) -> bytes:
    """Section `section_index` (from 0) of a battle file."""
    import struct
    count = struct.unpack_from("<I", data, 0)[0]
    offsets = list(struct.unpack_from(f"<{count + 1}I", data, 4))
    return bytes(data[offsets[section_index]:offsets[section_index + 1]])


def replace_dat_sequences(data: bytes, changes: dict, section_index=WEAPON_SEQUENCE_SECTION) -> bytes:
    """The battle file `data` with sequences {id (from 1): bytes} replaced, nothing else touched: only its
    sequence section changes (replace_sequences_in_section), the sections after it move and the header's
    offsets and file size follow. (Ifrit's save writes the whole file again, re-encoding the animations.)"""
    import struct
    count = struct.unpack_from("<I", data, 0)[0]
    offsets = list(struct.unpack_from(f"<{count + 1}I", data, 4))   # the sections, then the file size
    if not 0 <= section_index < count or offsets[-1] != len(data):
        raise GunbladeError("not a battle file this tool can write (its header does not match its size)")
    section = bytes(data[offsets[section_index]:offsets[section_index + 1]])
    new_section = replace_sequences_in_section(section, changes)
    delta = len(new_section) - len(section)
    header = struct.pack(f"<I{count + 1}I", count, *[offset + (delta if index > section_index else 0)
                                                       for index, offset in enumerate(offsets)])
    return (header + bytes(data[len(header):offsets[section_index]]) + new_section
            + bytes(data[offsets[section_index + 1]:]))
