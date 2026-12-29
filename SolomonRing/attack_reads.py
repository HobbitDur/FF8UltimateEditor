"""Which kernel bytes each attack type reads: one table for the greyed fields and the f(x) previews.

Battle_applyDamage (0x48FE20) loads the bytes of the action into globals (HIT_ATTACK_HITPERCENT, HIT_ATTACK_ACCURACY,
CURRENT_CRITICAL_BONUS, GF_POWER_MOD, GF_LEVEL_MOD) and hands the attack type and the power to
Damage_DispatchByAttackType (0x4922B0); the routine of that type then reads some of them only. Every set below comes
from those routines in FF8_EN.exe (2013), and the kernel bytes have no other reader (IDA xrefs), except a weapon's hit
rate, which the Status menu and the Junk Shop also show: it is never "unused".

``cronos`` = SolomonRing's Cronos box: the attack types the Cronos mod adds (kernellookups.CRONOS_ATTACK_TYPES) read what
their DLL reads, MoogleCharm.dll makes Moogle Dance read its power, and the GameplayCustomizer options Cronos turns on
make the gunblade roll its hit rate.
"""
from SolomonRing.kernellookups import MISSING_HP_POWER_TYPE, PERCENT_MAX_HP_TYPE, PHYSICAL_ITEM_TYPE

ATTACK_TYPE_REVIVE = 5
ATTACK_TYPE_GUNBLADE = 10
ATTACK_TYPE_MOOGLE_DANCE = 24
ATTACK_TYPE_LV_ATTACK = 26
ATTACK_TYPE_FIXED_DAMAGE = 27

# Physical hit roll (Damage_IsAutoHit + Damage_RollPhysicalHit, or inline in Damage_ComputePhysicalWithHitCritRoll), and
# the crit roll that always follows it. The gunblade (10) rolls neither.
PHYSICAL_ROLL_TYPES = frozenset({1, 7, 9, 18, 34, 36})
# Damage_ComputeCurativeItemSpecial (0x493450): curative item, White Wind, % heal. Works if hit rate > rand % 100 + 1.
CURATIVE_ITEM_TYPES = frozenset({4, 25, 32})
# Damage_ApplyPhysicalModifiers / Damage_ComputeMagicAndGF: Drain and the status roll read the status accuracy.
PHYSICAL_STATUS_TYPES = PHYSICAL_ROLL_TYPES | {ATTACK_TYPE_GUNBLADE}
MAGICAL_STATUS_TYPES = frozenset({2, 8, 11, 15, 20, 22, 26, 33})
LEVEL_CHANGE_TYPES = frozenset({13, 16})
# Revive and Revive at full HP: on a Zombie target they are a Magic Attack, the only case reading power and accuracy.
REVIVE_TYPES = frozenset({5, 6})

HIT_RATE_TYPES = PHYSICAL_ROLL_TYPES | CURATIVE_ITEM_TYPES | {ATTACK_TYPE_LV_ATTACK, ATTACK_TYPE_FIXED_DAMAGE}
CRIT_TYPES = PHYSICAL_ROLL_TYPES
ACCURACY_TYPES = (PHYSICAL_STATUS_TYPES | MAGICAL_STATUS_TYPES | CURATIVE_ITEM_TYPES | LEVEL_CHANGE_TYPES
                  | REVIVE_TYPES)
# 18 Kamikaze and 20 Diablos read the power only as 0 (Miss) or not 0, 25 White Wind as 0 or not 0 for its cure.
POWER_TYPES = frozenset({1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 16, 18, 20, 21, 22, 25, 26, 27, 29, 32, 33, 34, 36})
GF_MOD_TYPES = frozenset({11, 15, 20})

POWER, HIT_RATE, CRIT, ACCURACY = "power", "hit_rate", "crit", "accuracy"
ELEMENT_PERCENT = "element_percent"      # HIT_ELEMENT_PERCENT: only Damage_ApplyPhysicalModifiers (0x48F600) reads it
POWER_MOD, LEVEL_MOD, LEVEL_MOD_AND_HIT, REVIVE_PERCENT = "power_mod", "level_mod", "level_mod_and_hit", "revive_percent"

BLUE_MAGIC_SECTION = 20
BLUE_MAGIC_PARAM_SECTION = 21      # its attack type is its spell's, in section 20
WEAPON_SECTION = 5
GUNBLADE_CHARACTERS = (0, 6)       # Squall and Seifer always attack as type 10, whatever the weapon's byte says

