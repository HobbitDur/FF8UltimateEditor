"""Formula previews for kernel fields that feed a runtime formula.

A field tagged ``"formula": "<key>"`` gets a small "f(x)" button next to its editor
(see kernelsectiontab). Clicking it opens a popup that shows the formula, the same
formula with the current value + assumed parameters substituted, and the numeric
result - all live.

The *assumed parameters* (caster MAG, target SPR, battle speed, ...) are NOT stored in
kernel.bin; they're the runtime/battle inputs the player or enemy brings. They live in
the shared, user-editable ``PARAM_VALUES`` store so a value edited in one popup persists
and is reused by the next. Defaults follow doomtrain's damage-chart defaults where it has
them; the rest are sourced from IDA (noted per-parameter).
"""
from __future__ import annotations

import math

from SolomonRing import attack_reads

# --- assumed parameters -----------------------------------------------------
# name -> (label, default, min, max, help). Defaults sourced as noted.
PARAM_DEFS = {
    "caster_mag":     ("Caster MAG", 0, 0, 255,
                       "The MAG stat of the magic/GF caster. Doomtrain damage-chart default 0."),
    "target_spr":     ("Target SPR", 0, 0, 255,
                       "The SPR (spirit) stat of the target - magic defence. Doomtrain default 0."),
    "elem_defense":   ("Target element damage %", 100, -1650, 900,
                       "How much damage of the spell's element the target takes, as the Ifrit Stat "
                       "tab shows it: 100 = normal, 200 = double (weak), 0 = none (immune), below "
                       "0 = absorbs (heals). Steps of 10.\n"
                       "The game keeps elemDef = 900 - this value (a monster's .dat byte x 10, "
                       "setMonsterInfoFromDatInfoSection @0x48bbd0) and multiplies magic/GF damage "
                       "by (900 - elemDef)/100, i.e. by this %.\n"
                       "Vanilla monsters: mostly 100; e.g. Snow Lion Fire 250 / Ice -100, Bomb Fire "
                       "-100 / Ice 300."),
    "target_hp":      ("Target current HP", 1000, 1, 99999999,
                       "Target's current HP - used by Demi / %-HP attacks. Doomtrain default 1000."),
    "target_maxhp":   ("Target max HP", 1000, 1, 99999999,
                       "Target's max HP - used by Devour and Angelo Recover (value/16 x maxHP), and by Cronos's "
                       "attack type 38 (maxHP x power / 100)."),
    "target_hp_percent": ("Target HP % (cur/max)", 50, 0, 100,
                       "The target's current HP as a percent of its max HP - used by Cronos's attack type 30 "
                       "(MissingHpPower.dll), whose power grows as the target loses HP: +0 at 100 %, the "
                       "full +18 at 10 % and below."),
    "battle_speed":   ("Battle speed", 2, 0, 4,
                       "FF8 config Battle Speed (SG_SETTING.battleSpeed), 0 (fast) … 4 (slow) — five "
                       "settings, not 0-255 (Battle_SetMaxAtbFromBattleSpeed @0x484490: "
                       "max_atb = 4000×(battleSpeed+1)). Higher = slower ATB AND longer status timers, "
                       "since timer ticks = 4×(battleSpeed+1)×value. 2 is the config midpoint."),
    "dead_allies":    ("KO'd allies", 0, 0, 2,
                       "Number of KO'd party members - raises the crisis level (Limit Break "
                       "availability) faster."),
    "hp_ratio":       ("HP % (cur/max)", 25, 0, 100,
                       "Character's current HP as a percent of max. Lower HP raises the crisis "
                       "level; this is the dominant term in the crisis formula."),
    "crisis_hp_mult": ("Crisis HP mult", 250, 0, 255,
                       "Per-character crisisLevelHPMultiplier (kernel Characters section). Retail: "
                       "250 for everyone except Seifer (100). Weights the missing-HP term."),
    "char_level":     ("Character level", 100, 1, 100,
                       "The level (1-100) at which to evaluate the stat curve. The 4 coefficients "
                       "define the whole curve; this just picks which level's value to show."),
    "attacker_str":   ("Attacker STR", 128, 0, 255,
                       "The attacker's STR stat (the weapon's STR bonus is added on top). Drives "
                       "physical damage. A mid/late-game value is ~120-255."),
    "attacker_luck":  ("Attacker LUCK", 20, 0, 255,
                       "The attacker's LUCK stat — feeds critical-hit chance and half of it feeds "
                       "hit%."),
    "target_vit":     ("Target VIT", 64, 0, 255,
                       "The target's VIT stat — physical defence. Vit0/Meltdown force it to 0."),
    "target_eva":     ("Target EVA", 10, 0, 255,
                       "The target's Evade stat — subtracted from the attacker's hit%."),
    "target_luck":    ("Target LUCK", 20, 0, 255,
                       "The target CHARACTER's LUCK — also subtracted from the attacker's hit%. "
                       "Only asked when a character is the target: a monster's LUCK is always 0."),
    "monster_str":    ("Monster STR", 40, 0, 255,
                       "The attacking monster's STR (its .dat STR curve at its level × the AI "
                       "stat multiplier, capped 255). Monsters get no weapon STR bonus."),
    "monster_mag":    ("Monster MAG", 40, 0, 255,
                       "The attacking monster's MAG (its .dat MAG curve at its level × the AI "
                       "stat multiplier, capped 255)."),
    "attacker_maxhp": ("Attacker max HP", 2000, 1, 999999,
                       "The attacking monster's own max HP (Kamikaze deals 5× this)."),
    "target_kills":   ("Target kill count", 50, 0, 65535,
                       "How many enemies the target character has killed (savemap NumKills) - "
                       "Everyone's Grudge multiplies its power by this."),
    "hit_junction_bonus": ("Junctioned HIT bonus", 0, 0, 255,
                       "Extra Hit% from magic junctioned to the character's HIT stat "
                       "(K_MAGIC.hitJunctionValue × stock / 100). Added to the weapon's hit "
                       "rate; the total is capped at 255."),
    "attacker_spd":   ("Attacker SPD", 30, 0, 255,
                       "The battler's SPD stat — drives how fast their own ATB gauge fills. A "
                       "mid-game value is ~20-40."),
    "render_fps":     ("Assumed render FPS", 30, 15, 240,
                       "ATB is ticked 3x per RENDERED frame (Battle_TickAtbGaugesAndGfCountdown, "
                       "called from isBattle_HUDdisplay, called 3x per frame by "
                       "battle_cardgame_main_loop) — NOT on a fixed logic clock like the status "
                       "timers. This is the PC port's well-known 'ATB speeds up with framerate' "
                       "quirk: an uncapped/high-FPS setup fills ATB faster in real time. This value "
                       "is only a what-if assumption to turn ticks into seconds."),
    "target_resistance": ("Target status resistance %", 0, -100, 155,
                       "The target's resistance to this status, as the Ifrit Stat tab shows it: "
                       "0 = neutral, 100 or more = immune, below 0 = more vulnerable. Each point "
                       "lowers the chance by 1%.\n"
                       "The game stores it as this value + 100: setBattleSlotData @0x48b310 fills "
                       "every status resistance with 100 before a battle, then a monster's .dat or a "
                       "character's ST-Def junctions overwrite it.\n"
                       "Vanilla monsters: mostly 20 for Poison / Blind / Silence / Sleep / Doom, 0 "
                       "for Haste / Regen / Reflect / Drain, 155 (immune) for bosses.\n"
                       "Immunity (stored >= 200: Battle_ApplyStatusWithResistRoll @0x48f9f0, cmp "
                       "cl, 0C8h) is skipped only by an accuracy of 255."),
    "gf_level":       ("GF level", 100, 1, 100,
                       "The GF's level (1-100), at which to evaluate its HP / next-level EXP / "
                       "damage. GFs level from experience like characters."),
    "gf_boost":       ("GF Boost %", 100, 100, 250,
                       "The GF Boost minigame result: 100 = no boost (default), up to 250 for a "
                       "perfect boost. Multiplies GF damage."),
    "gf_summon_mag":  ("Summon MAG bonus", 0, 0, 255,
                       "The SumMag% bonus from magic junctioned to the GF's SumMag slots (raises GF "
                       "damage by (this+100)/100). 0 = no SumMag magic junctioned."),
    "caster_maxhp":   ("Quistis max HP", 3000, 1, 9999,
                       "Quistis's max HP in battle - White Wind heals the HP she is missing."),
    "caster_hp_percent": ("Quistis HP % (cur/max)", 25, 0, 100,
                       "Quistis's current HP as a percent of her max HP when she casts White Wind. "
                       "Her limit comes at low HP, so low values are the usual case."),
    "caster_spr":     ("Caster SPR", 60, 0, 255,
                       "The caster's SPR stat in battle (BATTLE_SLOT_DATA charaStat[3], junctions included). Only "
                       "Cronos's heals read it: the Cure spells (more than MAG), and White Wind (+SPR/1020, Quistis's)."),
    "junction_stock": ("Stock of the spell", 100, 0, 100,
                       "How many of this spell the character holds: a junction gives value × stock / 100."),
    "monster_level":  ("Monster level", 30, 1, 100, "Level of the monster the spell is drawn from."),
    "draw_quantity":  ("Monster's draw quantity", 0, 0, 255,
                       "The quantity beside this spell in the monster's draw list (its c0m file). 0 in every vanilla "
                       "file; Cronos sets it to make a spell harder to draw."),
    "chara_spd":      ("Character SPD", 30, 0, 255, "The character's final SPD (junctions and SPD+% included)."),
    "chara_luck":     ("Character LUCK", 20, 0, 255, "The character's final LUCK (junctions and LUCK+% included)."),
    "eva_junction":   ("Junctioned EVA bonus", 0, 0, 255, "J-EVA value × stock / 100 of the spell junctioned to EVA."),
    "base_stat":      ("Stat before the bonus", 100, 0, 9999,
                       "The stat this ability multiplies: level curve and junctions, before any +% ability."),
    # A switch, not a number: the popup shows it as a checkbox in its battle setup, never as
    # a spinbox (no formula lists it in its "params").
    "cronos_formula": ("Cronos damage formula", 0, 0, 1,
                       "Cronos's DamageFormulaUpdate hext: magic uses (285 - SPR) x 2 x MAG instead "
                       "of (265 - SPR) x (Power + MAG) and is no longer halved for a monster caster; "
                       "every physical attack (Attack, gunblade, monster) uses 285 - VIT instead of "
                       "265 - VIT. Every STR, MAG, GF and healing formula rolls rand 246..266 / 256 "
                       "instead of 240..272 / 256. GF damage is otherwise unchanged."),
}

# Live, user-editable values (start at defaults). Edited in the formula popups.
PARAM_VALUES = {k: v[1] for k, v in PARAM_DEFS.items()}

# SolomonRing's Cronos box: the attack types the Cronos mod gives a routine of its own (kernellookups
# CRONOS_ATTACK_TYPES) show that routine instead of vanilla's "no effect".
CRONOS_ATTACK_TYPES = False

# callable(formula_key) -> {param: value}, applied on top of PARAM_VALUES by compute(): the
# stats of a real character and monster picked in the battle setup (battle_setup.py) replace
# the typed assumptions they cover. None: typed assumptions only.
PARAM_OVERRIDES = None


def reset_params():
    for k, v in PARAM_DEFS.items():
        PARAM_VALUES[k] = v[1]
    PARAM_VALUES["cronos_formula"] = int(CRONOS_ATTACK_TYPES)


def set_cronos(enabled):
    """SolomonRing's Cronos box: the previews show what the Cronos mod's DLLs and hexts do, its damage formula
    (DamageFormulaUpdate) included. The popup's own switch can still turn that formula alone on or off."""
    global CRONOS_ATTACK_TYPES
    CRONOS_ATTACK_TYPES = bool(enabled)
    PARAM_VALUES["cronos_formula"] = int(CRONOS_ATTACK_TYPES)


def _field(entry, name, default=None):
    """That field of the entry, or ``default`` when the entry (or the field) does not exist."""
    if entry is None or (hasattr(entry, "has_field") and not entry.has_field(name)):
        return default               # the popup's live entry answers 0 for a field its section does not have
    try:
        value = entry.get(name)
    except KeyError:
        return default
    return default if value is None else value


def _idiv(a, b):
    """C-style integer division truncating toward zero (matches the game / doomtrain)."""
    if b == 0:
        return 0
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


def _floor_tex(inner):
    """LaTeX of a division the game rounds down on the spot. Every step has its own: one floor at the end instead
    gives 1 damage more now and then, which shows at a low level."""
    return r"\left\lfloor " + inner + r"\right\rfloor"


STEPS_NOTE = " Each ⌊ ⌋ is rounded down before the next step, as the game does. "


# --- Cronos's DamageFormulaUpdate hext -------------------------------------
# Checked against the exe (Cronos CronosFiles/DifficultyBalance/DamageFormulaUpdate): every
# "mov edx, 109h" (265) it patches gets 11Dh = 285 (the hext's old comment said 320; the bytes
# were always 285). In Damage_ComputeMagicAndGF's Magic case the defence constant (0x491C90)
# becomes 285, "add eax, ebp" (MAG + Power, 0x491C95) becomes "add eax, eax" (MAG + MAG), and
# "cmp ebx, 3" before the monster-caster halving (0x491CC6) becomes "cmp ebx, 15", which no slot
# reaches. The three physical copies, Damage_ComputeGunblade (0x48F58F),
# Damage_ComputePhysicalCore (0x492CC8) and Damage_ComputePhysicalWithHitCritRoll (0x49300B),
# all become 285 - VIT. GF damage keeps 265.
CRONOS_DEFENCE = 285
# The random roll of every STR / MAG / GF / healing formula (Gunblade, PhysicalCore,
# PhysicalWithHitCritRoll, MagicAndGF's Magic and GF cases, CurativeMagic): vanilla
# (GetRandomInt() & 0xFF) % 33 + 240, Cronos % 21 + 246; damage x rand / 256, same average 256.
VANILLA_ROLL = (240, 272)
CRONOS_ROLL = (246, 266)


def _cronos(P):
    return bool(P.get("cronos_formula"))


def _roll_range(P):
    """(lowest, highest) value of the damage roll (x / 256), vanilla or Cronos."""
    return CRONOS_ROLL if _cronos(P) else VANILLA_ROLL


def _rand_txt(P):
    """The roll's range as the formulas print it, e.g. '240..272'."""
    lo, hi = _roll_range(P)
    return f"{lo}..{hi}"


def _damage_cap():
    """The highest damage one hit can do, as the notes print it (Battle_applyDamage 0x49112C)."""
    if CRONOS_ATTACK_TYPES:
        return "65535 (GameplayCustomizer's Damage cap increased, which Cronos turns on)"
    return "9999 (60000 when the damage limit is broken)"


# --- Cronos's healing magic: GameplayCustomizer's "Healing stat" = Mainly Spirit, which Cronos turns on --------
# HealWithSpirit.dll replaces the formula of Damage_ComputeCurativeMagic (0x493280) and of the Magic menu (0x4F66B0,
# the same without the random roll); Damage_ComputeReviveHP / Damage_PrepareFullRevive's hit on a Zombie takes the
# same mix of SPR and MAG instead of MAG.
def mainly_spirit_heal(power, mag, spr):
    """HealWithSpirit_MainlyHeal: the heal before the random roll."""
    return power * (48 * mag + 55 * spr) * 67 // 10000 + 15


def _zombie_revive_note():
    note = " The power only counts against a Zombie target, which takes a Magic Attack instead"
    if CRONOS_ATTACK_TYPES:
        note += (", computed from (55 × SPR + 48 × MAG) / 103 in place of the caster's MAG (GameplayCustomizer's "
                 "HealWithSpirit.dll)")
    return note + "."


def _magic_core(P, power, mag):
    """(defence constant, magic term, then that term as text / substituted text / LaTeX /
    substituted LaTeX) for an offensive spell, vanilla or Cronos."""
    if _cronos(P):
        return CRONOS_DEFENCE, 2 * mag, "(2×MAG)", f"(2×{mag})", r"(2\,MAG)", rf"(2\cdot{mag})"
    return 265, power + mag, "(P+MAG)", f"({power}+{mag})", r"(P+MAG)", rf"({power}+{mag})"


def _magic_steps_tex(k, base_tex, halved):
    """LaTeX of an offensive spell's damage, step by step. ``halved``: the monster-caster halving, "" or r"/2"."""
    return (r"t_1=" + _floor_tex(rf"\frac{{({k}-SPR){base_tex}}}{{4}}") + "\nt_2=" + _floor_tex(r"\frac{P\,t_1}{256}")
            + "\ndmg=" + _floor_tex(_rolled_tex("rand", "t_2", halved) + r"\cdot\frac{element\%}{100}"))


def _magic_steps_sub(k, spr, base_tex_sub, t1, p, t2, P, element, halved):
    return (r"t_1=" + _floor_tex(rf"\frac{{({k}-{spr}){base_tex_sub}}}{{4}}") + f"={t1}\nt_2="
            + _floor_tex(rf"\frac{{{p}\cdot{t1}}}{{256}}") + f"={t2}\n"
            + _floor_tex(_rolled_tex(_rand_txt(P), t2, halved) + rf"\cdot\frac{{{element}}}{{100}}"))


def _rolled_tex(roll, damage, halved):
    rolled = _floor_tex(rf"\frac{{{roll}\cdot {damage}}}{{256}}")
    return _floor_tex(rf"\frac{{{rolled}}}{{2}}") if halved else rolled


def _cronos_magic_note(P):
    return ("Cronos damage formula: 285 instead of 265, 2×MAG instead of Power+MAG (the power "
            "still multiplies the result), no halving for a monster caster. ") if _cronos(P) else ""


# --- formula computations ---------------------------------------------------
# Each returns a dict: symbolic (str), substituted (str), result (str), note (str|None),
# params (tuple of PARAM_DEFS keys to expose editors for).
# A formula that is a CURVE over one of its params can add two more keys, and the popup then
# draws it (like doomtrain's stat charts) instead of only showing the single sampled value:
#   value: the numeric result at the current params (None when the formula can't be evaluated)
#   plot:  {"param": <PARAM_DEFS key to sweep>, "x_label": str, "y_label": str}

def _status_timer(value, P, entry):
    bs = P["battle_speed"]
    ticks = 4 * (bs + 1) * value
    # computeTimerStatus (0x483470) subtracts timer_speed_multiplier from the timer every
    # battle frame: 2 by default, 3 under Haste, 1 under Slow, 0 under Stop. The battle loop
    # runs ~15 fps, so ~30 ticks are consumed per second at the default rate.
    secs = ticks / 30.0
    return {
        "params": ("battle_speed",),
        "symbolic": "ticks = 4 × (battleSpeed+1) × value ;  −2 per frame (default) at ~15 fps → ÷30",
        "substituted": f"4 × ({bs}+1) × {value} = {ticks} ticks   →   {ticks} / 30",
        "result": f"≈ {secs:.1f} s  ({ticks} ticks)   default rate — Haste ≈1.5× faster, "
                  f"Slow 2× slower, Stop freezes it",
        "note": "setupStatus2Timer @0x4832f0 loads 4×(battleSpeed+1)×value ticks; computeTimerStatus "
                "@0x483470 subtracts 2 each idle battle frame (3 under Haste, 1 Slow, 0 Stop) at ~15 fps "
                "(pinned by the Regen tick: it heals every 30 frames ≈ 2 s). battleSpeed is the config "
                "0 (fast) … 4 (slow), midpoint 2 — NOT 0-255 (Battle_SetMaxAtbFromBattleSpeed: "
                "max_atb = 4000×(battleSpeed+1), the same tick unit). Timers only tick during idle ATB "
                "time, not during action animations, so real fights feel longer than this estimate."
                + (" Cronos TimedSilenceBlind.dll: this value is the party's only, the monsters have their own "
                   "(cronos\\timed_silence_blind.csv)." if CRONOS_ATTACK_TYPES else ""),
        "latex": r"t \approx \frac{4\,(battleSpeed+1)\,value}{2 \times 15}\ \text{s}",
        "latex_sub": rf"\frac{{4\cdot({bs}+1)\cdot{value}}}{{30}}\approx{secs:.1f}\ \text{{s}}",
    }


def _dead_timer(value, P, entry):
    return {
        "params": (),
        "symbolic": "interval ≈ value / 15   s   (decremented once per battle tick)",
        "substituted": f"{value} / 15",
        "result": f"≈ {value / 15:.1f} s between summon checks",
        "note": "Interval between the random Gilgamesh / Angelo / Phoenix auto-summon checks "
                "(Battle_TickAutoSummonRolls), not a death countdown.",
        "latex": r"interval \approx \frac{value}{15}\ \text{s}",
        "latex_sub": rf"\frac{{{value}}}{{15}}",
    }


