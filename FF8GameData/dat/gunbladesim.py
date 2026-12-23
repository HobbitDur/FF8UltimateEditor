"""Squall's R1 presses played the game's way: which hit each press makes critical, and what the
Renzokuken trigger bar shows at each clock. The Gunblade tool's simulation, no Qt.

Everything here is the vanilla code (FF8_EN.exe), in its own units: the clock counts 1/60 s from
the AB (Renzokuken_ClockMajor + Renzokuken_ClockSub, one unit per 60 Hz update), a window opens at
``Hit.open`` (Renzokuken_HitWindowEnd) and closes 27 units later (``Hit.close``).

- R1 (Renzokuken_UpdateTrigger @0x4BA6C0, one call per 60 Hz update, the pad read first). Hit k
  waits for its window from the close of hit k-1: a press while the clock is still <= its opening
  spoils it (LINKED_CRIT_DAMAGE = 1). Inside the window (elapsed = clock - open, 1..27) the FIRST
  press decides: elapsed + 5 >= 20 (attackIsCrit @0x48FE10) is a critical, LINKED_CRIT_DAMAGE =
  elapsed + 5, else 1 (too early). Later presses do nothing. At elapsed 27 the window closes and
  the hit is sent (GunbladeTrigger_SignalWindowClosed @0x485130: CRIT_DAMAGE = that value).
- Damage (Damage_ComputeGunblade @0x48F480): the formula's factor is CRIT_DAMAGE / 20 + 2, so 2
  for a normal hit and 3 for a critical one (1.5 times the damage).
- The target's reaction (Battle_applyDamage @0x48FE20, then Damage_ComputeGunblade): a gunblade
  hit asks for target sequence 4, 6 when critical (HIT_TYPE_CRIT also flashes the screen white,
  ApplyActionResultToTarget @0x506690). Every Renzokuken window but the last asks for none (-1),
  and the last one only when the target dies (4).
- The bar (Renzokuken_DrawTriggerWindow @0x4BAB00, 320x240 screen pixels): a battle window box
  (8, 171, 304, 41) holding a black strip (15, 181, 290, 24) framed by 2-pixel lines (13..307,
  179..207), grey, yellow while "Trigger!" shows; icon 37 (a bracket) at x 44 and 88, y 181, the
  box R1 aims at, yellow while "Trigger!" shows; each hit's block at x = 4 * (open - clock + 16) +
  88 (it reaches the box at elapsed 16 and its left side at 27), drawn while -128 < x < 320 and
  clipped to 16..304, hidden once the hit is critical: a 64-pixel gradient from its colour to
  black, a brighter 4-pixel edge added on its left, blue until open - clock + 16 < 8, then yellow;
  "Trigger!" (icon 165 at 160, 182) while a window is open and elapsed + 5 >= 12; a critical
  press lights the box (an additive grey tile 45, 181, 43x24 of 7 * timer, timer 31 -> 0, one
  step per update); after the last window, "N Hit!" (icon 166 + N) or "Perfect!!" (164, every hit
  critical) slides in to x 160 (RENZOKUKEN_RESULT_OPEN_SCALE - 682 per update, from 4096), only
  when at least one hit was critical.

Note: "Trigger!" shows from elapsed 7, while a press is critical only from elapsed 15: the first
8/60 s of the text are too early.
"""
from dataclasses import dataclass, field

from FF8GameData.dat.gunbladetrigger import WINDOW_UNITS

CRITICAL_VALUE = 20                  # attackIsCrit: LINKED_CRIT_DAMAGE >= 20
PRESS_BONUS = 5                      # LINKED_CRIT_DAMAGE = elapsed + 5
EARLY = 1                            # LINKED_CRIT_DAMAGE of a press too early
TRIGGER_TEXT_FROM = 12 - PRESS_BONUS  # "Trigger!" while elapsed + 5 >= 12
FLASH_START = 31                     # RENZOKUKEN_SUCCESS_FLASH_TIMER after a critical press
FLASH_STEP = 224 // 32               # the flash table: grey 7 * timer
RESULT_SCALE_START = 4096            # RENZOKUKEN_RESULT_OPEN_SCALE before it opens
RESULT_SCALE_STEP = 682
NORMAL_FACTOR, CRITICAL_FACTOR = 2, 3   # CRIT_DAMAGE / 20 + 2
REACTION_NORMAL, REACTION_CRITICAL = 4, 6   # target sequences of a gunblade hit

