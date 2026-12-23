"""R1 presses and the Renzokuken bar, played the way Renzokuken_UpdateTrigger and
Renzokuken_DrawTriggerWindow do it."""
from FF8GameData.dat.gunbladesim import (BLUE_TAIL, CRITICAL_FACTOR, HITS_ICON, NORMAL_FACTOR, PERFECT_ICON,
                                         YELLOW_TAIL, bar_state, reaction_sequence, simulate)
from FF8GameData.dat.gunbladetrigger import Hit

# effect 160 in vanilla: windows open at 57, 89, 121, 153 (close 27 later)
HITS = [Hit(index, close=opening + 27) for index, opening in enumerate((57, 89, 121, 153))]


def test_a_press_in_the_last_12_units_is_critical():
    results = simulate(HITS, [57 + 15]).results
    assert results[0].critical and results[0].value == 20 and results[0].damage_factor == CRITICAL_FACTOR
    assert simulate(HITS, [57 + 27]).results[0].critical          # the close's own update reads it
    assert [result.outcome for result in results[1:]] == ["none"] * 3


def test_too_early_spoils_the_hit_and_later_presses_do_nothing():
    results = simulate(HITS, [57 + 14, 57 + 20]).results
    assert results[0].outcome == "early" and results[0].damage_factor == NORMAL_FACTOR
    # before the window opens also spoils it (the press is read while the hit waits)
    assert simulate(HITS, [40, 57 + 20]).results[0].outcome == "early"
    # a press for hit 1 does not count for hit 0
    results = simulate(HITS, [89 + 20]).results
    assert results[0].outcome == "none" and results[1].critical


def test_each_window_waits_from_the_previous_close():
    presses = [opening + 20 for opening in (57, 89, 121, 153)]
    simulation = simulate(HITS, presses)
    assert simulation.perfect and simulation.critical_count == 4
    # a press right after hit 0's close is too early for hit 1
    assert simulate(HITS, [84 + 1, 89 + 20]).results[1].outcome == "early"


def test_reaction_sequences():
    normal, critical = simulate(HITS, []).results[0], simulate(HITS, [72]).results[0]
    assert reaction_sequence(normal, last=True, renzokuken=False) == 4
    assert reaction_sequence(critical, last=True, renzokuken=False) == 6
    assert reaction_sequence(critical, last=False, renzokuken=True) is None
    assert reaction_sequence(normal, last=True, renzokuken=True, target_dies=True) == 4


def test_bar_blocks_trigger_flash_and_result():
    none = simulate(HITS, [])
    state = bar_state(HITS, none, 57)                 # hit 0's window opens: its block at x 152
    assert state.blocks[0].x == 152 and state.blocks[0].tail == BLUE_TAIL and not state.trigger
    state = bar_state(HITS, none, 57 + 9)
    assert state.blocks[0].tail == YELLOW_TAIL and state.trigger   # "Trigger!" from elapsed 7
    assert not bar_state(HITS, none, 57 + 6).trigger
    hit = simulate(HITS, [57 + 20])
    state = bar_state(HITS, hit, 57 + 20)
    assert state.flash == 217 and all(block.x != 4 * (57 - 77 + 16) + 88 for block in state.blocks)
    assert bar_state(HITS, hit, 57 + 20 + 31).flash == 0
    after = bar_state(HITS, hit, 180 + 1)
    assert after.result_icon == HITS_ICON + 1 and after.result_x > 160
    assert bar_state(HITS, hit, 180 + 10).result_x == 160
    perfect = simulate(HITS, [opening + 20 for opening in (57, 89, 121, 153)])
    assert bar_state(HITS, perfect, 190).result_icon == PERFECT_ICON
    assert bar_state(HITS, none, 190).result_icon is None          # no critical hit: no result


def test_the_window_shown_for_each_clock():
    from Gunblade.gunbladebattle import GunbladeBattle
    from types import SimpleNamespace
    battle = GunbladeBattle()
    battle.set_timing(SimpleNamespace(hits=HITS), renzokuken=True)
    assert battle.window_at(40)["phase"] == "waiting" and battle.window_at(40)["hit"] == 0
    assert battle.window_at(57 + 5)["phase"] == "open"
    assert battle.window_at(57 + 15)["phase"] == "critical"
    assert battle.window_at(85)["hit"] == 1 and battle.window_at(85)["phase"] == "waiting"
    assert battle.window_at(181) is None
    battle.press(57 + 20)
    assert battle.window_at(70)["outcome"] == "critical" and battle.window_at(70)["press"] == 77


def test_each_press_says_what_it_did():
    from Gunblade.gunbladebattle import FEEDBACK_UNITS, GunbladeBattle
    from types import SimpleNamespace
    battle = GunbladeBattle()
    battle.set_timing(SimpleNamespace(hits=HITS), renzokuken=True)
    battle.press(57 + 20)
    assert battle.press_feedback(57 + 21) == ("R1 hit 1: CRITICAL!", "critical")
    assert battle.press_feedback(57 + 20 + FEEDBACK_UNITS) is None
    battle.press(57 + 25)                             # hit 1 already decided
    assert battle.press_feedback(57 + 26)[1] == "none"
    battle.press(89 + 5)
    assert battle.press_feedback(89 + 6) == ("R1 hit 2: too early", "early")
    battle.press(200)
    assert battle.press_feedback(201) == ("R1: no hit left", "none")