def _atb_speed(value, P, entry):
    # Battle_TickAtbGaugesAndGfCountdown @0x4842b0: cur_atb += rate * K_MISC.atb_speed_multiplier *
    # (SPD+30) / 100 each tick; rate = 10 normal / 15 Haste / 5 Slow. Ticked 3x per RENDERED frame
    # (isBattle_HUDdisplay, called 3x/frame by battle_cardgame_main_loop) - not the fixed ~15fps
    # logic clock the status timers use. max_atb = 4000*(battleSpeed+1) (Battle_SetMaxAtbFromBattle
    # Speed @0x484490).
    spd = P["attacker_spd"]
    bs = P["battle_speed"]
    fps = P["render_fps"]
    per_tick = _idiv(10 * value * (spd + 30), 100)
    per_frame = 3 * per_tick
    max_atb = 4000 * (bs + 1)
    if per_frame <= 0:
        return {
            "params": ("attacker_spd", "battle_speed", "render_fps"),
            "symbolic": "cur_atb += 10 × multiplier × (SPD+30) / 100, 3×/rendered frame",
            "substituted": f"multiplier {value} → 0 gain per tick",
            "result": "ATB never fills (multiplier or SPD too low)",
            "note": "See below.",
            "latex": r"\Delta atb = \frac{10\cdot mult\cdot(SPD+30)}{100}",
            "latex_sub": "0",
        }
    frames = max_atb / per_frame
    secs = frames / fps
    return {
        "params": ("attacker_spd", "battle_speed", "render_fps"),
        "symbolic": "cur_atb += 10 × multiplier × (SPD+30) / 100, applied 3×/rendered frame  "
                    "(max_atb = 4000×(battleSpeed+1))",
        "substituted": f"10 × {value} × ({spd}+30)/100 = {per_tick}/tick × 3 = {per_frame}/frame;  "
                       f"max_atb {max_atb} / {per_frame} = {frames:.0f} frames",
        "result": f"≈ {frames:.0f} frames to fill the ATB gauge  (≈ {secs:.1f} s at {fps} fps)",
        "note": "Battle_TickAtbGaugesAndGfCountdown @0x4842b0. ATB is ticked on the RENDER loop, not "
                "a fixed logic clock - this is the PC port's well-known framerate-coupled-ATB quirk, "
                "so the seconds figure is only as good as the FPS assumption above, not a fixed "
                "constant like the status timers. Retail value is 10 (not 100 - not a %-of-normal "
                "multiplier despite the name).",
        "latex": r"frames = \frac{4000(battleSpeed{+}1)}{3\left\lfloor\frac{10\cdot mult\cdot(SPD+30)}{100}\right\rfloor}",
        "latex_sub": rf"\frac{{{max_atb}}}{{{per_frame}}}\approx{frames:.0f}\ \text{{frames}}",
    }


def _devour_hp(value, P, entry):
    mhp = P["target_maxhp"]
    amount = _idiv(value * mhp, 16)
    return {
        "params": ("target_maxhp",),
        "symbolic": "HP healed/damaged = floor(value / 16 x maxHP)",
        "substituted": f"{value} / 16 x {mhp} = {amount}",
        "result": f"{amount} HP  ({value}/16 = {value / 16 * 100:.1f}% of max HP)",
        "note": "Devour restores (or, for a damage entry, deals) this many HP.",
        "latex": r"HP = \left\lfloor \frac{value}{16}\cdot maxHP \right\rfloor",
        "latex_sub": rf"\frac{{{value}}}{{16}}\cdot{mhp}={amount}",
    }


def _gf_compat(value, P, entry):
    # Verified in BattleAction_ExecuteCommand (0x485a2b): each time this magic is cast /
    # this GF is summoned, the character's stored compatibility with that GF changes by
    # (byte - 100), clamped to [1000, 6000]. NOT a per-tick summon-gauge fill.
    delta = value - 100
    if delta > 0:
        change = f"rises by {delta}"
    elif delta < 0:
        change = f"falls by {-delta}"
    else:
        change = "does not change"
    zero_hint = (" — NOTE: 100 is the neutral value, so 0 here is a real −100, not 'no change'."
                 if value == 0 else "")
    return {
        "params": (),
        "symbolic": "on each cast/summon:  storedCompatibility += (value − 100)   "
                    "[clamped 1000..6000;  100 = no change]",
        "substituted": f"delta = {value} − 100 = {delta:+d}",
        "result": f"Compatibility with this GF {change} each time it's used.{zero_hint}",
        "note": "100 = no change; >100 raises, <100 lowers. Verified in BattleAction_ExecuteCommand "
                "(0x485a2b): the change is applied to EVERY owned GF, the acting one included — there "
                "is no self-exclusion. That's why every GF's own column is 0 in retail (Eden 90): "
                "summoning a GF deliberately LOWERS your compatibility with that same GF by 100, "
                "while nudging the others up (108=+8, 'friendly' GF pairs 150=+50). Compatibility is "
                "raised mainly by casting magic the GF likes, not by summoning it. The stored value "
                "(1000-6000) then sets summon-gauge speed — higher = the GF arrives sooner.",
        "latex": r"\Delta\,compat = value - 100 \quad [1000..6000]",
        "latex_sub": rf"\Delta\,compat = {value} - 100 = {delta:+d}",
    }


# The elemental term, checked in IDA (Damage_ComputeMagicAndGF @0x491ad0 for magic/GF,
# Damage_ApplyPhysicalModifiers @0x48f600 for physical): the engine keeps elemDef = 900 - element%
# per element (a monster's .dat byte x 10), so "element%" here is what the Ifrit Stat tab shows.
_ELEMENT_NOTE_START = (
    "elemental term: damage × element%/100, where element% is the target's damage taken for "
    "that element as the Ifrit Stat tab shows it (100 = normal, 200 = double, 0 = immune, "
    "negative = absorbs: the result heals, shown as a GREEN number). Applied only when the "
    "attack has an element, and with several elements ")
_ELEMENT_NOTE_END = (
    " Holy against a Zombie target always "
    "counts as 200%. No cap on weakness. (Physical attacks use the attack's element % too: "
    "damage + damage × elementPercent/100 × (element% - 100)/100.)")


def _element_note():
    return (_ELEMENT_NOTE_START
            + ("the AVERAGE of the target's element% over all of them counts (Cronos MultiElementAverage.dll)."
               if CRONOS_ATTACK_TYPES else
               "only the FIRST one set (lowest bit: Fire, Ice, Thunder, Earth, Bio, Wind, Water, Holy) counts.")
            + _ELEMENT_NOTE_END)


# The real FF8 attack_type enum (kernel value -> meaning), from the attack_type dispatcher
# Damage_DispatchByAttackType (0x4922b0). Used to pick the correct damage formula per spell.
ATTACK_TYPE_NAMES = {
    0: "None", 1: "Physical Attack", 2: "Magic Attack", 3: "Curative Magic",
    4: "Curative Item", 5: "Revive", 6: "Revive at Full HP", 7: "% Physical Damage",
    8: "% Magic Damage (Demi)", 9: "Renzokuken Finisher", 10: "Squall Gunblade", 11: "GF",
    12: "Scan", 13: "LV Down", 14: "Summon Item", 15: "GF (Ignore SPR)", 16: "LV Up",
    17: "Card", 18: "Kamikaze", 19: "Devour", 20: "% GF Damage (Diablos)", 21: "Heal maxHP/16",
    22: "Magic Attack (Ignore SPR)", 23: "Angelo Search", 24: "Moogle Dance", 25: "White Wind",
    26: "LV? Attack", 27: "Fixed Damage", 28: "Target HP − 1", 29: "Fixed (GF level)",
    30: "Unknown", 31: "Unknown", 32: "Give % HP (heal)", 33: "Unknown",
    34: "Everyone's Grudge", 35: "1 HP Damage", 36: "Physical (Ignore VIT)",
}


# Magic/GF damage, per the real attack_type dispatch (Damage_DispatchByAttackType 0x4922b0).
# The offensive-magic core is Damage_ComputeMagicAndGF (0x491ad0); curative is computeCurativeMagic
# (0x493280). Includes the 240..272/256 random spread + elemental term that doomtrain drops. Every
# attack type resolves to a clean message (never a dead-end) even when it deals no HP damage.
def _gf_hp(value, P, entry):
    # getGFhpForLvl @0x496120: HP = HPMod3 + level*HPMod1 + 10*level^2/HPMod2.
    m1 = (entry.get("gf_hp_modifier_1") if entry else 0) or 0
    m2 = (entry.get("gf_hp_modifier_2") if entry else 0) or 0
    m3 = (entry.get("gf_hp_modifier_3") if entry else 0) or 0
    lvl = P["gf_level"]
    if m2 == 0:
        result = "HPMod2 = 0 → division by zero (invalid; retail HPMod2 is never 0)"
        hp = None
    else:
        hp = m3 + lvl * m1 + _idiv(10 * lvl * lvl, m2)
        result = f"{hp} HP at GF level {lvl}"
    return {
        "params": ("gf_level",),
        "symbolic": "GF HP = HPMod3 + level × HPMod1 + 10 × level² / HPMod2",
        "substituted": (f"{m3} + {lvl}×{m1} + 10×{lvl}²/{m2}" if m2 else f"{m3} + {lvl}×{m1} + 10×{lvl}²/0"),
        "result": result,
        "value": hp,
        "plot": {"param": "gf_level", "x_label": "GF level", "y_label": "HP"},
        "note": "getGFhpForLvl @0x496120. The three HP modifiers define the GF's whole HP curve; "
                "level is where it's sampled. HPMod1 = linear/level, HPMod2 = quadratic divisor, "
                "HPMod3 = flat base.",
        "latex": r"HP = HPMod_3 + level\cdot HPMod_1 + \left\lfloor\frac{10\,level^2}{HPMod_2}\right\rfloor",
        "latex_sub": (rf"{m3} + {lvl}\cdot{m1} + \lfloor 10\cdot{lvl}^2/{m2}\rfloor = {hp}"
                      if m2 else r"\text{div by 0}"),
    }


def _gf_next_exp(value, P, entry):
    # GetGFLevelFromExperience @0x4960c0: the loop starts at level 1 and moves on to level n+1
    # while experience >= 10*mod1*n + mod2*n^2/256, so level L is reached at that value for
    # n = L-1 (the same curve as Stat_ComputeLevelFromExp, see _char_exp).
    m1 = (entry.get("gf_level_modifier_1") if entry else 0) or 0
    m2 = (entry.get("gf_level_modifier_2") if entry else 0) or 0
    lvl = P["gf_level"]
    n = lvl - 1
    exp = 10 * m1 * n + _idiv(m2 * n * n, 256)
    per = (10 * m1 * lvl + _idiv(m2 * lvl * lvl, 256)) - exp  # L -> L+1 increment
    return {
        "params": ("gf_level",),
        "symbolic": "total EXP to reach level L = 10 × mod1 × (L−1) + mod2 × (L−1)² / 256",
        "substituted": f"10×{m1}×{n} + {m2}×{n}²/256 = {exp}",
        "result": f"≈ {exp} total EXP to reach GF level {lvl}   (+{per} for the next level)",
        "value": exp,
        "plot": {"param": "gf_level", "x_label": "GF level", "y_label": "Total EXP"},
        "note": "GetGFLevelFromExperience @0x4960c0 starts at level 1 and moves on to level n+1 while "
                "experience ≥ 10×mod1×n + mod2×n²/256, so level L is reached at n = L−1. "
                "mod1 = linear term, mod2 = quadratic (÷256) acceleration."
                + (" With Cronos a GF earns no EXP while its level is at or above its character's (GameplayCustomizer's GF level "
                   "cap, which Cronos turns on)." if CRONOS_ATTACK_TYPES else ""),
        "latex": r"Exp(L) = 10\,mod_1\,(L-1) + \left\lfloor\frac{mod_2\,(L-1)^2}{256}\right\rfloor",
        "latex_sub": rf"10\cdot{m1}\cdot{n} + \lfloor {m2}\cdot{n}^2/256\rfloor = {exp}",
    }


GF_TYPES = {11, 15, 20, 29}


def _gf_damage(value, P, entry):
    """A GF's damage, by its attack type: GF (11), GF ignoring SPR (15), Diablos (20), Cactuar (29). Any other type is
    the summoner's own attack with the GF's power."""
    att = _field(entry, "attack_type", 11)
    if att == 20:
        return _diablos_damage(P, entry)
    if att == 29:
        return _cactuar_damage(value, P, entry)
    if att not in GF_TYPES:
        power = _field(entry, "gf_power", value)
        out = _character_attack(power, P, entry, att, _field(entry, "hit_count", 1) or 1)
        out["note"] = "Not a GF damage type: the summoner's own attack, with the GF's power. " + (out.get("note") or "")
        return out
    # ComputeMagicAndGFDamage @0x491ad0 (GF_DAMAGE case): dmg = (rand%33+240) *
    # ((SumMag+100) * (Boost * (P * ((265-spr)*(levelMod*GFLvl/10 + P + powerMod)/8)/256)/100)/100)/256
    p = (entry.get("gf_power") if entry else 0) or 0
    lmod = (entry.get("level_mod") if entry else 0) or 0
    pmod = (entry.get("power_mod") if entry else 0) or 0
    lvl = P["gf_level"]
    ignore = att == 15
    spr = 0 if ignore else P["target_spr"]
    boost = P["gf_boost"]
    smag = P["gf_summon_mag"]
    inner = _idiv((265 - spr) * (_idiv(lmod * lvl, 10) + p + pmod), 8)
    a = _idiv(p * inner, 256)
    b = _idiv(boost * a, 100)
    c = _idiv((smag + 100) * b, 100)

    def roll(r):
        return _idiv(r * c, 256)

    avg, lo, hi = roll(256), *(roll(r) for r in _roll_range(P))
    return {
        "params": ("gf_level",) + (() if ignore else ("target_spr",)) + ("gf_boost", "gf_summon_mag"),
        "symbolic": "t1=⌊(265−SPR)×(⌊levelMod×GFLvl/10⌋+P+powerMod)/8⌋   t2=⌊P×t1/256⌋   t3=⌊Boost×t2/100⌋   "
                    f"t4=⌊(SumMag+100)×t3/100⌋   dmg=⌊rand[{_rand_txt(P)}]×t4/256⌋" + ("   [SPR forced 0]" if ignore else ""),
        "substituted": f"P={p}, levelMod={lmod}, powerMod={pmod}, GFLvl={lvl}, SPR={spr}, "
                       f"Boost={boost}, SumMag={smag}",
        "result": f"≈ {avg} damage  (random {lo}–{hi})",
        "note": f"Attack type '{ATTACK_TYPE_NAMES[att]}'. "
                "ComputeMagicAndGFDamage @0x491ad0 (GF damage case). P = GF power, levelMod & "
                "powerMod are the GF-damage tail bytes." + STEPS_NOTE + "Then Shell/Defend halve, and the elemental "
                "term applies (not shown).",
        "latex": (r"t_1=" + _floor_tex(r"\frac{(265{-}SPR)(\lfloor levelMod\cdot GFLvl/10\rfloor + P + powerMod)}{8}")
                  + "\nt_2=" + _floor_tex(r"\frac{P\,t_1}{256}")
                  + "\nt_3=" + _floor_tex(r"\frac{Boost\cdot t_2}{100}")
                  + "\nt_4=" + _floor_tex(r"\frac{(SumMag{+}100)\,t_3}{100}")
                  + "\ndmg=" + _floor_tex(r"\frac{rand\cdot t_4}{256}")),
        "latex_sub": rf"t_1={inner}\quad t_2={a}\quad t_3={b}\quad t_4={c}\quad dmg\approx {avg}",
    }


def _diablos_damage(P, entry):
    # GF_MAGIC_DAMAGE_TYPE_DIABLOS_DAMAGE @0x491e6e: GF_LEVEL * max_hp / (GF_POWER_MOD - GF_LEVEL_MOD + 100).
    pmod, lmod = _field(entry, "power_mod", 0), _field(entry, "level_mod", 0)
    lvl, mhp = P["gf_level"], P["target_maxhp"]
    divisor = pmod - lmod + 100
    dmg = _idiv(lvl * mhp, divisor)
    return {
        "params": ("gf_level", "target_maxhp"),
        "symbolic": "dmg = GFLvl × target maxHP / (powerMod − levelMod + 100)",
        "substituted": f"{lvl} × {mhp} / ({pmod} − {lmod} + 100 = {divisor})",
        "result": (f"≈ {dmg} damage  (no random spread)" if divisor else
                   "powerMod − levelMod = −100: the game would divide by zero"),
        "note": "Diablos's damage (attack type 20, Damage_ComputeMagicAndGF @0x491ad0): a share of the target's max HP "
                "that grows with the GF's level. The power only counts as 0 (Miss) or not 0; SPR, Boost and SumMag do "
                "not count. Misses a target immune to gravity. Shell ÷2, Defend ÷2, then the element.",
        "latex": r"dmg = \left\lfloor\frac{GFLvl\cdot maxHP}{powerMod - levelMod + 100}\right\rfloor",
        "latex_sub": rf"\frac{{{lvl}\cdot{mhp}}}{{{pmod}-{lmod}+100}}" + (rf"\approx{dmg}" if divisor else ""),
        "value": dmg,
        "plot": {"param": "gf_level", "x_label": "GF level", "y_label": "Damage"},
    }