# Bar geometry (screen pixels of the 320x240 battle screen)
SCREEN_WIDTH, SCREEN_HEIGHT = 320, 240
WINDOW_BOX = (8, 171, 304, 41)
STRIP = (15, 181, 290, 24)
FRAME_LINES = ((13, 179, 294, 2), (13, 205, 294, 2), (13, 181, 2, 24), (305, 181, 2, 24))
CLIP = (16, 181, 288, 24)
BRACKET_ICON, BRACKET_XS, BRACKET_Y = 37, (44, 88), 181
TRIGGER_ICON, TRIGGER_POS = 165, (160, 182)
PERFECT_ICON, HITS_ICON = 164, 166   # "Perfect!!", "0 Hit!" (+ N)
RESULT_Y = 182
FLASH_BOX = (45, 181, 43, 24)
BLOCK_TOP, BLOCK_BOTTOM, BLOCK_EDGE, BLOCK_TAIL = 182, 204, 4, 64
GREY, YELLOW = (144, 144, 144), (217, 235, 0)
BLUE_EDGE, BLUE_TAIL = (26, 20, 63), (78, 60, 191)
YELLOW_EDGE, YELLOW_TAIL = (54, 58, 0), (162, 176, 0)
YELLOW_PALETTE = 4                   # icon palette + 256 (4 TEX palettes): the yellow ones


@dataclass
class HitResult:
    """What R1 did to one hit."""
    index: int
    value: int = 0                   # LINKED_CRIT_DAMAGE when the window closed
    press: int = None                # clock of the press that decided it (None: no press counted)

    @property
    def critical(self) -> bool:
        return self.value >= CRITICAL_VALUE

    @property
    def outcome(self) -> str:
        if self.critical:
            return "critical"
        return "early" if self.value == EARLY else "none"

    @property
    def damage_factor(self) -> int:
        return self.value // CRITICAL_VALUE + NORMAL_FACTOR


@dataclass
class Simulation:
    results: list = field(default_factory=list)

    @property
    def critical_count(self) -> int:
        return sum(result.critical for result in self.results)

    @property
    def perfect(self) -> bool:
        return bool(self.results) and self.critical_count == len(self.results)


def simulate(hits, presses) -> Simulation:
    """Each hit's result for R1 pressed at these clocks (1/60 s units from the AB), as
    Renzokuken_UpdateTrigger decides it. A press at clock c is read by the update at clock c."""
    presses = sorted(presses)
    simulation = Simulation()
    start = None                    # hit k waits from the update after hit k-1's close
    for hit in hits:
        result = HitResult(hit.index)
        # the update reads the pad before it closes the window: a press at the close counts
        counted = [clock for clock in presses if (start is None or clock >= start) and clock <= hit.close]
        if counted:
            clock = counted[0]                  # only the first press of the wait decides
            elapsed = clock - hit.open
            if elapsed > 0 and elapsed + PRESS_BONUS >= CRITICAL_VALUE:
                result.value = elapsed + PRESS_BONUS
            else:
                result.value = EARLY            # before the window, or before its critical part
            result.press = clock
        simulation.results.append(result)
        start = hit.close + 1
    return simulation


def reaction_sequence(result: HitResult, last: bool, renzokuken: bool, target_dies=False):
    """The target sequence the game asks for when this hit lands, or None (Battle_applyDamage,
    Damage_ComputeGunblade): a Renzokuken hit asks for none unless it is the last and kills."""
    if renzokuken and not (last and target_dies):
        return None
    return REACTION_CRITICAL if result.critical else REACTION_NORMAL


@dataclass
class Block:
    x: int
    edge: tuple
    tail: tuple


@dataclass
class BarState:
    """What Renzokuken_DrawTriggerWindow draws at one clock."""
    blocks: list = field(default_factory=list)
    trigger: bool = False          # "Trigger!", and the brackets and frame in yellow
    flash: int = 0                 # the box's additive grey (0: none)
    result_icon: int = None        # "N Hit!" / "Perfect!!" icon id
    result_x: int = 0


def bar_state(hits, simulation: Simulation, clock) -> BarState:
    """The trigger bar at `clock`, for these hits and R1 results."""
    state = BarState()
    results = {result.index: result for result in simulation.results}
    current = next((hit for hit in hits if clock <= hit.close), None)   # the hit being waited for
    if current is not None:
        elapsed = clock - current.open
        if TRIGGER_TEXT_FROM <= elapsed <= WINDOW_UNITS:
            state.trigger = True
    for hit in hits:
        result = results.get(hit.index)
        if result is not None and result.critical and result.press is not None and clock >= result.press:
            age = clock - result.press
            if age < FLASH_START:
                state.flash = max(state.flash, FLASH_STEP * (FLASH_START - age))
            continue                # a critical hit's block is gone
        relative = hit.open - clock + 16
        x = 4 * relative + 88
        if -128 < x < SCREEN_WIDTH:
            edge, tail = (YELLOW_EDGE, YELLOW_TAIL) if relative < 8 else (BLUE_EDGE, BLUE_TAIL)
            state.blocks.append(Block(x, edge, tail))
    if hits and clock > hits[-1].close and simulation.critical_count:
        scale = max(0, RESULT_SCALE_START - RESULT_SCALE_STEP * (clock - hits[-1].close))
        if scale < RESULT_SCALE_START:
            state.result_icon = PERFECT_ICON if simulation.perfect else HITS_ICON + simulation.critical_count
            # the slide's curve (byte_1D2B050) is filled at run time: a straight slide here
            state.result_x = 304 * (scale * 64 // RESULT_SCALE_START) // 2 // 64 + 160
    return state