_POWER_AND_ACCURACY = {"attack_power": POWER, "status_attack_enabler": ACCURACY}
_LIMIT_ATTACK = {**_POWER_AND_ACCURACY, "element_percent": ELEMENT_PERCENT}
FIELD_ROLES = {
    2: {"spell_power": POWER, "status_accuracy": ACCURACY, "unknown_0x0f": REVIVE_PERCENT},
    3: {"gf_power": POWER, "ability1_unlocker": ACCURACY, "power_mod": POWER_MOD, "level_mod": LEVEL_MOD},
    4: {**_POWER_AND_ACCURACY, "hit_rate": HIT_RATE, "crit_bonus": CRIT},
    5: {"attack_power": POWER, "crit_bonus": CRIT},
    6: _LIMIT_ATTACK,
    8: {**_POWER_AND_ACCURACY, "hit_rate": HIT_RATE, "padding_0x0c": REVIVE_PERCENT},
    # A non-junctionable GF has no hit rate byte: the game loads its level mod as one (0x48FFDC).
    10: {"gf_power": POWER, "status_attack_enabler": ACCURACY, "power_mod": POWER_MOD, "level_mod": LEVEL_MOD_AND_HIT},
    11: _POWER_AND_ACCURACY,
    19: _LIMIT_ATTACK,
    20: {"status_attack": ACCURACY, "crit_bonus": CRIT},
    21: {"attack_power": POWER, "hit_rate": HIT_RATE},
    22: {**_LIMIT_ATTACK, "crit_increase": CRIT},
    23: _LIMIT_ATTACK,
    26: _LIMIT_ATTACK,
}

_REASONS = {
    POWER: "its effect does not use the power",
    HIT_RATE: "it rolls no hit chance",
    CRIT: "it never rolls a critical hit",
    ACCURACY: "it never reads the status accuracy",
    ELEMENT_PERCENT: "only the physical types do: magic takes the element in full",
    POWER_MOD: "only the GF damage types do",
    LEVEL_MOD: "only the GF damage types do",
    LEVEL_MOD_AND_HIT: "only the GF damage types and those with a hit rate do",
    REVIVE_PERCENT: "only Revive (5) does",
}


def game_type(attack_type, cronos=False):
    """The game's attack type whose routine ``attack_type`` runs: Cronos's own types reuse one of the game's."""
    if cronos:
        return {MISSING_HP_POWER_TYPE: 2, PHYSICAL_ITEM_TYPE: 1, PERCENT_MAX_HP_TYPE: 20}.get(attack_type, attack_type)
    return attack_type


def weapon_type(attack_type, character_id):
    """The attack type a weapon's Attack runs: Squall's and Seifer's is always the gunblade."""
    return ATTACK_TYPE_GUNBLADE if character_id in GUNBLADE_CHARACTERS else attack_type


def reads(role, attack_type, cronos=False):
    """Whether an attack of that type reads the byte playing ``role``."""
    if role == REVIVE_PERCENT:
        return bool(cronos) and attack_type == ATTACK_TYPE_REVIVE       # RevivePercent.dll
    if role in (POWER_MOD, LEVEL_MOD, LEVEL_MOD_AND_HIT) and cronos and attack_type == PERCENT_MAX_HP_TYPE:
        return False                                                    # AttackTypes.dll puts both mods at 0
    if role == POWER and cronos and attack_type == ATTACK_TYPE_MOOGLE_DANCE:
        return True                                                     # MoogleCharm.dll: % of max HP healed
    if role in (HIT_RATE, LEVEL_MOD_AND_HIT) and cronos and attack_type == ATTACK_TYPE_GUNBLADE:
        return True                                                     # GameplayCustomizer's Squall can miss
    played = game_type(attack_type, cronos)
    if role == LEVEL_MOD_AND_HIT:
        return played in GF_MOD_TYPES or played in HIT_RATE_TYPES
    return played in {POWER: POWER_TYPES, HIT_RATE: HIT_RATE_TYPES, CRIT: CRIT_TYPES, ACCURACY: ACCURACY_TYPES,
                      ELEMENT_PERCENT: PHYSICAL_STATUS_TYPES,
                      POWER_MOD: GF_MOD_TYPES, LEVEL_MOD: GF_MOD_TYPES}[role]


def unused_reason(role, attack_type, cronos=False):
    """Why the byte playing ``role`` does nothing with that attack type, or None when it is read."""
    if reads(role, attack_type, cronos):
        return None
    return (f"Not used: attack type {attack_type} does not read this value ({_REASONS[role]}). Pick another attack "
            "type, or tick \"Unlock fields unused by the vanilla game\", to edit it.")