def _cactuar_damage(value, P, entry):
    # DAMAGE_FORMULA_GF_LEVEL_THOUSANDS @0x493218: 1000 * (attack_power * GF_LEVEL / 1000 + 1).
    p = _field(entry, "gf_power", value)
    lvl = P["gf_level"]
    dmg = 1000 * (p * lvl // 1000 + 1)
    return {
        "params": ("gf_level",),
        "symbolic": "dmg = 1000 × (⌊P × GFLvl / 1000⌋ + 1)",
        "substituted": f"1000 × (⌊{p} × {lvl} / 1000⌋ + 1)",
        "result": f"{dmg} damage  (no random spread)",
        "note": "Cactuar's damage (attack type 29, Damage_ComputeFixedSpecial @0x4931c0): whole thousands that grow with "
                "the power and the GF's level. SPR, Boost, SumMag, the element and the two mods do not count. Capped at "
                + _damage_cap() + ".",
        "latex": r"dmg = 1000\left(\left\lfloor\frac{P\cdot GFLvl}{1000}\right\rfloor + 1\right)",
        "latex_sub": rf"1000\left(\left\lfloor\frac{{{p}\cdot{lvl}}}{{1000}}\right\rfloor + 1\right) = {dmg}",
        "value": dmg,
        "plot": {"param": "gf_level", "x_label": "GF level", "y_label": "Damage"},
    }


def _power_unused(power, att):
    """Render dict for an attack type that never reads the power (None: it does)."""
    reason = attack_reads.unused_reason(attack_reads.POWER, att, CRONOS_ATTACK_TYPES)
    if reason is None:
        return None
    name = ATTACK_TYPE_NAMES.get(att, f"type {att}")
    return {"params": (), "symbolic": "the power is not read", "substituted": f"power {power}, attack type {att} ({name})",
            "result": f"No HP damage — '{name}' does not use the power", "note": reason,
            "latex": r"\text{power not used}", "latex_sub": "", "value": None}


# --- Cronos's RepeatHitDamage.dll (magic byte 0x3A) ---------------------------------
def repeat_hit_percent(loss, hit):
    """What the ``hit``-th hit (1 = the first) of one action on the same target still deals, in %."""
    if loss <= 0 or hit <= 1:
        return 100
    lost = (hit - 1) * loss if loss <= 100 else (loss - 100) * hit * (hit - 1) // 2
    return max(10, 100 - lost)


def _with_repeat_hits(formula):
    """``formula``, its hits on the same target lowered by the spell's "Damage lost on repeat hits" with Cronos."""
    def compute_one(value, P, entry):
        hits = _field(entry, "hit_count", 1) or 1
        loss = _field(entry, "unknown_0x3a", 0) if CRONOS_ATTACK_TYPES else 0
        out = formula(value, P, entry)
        if not loss or hits < 2 or out.get("value") is None:
            return out
        one = formula(value, P, _EntryWith(entry, {"hit_count": 1}))["value"]
        percents = [repeat_hit_percent(loss, hit) for hit in range(1, hits + 1)]
        dealt = [max(1, one * percent // 100) if one > 0 else one for percent in percents]
        shown = ", ".join(f"{percent}%" for percent in percents[:6]) + ("..." if hits > 6 else "")
        out["result"] = (f"≈ {sum(dealt)} in all if the {hits} hits take the same target   ({shown} of {one})")
        out["value"] = sum(dealt)
        out["note"] = (f"Cronos RepeatHitDamage.dll: the value {loss} lowers each new hit on a target already hit in the "
                       "same action (never under 10%); hits on different targets keep 100%. " + (out.get("note") or ""))
        return out
    return compute_one


def _magic_damage(value, P, entry):
    # Read every input from the (live) entry so the f(x) button works from ANY of them
    # (spell power, attack type, hit count), not just the field the button sits on.
    p = _field(entry, "spell_power", value)   # value: opened without an entry
    att = entry.get("attack_type") if entry else 2
    hit = (entry.get("hit_count") if entry else 1) or 1
    name = ATTACK_TYPE_NAMES.get(att, f"type {att}")
    hits_txt = f"  × {hit} hits" if hit > 1 else ""

    def _msg(sym, sub, res, note, params=(), latex=None, latex_sub=None, value=None):
        return {"params": params, "symbolic": sym, "substituted": sub, "result": res,
                "note": note, "latex": latex, "latex_sub": latex_sub, "value": value}

    # --- offensive magic (Magic Attack, Ignore-SPR variant, LV? Attack all share the core) ---
    if att in (2, 22, 26):
        ignore = att == 22
        spr_eff = 0 if ignore else P["target_spr"]
        elem = P["elem_defense"]   # damage taken %, as Ifrit shows it (= 900 - engine elemDef)
        k, base, base_sym, base_sub, base_tex, base_tex_sub = _magic_core(P, p, P["caster_mag"])
        t1 = _idiv((k - spr_eff) * base, 4)
        t2 = _idiv(p * t1, 256)

        def roll(r):
            return _idiv(_idiv(r * t2, 256) * elem, 100) * hit

        avg, lo, hi = roll(256), *(roll(r) for r in _roll_range(P))
        return _msg(
            f"t1=⌊({k}−SPR)×{base_sym}/4⌋   t2=⌊P×t1/256⌋   dmg=⌊⌊rand[{_rand_txt(P)}]×t2/256⌋×element%/100⌋"
            + (" [SPR forced 0]" if ignore else ""),
            f"t1=⌊({k}−{spr_eff})×{base_sub}/4⌋={t1}   t2=⌊{p}×{t1}/256⌋={t2}   "
            f"×{elem}/100{hits_txt}",
            f"≈ {avg} damage   (random spread {lo}–{hi})",
            f"Attack type '{name}'. " + _cronos_magic_note(P)
            + "Real formula (Damage_ComputeMagicAndGF), incl. the random roll and " + _element_note() + STEPS_NOTE
            + " Not modelled: " + ("" if _cronos(P) else "monster casters halve, ") + "Shell halves (and shows the Shell shimmer, "
            "effect 40), Defend halves (magic only — Defend fully nullifies PHYSICAL); a spell cast straight from Draw is "
            + ("multiplied by 138 / 150 (DamageFormulaUpdate)." if _cronos(P) else "multiplied by (10 to 265) / 150, at random.")
            + (" LV? Attack also only hits on matching level." if att == 26 else ""),
            ("caster_mag", "target_spr", "elem_defense"),
            latex=_magic_steps_tex(k, base_tex, ""),
            latex_sub=_magic_steps_sub(k, spr_eff, base_tex_sub, t1, p, t2, P, elem, "") + (rf"\cdot{hit}" if hit > 1 else ""),
            value=avg)

    # --- curative magic ---
    if att == 3 and CRONOS_ATTACK_TYPES:
        mag, spr = P["caster_mag"], P["caster_spr"]
        base = mainly_spirit_heal(p, mag, spr)

        def roll(r):
            return _idiv(base * r, 256) * hit

        avg, lo, hi = roll(256), *(roll(r) for r in _roll_range(P))
        return _msg(
            f"heal = ⌊(⌊P × (0.55×SPR + 0.48×MAG) × 0.67⌋ + 15) × rand[{_rand_txt(P)}]/256⌋",
            f"{p} × (0.55×{spr} + 0.48×{mag}) × 0.67 + 15 = {base}{hits_txt}",
            f"≈ {avg} HP healed   (random spread {lo}–{hi})",
            "Cronos: healing magic uses the caster's SPR more than its MAG (GameplayCustomizer's Healing stat = Mainly "
            "Spirit, HealWithSpirit.dll, which Cronos turns on). A monster uses its own stats. The Magic menu heals the "
            "same without the random roll. Shell halves the heal in battle; a Zombie target takes it as damage.",
            ("caster_spr", "caster_mag"),
            latex=(r"t_1=" + _floor_tex(r"P\,(0.55\,SPR+0.48\,MAG)\cdot0.67") + "+15\nheal="
                   + _floor_tex(r"\frac{rand\cdot t_1}{256}")),
            latex_sub=(r"t_1=" + _floor_tex(rf"{p}\,(0.55\cdot{spr}+0.48\cdot{mag})\cdot0.67") + f"+15={base}\n"
                       + _floor_tex(rf"\frac{{{_rand_txt(P)}\cdot{base}}}{{256}}") + (rf"\cdot{hit}" if hit > 1 else "")),
            value=avg)
    if att == 3:
        half = _idiv(p + P["caster_mag"], 2)

        def roll(r):
            return _idiv(p * r * half, 256) * hit

        avg, lo, hi = roll(256), *(roll(r) for r in _roll_range(P))
        return _msg(
            f"t1=⌊(P+MAG)/2⌋   heal=⌊P×rand[{_rand_txt(P)}]×t1/256⌋",
            f"t1=⌊({p}+{P['caster_mag']})/2⌋={half}   heal={p}×(≈1)×{half}{hits_txt}",
            f"≈ {avg} HP healed   (random spread {lo}–{hi})",
            "Real formula (computeCurativeMagic). Shell halves healing in-game; Zombie targets take "
            "it as damage.", ("caster_mag",),
            latex=r"t_1=" + _floor_tex(r"\frac{P+MAG}{2}") + "\nheal=" + _floor_tex(r"\frac{P\cdot rand\cdot t_1}{256}"),
            latex_sub=(r"t_1=" + _floor_tex(rf"\frac{{{p}+{P['caster_mag']}}}{{2}}") + f"={half}\n"
                       + _floor_tex(rf"\frac{{{p}\cdot{_rand_txt(P)}\cdot{half}}}{{256}}")
                       + (rf"\cdot{hit}" if hit > 1 else "")),
            value=avg)

    # --- % current-HP damage (Demi family) ---
    if att == 8:
        hp = P["target_hp"]
        dmg = _idiv(p * hp, 16) * hit
        return _msg(
            "damage = ⌊P × currentHP / 16⌋",
            f"{p} × {hp} / 16{hits_txt}",
            f"≈ {dmg} damage   ({p}/16 = {p / 16 * 100:.1f}% of current HP)",
            "% current-HP attack (Demi). Misses Float / gravity-immune targets.", ("target_hp",),
            latex="dmg=" + _floor_tex(r"\frac{P\cdot currentHP}{16}"),
            latex_sub=_floor_tex(rf"\frac{{{p}\cdot{hp}}}{{16}}") + (rf"\cdot{hit}" if hit > 1 else ""), value=dmg)

    # --- revive ---
    if att == 5:
        mhp = P["target_maxhp"]
        percent = 0
        if CRONOS_ATTACK_TYPES:       # RevivePercent.dll: a spell's byte 0x0F, a battle item's 0x0C
            percent = min(100, _field(entry, "unknown_0x0f", 0) or _field(entry, "padding_0x0c", 0))
        if percent:
            revived = max(1, mhp * percent // 100)
            return _msg(
                "revive HP = maxHP × Revive HP % / 100", f"{mhp} × {percent} / 100",
                f"≈ {revived} HP on revive  ({percent}% of max)",
                "Cronos RevivePercent.dll: the \"Revive HP %\" field (0 = vanilla, 1/8 of max HP). From the Item command "
                "Med Data doubles it, never above max HP." + _zombie_revive_note(), ("target_maxhp",),
                latex="revive=" + _floor_tex(r"\frac{maxHP\cdot revive\%}{100}"),
                latex_sub=_floor_tex(rf"\frac{{{mhp}\cdot{percent}}}{{100}}"))
        return _msg(
            "revive HP = ⌊maxHP / 8⌋",
            f"{mhp} / 8",
            f"≈ {_idiv(mhp, 8)} HP on revive  (1/8 of max)",
            "Life-type revive (Damage_ComputeReviveHP). From the Item command with Med Data it's "
            "maxHP/4 instead." + _zombie_revive_note(),
            ("target_maxhp",),
            latex="revive=" + _floor_tex(r"\frac{maxHP}{8}"), latex_sub=_floor_tex(rf"\frac{{{mhp}}}{{8}}"))
    if att == 6:
        mhp = P["target_maxhp"]
        return _msg("revive HP = maxHP (full)", f"maxHP = {mhp}", f"{mhp} HP  (revive to full)",
                    "Full-Life-type: revives the target to full HP." + _zombie_revive_note(), ("target_maxhp",),
                    latex=r"revive=maxHP", latex_sub=rf"maxHP={mhp}")

    # --- %-of-maxHP heals (Full-cure / Angelo Recover; Unknown-1 also maxHP/16) ---
    if att in (21, 32):
        mhp = P["target_maxhp"]
        heal = _idiv(p * mhp, 16) * hit
        return _msg(
            "heal = ⌊P × maxHP / 16⌋",
            f"{p} × {mhp} / 16{hits_txt}",
            f"≈ {heal} HP healed   ({p}/16 = {p / 16 * 100:.1f}% of max HP)",
            "Percent-of-maxHP heal (Damage_ComputeCurativeItemSpecial). Full-cure uses P=16 → full "
            "heal.", ("target_maxhp",),
            latex="heal=" + _floor_tex(r"\frac{P\cdot maxHP}{16}"),
            latex_sub=_floor_tex(rf"\frac{{{p}\cdot{mhp}}}{{16}}") + (rf"\cdot{hit}" if hit > 1 else ""))

    # --- curative item (50 × power) ---
    if att == 4:
        heal = 50 * p * hit
        return _msg("heal = 50 × P", f"50 × {p}{hits_txt}", f"≈ {heal} HP healed",
                    "Curative-item formula; Med Data doubles it (not shown).", (),
                    latex=r"heal=50\cdot P", latex_sub=rf"50\cdot{p}" + (rf"\cdot{hit}" if hit > 1 else ""))

    # --- types that deal no HP damage (status / support / utility) ---
    if att == attack_reads.ATTACK_TYPE_MOOGLE_DANCE and CRONOS_ATTACK_TYPES:
        return _msg("each junctioned GF of the target gains  P % of its max HP", f"{p}%",
                    f"{min(100, p)}% of max HP given back to the GFs   (a KO'd GF comes back)",
                    "Moogle Dance with Cronos's MoogleCharm.dll: the power is the % of max HP (vanilla: the Chocobo World "
                    "level, power not used). The Moogle Charm item (attack type 14) uses the power of the "
                    "non-junctionable GF it summons, not its own.",
                    latex=r"HP_{GF} += maxHP_{GF}\cdot\frac{P}{100}", latex_sub=rf"{p}\%")
    unused = _power_unused(p, att)
    if unused is not None:
        return unused

    # --- everything else needs inputs this preview doesn't model (STR, GF level, fixed, ...) ---
    return _msg(
        f"'{name}': formula uses inputs not previewed here.",
        f"power = {p}, attack type = {att} ({name})",
        f"'{name}' — power {p}. (Not modelled in this preview.)",
        "This type needs a value this preview does not ask for: the target's level (LV Up / Down: new level = "
        "level × power / 8), the step count (type 33: power × steps / 1000) or the last summoned GF's level.")


class _PowerAs:
    """Entry view that answers ``get("spell_power")`` with another field (the Enemy-attack
    section calls its power byte ``attack_power``), so _magic_damage can be reused as is."""

    def __init__(self, entry, power):
        self._entry = entry
        self._power = power

    def get(self, name):
        if name == "spell_power":
            return self._power
        if name == "hit_count":
            return 1
        return self._entry.get(name) if self._entry else None


def _monster_damage(value, P, entry):
    # Enemy attack (kernel §4) power, per attack type through Damage_DispatchByAttackType
    # @0x4922b0. The attacker is a MONSTER: its STR/MAG come from the .dat stat curves, it has no
    # LUCK and no weapon STR bonus, and Damage_ComputeMagicAndGF @0x491ad0 HALVES offensive magic
    # when the attacker slot is >= 3 (a monster).
    p = entry.get("attack_power") if entry else None
    if p is None:
        p = value
    att = entry.get("attack_type") if entry else 1
    name = ATTACK_TYPE_NAMES.get(att, f"type {att}")

    def out(params, sym, sub, res, note, latex, latex_sub, value=None):
        return {"params": params, "symbolic": sym, "substituted": sub, "result": res,
                "note": note, "latex": latex, "latex_sub": latex_sub, "value": value}

    # --- physical (Damage_ComputePhysicalCore @0x492c40 mode 0; 36 = mode 19, VIT forced 0) ---
    if att in (1, 9, 36):
        s = P["monster_str"]
        vit = 0 if att == 36 else P["target_vit"]
        k = CRONOS_DEFENCE if _cronos(P) else 265
        t1, t2, roll = _physical_steps(p, k, s, vit)
        avg, lo, hi = roll(256), *(roll(r) for r in _roll_range(P))
        return out(
            ("monster_str",) + (() if att == 36 else ("target_vit",)),
            _physical_symbolic("P", k, "STR", P) + "   (×2 on crit)"
            + ("   [VIT forced 0]" if att == 36 else ""),
            _physical_substituted(p, k, s, vit, t1, t2),
            f"≈ {avg} damage per hit  (random {lo}–{hi}; a crit doubles it → ≈{2 * avg})",
            (f"Cronos damage formula: {CRONOS_DEFENCE} instead of 265. " if _cronos(P) else "")
            + f"Attack type '{name}'. Damage_ComputePhysicalCore @0x492c40 with the MONSTER's STR "
            "(its .dat STR curve × the AI stat multiplier) - no weapon STR bonus. VIT is the "
            "target character's (0 under Vit0/Meltdown). Crit ×2, Back Attack ×2, Protect ÷2, "
            "Zombie target ÷2 (Damage_ApplyPhysicalModifiers @0x48f600); Defend / Invincible / "
            "Petrify nullify it. Hit roll: see the Hit rate f(x). Elemental not shown." + STEPS_NOTE,
            _physical_tex("P", k, "STR"), _physical_tex_sub(p, k, s, vit, t1, t2, avg))

    # --- offensive magic: same core as a spell, then halved for a monster caster ---
    if att in (2, 22, 26):
        spr = 0 if att == 22 else P["target_spr"]
        elem = P["elem_defense"]   # damage taken %, as Ifrit shows it (= 900 - engine elemDef)
        k, base, base_sym, base_sub, base_tex, base_tex_sub = _magic_core(P, p, P["monster_mag"])
        t1 = _idiv((k - spr) * base, 4)
        t2 = _idiv(p * t1, 256)
        halve = 1 if _cronos(P) else 2       # Cronos never halves a monster caster

        def roll(r):
            return _idiv(_idiv(_idiv(r * t2, 256), halve) * elem, 100)

        avg, lo, hi = roll(256), *(roll(r) for r in _roll_range(P))
        halved = "" if halve == 1 else "/2"
        rolled = f"⌊rand[{_rand_txt(P)}]×t2/256⌋" if halve == 1 else f"⌊⌊rand[{_rand_txt(P)}]×t2/256⌋/2⌋ (monster)"
        return out(
            ("monster_mag",) + (() if att == 22 else ("target_spr",)) + ("elem_defense",),
            f"t1=⌊({k}−SPR)×{base_sym}/4⌋   t2=⌊P×t1/256⌋   dmg=⌊{rolled}×element%/100⌋"
            + ("   [SPR forced 0]" if att == 22 else ""),
            f"t1=⌊({k}−{spr})×{base_sub}/4⌋={t1}   t2=⌊{p}×{t1}/256⌋={t2}   " + ("÷2   " if halve == 2 else "")
            + f"×{elem}/100",
            f"≈ {avg} damage   (random {lo}–{hi})",
            f"Attack type '{name}'. " + _cronos_magic_note(P)
            + ("Damage_ComputeMagicAndGF @0x491ad0: a MONSTER caster's magic damage is halved "
               "(damage >>= 1 when the attacker slot >= 3) - the same spell hurts half as much from "
               "a monster as from a character. " if halve == 2 else "Damage_ComputeMagicAndGF @0x491ad0. ")
            + "Then Shell ÷2, Defend ÷2, then the " + _element_note()
            + (" LV? Attack only hits targets whose level is a multiple of the hit rate byte."
               if att == 26 else "") + STEPS_NOTE,
            _magic_steps_tex(k, base_tex, halved),
            _magic_steps_sub(k, spr, base_tex_sub, t1, p, t2, P, elem, halved) + rf"\approx {avg}",
            avg)

    # --- % current HP (7 = physical path mode 1, 8 = magic path): P × curHP / 16 ---
    if att in (7, 8):
        hp = P["target_hp"]
        dmg = _idiv(p * hp, 16)
        return out(
            ("target_hp",), "damage = ⌊P × currentHP / 16⌋", f"{p} × {hp} / 16",
            f"≈ {dmg} damage   ({p}/16 = {p / 16 * 100:.1f}% of current HP)",
            f"Attack type '{name}'. Gravity-immune targets are missed"
            + (" (physical path: also needs the hit roll; Protect halves)." if att == 7 else
               " (magic path: Shell / Defend halve). Not halved for a monster caster."),
            "dmg=" + _floor_tex(r"\frac{P\cdot currentHP}{16}"), _floor_tex(rf"\frac{{{p}\cdot{hp}}}{{16}}") + f"={dmg}")

    # --- Kamikaze: Damage_ComputePhysicalCore mode 3 ---
    if att == 18:
        mhp = P["attacker_maxhp"]
        return out(
            ("attacker_maxhp",), "damage = 5 × attacker max HP   (power: only 0 = Miss)",
            f"5 × {mhp}", f"≈ {5 * mhp} damage  (before the {_damage_cap().split()[0]} cap)",
            "Kamikaze (Damage_ComputePhysicalCore @0x492c40 mode 3): 5 × the monster's own max "
            "HP; the power byte only counts as 0 (shows Miss) or not 0. Rolls the physical hit and the crit; "
            "Protect halves.",
            r"dmg = 5\cdot maxHP_{atk}", rf"5\cdot{mhp}={5 * mhp}")

    # --- Everyone's Grudge: mode 16, P × target character's kill count ---
    if att == 34:
        kills = P["target_kills"]
        return out(
            ("target_kills",), "damage = P × target's kill count", f"{p} × {kills}",
            f"≈ {p * kills} damage  (before the {_damage_cap().split()[0]} cap)",
            "Everyone's Grudge (Damage_ComputePhysicalWithHitCritRoll @0x492e10 mode 16): power × "
            "the TARGET character's NumKills from the savemap; 0 against a monster target.",
            r"dmg = P\cdot kills_{tgt}", rf"{p}\cdot{kills}={p * kills}")

    # --- fixed family: Damage_ComputeFixedSpecial @0x4931c0 ---
    if att == 27:
        hr = (entry.get("hit_rate") if entry else 0) or 0
        dmg = 100 * p - hr
        return out(
            (), "damage = 100 × P − hitRate", f"100 × {p} − {hr}", f"{dmg} damage  (no random spread)",
            "Fixed Damage (Damage_ComputeFixedSpecial @0x4931c0 mode 11): the hit rate byte is "
            "SUBTRACTED from 100 × power - it is not an accuracy here. Ignores STR/MAG/VIT/SPR; "
            "misses Petrify/Invincible targets.",
            r"dmg = 100\,P - hitRate", rf"100\cdot{p}-{hr}={dmg}")
    if att == 28:
        hp = P["target_hp"]
        return out(("target_hp",), "damage = target current HP − 1", f"{hp} − 1",
                   f"{hp - 1} damage  (leaves the target at 1 HP)",
                   "Damage_ComputeFixedSpecial @0x4931c0 mode 12; power is ignored.",
                   r"dmg = currentHP - 1", rf"{hp}-1={hp - 1}")
    if att == 35:
        return out((), "damage = 1", "power not used", "1 damage",
                   "Damage_ComputeFixedSpecial @0x4931c0 mode 18 (Excalipoor-style): always 1.",
                   r"dmg = 1", r"1")

    # --- heals / revive / status-only types: same formulas as a spell, power = this byte, the monster's own MAG ---
    result = _magic_damage(p, {**P, "caster_mag": P["monster_mag"]}, _PowerAs(entry, p))
    result["params"] = tuple("monster_mag" if key == "caster_mag" else key for key in result["params"])
    return result


def _crisis(value, P, entry):
    da = P["dead_allies"]
    hpr = P["hp_ratio"]
    mult = P["crisis_hp_mult"]
    RAND = 127  # average of GetRandomInt() 0..255
    status_sum = value  # this status's contribution when it (alone) is active
    num = 10 * (status_sum + 4 * (5 * da + 40)) - 10 * mult * hpr // 100
    lvl = _idiv(num, RAND + 160) - 4
    lvl = max(0, min(4, lvl))
    return {
        "params": ("dead_allies", "hp_ratio", "crisis_hp_mult"),
        "symbolic": "crisis = (10 x (statusSum + 4 x (5 x deadAllies + 40)) "
                    "- 10 x hpMult x HP% ) / (rand + 160) - 4   [clamp 0..4]",
        "substituted": f"(10 x ({status_sum} + 4 x (5 x {da} + 40)) "
                       f"- 10 x {mult} x {hpr}%) / ({RAND}+160) - 4",
        "result": f"crisis level ≈ {lvl}   (Limit Break available if > 0)",
        "note": "This status alone contributes statusSum = its byte. rand (0-255) is fixed at "
                "its average 127 here; in-game it makes the level flicker. Higher = Limit Break "
                "triggers more readily.",
        "latex": (r"crisis=\left\lfloor\frac{10\,(statusSum+4(5\,deadAllies+40))-10\,hpMult\,"
                  r"\frac{HP\%}{100}}{rand+160}\right\rfloor-4"),
        "latex_sub": (rf"\left\lfloor\frac{{10\,({status_sum}+4(5\cdot{da}+40))-10\cdot{mult}\cdot"
                      rf"\frac{{{hpr}}}{{100}}}}{{{RAND}+160}}\right\rfloor-4={lvl}"),
    }


# --- character base-stat curves (kernel section 7) --------------------------
# Each stat stores 4 coefficients (c1..c4) defining the character's BASE value of that
# stat at a given level (before junctions/bonuses). Three distinct curve shapes, all
# verified against the engine:
#   HP            (Stat_ComputeCharaMaxHP  0x496310): L*c1 - 10*L^2/c2 + c3   (c4 UNUSED)
#   STR/VIT/MAG/SPR (Stat_ComputeCharaStat 0x496440): (L*c1/10 + L/c2 - L^2/(2*c4) + c3)/4
#   SPD/LUCK      (same fn, separate branch 0x496440): L*c1 + L/c2 - L/c4 + c3  (linear!)
# All divisions truncate. HP has no base cap (final maxHP capped 9999 after junction);
# the other stats are capped at 255 by CapTo255 (0x495930). doomtrain's charts get HP and
# the STR family right but apply the STR-family formula to SPD/LUCK, which is wrong - they
# use the simpler linear shape above.
_CHAR_STAT_LABELS = {"hp": "HP", "str": "STR", "vit": "VIT", "mag": "MAG",
                     "spr": "SPR", "spd": "SPD", "luck": "LUCK"}
_CHAR_STAT_KIND = {"hp": "hp", "str": "std", "vit": "std", "mag": "std", "spr": "std",
                   "spd": "lin", "luck": "lin"}


def _make_char_stat(stat):
    kind = _CHAR_STAT_KIND[stat]
    ST = _CHAR_STAT_LABELS[stat]

    def fn(value, P, entry):
        L = P["char_level"]
        c1 = entry.get(f"{stat}_1") if entry else 0
        c2 = entry.get(f"{stat}_2") if entry else 0
        c3 = entry.get(f"{stat}_3") if entry else 0
        c4 = entry.get(f"{stat}_4") if entry else 0
        if kind == "hp":
            base = L * c1 - _idiv(10 * L * L, c2) + c3
            capped = max(base, 0)
            sym = "HP = level x c1  -  10 x level² / c2  +  c3"
            sub = f"{L} x {c1} - 10 x {L}² / {c2} + {c3} = {base}"
            res = f"Base HP at level {L}: {capped}"
            note = ("Character base HP (Stat_ComputeCharaMaxHP @0x496310), before HP-J and "
                    "bonuses. c4 is unused for HP. Final battle maxHP = junctionMult% x this, "
                    "capped at 9999.")
            latex = r"HP = level\cdot c_1 - " + _floor_tex(r"\frac{10\,level^2}{c_2}") + " + c_3"
            latex_sub = rf"{L}\cdot{c1} - " + _floor_tex(rf"\frac{{10\cdot{L}^2}}{{{c2}}}") + f" + {c3} = {base}"
        elif kind == "std":
            base = _idiv(_idiv(L * c1, 10) + _idiv(L, c2) - _idiv(L * L, c4 * 2) + c3, 4)
            capped = max(0, min(255, base))
            sym = f"{ST} = ( level x c1 / 10  +  level / c2  -  level² / (2 x c4)  +  c3 ) / 4"
            sub = f"({L}x{c1}/10 + {L}/{c2} - {L}²/(2x{c4}) + {c3}) / 4 = {base}"
            res = f"Base {ST} at level {L}: {capped}" + ("  (capped at 255)" if base > 255 else "")
            note = ("Character base stat (Stat_ComputeCharaStat @0x496440), before junctions/"
                    "bonuses. All divisions truncate; result capped at 255.")
            latex = f"{ST} = " + _floor_tex(rf"\frac{{\lfloor level\cdot c_1/10\rfloor + \lfloor level/c_2\rfloor "
                                            rf"- \lfloor level^2/2c_4\rfloor + c_3}}{{4}}")
            latex_sub = _floor_tex(rf"\frac{{{_idiv(L * c1, 10)} + {_idiv(L, c2)} - {_idiv(L * L, c4 * 2)} + {c3}}}{{4}}") \
                + f" = {base}"
        else:  # lin (SPD, LUCK)
            base = L * c1 + _idiv(L, c2) - _idiv(L, c4) + c3
            capped = max(0, min(255, base))
            sym = f"{ST} = level x c1  +  level / c2  -  level / c4  +  c3"
            sub = f"{L}x{c1} + {L}/{c2} - {L}/{c4} + {c3} = {base}"
            res = f"Base {ST} at level {L}: {capped}" + ("  (capped at 255)" if base > 255 else "")
            note = (f"Character base {ST} (Stat_ComputeCharaStat @0x496440, SPD/LUCK branch). "
                    "A plain LINEAR curve — no quadratic term and no /4, unlike STR/VIT/MAG/SPR. "
                    "Divisions truncate; result capped at 255. (doomtrain charts this stat with "
                    "the STR-family formula, which is incorrect.)")
            latex = (rf"{ST} = level\cdot c_1 + " + _floor_tex(r"\frac{level}{c_2}") + " - "
                     + _floor_tex(r"\frac{level}{c_4}") + " + c_3")
            latex_sub = (rf"{L}\cdot{c1} + " + _floor_tex(rf"\frac{{{L}}}{{{c2}}}") + " - "
                         + _floor_tex(rf"\frac{{{L}}}{{{c4}}}") + f" + {c3} = {base}")
        return {
            "params": ("char_level",),
            "symbolic": sym,
            "substituted": sub,
            "result": res,
            "note": note,
            "latex": latex,
            "latex_sub": latex_sub,
            "value": capped,
            "plot": {"param": "char_level", "x_label": "Level", "y_label": f"Base {ST}"},
        }

    return fn


def _char_exp(value, P, entry):
    # Verified in Stat_ComputeLevelFromExp @0x4961d0: the EXP curve has two sub-parameters, now
    # exposed as two separate bytes. LOW (exp_linear) scales a linear term (x10 EXP/level); HIGH
    # (exp_quadratic) scales a quadratic term (/256). Cumulative EXP to reach level L =
    # 10*(L-1)*lo + (L-1)^2*hi/256.
    lo = (entry.get("exp_linear") if entry else 0) or 0
    hi = (entry.get("exp_quadratic") if entry else 0) or 0
    L = P["char_level"]
    n = L - 1
    total = 10 * n * lo + _idiv(n * n * hi, 256)
    per = (10 * L * lo + _idiv(L * L * hi, 256)) - total  # L -> L+1 increment
    curve = "flat (linear)" if hi == 0 else "accelerating (quadratic)"
    return {
        "params": ("char_level",),
        "symbolic": "totalExp(L) = 10 x (L−1) x expLow  +  (L−1)² x expHigh / 256   "
                    "[expLow = low byte, expHigh = high byte]",
        "substituted": f"expLow={lo}, expHigh={hi}   →   10x{n}x{lo} + {n}²x{hi}/256 = {total}",
        "result": f"Total EXP to reach level {L}: {total}   (+{per} for the next level)",
        "value": total,
        "plot": {"param": "char_level", "x_label": "Level", "y_label": "Total EXP"},
        "note": (f"The 'EXP modifier' WORD packs two values: low byte {lo} (linear, x10/level) and "
                 f"high byte {hi} (quadratic, /256). Here the curve is {curve}. Retail value 100 "
                 "(low=100, high=0) → a flat 1000 EXP per level. Verified in "
                 "Stat_ComputeLevelFromExp @0x4961d0."),
        "latex": (r"totalExp(L) = 10\,(L-1)\,expLow + \left\lfloor\frac{(L-1)^2\,expHigh}{256}"
                  r"\right\rfloor"),
        "latex_sub": (rf"10\cdot{n}\cdot{lo} + \left\lfloor\frac{{{n}^2\cdot{hi}}}{{256}}"
                      rf"\right\rfloor = {total}"),
    }


# --- weapon / physical-combat formulas (kernel section 5) -------------------
def _character_attack(power, P, entry, att, hits=1):
    """What a character's attack of type ``att`` deals at ``power``: a battle item, a Blue Magic, a weapon..."""
    view = _BlueMagicView(entry, {"attack_type": att, "spell_power": power, "attack_power": power,
                                  "hit_count": hits, "str_bonus": 0})
    if att in (1, 9, 10, 36):
        return _physical_damage(power, P, view)
    if att in (7, 18, 27, 28, 34, 35):
        return _monster_damage(power, P, view)    # no monster stat in these: same formula from a character
    return _magic_damage(power, P, view)


def _weapon_attack_type(entry, default=None):
    """The attack type of a weapon's Attack (Squall's and Seifer's is always the gunblade), or any entry's own."""
    att = _field(entry, "attack_type", default)
    if att is not None and _field(entry, "weapon_tier") is not None:
        return attack_reads.weapon_type(att, _field(entry, "character_id"))
    return att


def _weapon_damage(value, P, entry):
    """A weapon's attack power: the physical formula, or the one of the weapon's own attack type."""
    att = _weapon_attack_type(entry, 1)
    if att in (1, 9, 10, 36):
        return _physical_damage(value, P, _EntryWith(entry, {"attack_type": att}) if entry else entry)
    out = _character_attack(_field(entry, "attack_power", value), P, entry, att)
    out["note"] = f"The weapon's attack type is {att}: not the usual physical attack. " + (out.get("note") or "")
    return out


def _physical_steps(power, k, strength, vit, gunblade=False):
    """(t1, t2, roll) of the physical formula: ``roll(r, factor)`` is the damage at the random roll r (256 = average).

    Damage_ComputePhysicalCore @0x492c40 / Damage_ComputePhysicalWithHitCritRoll @0x492e10 divide by 16 and a crit
    doubles the result afterwards. Damage_ComputeGunblade @0x48f480 divides by 128 a value x4 (= / 32) and multiplies
    by 2, or 3 on a trigger (CRIT_DAMAGE / 20 + 2), before the roll is divided: up to 1 damage apart."""
    t1 = _idiv((k - vit) * (strength + _idiv(strength * strength, 16)), 256)
    if gunblade:
        t2 = _idiv(4 * power * t1, 128)
        return t1, t2, lambda r, factor=2: _idiv(r * factor * t2, 256)
    t2 = _idiv(power * t1, 16)
    return t1, t2, lambda r, factor=1: _idiv(r * t2, 256) * factor


def _physical_symbolic(power, k, strength, P, gunblade=False):
    last = (f"t2=⌊{power}×t1/32⌋   dmg=⌊rand[{_rand_txt(P)}]×2×t2/256⌋   (×3 instead of ×2 on a trigger)" if gunblade else
            f"t2=⌊{power}×t1/16⌋   dmg=⌊rand[{_rand_txt(P)}]×t2/256⌋")
    return f"t1=⌊({k}−VIT)×({strength}+⌊{strength}²/16⌋)/256⌋   " + last


def _physical_substituted(p, k, s, vit, t1, t2, gunblade=False):
    return (f"t1=⌊({k}−{vit})×({s}+⌊{s}²/16⌋)/256⌋={t1}   t2=⌊{p}×{t1}/{32 if gunblade else 16}⌋={t2}   "
            f"dmg=(≈1)×{'2×' if gunblade else ''}{t2}")


def _physical_tex(power, k, strength, gunblade=False):
    divisor, factor = (32, r"2\cdot ") if gunblade else (16, "")
    return (r"t_1=" + _floor_tex(rf"\frac{{({k}{{-}}VIT)({strength} + \lfloor {strength}^2/16\rfloor)}}{{256}}")
            + "\nt_2=" + _floor_tex(rf"\frac{{{power}\cdot t_1}}{{{divisor}}}")
            + "\ndmg=" + _floor_tex(rf"\frac{{rand\cdot {factor}t_2}}{{256}}"))


def _physical_tex_sub(p, k, s, vit, t1, t2, average, gunblade=False):
    return (r"t_1=" + _floor_tex(rf"\frac{{({k}{{-}}{vit})({s}+\lfloor {s}^2/16\rfloor)}}{{256}}") + f"={t1}\nt_2="
            + _floor_tex(rf"\frac{{{p}\cdot{t1}}}{{{32 if gunblade else 16}}}") + f"={t2}\n" + rf"dmg\approx {average}")


def _physical_damage(value, P, entry):
    # Physical damage core, verified in ComputeWithDamageSTRFormula @0x492c40 /
    # computeAttackPhysical @0x492e10: dmg = P*(265-VIT)*(STR + STR^2/16)/256/16 * rand/256.
    # The weapon's STR bonus is added to the attacker's STR first; a crit doubles the result.
    p = entry.get("attack_power") if entry else None
    if p is None:
        p = value
    sbonus = (entry.get("str_bonus") if entry else 0) or 0
    base_str = P["attacker_str"]
    eff_str = min(255, base_str + sbonus)
    ignore_vit = bool(entry) and entry.get("attack_type") == 36
    vit = 0 if ignore_vit else P["target_vit"]
    # Cronos patches the constant of every physical copy (gunblade included): 285 - VIT.
    gunblade = bool(entry) and entry.get("attack_type") == ATTACK_TYPE_GUNBLADE
    k = CRONOS_DEFENCE if _cronos(P) else 265
    t1, t2, roll = _physical_steps(p, k, eff_str, vit, gunblade)
    avg, lo, hi = roll(256), *(roll(r) for r in _roll_range(P))
    strp = f"STR₊ = {base_str} + {sbonus} = {eff_str}" if sbonus else f"STR₊ = {eff_str}"
    return {
        "params": ("attacker_str",) + (() if ignore_vit else ("target_vit",)),
        "symbolic": "STR₊ = STR + weaponStrBonus;  "
                    + _physical_symbolic("power", k, "STR₊", P, gunblade)
                    + ("   [VIT forced 0]" if ignore_vit else "") + ("" if gunblade else "   (×2 on crit)"),
        "substituted": f"{strp};   " + _physical_substituted(p, k, eff_str, vit, t1, t2, gunblade),
        "result": f"≈ {avg} damage per hit  (random {lo}–{hi}; "
                  + (f"a perfect trigger → ≈{roll(256, 3)})" if gunblade else f"a crit doubles it → ≈{2 * avg})"),
        "note": (f"Cronos damage formula: {CRONOS_DEFENCE} instead of 265 for every physical attack. "
                 if _cronos(P) else "")
                + ("A gunblade (Damage_ComputeGunblade): a trigger hit is ×1.5, and it never rolls a crit. "
                   if gunblade else "")
                + "Physical damage core (ComputeWithDamageSTRFormula @0x492c40). The STR bonus IS "
                "accounted for — this weapon's STR bonus is added into the STR stat (GetCharacterStat "
                "@0x496440, STR only) and that boosted STR₊ is what feeds this formula. So set "
                "'Attacker STR' to your STR before this weapon; the bonus is added on top. VIT is the "
                "target's (0 under Vit0/Meltdown). Crit ×2 (+ white screen flash), Back Attack ×2, "
                "Protect ÷2 (and shows the Protect shimmer, effect 39), Zombie target ÷2 "
                "(Damage_ApplyPhysicalModifiers @0x48f600). Defend/Invincible/Petrify fully NULLIFY "
                "physical (unlike magic, which Defend only halves). Elemental and drain modifiers "
                "not shown; a negative final result (elemental absorb) displays as a GREEN heal "
                "number (HIT_TYPE_RESTORATIVE)." + STEPS_NOTE,
        "latex": "STR_{+}=STR+bonus\n" + _physical_tex("power", k, "STR_{+}", gunblade),
        "value": avg,
        "latex_sub": f"STR_{{+}}={eff_str}\n" + _physical_tex_sub(p, k, eff_str, vit, t1, t2, avg, gunblade),
    }


def _no_crit(value, att):
    """Render dict for an attack type that never rolls a crit (None: it does)."""
    if att is None or att == ATTACK_TYPE_GUNBLADE \
            or attack_reads.reads(attack_reads.CRIT, att, CRONOS_ATTACK_TYPES):
        return None
    name = ATTACK_TYPE_NAMES.get(att, f"type {att}")
    return {
        "params": (),
        "symbolic": "no crit roll for this Attack Type",
        "substituted": f"Attack Type {att} ({name}) - crit bonus {value} is not read",
        "result": "0% critical-hit chance — this attack type never crits",
        "note": "Only the physical attacks roll a crit (Damage_RollCrit @0x492b30): Physical (1), % Physical (7), "
                "Renzokuken finisher (9), Kamikaze (18), Everyone's Grudge (34), Physical ignore VIT (36)"
                + (" and Cronos's Physical Item (37)" if CRONOS_ATTACK_TYPES else "")
                + ". The ×2 of a crit is in Damage_ApplyPhysicalModifiers @0x48f600, which magic, GF, healing and fixed "
                "damage never go through.",
        "latex": r"\text{no crit roll}",
        "latex_sub": r"P(crit) = 0",
    }


def _crit_chance(value, P, entry):
    att = _weapon_attack_type(entry)
    none = _no_crit(value, att)
    if none is not None:
        return none
    # Damage_RollCrit @0x492b30: crit if random byte 0..255 <= critBonus + LUCK. The kernel byte
    # feeding this is named crit_bonus on Weapons/Enemy attacks/Blue Magic and crit_increase on
    # Shot - confirmed the SAME roll for all 4 via their RELATED_TO_CRIT_BONUS write sites in
    # Battle_applyDamage (0x4901e9 Blue Magic, 0x49041e default/weapon+enemy-attack+Shot dispatch).
    # `value` is always this specific field's own current value, so no need to know its name.
    if att == ATTACK_TYPE_GUNBLADE:
        # Damage_ComputeGunblade @0x48f480 clears BOOL_ATTACK_CRITED and never calls the roll.
        return {
            "params": (),
            "symbolic": "Gunblade attack: no crit roll",
            "substituted": f"crit bonus {value} is not read in battle",
            "result": "0% critical-hit chance — the trigger replaces crits (×1.5 on a perfect "
                      "trigger)",
            "note": "Damage_DispatchByAttackType @0x4922b0 sends Attack Type 10 to "
                    "Damage_ComputeGunblade @0x48f480, which sets BOOL_ATTACK_CRITED = 0 and never "
                    "calls Damage_RollCrit. Its damage multiplier is (triggerDamage/20 + 2)/2: "
                    "×1 without a trigger, ×1.5 with a perfect one.",
            "latex": r"\text{Gunblade: no crit roll}",
            "latex_sub": r"P(crit) = 0",
        }
    luck = P["attacker_luck"]
    thr = min(255, value + luck)
    pct = (thr + 1) / 256 * 100 if thr > 0 else 0.0
    return {
        "params": ("attacker_luck",),
        "symbolic": "crit if  rand(0..255) ≤ thisValue + LUCK",
        "substituted": f"{value} + {luck} = {thr}   (threshold out of 256)",
        "result": f"≈ {pct:.1f}% critical-hit chance",
        "note": "Damage_RollCrit @0x492b30: this value plus the attacker's LUCK is the threshold; "
                "a random byte (0-255) ≤ it crits, doubling physical damage. (The wiki's old "
                "255×(critBonus+LUCK)/255 is the same value — the ×255/255 is a no-op.) Verified "
                "for Weapons, Enemy attacks, Blue Magic and Shot - all four feed the identical roll.",
        "latex": r"P(crit) = \frac{value + LUCK + 1}{256}",
        "latex_sub": rf"\frac{{{value} + {luck} + 1}}{{256}}\approx {pct:.1f}\%" if thr > 0 else r"P(crit) = 0",
    }


def _crit_chance_monster(value, P, entry):
    # Same Damage_RollCrit roll, but the attacker is a MONSTER, and a monster has no LUCK stat:
    # setMonsterInfoFromDatInfoSection @0x48bbd0 writes charaStat[5] (LUCK) = 0 at load and nothing
    # ever writes it again for a monster slot (the monster .dat info section only carries
    # HP/STR/VIT/MAG/SPR/SPD/EVA curves - there is no LUCK curve). Damage_RollCrit reads exactly
    # that byte, so the LUCK term is a hard 0 here and this kernel byte alone decides the chance.
    # Hence no editable LUCK parameter: offering one would only invite a wrong assumption.
    att = _field(entry, "attack_type")
    if att == ATTACK_TYPE_GUNBLADE:
        return _crit_chance(value, P, entry)
    none = _no_crit(value, att)
    if none is not None:
        return none
    thr = min(255, value)
    pct = (thr + 1) / 256 * 100 if thr > 0 else 0.0
    return {
        "params": (),
        "symbolic": "crit if  rand(0..255) ≤ thisValue     (monster LUCK is always 0)",
        "substituted": f"{value} + 0 = {thr}   (threshold out of 256)",
        "result": f"≈ {pct:.1f}% critical-hit chance"
                  + ("   — 255 = always crits" if value >= 255 else ""),
        "note": "Damage_RollCrit @0x492b30 adds the attacker's LUCK (charaStat[5]) to this value, "
                "but a monster's LUCK is hard-set to 0 by setMonsterInfoFromDatInfoSection "
                "@0x48bbd0 and never changes - monsters have no LUCK stat in their .dat. So for "
                "enemy attacks the chance is exactly (thisValue + 1)/256 (0 for 0) and this byte is the ONLY source "
                "of crits for a monster. A crit doubles the physical damage (and fires the white "
                "screen flash). Only the physical Attack Types use it: Physical (1), % Physical (7), "
                "Renzokuken finisher (9), Kamikaze (18), Everyone's Grudge (34), Physical ignore VIT (36)"
                + (", Cronos's Physical Item (37)" if CRONOS_ATTACK_TYPES else "")
                + " - on any other Attack Type this byte is inert.",
        # No \underbrace / \text here: matplotlib's mathtext (formula_latex.render) doesn't
        # support them and would silently fall back to the plain-text formula.
        "latex": r"P(crit) = \frac{value + LUCK_{monster} + 1}{256} = \frac{value + 1}{256}"
                 r"\quad (LUCK_{monster} = 0)",
        "latex_sub": rf"\frac{{{value} + 0 + 1}}{{256}}\approx {pct:.1f}\%" if thr > 0 else r"P(crit) = 0",
    }


# ALL 37 Attack Types (0-36) are now individually decompiled and categorized off the dispatcher
# Battle_DamageGettingRelated @0x4922b0 - nothing below is inferred from a field name. Two sets
# route the status-accuracy byte through the real STR/VIT vs MAG/SPR Battle_ApplyStatusWithResist
# Roll; the remaining sets each use a DIFFERENT mechanism (or ignore the byte entirely) - see the
# per-set decompile notes just below.
#   STR/VIT physical: Damage_ComputePhysicalCore / Damage_ComputePhysicalWithHitCritRoll ->
#     HpModifierComputationForPhysical's STR/VIT status roll.
#   MAG/SPR magic/GF: Damage_ComputeMagicAndGF -> applyHitStatusEffect(STATUS_DEF_CATEGORY_MAGICAL).
_PHYSICAL_ATTACK_TYPES = attack_reads.PHYSICAL_STATUS_TYPES
_MAGICAL_ATTACK_TYPES = attack_reads.MAGICAL_STATUS_TYPES
# Every other Attack Type's downstream function was individually decompiled and read (not
# inferred) - each routes status_attack_enabler through a DIFFERENT, non-Battle_ApplyStatus
# WithResistRoll mechanism, or doesn't read it at all:
#   Curative Item / White Wind / Angelo Recover (Damage_ComputeCurativeItemSpecial @0x493450):
#     `if (HIT_ATTACK_ACCURACY > rand(1..100)) checkDoubleStatusApply(...)` - a flat %, no stat
#     terms at all, and it CURES the listed statuses (removeStatus), not inflicts them.
#   Curative Magic / the Demi-type Unknown_1 (Damage_ComputeCurativeMagic @0x493280): calls
#     checkDoubleStatusApply UNCONDITIONALLY - HIT_ATTACK_ACCURACY is never read. Byte is dead.
#   Revive / Revive At Full HP (Damage_ComputeReviveHP @0x491940): clears Death unconditionally (if
#     present, not sealed). A Zombie-status target takes a Magic Attack instead, statuses included:
#     the only case that reads HIT_ATTACK_ACCURACY.
#   LV Down / LV Up (computeLvlUpDown @0x493650): `if (accuracy <= rand(0..255)) fail` gates the
#     WHOLE level-change action (a plain byte-range roll, no STR/VIT or MAG/SPR term) - this is a
#     success chance, not a "status inflicted" roll, but reuses the same kernel byte position.
#   Fixed Damage / Target-Current-HP-1 / Fixed-Magic-Based-on-GF-Level / 1 HP Damage
#     (Damage_ComputeFixedSpecial @0x4931c0): no HIT_ATTACK_ACCURACY reference anywhere. Dead.
#   Card (Battle_DamageGettingRelated case @0x492796 -> the actual capture roll is
#     Battle_RollCardCommand @0x48fba0): capture = (256 - 255*curHP/maxHP)/256 vs rand byte, rare
#     card 6.25%. This byte is NOT read.
#   Devour (dispatcher case @0x4926cf): success needs attacker_HP >= target_HP, chance =
#     (attackerHP - targetHP)/attackerHP; the byte is NOT read (Devour's status/stat effect comes
#     from the Devour kernel section, applied on success).
#   Scan (case @0x4925a6): reveals monster info, no roll, byte not read.
#   Angelo Search (case @0x49284b): finds a random item, no roll, byte not read.
#   Moogle Dance (case @0x4928d3): flags the target's junctioned GFs for HP recovery, no roll,
#     byte not read.
_CURE_FLAT_TYPES = attack_reads.CURATIVE_ITEM_TYPES
_CURE_ALWAYS_TYPES = {3, 21}
_REVIVE_ALWAYS_TYPES = attack_reads.REVIVE_TYPES
_LV_UPDOWN_TYPES = attack_reads.LEVEL_CHANGE_TYPES
_CARD_TYPES = {17}
_DEVOUR_TYPES = {19}
_UTILITY_TYPES = {12, 23, 24}  # Scan, Angelo Search, Moogle Dance
# None (0) hits the dispatcher's LABEL_46 (sets the success flag, no damage/roll); 14 (Summon
# Item?), 30/31 (Unknown 2/3) have no dispatcher case at all -> default -> no effect. None read
# HIT_ATTACK_ACCURACY.
_NO_EFFECT_TYPES = {0, 14, 30, 31}
_NO_ROLL_TYPES = {27, 28, 29, 35}


def _above_roll_percent(value):
    """Chance in % of ``value`` > GetRandomInt() % 100 + 1 (the curative item family's hit and cure rolls). The random
    byte is 0-255, so the results 1-56 come up 3 times in 256 and 57-100 twice: not a plain percentage."""
    return sum(value > byte % 100 + 1 for byte in range(256)) / 256 * 100


def _status_accuracy(value, P, entry):
    atk_type = entry.get("attack_type") if entry and entry.has_field("attack_type") else None
    if atk_type == MISSING_HP_POWER_TYPE:
        atk_type = attack_reads.game_type(atk_type, CRONOS_ATTACK_TYPES)    # Cronos: a Magic Attack
    res_pct = P["target_resistance"]   # as the Ifrit Stat tab shows it: 0 = neutral, >= 100 immune
    res = res_pct + 100                # the stored resistance the engine compares

    if atk_type in _PHYSICAL_ATTACK_TYPES or atk_type in _MAGICAL_ATTACK_TYPES:
        # Battle_ApplyStatusWithResistRoll @0x48f9f0: fails outright if the target already has
        # the status, or its per-status mental resistance is >=200 (0xC8). Otherwise:
        #   chance = accuracy + attackerStat/4 - targetStat/4 - targetResistance
        #   accuracy 255      -> guaranteed (stat/resistance check skipped entirely)
        #   chance <= 0       -> fails
        #   accuracy 250..254 -> guaranteed if chance > 0
        #   else              -> roll floor(chance*255/100) against rand(0..255)
        if atk_type in _PHYSICAL_ATTACK_TYPES:
            atk_stat, tgt_stat, stat_label = P["attacker_str"], P["target_vit"], "STR/VIT"
            params = ("attacker_str", "target_vit", "target_resistance")
        else:
            atk_stat, tgt_stat, stat_label = P["caster_mag"], P["target_spr"], "MAG/SPR"
            params = ("caster_mag", "target_spr", "target_resistance")
        physical = atk_type in _PHYSICAL_ATTACK_TYPES
        note = ("Battle_ApplyStatusWithResistRoll @0x48f9f0, called by "
                + ("Damage_ApplyPhysicalModifiers @0x48f600" if physical
                   else "applyHitStatusEffect @0x492090 (from Damage_ComputeMagicAndGF)")
                + f": this Attack Type goes through the {'physical' if physical else 'magic/GF'} "
                f"damage core, so the stat pair is {stat_label}. Each listed status is rolled "
                "separately.\n"
                "Also: Vit0 / Meltdown on the target makes its "
                + ("VIT" if physical else "SPR") + " count as 0; nothing is rolled if the attack "
                "itself missed, nor while the target still has hits to receive (a multi-hit "
                "attack rolls its statuses once, on the last hit); the target's resistance is "
                "per status (0% = neutral, >= 100% = immune, as the Ifrit Stat tab shows it).\n"
                "Exceptions, whatever the roll: Stop never lands on a monster; a Zombie target "
                "can't get Slow or Death; Angel Wing blocks Shell, Silence and Berserk; "
                "inflicting Zombie removes Doom."
                + (" Cronos DoubleTripleImmune.dll: Double and Triple never land on a monster, except the few that use them "
                   "(cronos\\doubletriple_whitelist.csv)." if CRONOS_ATTACK_TYPES else ""))
        if value == 255:
            return {"params": params, "note": note, "latex": r"accuracy=255\Rightarrow 100\%",
                    "latex_sub": r"255 \Rightarrow \text{always}",
                    "symbolic": f"accuracy 255 → guaranteed ({stat_label}/resistance ignored)",
                    "substituted": "accuracy = 255",
                    "result": "Always inflicts (100%) - unless the target already has it, or "
                              "it's immune"}
        if res >= 200:
            return {
                "params": params, "note": note,
                "symbolic": "resistance >= 100% -> immune, checked before any roll",
                "substituted": f"resistance {res_pct}% >= 100%  (stored {res} >= 200)",
                "result": "Never inflicts (0%) - the target is immune to this status. Only "
                          "accuracy 255 bypasses it, by skipping the resistance check.",
                "latex": r"resistance \geq 100\% \Rightarrow 0\%",
                "latex_sub": rf"{res_pct}\% \geq 100\% \Rightarrow \text{{immune}}",
            }
        # "score" is not a percentage: 250-254 only need it above 0, and below 250 it becomes a
        # roll of floor(score*255/100) against rand(0..255), so 100 or more always lands.
        # Printing it with a "%" made Siren's 254 read as "154%".
        chance = value + _idiv(atk_stat, 4) - _idiv(tgt_stat, 4) - res
        if chance <= 0:
            pct = 0.0
            how = "score <= 0: never lands"
        elif 250 <= value <= 254:
            pct = 100.0
            how = "accuracy 250-254 and score > 0: always lands"
        else:
            thr = _idiv(chance * 255, 100)
            pct = min(100.0, (thr + 1) / 256 * 100) if thr > 0 else 0.0
            how = ("score >= 100: always lands" if chance >= 100 else
                   f"lands if {thr} (= {chance} × 255 / 100) >= rand(0..255)")
        return {
            "params": params, "note": note,
            "symbolic": f"score = accuracy + {stat_label.split('/')[0]}/4 − "
                        f"{stat_label.split('/')[1]}/4 − (resistance% + 100). Accuracy 255 = always; "
                        "250-254 = lands if score > 0; below 250 = about score % (100+ = always)",
            "substituted": f"{value} + {atk_stat}/4 − {tgt_stat}/4 − ({res_pct} + 100) = {chance}  →  {how}",
            "result": f"≈ {pct:.1f}% chance to inflict  (before target-already-has-it / "
                      "immunity checks)",
            "latex": r"score = accuracy + \lfloor atkStat/4\rfloor - \lfloor tgtStat/4\rfloor - (resistance\% + 100)",
            "latex_sub": rf"{value} + \frac{{{atk_stat}}}{{4}} - \frac{{{tgt_stat}}}{{4}} "
                         rf"- ({res_pct} + 100) = {chance}",
        }

    if atk_type in _CURE_FLAT_TYPES:
        # Damage_ComputeCurativeItemSpecial @0x493450: cures if accuracy > rand % 100 + 1 - no
        # STR/VIT or MAG/SPR term. This CURES the listed statuses, not inflicts.
        pct = _above_roll_percent(value)
        return {
            "params": (), "symbolic": "cures if  accuracy > rand(1..100)  (flat %, no stat terms)",
            "substituted": f"accuracy {value} > rand(1..100)", "result": f"≈ {pct:.1f}% chance to CURE"
            " the listed statuses (Curative Item / White Wind / Angelo Recover)",
            "note": "Damage_ComputeCurativeItemSpecial @0x493450. This byte gates whether the "
                    "cure happens at all - it removes the Status 1/2 listed on this entry, it "
                    "does not inflict them. The hit rate is rolled first: a miss heals and cures nothing. "
                    "101 or more always cures.",
            "latex": r"accuracy > rand_{1..100}", "latex_sub": rf"\approx {pct:.1f}\%",
        }
    if atk_type in _CURE_ALWAYS_TYPES:
        return {
            "params": (), "symbolic": "unconditional - this byte is never read",
            "substituted": f"accuracy = {value}  (ignored)",
            "result": "Always cures the listed statuses (100%) - this byte is dead for Curative "
                     "Magic / the Demi-type effect",
            "note": "Damage_ComputeCurativeMagic @0x493280 calls checkDoubleStatusApply "
                    "unconditionally - HIT_ATTACK_ACCURACY (this byte) is never read in this "
                    "function. Confirmed dead for this Attack Type.",
            "latex": r"\text{always cures}", "latex_sub": r"\text{byte unused}",
        }
    if atk_type in _REVIVE_ALWAYS_TYPES:
        return {
            "params": (), "symbolic": "the revive itself is unconditional - this byte only counts against a Zombie",
            "substituted": f"accuracy = {value}  (Zombie target only)",
            "result": "Always revives (100%) if the target has Death and it isn't sealed; this byte is "
                     "only the status chance against a Zombie target",
            "note": "Damage_ComputeReviveHP @0x491940 / Damage_PrepareFullRevive @0x4935a0 clear Death "
                    "without a roll. A Zombie-status target takes a Magic Attack instead: there, and only "
                    "there, this byte is the MAG/SPR status chance of a Magic Attack (not computed here).",
            "latex": r"\text{always revives}", "latex_sub": r"\text{Zombie target only}",
        }
    if atk_type in _LV_UPDOWN_TYPES:
        # computeLvlUpDown @0x493650: fails if accuracy <= rand(0..255) - a plain byte-range
        # roll gating the WHOLE level-change action, no stat terms.
        pct = min(100.0, value / 256 * 100)
        return {
            "params": (), "symbolic": "succeeds if  accuracy > rand(0..255)  (action gate, no "
                        "stat terms)",
            "substituted": f"accuracy {value} > rand(0..255)",
            "result": f"≈ {pct:.1f}% chance the level change happens at all",
            "note": "computeLvlUpDown @0x493650. This isn't a 'status inflicted' roll - it gates "
                    "whether the LV Up/Down action succeeds at all (also fails outright if the "
                    "target is level-change-immune).",
            "latex": r"P(succeed) = \frac{accuracy}{256}", "latex_sub": rf"\approx {pct:.1f}\%",
        }
    if atk_type in _NO_ROLL_TYPES:
        return {
            "params": (), "symbolic": "not read - no status/action roll happens for this "
                        "Attack Type",
            "substituted": f"accuracy = {value}  (unused)",
            "result": "This byte has no effect for Fixed Damage-family Attack Types",
            "note": "Damage_ComputeFixedSpecial @0x4931c0 has no reference to HIT_ATTACK_ACCURACY "
                    "anywhere in the function - confirmed dead, not just unconfirmed.",
            "latex": r"\text{unused for this Attack Type}", "latex_sub": "",
        }
    if atk_type in _CARD_TYPES:
        # Battle_RollCardCommand @0x48fba0: capture uses the TARGET monster's HP ratio, not this
        # byte. card_percent (byte scale) = 256 - 255*curHP/maxHP; crit if >= rand byte.
        hpr = P["hp_ratio"]
        card_thr = 256 - _idiv(255 * hpr, 100)
        pct = min(100.0, max(0.0, card_thr / 256 * 100))
        return {
            "params": ("hp_ratio",),
            "symbolic": "capture chance = (256 − 255 × curHP/maxHP) / 256   (this status byte is "
                        "NOT read)",
            "substituted": f"(256 − 255 × {hpr}/100) / 256 = {card_thr}/256",
            "result": f"≈ {pct:.1f}% capture chance at {hpr}% target HP  —  this status-accuracy "
                      "byte is DEAD for Card",
            "note": "Battle_RollCardCommand @0x48fba0: whether the monster is carded depends on its "
                    "HP ratio (~0.4% at full HP → 100% near 0 HP), not this kernel byte. On success "
                    "a second rand byte < 16 (6.25%) yields the rare (mod) card, else the common "
                    "card; fails outright if the monster has no card. Carded → ejected, AP but no "
                    "EXP. (Here 'HP %' is the TARGET monster's, not the caster's.)",
            "latex": r"P(card) = \frac{256 - \lfloor 255\,curHP/maxHP\rfloor}{256}",
            "latex_sub": rf"\frac{{{card_thr}}}{{256}}\approx {pct:.1f}\%",
        }
    if atk_type in _DEVOUR_TYPES:
        return {
            "params": (),
            "symbolic": "success if  attackerHP ≥ targetHP  and  rand < (attackerHP − targetHP)/"
                        "attackerHP   (this status byte is NOT read)",
            "substituted": "uses both combatants' current HP, not this byte",
            "result": "This status-accuracy byte is DEAD for Devour — success is an HP-ratio roll",
            "note": "Battle_DamageGettingRelated Devour case @0x4926cf: needs the attacker's "
                    "current HP ≥ the target's, then succeeds with chance (attackerHP − targetHP)/"
                    "attackerHP. On success the Devour effect (heal + temporary stat boost + status) "
                    "is read from the Devour kernel section, not from this byte."
                    + (" Cronos QuistisDevour.dll replaces that roll: the monster must be under a share of its max HP, "
                       "then the chance grows as its HP falls and with the crisis level "
                       "(cronos\\quistis_devour.csv)." if CRONOS_ATTACK_TYPES else ""),
            "latex": r"P(devour) = \frac{HP_{atk} - HP_{tgt}}{HP_{atk}}\ (HP_{atk}\geq HP_{tgt})",
            "latex_sub": r"\text{HP-ratio roll}",
        }
    if atk_type in _UTILITY_TYPES:
        names = {12: ("Scan", "reveals the monster's info", "@0x4925a6"),
                 23: ("Angelo Search", "finds a random battle item", "@0x49284b"),
                 24: ("Moogle Dance", "flags the target's junctioned GFs for HP recovery",
                      "@0x4928d3")}
        nm, what, addr = names[atk_type]
        return {
            "params": (),
            "symbolic": f"{nm} {what} — no accuracy roll, this byte is NOT read",
            "substituted": f"accuracy = {value}  (unused)",
            "result": f"This status-accuracy byte is DEAD for {nm} (a utility action, no roll)",
            "note": f"Battle_DamageGettingRelated {nm} case {addr}: {what}; it never reads "
                    "HIT_ATTACK_ACCURACY. Confirmed dead.",
            "latex": rf"\text{{{nm}: no roll}}", "latex_sub": "",
        }
    if atk_type in _NO_EFFECT_TYPES:
        which = ("None" if atk_type == 0 else
                 "Summon Item?" if atk_type == 14 else "an Unknown/unused")
        return {
            "params": (),
            "symbolic": f"{which} Attack Type — the dispatcher does no damage or status roll",
            "substituted": f"accuracy = {value}  (unused)",
            "result": f"This status-accuracy byte is DEAD ({which} Attack Type does nothing "
                      "with it)",
            "note": "Battle_DamageGettingRelated @0x4922b0: None (0) hits LABEL_46 (sets the "
                    "success flag, no damage/roll); Attack Types 14/30/31 have no case at all and "
                    "fall to the no-op default. HIT_ATTACK_ACCURACY is never read for any of them.",
            "latex": r"\text{no effect}", "latex_sub": "",
        }
    # Genuinely out-of-range values only (attack_type is a byte; 37-255 are undefined).
    return {
        "params": (),
        "symbolic": f"Attack Type {atk_type} is out of range (defined values are 0-36)",
        "substituted": f"attack_type = {atk_type}",
        "result": "Out-of-range Attack Type — no dispatcher case, no status mechanism",
        "note": "This entry's Attack Type byte is above the 37 defined values (0-36); the damage "
                "dispatcher (Battle_DamageGettingRelated @0x4922b0) has no case for it and treats "
                "it as the no-op default.",
        "latex": r"\text{out-of-range Attack Type}", "latex_sub": "",
    }


# Attack types whose damage path rolls the physical hit (Damage_DispatchByAttackType @0x4922b0):
# Physical (1), % Physical (7), Renzokuken finisher (9) and Kamikaze (18) call Damage_IsAutoHit +
# Damage_RollPhysicalHit; Everyone's Grudge (34) / Physical ignore VIT (36) roll the same formula
# inline in Damage_ComputePhysicalWithHitCritRoll @0x492e10.
_PHYS_HIT_ROLL_TYPES = attack_reads.PHYSICAL_ROLL_TYPES
ATTACK_TYPE_GUNBLADE = attack_reads.ATTACK_TYPE_GUNBLADE
ATTACK_TYPE_LV_ATTACK = attack_reads.ATTACK_TYPE_LV_ATTACK
ATTACK_TYPE_FIXED_DAMAGE = attack_reads.ATTACK_TYPE_FIXED_DAMAGE


def _rolls_physical_hit(att):
    """Whether that attack type rolls to hit: with Cronos the gunblade does too (GameplayCustomizer's Squall can miss,
    SquallComputeHit.dll at 0x4922E7, which Cronos turns on)."""
    return att in _PHYS_HIT_ROLL_TYPES or (CRONOS_ATTACK_TYPES and att == ATTACK_TYPE_GUNBLADE)


# Damage_ComputePhysicalWithHitCritRoll tests the hit rate of 255 itself, so the Customizer's 255HitCanFail hext (on
# with Cronos), which only removes the test of Damage_IsAutoHit (0x492B16), leaves these two always hitting at 255.
_INLINE_HIT_ROLL_TYPES = (34, 36)


def _hit_rate_not_rolled(att, hr):
    """Render dict for an attack type that never runs the physical hit roll."""
    name = ATTACK_TYPE_NAMES.get(att, f"type {att}")
    if att == ATTACK_TYPE_GUNBLADE:
        return {
            "params": (),
            "symbolic": "Gunblade attack: no hit roll (and no crit roll) → always hits",
            "substituted": f"Attack Type {att} ({name}) - hit rate {hr} is not read in battle",
            "result": "Always hits (100%) — only Petrify / Invincible / Defend on the target "
                      "nullify it",
            "note": "Damage_DispatchByAttackType @0x4922b0 sends type 10 straight to "
                    "Damage_ComputeGunblade @0x48f480, which has NO accuracy roll and NO crit roll "
                    "(the trigger replaces crits: ×1.5 on a perfect trigger). So for Squall's "
                    "gunblades this byte - like Darkness, target EVA and LUCK - never affects the "
                    "attack; it only shows as the Hit% stat in the Status menu "
                    "(Stat_ComputeCharaHit @0x4967c0).",
            "latex": r"\text{Gunblade: no hit roll} \Rightarrow 100\%",
            "latex_sub": rf"type\ {att} \Rightarrow \text{{always hits}}",
        }
    if att == ATTACK_TYPE_LV_ATTACK:
        return {
            "params": (),
            "symbolic": "LV? Attack: hits only if  targetLevel mod hitRate = 0",
            "substituted": f"divisor = {hr}",
            "result": (f"Hits targets whose level is a multiple of {hr}" if hr else
                       "Divisor 0 — the engine would divide by zero; do not use 0 here"),
            "note": "Damage_ComputeMagicAndGF @0x491ad0 (MAGIC_DAMAGE mode): for LV? Attack this "
                    "byte is the level divisor, not an accuracy percentage.",
            "latex": r"hit \Leftrightarrow level_{tgt} \mathrm{mod} hitRate = 0",
            "latex_sub": rf"level_{{tgt}} \mathrm{{mod}} {hr} = 0",
        }
    if att == ATTACK_TYPE_FIXED_DAMAGE:
        return {
            "params": (),
            "symbolic": "Fixed Damage: no hit roll;  damage = 100 × power − hitRate",
            "substituted": f"subtracts {hr} from the damage",
            "result": f"Always hits; this byte lowers the damage by {hr}",
            "note": "Damage_ComputeFixedSpecial @0x4931c0 (mode 11): damage = 100 × attack power "
                    "− this byte. It is a damage fine-tune here, not an accuracy.",
            "latex": r"dmg = 100\,P - hitRate",
            "latex_sub": rf"dmg = 100\,P - {hr}",
        }
    if att in attack_reads.CURATIVE_ITEM_TYPES:
        pct = _above_roll_percent(hr)
        return {
            "params": (),
            "symbolic": "works if  hitRate > rand(0..255) mod 100 + 1   (EVA and LUCK do not count)",
            "substituted": f"{hr} > rand(1..100)",
            "result": f"≈ {pct:.1f}% chance to work" + ("  (101 or more: always)" if hr > 100 else ""),
            "note": f"'{name}' goes through Damage_ComputeCurativeItemSpecial @0x493450, which rolls the hit rate first: "
                    "a miss heals nothing and cures nothing.",
            "latex": r"hitRate > rand_{1..100}",
            "latex_sub": rf"\approx {pct:.1f}\%",
        }
    return {
        "params": (),
        "symbolic": "no physical hit roll for this Attack Type",
        "substituted": f"Attack Type {att} ({name})",
        "result": "This byte is not used as accuracy by this Attack Type",
        "note": "Only Physical (1), % Physical (7), Renzokuken finisher (9), Kamikaze (18), "
                "Everyone's Grudge (34) and Physical ignore VIT (36) roll the physical hit "
                "(Damage_DispatchByAttackType @0x4922b0); Curative Item (4), White Wind (25) and Give % HP (32) roll "
                "this byte alone. Magic/GF types never miss on accuracy; "
                "status landing uses the separate status accuracy byte.",
        "latex": r"\text{no hit roll}",
        "latex_sub": "",
    }


def _physical_hit_roll(hr, aluck, eva, tluck, params, who_note, att=None):
    # Damage_IsAutoHit @0x492b00 + Damage_RollPhysicalHit @0x492ba0: auto-hit if hit% == 255 (or
    # target Sleep/Stop); else (Darkness: hit% >>= 2) hit = hit% + atkLUCK/2 - tgtEVA - tgtLUCK,
    # clamped >= 0; lands if 255*hit/100 >= rand byte (and != 0).
    if hr >= 255 and (not CRONOS_ATTACK_TYPES or att in _INLINE_HIT_ROLL_TYPES):
        return {
            "params": params,
            "symbolic": "hit% = 255 → always hits (accuracy roll skipped)",
            "substituted": "hit% = 255",
            "result": "Always hits (100%) — only Petrify / Invincible / Defend on the target "
                      "nullify it",
            "note": "Damage_IsAutoHit @0x492b00: a hit% of exactly 255 (or a Sleeping/Stopped "
                    "target) skips the accuracy roll, so Darkness never applies. " + who_note,
            "latex": r"hit\% = 255 \Rightarrow 100\%",
            "latex_sub": r"255 \Rightarrow \text{always hits}",
        }
    if CRONOS_ATTACK_TYPES:
        # EvaFormula.dll NOPs "- target LUCK" in both rolls (0x492BEC, 0x492F01): it is in the Eva stat now.
        hit = max(0, hr + aluck // 2 - eva)
        thr = _idiv(255 * hit, 100)
        pct = min(100.0, (thr + 1) / 256 * 100) if thr > 0 else 0.0
        return {
            "params": tuple(param for param in params if param != "target_luck"),
            "symbolic": "hit = hit% + atkLUCK/2 − tgtEVA ;  lands if rand(0..255) ≤ 255×hit/100",
            "substituted": f"{hr} + {aluck}/2 − {eva} = {hit}   → threshold {thr}",
            "result": f"≈ {pct:.1f}% chance to land",
            "note": "Cronos EvaFormula.dll: the target's LUCK no longer lowers the hit chance by itself (a character's "
                    "LUCK counts in the Eva stat instead). Damage_RollPhysicalHit @0x492ba0. Darkness on the attacker "
                    "quarters hit% first (hit% >> 2); a Sleeping/Stopped target is always hit. "
                    + ("" if att in _INLINE_HIT_ROLL_TYPES else
                       "255 is no longer a sure hit (GameplayCustomizer's Selphie can miss, which Cronos turns on). ")
                    + ("The gunblade rolls to hit like any weapon (Squall can miss, SquallComputeHit.dll); in vanilla it "
                       "never misses. " if att == ATTACK_TYPE_GUNBLADE else "") + who_note,
            "latex": r"hit = hit\% + \lfloor LUCK_{atk}/2\rfloor - EVA_{tgt}",
            "latex_sub": rf"{hr} + \frac{{{aluck}}}{{2}} - {eva} = {hit}",
        }
    hit = max(0, hr + aluck // 2 - eva - tluck)
    thr = _idiv(255 * hit, 100)
    pct = min(100.0, (thr + 1) / 256 * 100) if thr > 0 else 0.0
    return {
        "params": params,
        "symbolic": "hit = hit% + atkLUCK/2 − tgtEVA − tgtLUCK ;  lands if rand(0..255) ≤ 255×hit/100",
        "substituted": f"{hr} + {aluck}/2 − {eva} − {tluck} = {hit}   → threshold {thr}",
        "result": f"≈ {pct:.1f}% chance to land",
        "note": "Damage_RollPhysicalHit @0x492ba0. Darkness on the attacker quarters hit% first "
                "(hit% >> 2); a Sleeping/Stopped target is always hit. " + who_note,
        "latex": r"hit = hit\% + \lfloor LUCK_{atk}/2\rfloor - EVA_{tgt} - LUCK_{tgt}",
        "latex_sub": rf"{hr} + \frac{{{aluck}}}{{2}} - {eva} - {tluck} = {hit}",
    }


def _weapon_hit(value, P, entry):
    # A weapon is swung by a CHARACTER: HIT_ATTACK_HITPERCENT = charaStat[7] = the Hit% stat,
    # Stat_ComputeCharaHit @0x4967c0 = weapon.hitRate + HIT-junction bonus, capped 255; the 255
    # auto-hit test is on that FINAL stat. The target is a monster, whose LUCK is always 0
    # (setMonsterInfoFromDatInfoSection @0x48bbd0), so the target-LUCK term is a hard 0.
    hr = entry.get("hit_rate") if entry else None
    if hr is None:
        hr = value
    att = _weapon_attack_type(entry)
    if att is not None and not _rolls_physical_hit(att):
        return _hit_rate_not_rolled(att, hr)
    bonus = P["hit_junction_bonus"]
    stat = min(255, hr + bonus)
    out = _physical_hit_roll(
        stat, P["attacker_luck"], P["target_eva"], 0,
        ("attacker_luck", "hit_junction_bonus", "target_eva"),
        "Target is a monster: monsters have no LUCK stat (always 0), so the target-LUCK term "
        f"drops out. hit% is the character's Hit% stat = weapon hit rate {hr} + junctioned HIT "
        f"bonus {bonus}, capped at 255 (Stat_ComputeCharaHit @0x4967c0)"
        + ("." if CRONOS_ATTACK_TYPES else " - reaching 255 through junctions also makes the character never miss."), att)
    if bonus:
        out["substituted"] = f"hit% = min(255, {hr} + {bonus}) = {stat};   " + out["substituted"]
    return out


def _monster_hit(value, P, entry):
    # Enemy attack (kernel §4): HIT_ATTACK_HITPERCENT = K_ENEMY_ATTACK.hitRate (Battle_applyDamage
    # @0x4902d9). Attacker is a monster -> attacker LUCK = 0; target is a character (EVA + LUCK).
    hr = entry.get("hit_rate") if entry else None
    if hr is None:
        hr = value
    att = entry.get("attack_type") if entry else None
    if att is not None and not _rolls_physical_hit(att):
        return _hit_rate_not_rolled(att, hr)
    return _physical_hit_roll(
        hr, 0, P["target_eva"], P["target_luck"], ("target_eva", "target_luck"),
        "Attacker is a monster: monsters have no LUCK stat (always 0, "
        "setMonsterInfoFromDatInfoSection @0x48bbd0), so the attacker LUCK/2 bonus is 0. "
        "Target EVA and LUCK are the character's.", att)


# --- Cronos's attack type 30 (MissingHpPower.dll) -------------------------------
# Vanilla 0x1E has no case in Damage_DispatchByAttackType (no effect). The DLL sends it to the Magic
# Attack case (type 2) with power = kernel power + 18 x min(1, (1 - HP / max HP) / 0.9), rounded
# down: with the HP as a whole percent, min(18, 18 x (100 - HP%) / 90).
MISSING_HP_POWER_TYPE = 30
MISSING_HP_BONUS_MAX = 18
MISSING_HP_FULL_BONUS = 90    # % of max HP missing for the full bonus


def missing_hp_bonus(hp_percent):
    """The power MissingHpPower.dll adds against a target at ``hp_percent`` % of its max HP."""
    missing = 100 - max(0, min(100, hp_percent))
    return min(MISSING_HP_BONUS_MAX, MISSING_HP_BONUS_MAX * missing // MISSING_HP_FULL_BONUS)


class _EntryWith:
    """Entry view that answers some fields with other values (the rest from the entry)."""

    def __init__(self, entry, values):
        self._entry = entry
        self._values = values

    def get(self, name, default=None):
        if name in self._values:
            return self._values[name]
        return _field(self._entry, name, default)     # a KernelEntry takes no default and raises on another section's field

    def has_field(self, name):
        if name in self._values:
            return True
        return self._entry is not None and hasattr(self._entry, "has_field") and self._entry.has_field(name)


def _with_missing_hp_power(formula, power_field):
    """``formula`` (magic_damage / monster_damage), with Cronos's attack type 30 shown as the Magic Attack
    formula at the bigger power, drawn over the target's HP %."""
    def compute_one(value, P, entry):
        att = entry.get("attack_type") if entry else None
        if not (CRONOS_ATTACK_TYPES and att == MISSING_HP_POWER_TYPE):
            return formula(value, P, entry)
        power = entry.get(power_field)
        if power is None:
            power = value
        hp = P["target_hp_percent"]
        bonus = missing_hp_bonus(hp)
        out = formula(value, P, _EntryWith(entry, {"attack_type": 2, power_field: power + bonus}))
        out["params"] = tuple(out.get("params") or ()) + ("target_hp_percent",)
        out["symbolic"] = (f"P = power + {MISSING_HP_BONUS_MAX}×min(1, (1−HP/maxHP)/0.9)   then   "
                           + out["symbolic"])
        out["substituted"] = (f"P = {power} + {MISSING_HP_BONUS_MAX}×min(1, (1−{hp}%)/0.9) = {power}+{bonus} = "
                              f"{power + bonus}   " + out["substituted"])
        out["note"] = ("Cronos attack type 30 (MissingHpPower.dll; vanilla 0x1E does nothing): the Magic Attack "
                       f"formula, its power raised by up to {MISSING_HP_BONUS_MAX} as the target loses HP (+0 at "
                       "full HP, +9 at 55 %, the full bonus at 10 % HP and below; rounded down). Shell, Reflect, "
                       "elements, Drain and statuses as for a Magic Attack. " + (out.get("note") or ""))
        if out.get("latex"):
            out["latex"] = (rf"P=power+{MISSING_HP_BONUS_MAX}\cdot\min\left(1,\frac{{1-HP/maxHP}}{{0.9}}\right)"
                            "\n" + out["latex"])
        if out.get("latex_sub"):
            out["latex_sub"] = f"P={power}+{bonus}={power + bonus}\n" + out["latex_sub"]
        out["plot"] = {"param": "target_hp_percent", "x_label": "Target HP %", "y_label": "Damage"}
        return out
    return compute_one


# --- Cronos's attack type 37 (AttackTypes.dll: Physical Item, the grenades) ---------------------------------
# Vanilla 37 is past the dispatcher's last case (36): no effect. AttackTypes.dll gives it the Physical Attack's
# immunity test, hit and crit rolls, then its own damage:
#     base = floor(power x 3 + (STR - 2) x 1.8)    (0 if negative; the power counted x24 before)
#     dmg  = floor(base x (285 - VIT) / 256 x (rand 0..20 + 246) / 256)
# then Damage_ApplyPhysicalModifiers (Protect, back attack, crit, Zombie, elements, Drain, the STR / VIT status
# roll). Its hit, crit and status rolls are the Physical Attack's: those previews show type 1's.
PHYSICAL_ITEM_TYPE = 37
PHYSICAL_ITEM_K = 285
PHYSICAL_ITEM_POWER_FACTOR = 3
PHYSICAL_ITEM_ROLL_MIN = 246
PHYSICAL_ITEM_ROLLS = 21            # rand 0..20
PHYSICAL_ITEM_NOTE = ("Cronos attack type 37, Physical Item (AttackTypes.dll; vanilla: past the last attack type, "
                      "no effect): the Physical Attack's immunity test, hit and crit rolls. ")


def physical_item_damage(power, strength, vit, roll):
    """AttackTypes.dll's Physical Item damage before the physical modifiers (roll = 0..20), exactly as the DLL
    computes it: one floor at the end, no damage if the base is not positive."""
    base = power * PHYSICAL_ITEM_POWER_FACTOR + (strength - 2) * 9 // 5   # floor((STR - 2) x 1.8): // floors negatives
    if base <= 0:
        return 0
    return base * (PHYSICAL_ITEM_K - vit) * (roll + PHYSICAL_ITEM_ROLL_MIN) // 65536


def _physical_item(power, P, str_param, who):
    """The Physical Item preview at ``power``, the attacker's STR read from ``str_param``."""
    s = P[str_param]
    vit = P["target_vit"]
    m = PHYSICAL_ITEM_POWER_FACTOR
    base = max(0, power * m + (s - 2) * 9 // 5)
    lo, avg, hi = (physical_item_damage(power, s, vit, r) for r in (0, 10, PHYSICAL_ITEM_ROLLS - 1))
    k = PHYSICAL_ITEM_K
    return {
        "params": (str_param, "target_vit"),
        "symbolic": (f"base = ⌊power×{m} + (STR−2)×1.8⌋;  dmg = ⌊base × ({k}−VIT)/256 × rand[246..266]/256⌋"
                     "   (×2 on crit)"),
        "substituted": (f"base = ⌊{power}×{m} + ({s}−2)×1.8⌋ = {base};   {base} × ({k}−{vit})/256 × ~1"),
        "result": f"≈ {avg} damage per hit  (random {lo}–{hi}; a crit doubles it → ≈{2 * avg})",
        "note": (PHYSICAL_ITEM_NOTE + f"Damage: the item's power and {who} STR against the target's VIT (0 under "
                 "Vit0 / Meltdown), the random roll 246-266 / 256, one floor at the end. Then the physical "
                 "modifiers (Damage_ApplyPhysicalModifiers @0x48f600): Defend / Invincible / Petrify nullify it, "
                 "Protect ÷2, back attack ×2, crit ×2, Zombie target ÷2, elements and Drain; the status chance "
                 "is STR against VIT, as a Physical Attack's. Capped at " + _damage_cap() + "."),
        "latex": (rf"dmg=\left\lfloor\left\lfloor power\cdot{m}+(STR-2)\cdot1.8\right\rfloor"
                  rf"\cdot\frac{{{k}-VIT}}{{256}}\cdot\frac{{rand_{{0..20}}+246}}{{256}}\right\rfloor"),
        "latex_sub": (rf"\left\lfloor {power}\cdot{m}+({s}-2)\cdot1.8\right\rfloor={base};\ "
                      rf"{base}\cdot\frac{{{k}-{vit}}}{{256}}\cdot\frac{{246..266}}{{256}}\approx {avg}"),
        "value": avg,
        "plot": {"param": str_param, "x_label": "Attacker STR", "y_label": "Damage"},
    }


def _with_physical_item(formula, power_field=None, str_param="attacker_str", who="the thrower's"):
    """``formula``, with Cronos's attack type 37 while the Cronos box is ticked: a damage formula (``power_field``
    given) shows the Physical Item formula, the others (hit, status) the Physical Attack's (type 1)."""
    def compute_one(value, P, entry):
        att = entry.get("attack_type") if entry else None
        if not (CRONOS_ATTACK_TYPES and att == PHYSICAL_ITEM_TYPE):
            return formula(value, P, entry)
        if power_field is not None:
            power = entry.get(power_field)
            return _physical_item(value if power is None else power, P, str_param, who)
        out = formula(value, P, _EntryWith(entry, {"attack_type": 1}))
        out["note"] = PHYSICAL_ITEM_NOTE + "Same as the Physical Attack here. " + (out.get("note") or "")
        return out
    return compute_one


# --- Cronos's attack type 38 (AttackTypes.dll: % Max HP Damage) -------------------------------------------
# Vanilla 38 is past the dispatcher's last case (36): no effect. AttackTypes.dll runs the game's Diablos case
# (type 20, Damage_ComputeMagicAndGF: GF level x max HP / (powerMod - levelMod + 100)) with the power as the
# level and no mods: max HP x power / 100, rounded down. Everything else is type 20's: gravity immunity, Shell,
# Defend, elements, the MAG / SPR status roll, no hit roll.
PERCENT_MAX_HP_TYPE = 38
DIABLOS_TYPE = 20
PERCENT_MAX_HP_NOTE = ("Cronos attack type 38, % Max HP Damage (AttackTypes.dll; vanilla: past the last attack type, "
                       "no effect). ")


def percent_max_hp_damage(power, max_hp):
    """AttackTypes.dll's % Max HP Damage: a power of 25 takes a quarter of the target's max HP."""
    return max_hp * max(0, min(255, power)) // 100


def _percent_max_hp(power, P, hits=1):
    mhp = P["target_maxhp"]
    dmg = percent_max_hp_damage(power, mhp)
    total = dmg * hits
    hits_txt = f"   × {hits} hits = {total}" if hits > 1 else ""
    return {
        "params": ("target_maxhp",),
        "symbolic": "damage = ⌊target max HP × power / 100⌋",
        "substituted": f"{mhp} × {power} / 100 = {dmg}{hits_txt}",
        "result": f"≈ {total} damage   (power {power} = {power}% of max HP{' per hit' if hits > 1 else ''}, no random spread)",
        "note": (PERCENT_MAX_HP_NOTE + "Diablos's damage (Damage_ComputeMagicAndGF @0x491ad0) with the power as the "
                 "percentage instead of the GF's level: MAG, SPR and levels do not count, and a monster caster is not "
                 "halved. Misses a target immune to gravity (most bosses), to magic, Petrified or Invincible. Shell ÷2 "
                 "(magical category), Defend ÷2, then the element if the attack has one. Power 0: no damage, only the "
                 "statuses. Capped at " + _damage_cap() + "."),
        "latex": r"dmg=\left\lfloor\frac{maxHP\cdot power}{100}\right\rfloor",
        "latex_sub": (rf"\left\lfloor\frac{{{mhp}\cdot{power}}}{{100}}\right\rfloor={dmg}"
                      + (rf"\quad\times{hits}={total}" if hits > 1 else "")),
        "value": total,
    }


def _with_percent_max_hp(formula, power_field=None, multi_hit=False):
    """``formula``, with Cronos's attack type 38 while the Cronos box is ticked: a damage formula (``power_field``
    given) shows max HP x power / 100, the others (hit, status) the Diablos type's (20)."""
    def compute_one(value, P, entry):
        att = entry.get("attack_type") if entry else None
        if not (CRONOS_ATTACK_TYPES and att == PERCENT_MAX_HP_TYPE):
            return formula(value, P, entry)
        if power_field is not None:
            power = entry.get(power_field)
            return _percent_max_hp(value if power is None else power, P,
                                   (entry.get("hit_count") or 1) if multi_hit else 1)
        out = formula(value, P, _EntryWith(entry, {"attack_type": DIABLOS_TYPE}))
        out["substituted"] = out["substituted"].replace(
            f"Attack Type {DIABLOS_TYPE} ({ATTACK_TYPE_NAMES[DIABLOS_TYPE]})",
            f"Attack Type {PERCENT_MAX_HP_TYPE} (% Max HP Damage)")
        out["note"] = PERCENT_MAX_HP_NOTE + (out.get("note") or "")
        return out
    return compute_one


# --- Blue Magic parameters (kernel section 21: 16 spells x 4 crisis levels) -----------------------
# Battle_applyDamage (COMMAND_BLUE_MAGIC) reads the row spell * 4 + crisis level - 1 (QuistisDevour's
# Overload: its level instead) for the statuses, hit rate and power, and the spell's own Blue Magic
# entry (section 20) for the attack type, hit count and element. The power goes to
# Damage_DispatchByAttackType like a spell's: a Quistis cast (a character, never halved as a monster).
BLUE_MAGIC_SECTION = 20
BLUE_MAGIC_CRISIS_LEVELS = 4
WHITE_WIND_TYPE = 25
WHITE_WIND_DIVISOR = 1020     # 1 + SPR/1020 + power/255 = (1020 + SPR + 4 x power) / 1020
HEAL_CAP = 9999

# callable(section_id, index) -> that entry of another kernel section, or None (set by SolomonRing):
# a Blue Magic parameter row finds its spell's attack type through it.
SECTION_ENTRY = None


def white_wind_heal(missing, spr, power, cronos):
    """The HP White Wind heals: vanilla the missing HP, Cronos's WhiteWindFormula.dll
    missing x (1020 + SPR + 4 x power) / 1020, rounded down, at most 9999."""
    if not cronos or missing <= 0:
        return missing
    p = max(0, min(255, power))
    return min(HEAL_CAP, missing * (WHITE_WIND_DIVISOR + spr + 4 * p) // WHITE_WIND_DIVISOR)


def _white_wind(power, P, row_text):
    mhp = P["caster_maxhp"]
    pct = P["caster_hp_percent"]
    cur = max(1, _idiv(mhp * pct, 100))
    missing = mhp - cur
    spr = P["caster_spr"]
    cronos = bool(CRONOS_ATTACK_TYPES)
    heal = white_wind_heal(missing, spr, power, cronos)
    plot = {"param": "caster_hp_percent", "x_label": "Quistis HP %", "y_label": "HP healed"}
    if not cronos:
        return {
            "params": ("caster_maxhp", "caster_hp_percent"),
            "symbolic": "heal = Quistis maxHP − Quistis currentHP   (power not used)",
            "substituted": f"{mhp} − {cur} = {missing}   (power {power} ignored)",
            "result": f"{missing} HP healed on each ally",
            "note": row_text + "White Wind (attack type 25, Damage_ComputeCurativeItemSpecial @0x493450 mode 9): "
                    "every ally gets the HP Quistis is missing; this power byte is never read for the heal "
                    "(only as 0 / not 0 by the status cure). A Zombie ally takes it as damage. Tick the "
                    "Cronos box for WhiteWindFormula.dll, where the power raises the heal.",
            "latex": r"heal = maxHP_{Q} - HP_{Q}",
            "latex_sub": rf"{mhp} - {cur} = {missing}",
            "value": missing, "plot": plot,
        }
    factor = (WHITE_WIND_DIVISOR + spr + 4 * max(0, min(255, power))) / WHITE_WIND_DIVISOR
    return {
        "params": ("caster_maxhp", "caster_hp_percent", "caster_spr"),
        "symbolic": "heal = (maxHP − HP) × (1 + SPR/1020 + power/255), rounded down, max 9999",
        "substituted": (f"({mhp} − {cur}) × (1020 + {spr} + 4×{power}) / 1020 = {missing} × {factor:.3f}"
                        f" = {heal}"),
        "result": f"{heal} HP healed on each ally   (×{factor:.2f})",
        "note": row_text + "Cronos WhiteWindFormula.dll: White Wind heals the HP Quistis is missing times "
                "1 + SPR/1020 (Quistis's SPR, up to +25 %) + power/255 (this byte, up to +100 %): ×1 to ×2.25, "
                "capped at 9999. Vanilla: the missing HP, power unused. An ally never gets more than its own "
                "missing HP; a Zombie ally takes it as damage.",
        "latex": r"heal = \left\lfloor(maxHP_{Q} - HP_{Q})\left(1 + \frac{SPR}{1020} + \frac{power}{255}\right)\right\rfloor",
        "latex_sub": rf"\left\lfloor {missing}\cdot\frac{{1020 + {spr} + 4\cdot{power}}}{{1020}}\right\rfloor = {heal}",
        "value": heal, "plot": plot,
    }


class _BlueMagicView:
    """A Blue Magic parameter row seen as a spell: the spell's attack type and hit count, the row's power,
    the row's other bytes (hit rate) as they are; a field neither has reads as 0."""

    def __init__(self, entry, values):
        self._entry = entry
        self._values = values

    def get(self, name, default=0):
        if name in self._values:
            return self._values[name]
        try:
            value = self._entry.get(name) if self._entry is not None else None
        except Exception:
            value = None
        return default if value is None else value


def _blue_magic_power(value, P, entry):
    p = entry.get("attack_power") if entry else None
    if p is None:
        p = value
    index = getattr(entry, "entry_index", None)
    spell = None
    if index is not None and SECTION_ENTRY is not None:
        spell = SECTION_ENTRY(BLUE_MAGIC_SECTION, index // BLUE_MAGIC_CRISIS_LEVELS)
    if spell is not None:
        att = spell.get("attack_type")
        hit = spell.get("hit_count") or 1
        row_text = (f"Crisis level {index % BLUE_MAGIC_CRISIS_LEVELS + 1} row of Blue Magic "
                    f"{index // BLUE_MAGIC_CRISIS_LEVELS}; the attack type comes from its Blue Magic entry. ")
    else:   # no other section to read: the entry itself (a test entry) or a Magic Attack
        try:
            att = entry.get("attack_type") if entry else 2
        except Exception:
            att = 2
        hit = 1
        row_text = ""
    if att == WHITE_WIND_TYPE:
        return _white_wind(p, P, row_text)
    if CRONOS_ATTACK_TYPES and att == PERCENT_MAX_HP_TYPE:
        out = _percent_max_hp(p, P, hit)
        out["note"] = row_text + out["note"]
        return out
    out = _character_attack(p, P, entry, att, hit)
    out["note"] = row_text + (out.get("note") or "")
    return out


def _item_damage(value, P, entry):
    """A battle item's power (kernel section 8), thrown by a party member with the Item command: Battle_applyDamage
    sends the item's attack type and power to Damage_DispatchByAttackType with the thrower as attacker."""
    p = entry.get("attack_power") if entry else None
    if p is None:
        p = value
    att = entry.get("attack_type") if entry else 1
    hit = (entry.get("hit_count") if entry else 1) or 1
    out = _character_attack(p, P, entry, att, hit)
    out["note"] = "Battle item, thrown by a party member (the Item command). " + (out.get("note") or "")
    return out


def _spell_damage(value, P, entry):
    """A spell's power, by its attack type (a character's cast)."""
    power = _field(entry, "spell_power", value)
    return _character_attack(power, P, entry, _field(entry, "attack_type", 2), _field(entry, "hit_count", 1) or 1)


# --- attack powers and hit rates of the sections without a formula of their own ------------------------------
def _ability_damage(value, P, entry):
    """The power of a character's special attack: Renzokuken finisher, command ability, guest limit, Shot, Duel, Angelo."""
    return _character_attack(_field(entry, "attack_power", value), P, entry, _field(entry, "attack_type", 1),
                             _field(entry, "hit_count", 1) or 1)


def _nonj_gf_damage(value, P, entry):
    """A non-junctionable GF (Odin, Gilgamesh, Phoenix, Chocobo...): the GF formula, Boost 100 and SumMag 0."""
    out = _gf_damage(_field(entry, "gf_power", value), {**P, "gf_boost": 100, "gf_summon_mag": 0}, entry)
    out["params"] = tuple(p for p in out.get("params") or () if p not in ("gf_boost", "gf_summon_mag"))
    if "gf_level" in out["params"]:
        out["note"] = ("Non-junctionable GF: its level is the average level of the GFs you own (Chocobo with a Gysahl "
                       "Greens: the Chocobo World level), Boost is always 100 and there is no SumMag. "
                       + (out.get("note") or ""))
    return out


def _character_hit(hr, P, att, note):
    """The hit rate byte of a character's attack that is not its weapon's (no HIT stat: the byte itself is rolled)."""
    if att is not None and not _rolls_physical_hit(att):
        return _hit_rate_not_rolled(att, hr)
    return _physical_hit_roll(hr, P["attacker_luck"], P["target_eva"], 0, ("attacker_luck", "target_eva"),
                              note + " The target is a monster: its LUCK is always 0.", att)


def _item_hit(value, P, entry):
    return _character_hit(_field(entry, "hit_rate", value), P, _field(entry, "attack_type"),
                          "Battle item: this byte is rolled as it is, the thrower's Hit% stat does not count.")


def _blue_magic_spell(entry):
    """(attack type, hit count) of a Blue Magic parameter row's spell, or (None, 1)."""
    index = getattr(entry, "entry_index", None)
    spell = SECTION_ENTRY(BLUE_MAGIC_SECTION, index // BLUE_MAGIC_CRISIS_LEVELS) \
        if index is not None and SECTION_ENTRY is not None else None
    if spell is None:
        return _field(entry, "attack_type"), 1
    return spell.get("attack_type"), spell.get("hit_count") or 1


def _blue_magic_hit(value, P, entry):
    return _character_hit(_field(entry, "hit_rate", value), P, _blue_magic_spell(entry)[0],
                          "Blue Magic: this row's byte is rolled as it is, Quistis's Hit% stat does not count.")


def _nonj_level_mod(value, P, entry):
    """A non-junctionable GF's level mod: a term of the GF damage, or the hit rate of the types that roll one."""
    level_mod = _field(entry, "level_mod", value)
    att = _field(entry, "attack_type")
    if attack_reads.reads(attack_reads.HIT_RATE, att, CRONOS_ATTACK_TYPES):
        out = _character_hit(level_mod, P, attack_reads.game_type(att, CRONOS_ATTACK_TYPES),
                             "The game loads a non-junctionable GF's level mod as its hit rate (Battle_applyDamage 0x48ffdc).")
        return out
    return _nonj_gf_damage(_field(entry, "gf_power", 0), P, entry)


def _element_percent_effect(percent, P, att, source):
    element = P["elem_defense"]
    if att is not None and not attack_reads.reads(attack_reads.ELEMENT_PERCENT, att, CRONOS_ATTACK_TYPES):
        return {"params": (), "symbolic": "not read by this Attack Type", "substituted": f"{percent}% (unused)",
                "result": "No effect — only the physical attack types read the element %",
                "note": "Magic and GF attacks take the target's element % in full (Damage_ComputeMagicAndGF @0x491ad0); "
                        "only Damage_ApplyPhysicalModifiers @0x48f600 reads this byte.",
                "latex": r"\text{not read}", "latex_sub": ""}
    total = 100 + percent * (element - 100) / 100
    return {
        "params": ("elem_defense",),
        "symbolic": "dmg × (1 + element attack %/100 × (target element% − 100)/100)",
        "substituted": f"1 + {percent}/100 × ({element} − 100)/100",
        "result": f"damage × {total / 100:.2f}" + ("  (negative: the target is healed)" if total < 0 else ""),
        "value": total,
        "plot": {"param": "elem_defense", "x_label": "Target element %", "y_label": "Damage %"},
        "note": source + "Damage_ApplyPhysicalModifiers @0x48f600: damage += damage × this % × (target element% − 100) / "
                "10000. 100 = the target's weakness or resistance counts in full, 50 = half of it, 0 = not at all. "
                + ("With several elements, the average of the target's element% counts (Cronos MultiElementAverage.dll). "
                   if CRONOS_ATTACK_TYPES else "With several elements, only the first one counts. ")
                + "Nothing without an element.",
        "latex": r"dmg\cdot\left(1 + \frac{attack\%}{100}\cdot\frac{element\% - 100}{100}\right)",
        "latex_sub": rf"1 + \frac{{{percent}}}{{100}}\cdot\frac{{{element} - 100}}{{100}} = {total / 100:.2f}",
    }


def _element_percent(value, P, entry):
    return _element_percent_effect(value, P, _field(entry, "attack_type"), "")


# --- junction values (kernel section 2) ----------------------------------------------------------------------
_JUNCTION_STATS = {"str": "STR", "vit": "VIT", "mag": "MAG", "spr": "SPR", "spd": "SPD", "eva": "EVA", "hit": "HIT",
                   "luck": "LUCK"}


# GameplayCustomizer's Junction value rework = Based on level and stock, which Cronos turns on
# (JunctionDependOfMinLevelQuantity.dll, 0x4963CB / 0x4966E5 / 0x496788): these stats count min(level, stock) spells.
# Hit, Eva, elements and statuses keep the stock.
_LEVEL_LIMITED_JUNCTIONS = ("hp", "str", "vit", "mag", "spr", "spd", "luck")


def _junction_count(stat, P):
    """(spells counted, params, how the formula writes it, LaTeX, note) for a junction to that stat."""
    stock, level = P["junction_stock"], P["char_level"]
    if CRONOS_ATTACK_TYPES and stat in _LEVEL_LIMITED_JUNCTIONS:
        return (min(stock, level), ("junction_stock", "char_level"), "min(stock, level)", r"\min(stock, level)",
                " Cronos counts the lower of the stock and the character's level (GameplayCustomizer's Junction value "
                "rework, which Cronos turns on; vanilla: the stock).")
    return stock, ("junction_stock",), "stock", "stock", ""


def _junction_hp(value, P, entry):
    stock, params, counted, counted_tex, extra = _junction_count("hp", P)
    return {
        "params": params,
        "symbolic": f"max HP += value × {counted}   (not divided by 100, unlike the other stats)",
        "substituted": f"{value} × {stock} = {value * stock}",
        "result": f"+{value * stock} max HP",
        "value": value * stock,
        "plot": {"param": "junction_stock", "x_label": "Stock", "y_label": "Max HP added"},
        "note": "Stat_ComputeCharaMaxHP @0x496310: added to the level curve, then the HP+% abilities multiply the whole "
                "(Stat_RefreshCharaBattleStats @0x495960), at most 9999." + extra,
        "latex": rf"HP += value\cdot {counted_tex}",
        "latex_sub": rf"{value}\cdot{stock} = {value * stock}",
    }


def _make_junction_stat(stat):
    label = _JUNCTION_STATS[stat]

    def fn(value, P, entry):
        stock, params, counted, counted_tex, level_note = _junction_count(stat, P)
        gain = value * stock // 100
        extra = ""
        if CRONOS_ATTACK_TYPES and stat in ("spd", "luck"):
            extra = (" With Cronos's EvaFormula.dll it also raises Eva: (SPD × 1.2 + LUCK × 0.8) / 20 "
                     "(vanilla: SPD / 4).")
        elif stat == "spd":
            extra = " It also raises Eva: SPD / 4 (Stat_ComputeCharaEva @0x4968a0)."
        elif stat == "eva":
            extra = (" Added to Cronos's Eva: base + √(level / scaling) + (SPD × 1.2 + LUCK × 0.8) / 20 (EvaFormula.dll)."
                     if CRONOS_ATTACK_TYPES else " Added to SPD / 4 (Stat_ComputeCharaEva @0x4968a0).")
        elif stat == "hit":
            extra = " Added to the weapon's hit rate (Stat_ComputeCharaHit @0x4967c0)" + (
                "." if CRONOS_ATTACK_TYPES else "; 255 never misses.")
        return {
            "params": params,
            "symbolic": f"{label} += value × {counted} / 100",
            "substituted": f"{value} × {stock} / 100 = {gain}",
            "result": f"+{gain} {label}",
            "value": gain,
            "plot": {"param": "junction_stock", "x_label": "Stock", "y_label": f"{label} added"},
            "note": f"Rounded down, added to the character's own {label}, at most 255 in all; then the {label}+% abilities "
                    "multiply the total (Stat_RefreshCharaBattleStats @0x495960), again at most 255." + extra + level_note,
            "latex": rf"{label} += \left\lfloor\frac{{value\cdot {counted_tex}}}{{100}}\right\rfloor",
            "latex_sub": rf"\left\lfloor\frac{{{value}\cdot{stock}}}{{100}}\right\rfloor = {gain}",
        }
    return fn


def _junction_elem_attack(value, P, entry):
    stock = P["junction_stock"]
    percent = value * stock // 100
    out = _element_percent_effect(percent, P, None, f"Element attack % = value × stock / 100 = {percent} "
                                                    "(Stat_ComputeElementAttackPercent @0x496960). ")
    out["params"] = ("junction_stock", "elem_defense")
    out["symbolic"] = "attack% = value × stock / 100 ;  " + out["symbolic"]
    out["substituted"] = f"attack% = {value} × {stock} / 100 = {percent} ;  " + out["substituted"]
    out["latex"] = r"attack\% = " + _floor_tex(r"\frac{value\cdot stock}{100}") + r"\quad " + out["latex"]
    out["result"] = f"{percent}% element attack: weapon " + out["result"]
    return out


def _junction_elem_defense(value, P, entry):
    stock = P["junction_stock"]
    percent = value * stock // 100
    shown = min(200, percent)
    return {
        "params": ("junction_stock",),
        "symbolic": "resistance% += value × stock / 100   (100% = immune, above = absorbs, at most 200%)",
        "substituted": f"{value} × {stock} / 100 = {percent}",
        "result": f"+{shown}% resistance: takes {100 - shown}% of the damage" + ("  (absorbs)" if shown > 100 else ""),
        "value": shown,
        "plot": {"param": "junction_stock", "x_label": "Stock", "y_label": "Resistance %"},
        "note": "Stat_ComputeElementDefense @0x4969e0: for each element ticked in J-Elem defense, the up to four Elem-Def slots "
                "add up (800 + the sum, at most 1000)."
                + (" Cronos NegativeElemDef.dll: a spell with a line in the elemental defense table (the Cronos extension "
                   "button) uses that line's value per element instead of this one, × stock / 100 too, and the values of "
                   "the character and its GFs are added." if CRONOS_ATTACK_TYPES else ""),
        "latex": r"resist\% += \left\lfloor\frac{value\cdot stock}{100}\right\rfloor",
        "latex_sub": rf"\left\lfloor\frac{{{value}\cdot{stock}}}{{100}}\right\rfloor = {percent}\%",
    }


def _junction_status_attack(value, P, entry):
    stock = P["junction_stock"]
    accuracy = value * stock // 100 + 100
    out = _status_accuracy(accuracy, P, _EntryWith(None, {"attack_type": 1}))
    out["params"] = ("junction_stock",) + tuple(out["params"])
    out["symbolic"] = "accuracy = 100 + value × stock / 100 ;  " + out["symbolic"]
    out["substituted"] = f"100 + {value} × {stock} / 100 = {accuracy} ;  " + out["substituted"]
    out["latex"] = r"accuracy = 100 + " + _floor_tex(r"\frac{value\cdot stock}{100}") + r"\quad " + out["latex"]
    out["note"] = ("Stat_ComputeStatusAttackValue @0x496b50 gives the status accuracy of the character's weapon attack, then the "
                   "roll of any physical attack. " + out["note"])
    return out


def _junction_status_defense(value, P, entry):
    stock = P["junction_stock"]
    percent = value * stock // 100
    return {
        "params": ("junction_stock",),
        "symbolic": "status resistance% += value × stock / 100   (100% = immune)",
        "substituted": f"{value} × {stock} / 100 = {percent}",
        "result": f"+{min(100, percent)}% resistance to each ticked status" + ("  (immune)" if percent >= 100 else ""),
        "value": min(100, percent),
        "plot": {"param": "junction_stock", "x_label": "Stock", "y_label": "Status resistance %"},
        "note": "Stat_ComputeStatusDefense @0x496bd0: for each status ticked in J-Status defense, the up to four Status-Def slots "
                "add up (100 + the sum, at most 200 = immune). Each point lowers the chance of the status by 1%; an "
                "accuracy of 255 ignores it.",
        "latex": r"resist\% += \left\lfloor\frac{value\cdot stock}{100}\right\rfloor",
        "latex_sub": rf"\left\lfloor\frac{{{value}\cdot{stock}}}{{100}}\right\rfloor = {percent}\%",
    }


def draw_cap(cronos):
    """Most spells one draw gives: 9, or 100 with GameplayCustomizer's Draw - Battle = DrawNotLimited (0x48FDFE), which
    Cronos turns on."""
    return 100 if cronos else 9


def draw_amount(resist, level, monster_level, mag, quantity, roll, cronos):
    """Battle_ComputeDrawQuantity @0x48fd20: spells drawn for a roll of 1..32 (0 = the draw fails). ``quantity`` = the
    monster's own quantity for that spell; Cronos's DrawResistQuantity hext adds it to the resist, before the / 5."""
    base = ((level - monster_level + 10) >> 1) - resist + roll + mag
    drawn = _idiv(base - quantity, 5) if cronos else _idiv(base, 5) - quantity
    return max(0, min(draw_cap(cronos), drawn))


def _draw_resist(value, P, entry):
    level, monster, mag, quantity = P["char_level"], P["monster_level"], P["caster_mag"], P["draw_quantity"]
    drawn = [draw_amount(value, level, monster, mag, quantity, roll, CRONOS_ATTACK_TYPES) for roll in range(1, 33)]
    average, failed = sum(drawn) / 32, drawn.count(0) / 32 * 100
    if CRONOS_ATTACK_TYPES:
        symbolic = "drawn = ((Lv − monsterLv + 10)/2 − (resist + quantity) + rand[1..32] + MAG) / 5   [0..100]"
        latex = r"\left\lfloor\frac{\frac{Lv - Lv_{mon} + 10}{2} - (resist + quantity) + rand + MAG}{5}\right\rfloor"
        rule = ("Cronos DrawResistQuantity.hext: the monster's quantity for this spell (its c0m file) adds to the resist, "
                "before the / 5. ")
    else:
        symbolic = "drawn = ((Lv − monsterLv + 10)/2 − resist + rand[1..32] + MAG) / 5 − quantity   [0..9]"
        latex = r"\left\lfloor\frac{\frac{Lv - Lv_{mon} + 10}{2} - resist + rand + MAG}{5}\right\rfloor - quantity"
        rule = "The monster's own quantity for this spell (its c0m file) is taken off at the end; 0 in every vanilla file. "
    return {
        "params": ("char_level", "monster_level", "caster_mag", "draw_quantity"),
        "symbolic": symbolic,
        "substituted": f"Lv {level}, monster Lv {monster}, resist {value}, quantity {quantity}, MAG {mag}",
        "result": f"≈ {average:.1f} drawn on average   ({min(drawn)}–{max(drawn)}; fails {failed:.0f}% of the time)",
        "value": average,
        "plot": {"param": "caster_mag", "x_label": "MAG", "y_label": "Spells drawn"},
        "note": "Battle_ComputeDrawQuantity @0x48fd20, Draw in battle (Stock). " + rule + "A spell that is not in the monster's "
                "list counts a quantity of 1. 0 = the draw fails; at most "
                + (f"{draw_cap(True)} (GameplayCustomizer's Draw - Battle, which Cronos turns on; vanilla: 9)."
                   if CRONOS_ATTACK_TYPES else "9."),
        "latex": latex, "latex_sub": rf"\approx {average:.1f}",
    }


# --- characters, abilities, GF and Slot ----------------------------------------------------------------------
def _crisis_hp(value, P, entry):
    """A character's crisis level HP multiplier: the odds of a limit break at this HP, no status."""
    allies, hp = P["dead_allies"], P["hp_ratio"]
    n = 10 * (4 * (5 * allies + 40)) - 10 * value * hp // 100
    levels = [max(0, min(4, _idiv(n, roll + 160) - 4)) for roll in range(256)]
    limit = sum(level > 0 for level in levels) / 256 * 100
    per_level = ", ".join(f"{level}: {levels.count(level) / 256 * 100:.0f}%" for level in range(1, 5))
    return {
        "params": ("dead_allies", "hp_ratio"),
        "symbolic": "crisis = (10 × 4 × (5 × deadAllies + 40) − 10 × value × HP%) / (rand[0..255] + 160) − 4   [0..4]",
        "substituted": f"({40 * (5 * allies + 40)} − 10 × {value} × {hp}%) / (rand + 160) − 4",
        "result": f"≈ {limit:.0f}% chance of a limit break each turn   (level {per_level})",
        "value": round(limit, 1),
        "plot": {"param": "hp_ratio", "x_label": "HP %", "y_label": "Limit break %"},
        "note": "Battle_ComputeCrisisLevelAndLimitFlag @0x4941f0, without any status (each one adds its own value, section "
                "Misc). A higher multiplier makes the HP left count more: the limit comes at lower HP. Rolled each time the "
                "command window opens" + (", but once a turn only: switching characters no longer rolls it again (GameplayCustomizer's "
                "Limit break not refreshable, which Cronos turns on)." if CRONOS_ATTACK_TYPES else
                ", so switching characters rolls it again."),
        "latex": r"\frac{40\,(5\,deadAllies + 40) - 10\,value\cdot HP\%}{rand + 160} - 4",
        "latex_sub": rf"P(limit) \approx {limit:.0f}\%",
    }


def _renzokuken_power(value, P, entry):
    out = _physical_damage(value, P, _BlueMagicView(None, {"attack_type": ATTACK_TYPE_GUNBLADE, "attack_power": value,
                                                          "str_bonus": 0}))
    out["note"] = ("The power of each Renzokuken hit before the finisher (Battle_applyDamage 0x490fce, attack type 10); only "
                   "Squall's is ever read. The weapon's STR bonus is already in his STR. " + out["note"])
    return out


def cronos_eva(base, scaling, level, spd, luck, junction):
    """EvaFormula.dll's Eva, before the Eva+% abilities."""
    return min(255, base + math.isqrt(level // max(1, scaling)) + (6 * spd + 4 * luck + 50) // 100 + junction)


def _cronos_eva(value, P, entry):
    base, scaling = _field(entry, "eva_base", 0), _field(entry, "eva_scaling", 0)
    if scaling > 15:                 # the stored byte's high half; the form shows it as 0-15
        scaling >>= 4
    level, spd, luck, junction = P["char_level"], P["chara_spd"], P["chara_luck"], P["eva_junction"]
    eva = cronos_eva(base, scaling, level, spd, luck, junction)
    return {
        "params": ("char_level", "chara_spd", "chara_luck", "eva_junction"),
        "symbolic": "Eva = base + ⌊√(level / scaling)⌋ + (SPD × 1.2 + LUCK × 0.8) / 20 + Eva-J   (max 255)",
        "substituted": f"{base} + ⌊√({level} / {max(1, scaling)})⌋ + ({spd} × 1.2 + {luck} × 0.8) / 20 + {junction} = {eva}",
        "result": f"Eva {eva} at level {level}   (vanilla: {min(255, spd // 4 + junction)})",
        "value": eva,
        "plot": {"param": "char_level", "x_label": "Level", "y_label": "Eva"},
        "note": "Cronos EvaFormula.dll (vanilla: SPD / 4 + Eva-J). The Eva+% abilities then multiply it. Each point lowers the "
                "enemy's hit chance by 1%; the target's LUCK no longer does by itself.",
        "latex": r"Eva = base + \left\lfloor\sqrt{\frac{level}{scaling}}\right\rfloor + \left\lfloor\frac{1.2\,SPD + 0.8\,LUCK}{20} + 0.5\right\rfloor + EvaJ",
        "latex_sub": (rf"{base} + \left\lfloor\sqrt{{\frac{{{level}}}{{{max(1, scaling)}}}}}\right\rfloor + "
                      + _floor_tex(rf"\frac{{1.2\cdot{spd} + 0.8\cdot{luck}}}{{20}} + 0.5") + f" + {junction} = {eva}"),
    }


_STAT_INDEX = ("HP", "STR", "VIT", "MAG", "SPR", "SPD", "EVA", "HIT", "LUCK")


def _stat_percent(value, P, entry):
    index = _field(entry, "chara_stat_to_increase", 0)
    stat = _STAT_INDEX[index] if 0 <= index < len(_STAT_INDEX) else f"stat {index}"
    cap = 9999 if index == 0 else 255
    base = P["base_stat"]
    total = min(cap, base * (100 + value) // 100)
    return {
        "params": ("base_stat",),
        "symbolic": f"{stat} = {stat} before × (100 + sum of the equipped {stat}+%) / 100   (max {cap})",
        "substituted": f"{base} × (100 + {value}) / 100 = {total}",
        "result": f"{stat} {base} → {total}   (+{value}%)",
        "value": total,
        "note": "GetCharaStatPercentBonus @0x4962c0 adds up the abilities of the same stat (20% + 40% = 60%), then "
                "Stat_RefreshCharaBattleStats @0x495960 multiplies the stat, junctions included.",
        "latex": _floor_tex(rf"\frac{{{stat if stat in _STAT_INDEX else 'stat'}\cdot(100 + value)}}{{100}}"),
        "latex_sub": _floor_tex(rf"\frac{{{base}\cdot{100 + value}}}{{100}}") + f" = {total}",
    }


def _gf_percent(value, P, entry):
    stat = _field(entry, "stat_to_increase", 255)
    note = ("Stat_RefreshGFBattleData @0x495d80 adds up the learned abilities of the same kind (10% + 20% = 30%). ")
    if stat == 1:
        base = P["base_stat"]
        total = min(9999, base * (100 + value) // 100)
        return {
            "params": ("base_stat",),
            "symbolic": "GF max HP = curve HP × (100 + sum of the learned GFHP+%) / 100   (max 9999)",
            "substituted": f"{base} × (100 + {value}) / 100 = {total}", "result": f"GF HP {base} → {total}   (+{value}%)",
            "value": total, "note": note, "latex": _floor_tex(r"\frac{HP\cdot(100 + value)}{100}"),
            "latex_sub": _floor_tex(rf"\frac{{{base}\cdot{100 + value}}}{{100}}") + f" = {total}",
        }
    if stat == 0:
        return {
            "params": (), "symbolic": "GF damage × (100 + sum of the learned SumMag+%) / 100",
            "substituted": f"(100 + {value}) / 100", "result": f"GF damage × {(100 + value) / 100:.2f}   (+{value}%)",
            "note": note + "It is the SumMag term of the GF damage formula: Diablos and Cactuar do not use it.",
            "latex": r"dmg\cdot\frac{100 + value}{100}", "latex_sub": rf"\frac{{100 + {value}}}{{100}}",
        }
    return {"params": (), "symbolic": "not read for this ability", "substituted": f"value {value} (unused)",
            "result": "No effect — only SumMag (0) and HP (1) abilities read it", "note": note,
            "latex": r"\text{not read}", "latex_sub": ""}


def _slot_casts(value, P, entry):
    counts = [byte % value + 1 for byte in range(256)] if value else []
    average = sum(counts) / 256 if counts else 0
    cronos = CRONOS_ATTACK_TYPES
    warning = "" if value <= 3 or cronos else "  — more than 3 breaks the vanilla game"
    return {
        "params": (),
        "symbolic": "casts = rand[0..255] mod value + 1",
        "substituted": f"rand mod {value} + 1",
        "result": (f"1 to {value} casts, {average:.1f} on average" + warning if value else
                   "0: the game divides by zero when this spell comes up"),
        "note": "Battle_RollSelphieSlotSpell @0x48cbb0. "
                + ("Cronos SlotMoreCasts.dll plays more than 3 casts." if cronos else
                   "The game has room for 3 casts per character; Cronos's SlotMoreCasts.dll plays more."),
        "latex": r"casts = (rand \mathrm{mod} value) + 1",
        "latex_sub": rf"1..{value}\quad(\approx {average:.1f})",
    }


def _boost_time(value, P, entry):
    return {
        "params": (),
        "symbolic": "15 × value steps, 15 steps a second",
        "substituted": f"15 × {value} / 15",
        "result": f"{value} s",
        "note": "GFBoost_Open @0x56dce0. The later phases are rolled: 2-6 s where Square raises Boost, 1-3 s of red X."
                + (" Cronos GFBoostTuning.dll counts 30 steps a second and doubles every length: the same time; its tiers "
                   "(cronos\\gf_boost_tuning.csv) then shorten the later phases as Boost rises." if CRONOS_ATTACK_TYPES else ""),
        "latex": r"\frac{15\cdot value}{15}\ s", "latex_sub": rf"{value}\ s",
    }


def _revive_percent(value, P, entry):
    """Cronos's RevivePercent byte (magic 0x0F, battle item 0x0C), shown with the Cronos box."""
    att = _field(entry, "attack_type")
    if att != attack_reads.ATTACK_TYPE_REVIVE:
        return {"params": (), "symbolic": "only read by attack type 5 (Revive)", "substituted": f"{value}% (unused)",
                "result": "No effect with this attack type", "note": "Cronos RevivePercent.dll.",
                "latex": r"\text{not read}", "latex_sub": ""}
    return _magic_damage(0, P, _BlueMagicView(None, {"attack_type": att, "spell_power": 0, "hit_count": 1,
                                                    "unknown_0x0f": value}))


def _repeat_hits(value, P, entry):
    """Cronos's RepeatHitDamage byte (magic 0x3A), shown with the Cronos box."""
    percents = [repeat_hit_percent(value, hit) for hit in range(1, 11)]
    grows = value > 100
    return {
        "params": (),
        "symbolic": ("hit n deals 100 − (value − 100) × n × (n − 1) / 2 %   (at least 10%)" if grows else
                     "hit n deals 100 − (n − 1) × value %   (at least 10%)"),
        "substituted": "hits 1-10: " + ", ".join(f"{percent}%" for percent in percents),
        "result": (f"{sum(percents[:3]) / 3:.0f}% on average over 3 hits, {sum(percents) / 10:.0f}% over 10" if value else
                   "0: every hit deals its full damage"),
        "note": "Cronos RepeatHitDamage.dll: n counts the hits already taken by the same target in the action.",
        "latex": (r"100 - \frac{(value - 100)\,n\,(n-1)}{2}" if grows else r"100 - (n-1)\cdot value"),
        "latex_sub": r",\ ".join(rf"{percent}\%" for percent in percents[:6]),
    }


def _character_power(formula, power_field, **physical_item):
    """A character's attack power formula, with Cronos's attack types 30, 37 and 38 while the Cronos box is ticked."""
    return _with_percent_max_hp(
        _with_physical_item(_with_missing_hp_power(formula, power_field), power_field, **physical_item),
        power_field, multi_hit=True)


FORMULAS = {
    "status_timer": ("Status duration", _status_timer),
    "dead_timer": ("Summon-check interval", _dead_timer),
    "atb_speed": ("ATB fill time", _atb_speed),
    "devour_hp": ("Devour HP amount", _devour_hp),
    "gf_compat": ("GF compatibility change", _gf_compat),
    "gf_hp": ("GF HP curve", _gf_hp),
    "gf_next_exp": ("GF next-level EXP", _gf_next_exp),
    "gf_damage": ("GF damage", _with_percent_max_hp(_gf_damage, "gf_power")),
    "magic_damage": ("Magic damage / healing",
                     _with_percent_max_hp(
                         _with_physical_item(_with_missing_hp_power(_with_repeat_hits(_spell_damage), "spell_power"),
                                             "spell_power", who="the caster's"), "spell_power", multi_hit=True)),
    "item_damage": ("Battle item damage / healing",
                    _with_percent_max_hp(
                        _with_physical_item(_with_missing_hp_power(_item_damage, "attack_power"), "attack_power"),
                        "attack_power", multi_hit=True)),
    "crisis": ("Crisis level contribution", _crisis),
    "char_exp": ("Character EXP curve", _char_exp),
    "physical_damage": ("Weapon damage",
                        _with_percent_max_hp(
                            _with_physical_item(_with_missing_hp_power(_weapon_damage, "attack_power"), "attack_power"),
                            "attack_power")),
    "weapon_crit": ("Critical-hit chance", _with_physical_item(_crit_chance)),
    "monster_crit": ("Critical-hit chance (monster attacker)", _with_physical_item(_crit_chance_monster)),
    "weapon_hit": ("Hit rate (character weapon)", _with_percent_max_hp(_with_physical_item(_weapon_hit))),
    "monster_hit": ("Hit rate (monster attacker)", _with_percent_max_hp(_with_physical_item(_monster_hit))),
    "monster_damage": ("Enemy attack damage",
                       _with_percent_max_hp(
                           _with_physical_item(_with_missing_hp_power(_monster_damage, "attack_power"),
                                               "attack_power", "monster_str", "the monster's"), "attack_power")),
    "status_accuracy": ("Status inflict chance", _with_percent_max_hp(_with_physical_item(_status_accuracy))),
    "blue_magic_power": ("Blue Magic damage / healing", _blue_magic_power),
    "ability_damage": ("Attack damage / healing", _character_power(_ability_damage, "attack_power")),
    "nonj_gf_damage": ("Non-junctionable GF damage / effect", _character_power(_nonj_gf_damage, "gf_power")),
    "nonj_level_mod": ("Level mod: GF damage or hit rate", _with_percent_max_hp(_nonj_level_mod)),
    "item_hit": ("Hit rate (battle item)", _with_percent_max_hp(_with_physical_item(_item_hit))),
    "blue_magic_hit": ("Hit rate (Blue Magic)", _blue_magic_hit),
    "element_percent": ("Element attack %", _element_percent),
    "junction_hp": ("HP junction", _junction_hp),
    "junction_elem_attack": ("Elem-Atk junction", _junction_elem_attack),
    "junction_elem_defense": ("Elem-Def junction", _junction_elem_defense),
    "junction_status_attack": ("Status-Atk junction", _junction_status_attack),
    "junction_status_defense": ("Status-Def junction", _junction_status_defense),
    "draw_resist": ("Spells drawn", _draw_resist),
    "crisis_hp": ("Limit break chance", _crisis_hp),
    "renzokuken_power": ("Renzokuken hit damage", _renzokuken_power),
    "cronos_eva": ("Eva (Cronos)", _cronos_eva),
    "stat_percent": ("Stat bonus", _stat_percent),
    "gf_percent": ("GF bonus", _gf_percent),
    "slot_casts": ("Number of casts", _slot_casts),
    "boost_time": ("Boost time", _boost_time),
    "revive_percent": ("HP on revive (Cronos)", _revive_percent),
    "repeat_hits": ("Damage of repeat hits (Cronos)", _repeat_hits),
}
for _st in _JUNCTION_STATS:
    FORMULAS[f"junction_{_st}"] = (f"{_JUNCTION_STATS[_st]} junction", _make_junction_stat(_st))
for _st in _CHAR_STAT_LABELS:
    FORMULAS[f"char_{_st}"] = (f"{_CHAR_STAT_LABELS[_st]} stat curve", _make_char_stat(_st))


def compute(formula_key, value, entry):
    """Return the render dict for ``formula_key`` at ``value`` (entry supplies sibling
    fields for multi-input formulas). Returns None for an unknown key."""
    spec = FORMULAS.get(formula_key)
    if not spec:
        return None
    params = dict(PARAM_VALUES)
    if PARAM_OVERRIDES is not None:
        params.update(PARAM_OVERRIDES(formula_key))
    out = spec[1](value, params, entry)
    out["title"] = spec[0]
    return out
