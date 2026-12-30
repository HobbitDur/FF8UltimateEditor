"""SolomonRing's f(x) formulas: every one renders as math, and the status resistance input uses the
Ifrit Stat tab's scale.

matplotlib's mathtext is a LaTeX subset: \\tfrac, \\iff, \\bmod, \\ge are not in it, and a formula
using one silently falls back to plain text. Rendering all of them catches that."""
import re

import pytest
from PyQt6.QtWidgets import QApplication

from SolomonRing import formula_latex, formula_specs

ATTACK_TYPED = ("magic_damage", "monster_damage", "status_accuracy", "weapon_hit", "monster_hit",
                "blue_magic_power", "item_damage")


class _Entry(dict):
    """Any field an entry is asked for exists and holds 10, unless set."""

    def has_field(self, _name):
        return True

    def get(self, key, default=None):
        return dict.get(self, key, 10)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.mark.skipif(not formula_latex.AVAILABLE, reason="matplotlib not installed")
def test_every_formula_renders_as_math(qapp):
    failed = []
    for key in formula_specs.FORMULAS:
        for attack_type in (range(37) if key in ATTACK_TYPED else [None]):
            entry = _Entry() if attack_type is None else _Entry(attack_type=attack_type)
            out = formula_specs.compute(key, 20, entry)
            for field in ("latex", "latex_sub"):
                if out.get(field) and formula_latex.render(out[field], "#000000") is None:
                    failed.append((key, attack_type, field, out[field]))
    assert failed == []


def test_status_resistance_is_the_ifrit_percentage():
    """0 = neutral (stored 100), 100+ = immune (stored 200+), as the Ifrit Stat tab shows it."""
    label, default, low, high, _help = formula_specs.PARAM_DEFS["target_resistance"]
    assert (default, low, high) == (0, -100, 155) and "%" in label
    saved = formula_specs.PARAM_VALUES["target_resistance"]
    try:
        formula_specs.PARAM_VALUES["target_resistance"] = 0
        # accuracy 150 + STR 128/4 - VIT 64/4 - (0 + 100) = 66
        assert "= 66  →" in formula_specs.compute("status_accuracy", 150, _Entry(attack_type=1))["substituted"]
        # The score is not a percentage: 254 gives a score of 170 here, and simply always lands.
        siren = formula_specs.compute("status_accuracy", 254, _Entry(attack_type=1))
        assert "= 170  →" in siren["substituted"] and "%" not in siren["substituted"]
        assert siren["result"].startswith("≈ 100.0%")
        # Below 250 a score of 100 or more always lands too (200 against a neutral target).
        assert formula_specs.compute("status_accuracy", 200, _Entry(attack_type=1))["result"].startswith("≈ 100.0%")
        formula_specs.PARAM_VALUES["target_resistance"] = 100
        assert "immune" in formula_specs.compute("status_accuracy", 150, _Entry(attack_type=1))["result"]
    finally:
        formula_specs.PARAM_VALUES["target_resistance"] = saved


def test_element_input_is_the_ifrit_damage_percentage():
    """100 = normal damage, 200 = double, 0 = none, negative = absorbs - Ifrit Stat's scale; the
    engine multiplies magic damage by (900 - elemDef)/100 where elemDef = 900 - this %."""
    label, default, low, high, _help = formula_specs.PARAM_DEFS["elem_defense"]
    assert (default, low, high) == (100, -1650, 900) and "%" in label
    saved = formula_specs.PARAM_VALUES["elem_defense"]
    try:
        results = {}
        for pct in (100, 200, 0, -100):
            formula_specs.PARAM_VALUES["elem_defense"] = pct
            out = formula_specs.compute("magic_damage", 20, _Entry(attack_type=2, spell_power=20, hit_count=1))
            results[pct] = int(out["result"].split("≈ ")[1].split(" ")[0])
        assert results[200] == 2 * results[100] or abs(results[200] - 2 * results[100]) <= 1
        assert results[0] == 0 and results[-100] == -results[100]
    finally:
        formula_specs.PARAM_VALUES["elem_defense"] = saved
        assert "weakness caps" not in formula_specs.compute(
            "magic_damage", 20, _Entry(attack_type=2))["note"]


def test_ifrit_element_range_covers_every_byte():
    from FF8GameData.monsterdata import AIData
    # 900 - 10 * byte, byte 0..255
    assert (AIData.ELEM_DEF_MAX_VAL, AIData.ELEM_DEF_MIN_VAL) == (900 - 10 * 0, 900 - 10 * 255)


# --- Cronos damage formula and battle setup ----------------------------------
from SolomonRing import battle_setup  # noqa: E402


@pytest.fixture
def cronos():
    formula_specs.PARAM_VALUES["cronos_formula"] = 1
    yield
    formula_specs.PARAM_VALUES["cronos_formula"] = 0


@pytest.mark.skipif(not formula_latex.AVAILABLE, reason="matplotlib not installed")
def test_every_formula_renders_as_math_with_the_cronos_formula(qapp, cronos):
    failed = []
    for key in formula_specs.FORMULAS:
        for attack_type in (range(37) if key in ATTACK_TYPED else [None]):
            entry = _Entry() if attack_type is None else _Entry(attack_type=attack_type)
            out = formula_specs.compute(key, 20, entry)
            for field in ("latex", "latex_sub"):
                if out.get(field) and formula_latex.render(out[field], "#000000") is None:
                    failed.append((key, attack_type, field, out[field]))
    assert failed == []


def _average(out):
    return int(out["result"].split("≈ ")[1].split()[0])


def test_cronos_magic_uses_285_and_twice_the_mag(cronos):
    """DamageFormulaUpdate: 265 -> 285 (mov edx, 11Dh) and Power+MAG -> MAG+MAG, the power still
    multiplying."""
    params = {"caster_mag": 100, "target_spr": 50, "elem_defense": 100}
    saved = {k: formula_specs.PARAM_VALUES[k] for k in params}
    formula_specs.PARAM_VALUES.update(params)
    try:
        spell = _Entry(attack_type=2, spell_power=20, hit_count=1)
        # t1 = (285-50) * 200 / 4 = 11750, t2 = 20 * 11750 / 256 = 917
        assert _average(formula_specs.compute("magic_damage", 20, spell)) == 917
        formula_specs.PARAM_VALUES["cronos_formula"] = 0
        # t1 = (265-50) * 120 / 4 = 6450, t2 = 20 * 6450 / 256 = 503
        assert _average(formula_specs.compute("magic_damage", 20, spell)) == 503
    finally:
        formula_specs.PARAM_VALUES.update(saved)


def test_cronos_does_not_halve_a_monster_caster(cronos):
    attack = _Entry(attack_type=2, attack_power=20)
    params = {"monster_mag": 100, "target_spr": 50, "elem_defense": 100}
    saved = {k: formula_specs.PARAM_VALUES[k] for k in params}
    formula_specs.PARAM_VALUES.update(params)
    try:
        assert _average(formula_specs.compute("monster_damage", 20, attack)) == 917
        formula_specs.PARAM_VALUES["cronos_formula"] = 0
        assert _average(formula_specs.compute("monster_damage", 20, attack)) == 251   # 503 / 2
    finally:
        formula_specs.PARAM_VALUES.update(saved)


def test_cronos_physical_uses_285_for_every_weapon(cronos):
    """DamageFormulaUpdate patches the 265 of all three physical copies (gunblade, PhysicalCore,
    PhysicalWithHitCritRoll) to 285."""
    params = {"attacker_str": 100, "target_vit": 50}
    saved = {k: formula_specs.PARAM_VALUES[k] for k in params}
    formula_specs.PARAM_VALUES.update(params)
    try:
        gunblade = _Entry(attack_type=formula_specs.ATTACK_TYPE_GUNBLADE, attack_power=20, str_bonus=0)
        other = _Entry(attack_type=1, attack_power=20, str_bonus=0)
        # (285-50) * (100 + 625) / 256 = 665, * 20 / 16 = 831; the gunblade: 665 * 4 * 20 / 128 = 415, x2 = 830
        assert _average(formula_specs.compute("physical_damage", 20, gunblade)) == 830
        assert _average(formula_specs.compute("physical_damage", 20, other)) == 831
        formula_specs.PARAM_VALUES["cronos_formula"] = 0
        # (265-50) * 725 / 256 = 608, * 20 / 16 = 760
        assert _average(formula_specs.compute("physical_damage", 20, other)) == 760
    finally:
        formula_specs.PARAM_VALUES.update(saved)


def test_cronos_damage_roll_is_246_to_266(cronos):
    """DamageFormulaUpdate: every STR / MAG / GF / healing roll is (rand & 0xFF) % 21 + 246 instead of
    % 33 + 240; the average stays rand 256."""
    params = {"attacker_str": 100, "target_vit": 50, "caster_mag": 100, "target_spr": 50,
              "elem_defense": 100, "monster_str": 100, "monster_mag": 100}
    saved = {k: formula_specs.PARAM_VALUES[k] for k in params}
    formula_specs.PARAM_VALUES.update(params)
    cases = [("physical_damage", _Entry(attack_type=1, attack_power=20, str_bonus=0)),
             ("magic_damage", _Entry(attack_type=2, spell_power=20, hit_count=1)),
             ("magic_damage", _Entry(attack_type=3, spell_power=20, hit_count=1)),   # healing
             ("monster_damage", _Entry(attack_type=1, attack_power=20)),
             ("monster_damage", _Entry(attack_type=2, attack_power=20)),
             ("gf_damage", _Entry(attack_type=11, gf_power=20, level_mod=10, power_mod=0))]
    def spread(out):
        avg, lo, hi = re.search(r"≈ (\d+) .*random(?: spread)? (\d+)–(\d+)", out["result"]).groups()
        return int(avg), int(lo), int(hi)

    try:
        for key, entry in cases:
            cronos_out = formula_specs.compute(key, 20, entry)
            assert "rand[246..266]" in cronos_out["symbolic"], (key, cronos_out["symbolic"])
            formula_specs.PARAM_VALUES["cronos_formula"] = 0
            vanilla_out = formula_specs.compute(key, 20, entry)
            formula_specs.PARAM_VALUES["cronos_formula"] = 1
            assert "rand[240..272]" in vanilla_out["symbolic"], (key, vanilla_out["symbolic"])
            avg, lo, hi = spread(cronos_out)
            vavg, vlo, vhi = spread(vanilla_out)
            # the spread against the formula's own average (Cronos also changes physical and magic cores)
            assert avg * 246 // 256 - 1 <= lo <= avg <= hi <= avg * 266 // 256 + 1, (key, lo, avg, hi)
            assert vavg * 240 // 256 - 1 <= vlo <= vavg <= vhi <= vavg * 272 // 256 + 1, (key, vlo, vavg, vhi)
            if key == "gf_damage" or entry["attack_type"] == 3:
                # GF damage and healing change only their roll: same average, narrower spread
                assert avg == vavg and vlo < lo <= hi < vhi, (key, (lo, avg, hi), (vlo, vavg, vhi))
    finally:
        formula_specs.PARAM_VALUES.update(saved)


def _c_div(a, b):
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


def test_monster_stats_follow_the_game_curve():
    """Stat_ComputeMonsterStatCurve @0x48c3f0, instruction by instruction: STR/MAG subtract the
    quadratic term, VIT/SPR/SPD/EVA are linear, and a negative result wraps into a byte."""
    for curve in ([40, 5, 20, 30], [12, 3, 200, 7], [255, 1, 255, 1]):
        a, b, c, d = curve
        for level in (1, 30, 60, 100):
            quad = _c_div(level * level, d)
            # CapTo255 caps the top only; the byte store wraps a negative value
            want = min(255, _c_div(_c_div(level * a, 10) + _c_div(level, b) - (quad - (quad >> 31)) // 2 + c, 4)) & 0xFF
            assert battle_setup.monster_stat("str", curve, level) == want
            assert battle_setup.monster_stat("vit", curve, level) == min(255, c + level * a + level // b - level // d) & 0xFF
    assert battle_setup.monster_hp([10, 20, 1, 2], 30) == 10 * 900 // 20 + 30 * 110 + 10 * 220


def test_the_setup_fills_each_side_of_the_formula():
    setup = battle_setup.BattleSetup()
    setup.monsters_provider = lambda: [{"name": "Grat", "curves": {s: [10, 2, 5, 4] for s in
                                                                  ("hp", "str", "vit", "mag", "spr", "spd", "eva")}}]
    setup.monster = 0
    setup.monster_level = 20
    values, sources = setup.overrides("magic_damage")
    assert values["target_spr"] == battle_setup.monster_stat("spr", [10, 2, 5, 4], 20)
    assert sources["target_spr"] == "Grat" and "caster_mag" not in values   # no character picked
    values, _ = setup.overrides("monster_damage")
    assert values["monster_mag"] == battle_setup.monster_stat("mag", [10, 2, 5, 4], 20)
    assert "target_spr" not in values                                      # the target is the character
    assert setup.overrides("gf_hp") == ({}, {})


@pytest.fixture
def cronos_attack_types():
    formula_specs.CRONOS_ATTACK_TYPES = True
    yield
    formula_specs.CRONOS_ATTACK_TYPES = False


def test_missing_hp_bonus_follows_the_dll():
    """MissingHpPower.dll: power + 18 x min(1, (1 - HP / max HP) / 0.9), rounded down."""
    bonus = formula_specs.missing_hp_bonus
    assert [bonus(hp) for hp in (100, 95, 94, 55, 50, 11, 10, 1, 0)] == [0, 1, 1, 9, 10, 17, 18, 18, 18]
    assert all(bonus(hp) == min(18, int(18 * min(1.0, (1 - hp / 100) / 0.9) + 1e-9)) for hp in range(101))


def test_cronos_attack_type_30_is_magic_with_the_missing_hp_power(cronos_attack_types):
    params = {"caster_mag": 100, "target_spr": 50, "elem_defense": 100, "target_hp_percent": 10}
    saved = {k: formula_specs.PARAM_VALUES[k] for k in params}
    formula_specs.PARAM_VALUES.update(params)
    try:
        for key, power_field in (("magic_damage", "spell_power"), ("monster_damage", "attack_power")):
            new = formula_specs.compute(key, 20, _Entry(attack_type=30, hit_count=1, **{power_field: 20}))
            magic = formula_specs.compute(key, 38, _Entry(attack_type=2, hit_count=1, **{power_field: 38}))
            assert _average(new) == _average(magic) == new["value"]
            assert "target_hp_percent" in new["params"] and new["plot"]["param"] == "target_hp_percent"
            assert new["substituted"].startswith("P = 20 + 18×min(1, (1−10%)/0.9) = 20+18 = 38")
        formula_specs.PARAM_VALUES["target_hp_percent"] = 100      # full HP: the kernel power
        full = formula_specs.compute("magic_damage", 20, _Entry(attack_type=30, spell_power=20, hit_count=1))
        assert _average(full) == _average(
            formula_specs.compute("magic_damage", 20, _Entry(attack_type=2, spell_power=20, hit_count=1)))
        formula_specs.CRONOS_ATTACK_TYPES = False                  # vanilla: type 30 does nothing
        assert "≈" not in formula_specs.compute("magic_damage", 20, _Entry(attack_type=30, spell_power=20))["result"]
    finally:
        formula_specs.PARAM_VALUES.update(saved)


def test_physical_item_damage_follows_the_dll():
    """AttackTypes.dll's Physical Item: floor(power*3 + (STR-2)*1.8) * (285-VIT)/256 * (roll+246)/256, one floor
    at the end; the same hand-computed examples as the DLL's own test."""
    damage = formula_specs.physical_item_damage
    examples = [((44, 30, 20, 0), 181), ((44, 30, 20, 20), 195), ((44, 0, 0, 10), 142), ((44, 1, 0, 10), 144),
                ((44, 2, 0, 10), 146), ((0, 0, 0, 0), 0), ((1, 0, 0, 10), 0), ((255, 255, 0, 20), 1411),
                ((40, 50, 255, 10), 24), ((44, 30, 20, 7), 186)]
    assert [damage(*args) for args, _ in examples] == [want for _, want in examples]
    from fractions import Fraction
    from math import floor
    for power in range(0, 256, 5):
        for strength in range(0, 256, 9):
            for vit in range(0, 256, 13):
                for roll in (0, 7, 20):
                    base = floor(Fraction(power * 3) + Fraction(strength - 2) * Fraction(9, 5))
                    want = 0 if base <= 0 else floor(base * Fraction(285 - vit, 256) * Fraction(roll + 246, 256))
                    assert damage(power, strength, vit, roll) == want, (power, strength, vit, roll)


def test_cronos_attack_type_37_has_the_grenade_formula(cronos_attack_types):
    """With the Cronos box, attack type 37's damage previews show the Physical Item formula (the thrower's,
    caster's or monster's STR against VIT); its hit and status rolls stay the Physical Attack's."""
    params = {"attacker_str": 30, "monster_str": 30, "target_vit": 20}
    saved = {k: formula_specs.PARAM_VALUES[k] for k in params}
    formula_specs.PARAM_VALUES.update(params)
    try:
        for key, power_field, str_param in (("item_damage", "attack_power", "attacker_str"),
                                            ("magic_damage", "spell_power", "attacker_str"),
                                            ("monster_damage", "attack_power", "monster_str")):
            out = formula_specs.compute(key, 44, _Entry(attack_type=37, hit_count=1, **{power_field: 44}))
            assert out["value"] == 188, key                        # 182 x 265/256 x 256/256 = 188.4
            assert out["result"].startswith("≈ 188 damage per hit  (random 181–195"), key
            assert out["params"] == (str_param, "target_vit") and out["plot"]["param"] == str_param, key
            assert out["substituted"].startswith("base = ⌊44×3 + (30−2)×1.8⌋ = 182"), key
            assert out["note"].startswith("Cronos attack type 37, Physical Item"), key
        for key, fields in (("monster_hit", {"hit_rate": 200}), ("weapon_hit", {"hit_rate": 200}),
                            ("status_accuracy", {})):
            item = formula_specs.compute(key, 40, _Entry(attack_type=37, hit_count=1, **fields))
            physical = formula_specs.compute(key, 40, _Entry(attack_type=1, hit_count=1, **fields))
            assert {k: v for k, v in item.items() if k != "note"} == {k: v for k, v in physical.items() if k != "note"}
            assert item["note"].startswith("Cronos attack type 37, Physical Item") and item["note"].endswith(
                physical["note"] or ""), key
        formula_specs.CRONOS_ATTACK_TYPES = False
        assert "out of range" in formula_specs.compute("status_accuracy", 40, _Entry(attack_type=37))["symbolic"]
        assert "≈" not in formula_specs.compute("item_damage", 44, _Entry(attack_type=37, attack_power=44))["result"]
    finally:
        formula_specs.PARAM_VALUES.update(saved)


def test_percent_max_hp_damage_follows_the_dll():
    """AttackTypes.dll's % Max HP Damage: max HP x power / 100 rounded down, the DLL's own test's examples."""
    damage = formula_specs.percent_max_hp_damage
    examples = [((25, 8000), 2000), ((1, 8000), 80), ((33, 9999), 3299), ((100, 9999), 9999), ((255, 1000), 2550),
                ((50, 2000000), 1000000), ((1, 99), 0), ((0, 8000), 0)]
    assert [damage(*args) for args, _ in examples] == [want for _, want in examples]


def test_cronos_attack_type_38_takes_a_share_of_the_max_hp(cronos_attack_types, blue_magic_spells):
    """With the Cronos box, attack type 38 shows max HP x power / 100 wherever a power has an f(x); its hit and status
    previews are the Diablos type's (20). Without the box it is an unknown type."""
    saved = formula_specs.PARAM_VALUES["target_maxhp"]
    formula_specs.PARAM_VALUES["target_maxhp"] = 8000
    try:
        for key, power_field in (("item_damage", "attack_power"), ("magic_damage", "spell_power"),
                                 ("monster_damage", "attack_power"), ("physical_damage", "attack_power"),
                                 ("gf_damage", "gf_power")):
            out = formula_specs.compute(key, 25, _Entry(attack_type=38, hit_count=1, **{power_field: 25}))
            assert out["value"] == 2000 and out["result"].startswith("≈ 2000 damage   (power 25 = 25% of max HP"), key
            assert out["params"] == ("target_maxhp",), key
            assert out["note"].startswith("Cronos attack type 38, % Max HP Damage"), key
        three = formula_specs.compute("magic_damage", 25, _Entry(attack_type=38, hit_count=3, spell_power=25))
        assert three["value"] == 6000 and "per hit" in three["result"]
        spells = {0: _Entry(attack_type=38, hit_count=1)}
        formula_specs.SECTION_ENTRY = lambda section, index: spells.get(index) if section == 20 else None
        assert formula_specs.compute("blue_magic_power", 25, _BlueMagicRow(2, attack_power=25))["value"] == 2000
        for key in ("monster_hit", "weapon_hit", "status_accuracy"):
            percent = formula_specs.compute(key, 40, _Entry(attack_type=38))
            diablos = formula_specs.compute(key, 40, _Entry(attack_type=20))
            assert percent["result"] == diablos["result"] and percent["params"] == diablos["params"], key
            assert "Diablos" not in percent["substituted"], key
        formula_specs.CRONOS_ATTACK_TYPES = False
        assert "out of range" in formula_specs.compute("status_accuracy", 40, _Entry(attack_type=38))["symbolic"]
        assert "≈" not in formula_specs.compute("item_damage", 25, _Entry(attack_type=38, attack_power=25))["result"]
    finally:
        formula_specs.PARAM_VALUES["target_maxhp"] = saved


def test_battle_item_power_has_a_formula_button():
    """Battle items (kernel section 8): the attack power's f(x) shows the formula of the item's attack type, from
    the thrower (a character in the battle setup)."""
    import json
    import os
    from SolomonRing import battle_setup
    path = os.path.join(os.path.dirname(formula_specs.__file__), "..", "FF8GameData", "Resources", "json",
                        "kernel_section_fields.json")
    with open(path, encoding="utf-8") as file:
        fields = json.load(file)["8"]["fields"]
    assert next(f for f in fields if f["name"] == "attack_power")["formula"] == "item_damage"
    assert "item_damage" in battle_setup.CHARACTER_ATTACKS
    params = {"attacker_str": 30, "target_vit": 20}
    saved = {k: formula_specs.PARAM_VALUES[k] for k in params}
    formula_specs.PARAM_VALUES.update(params)
    try:
        grenade = formula_specs.compute("item_damage", 44, _Entry(attack_type=1, attack_power=44, hit_count=1))
        physical = formula_specs.compute("physical_damage", 44, _Entry(attack_type=1, attack_power=44, str_bonus=0))
        assert grenade["result"] == physical["result"] and grenade["note"].startswith("Battle item")
        potion = formula_specs.compute("item_damage", 4, _Entry(attack_type=4, attack_power=4, hit_count=1))
        assert potion["result"] == "≈ 200 HP healed"
    finally:
        formula_specs.PARAM_VALUES.update(saved)


@pytest.mark.skipif(not formula_latex.AVAILABLE, reason="matplotlib not installed")
def test_cronos_attack_type_30_renders_as_math(qapp, cronos_attack_types):
    for key, att in (("magic_damage", 30), ("monster_damage", 30), ("magic_damage", 37), ("monster_damage", 37),
                     ("item_damage", 37), ("item_damage", 30), ("magic_damage", 38), ("monster_damage", 38),
                     ("item_damage", 38), ("gf_damage", 38), ("physical_damage", 38)):
        out = formula_specs.compute(key, 20, _Entry(attack_type=att))
        for field in ("latex", "latex_sub"):
            assert formula_latex.render(out[field], "#000000") is not None, (key, field, out[field])


class _BlueMagicRow(_Entry):
    """A Blue Magic parameter row (kernel section 21): its index is spell x 4 + crisis level - 1."""

    def __init__(self, index, **fields):
        super().__init__(**fields)
        self.entry_index = index


@pytest.fixture
def blue_magic_spells():
    """Section 20 as SolomonRing serves it: Laser Eye (0) Magic Attack, Gatling Gun (8) physical,
    White Wind (11) attack type 25."""
    spells = {0: _Entry(attack_type=2, hit_count=1), 8: _Entry(attack_type=1, hit_count=1),
              11: _Entry(attack_type=25, hit_count=1)}
    formula_specs.SECTION_ENTRY = lambda section, index: spells.get(index) if section == 20 else None
    saved = {k: formula_specs.PARAM_VALUES[k] for k in ("caster_maxhp", "caster_hp_percent", "caster_spr")}
    yield
    formula_specs.SECTION_ENTRY = None
    formula_specs.PARAM_VALUES.update(saved)


def test_white_wind_heal_follows_the_dll():
    """WhiteWindFormula.dll's own examples (its in-process test): missing x (1020 + SPR + 4 x power) / 1020."""
    heal = formula_specs.white_wind_heal
    assert heal(6000, 120, 0, True) == 6705
    assert heal(1000, 0, 64, True) == 1250
    assert heal(1000, 255, 255, True) == 2250
    assert heal(6000, 255, 255, True) == 9999                   # 13500, capped
    assert heal(2000, 102, 128, True) == 3203
    assert heal(0, 200, 255, True) == 0
    assert heal(6000, 255, 255, False) == 6000                  # vanilla: the missing HP


def test_white_wind_row_uses_the_power_only_with_cronos(blue_magic_spells):
    formula_specs.PARAM_VALUES.update(caster_maxhp=7000, caster_hp_percent=14, caster_spr=120)   # 980 HP
    row = _BlueMagicRow(11 * 4 + 3, attack_power=128, hit_rate=255)                             # CL4
    vanilla = formula_specs.compute("blue_magic_power", 128, row)
    assert vanilla["value"] == 6020 and "caster_spr" not in vanilla["params"]
    formula_specs.CRONOS_ATTACK_TYPES = True
    try:
        cronos = formula_specs.compute("blue_magic_power", 128, row)
    finally:
        formula_specs.CRONOS_ATTACK_TYPES = False
    assert cronos["value"] == 6020 * (1020 + 120 + 512) // 1020 == 9750
    assert cronos["plot"]["param"] == "caster_hp_percent" and "caster_spr" in cronos["params"]
    assert "Crisis level 4 row of Blue Magic 11" in cronos["note"]


def test_blue_magic_rows_use_their_spells_attack_type(blue_magic_spells):
    laser = formula_specs.compute("blue_magic_power", 40, _BlueMagicRow(0, attack_power=40))
    spell = formula_specs.compute("magic_damage", 40, _Entry(attack_type=2, spell_power=40, hit_count=1))
    assert laser["value"] == spell["value"] and laser["title"] == "Blue Magic damage / healing"
    gatling = formula_specs.compute("blue_magic_power", 100, _BlueMagicRow(8 * 4 + 2, attack_power=100))
    assert "attacker_str" in gatling["params"]                 # physical, Quistis's STR


def test_blue_magic_offers_the_battle_setup_and_the_cronos_formula(blue_magic_spells):
    """A player's report: Aqua Breath CL3 (power 54), MAG 18 on SPR 108 weak 150 %, ~540 in Cronos;
    the popup had no Cronos switch and showed vanilla's 837-949."""
    assert "blue_magic_power" in battle_setup.CHARACTER_ATTACKS
    params = {"caster_mag": 18, "target_spr": 108, "elem_defense": 150}
    saved = {k: formula_specs.PARAM_VALUES[k] for k in params}
    formula_specs.PARAM_VALUES.update(params)
    row = _BlueMagicRow(0 * 4 + 2, attack_power=54)
    try:
        assert formula_specs.compute("blue_magic_power", 54, row)["value"] == 894         # vanilla
        formula_specs.PARAM_VALUES["cronos_formula"] = 1
        out = formula_specs.compute("blue_magic_power", 54, row)
        # t1 = (285-108) * 36 / 4 = 1593, t2 = 54 * 1593 / 256 = 336, x150/100 = 504
        # (Cronos roll 246..266: 246*336/256 = 322 x1.5 = 483, 266*336/256 = 349 x1.5 = 523)
        assert out["value"] == 504 and "483–523" in out["result"]
    finally:
        formula_specs.PARAM_VALUES["cronos_formula"] = 0
        formula_specs.PARAM_VALUES.update(saved)


# --- the game rounds down after each step, not once at the end -----------------------------------------------
def _game_physical(power, k, strength, vit, roll):
    """Damage_ComputePhysicalCore @0x492c40, division by division."""
    return roll * (power * ((k - vit) * (strength + strength * strength // 16) // 256) // 16) // 256


def _game_gunblade(power, k, strength, vit, roll, factor):
    """Damage_ComputeGunblade @0x48f480: factor = CRIT_DAMAGE / 20 + 2 (2, or 3 on a trigger)."""
    return roll * factor * (4 * power * ((k - vit) * (strength + strength * strength // 16) // 256) // 128) // 256


@pytest.mark.parametrize("cronos", [0, 1])
def test_the_physical_previews_round_down_at_the_games_steps(cronos, monkeypatch):
    k, (low, high) = (285, (246, 266)) if cronos else (265, (240, 272))
    apart = 0
    for power in range(1, 60, 7):
        for strength in range(1, 256, 11):
            for vit in (0, 3, 20, 77):
                for param, value in (("cronos_formula", cronos), ("attacker_str", strength), ("target_vit", vit)):
                    monkeypatch.setitem(formula_specs.PARAM_VALUES, param, value)
                normal = formula_specs.compute("physical_damage", power, _Entry(attack_type=1, attack_power=power, str_bonus=0))
                gunblade = formula_specs.compute("physical_damage", power, _Entry(
                    attack_type=formula_specs.ATTACK_TYPE_GUNBLADE, attack_power=power, str_bonus=0))
                want = [_game_physical(power, k, strength, vit, roll) for roll in (256, low, high)]
                assert normal["result"] == (f"≈ {want[0]} damage per hit  (random {want[1]}–{want[2]}; "
                                            f"a crit doubles it → ≈{2 * want[0]})")
                hit = [_game_gunblade(power, k, strength, vit, roll, 2) for roll in (256, low, high)]
                assert gunblade["result"] == (f"≈ {hit[0]} damage per hit  (random {hit[1]}–{hit[2]}; "
                                              f"a perfect trigger → ≈{_game_gunblade(power, k, strength, vit, 256, 3)})")
                assert 0 <= want[0] - hit[0] <= 1
                apart += want[0] != hit[0]
    assert apart > 100     # the point of damage between the two copies of the formula


def test_the_shown_damage_formulas_say_where_the_game_rounds_down():
    magic = _Entry(attack_type=2, spell_power=20, hit_count=1)
    for key, value, entry, steps in (("magic_damage", 20, magic, 2),
                                     ("physical_damage", 20, _Entry(attack_type=1, attack_power=20, str_bonus=0), 2)):
        out = formula_specs.compute(key, value, entry)
        for step in range(1, steps + 1):
            assert f"t{step}=⌊" in out["symbolic"] and f"t{step}=⌊" in out["substituted"], (key, step)
            assert rf"t_{step}=\left\lfloor" in out["latex"], (key, step)
        assert out["latex"].count(r"\left\lfloor") == out["latex"].count(r"\right\rfloor") >= steps + 1


def test_a_monster_heals_with_its_own_mag():
    """An enemy attack of type 3 reads Monster MAG like the monster's other spells, not the character's Caster MAG."""
    attack = _Entry(attack_type=3, attack_power=20)
    saved = dict(formula_specs.PARAM_VALUES)
    try:
        formula_specs.PARAM_VALUES.update(monster_mag=40, caster_mag=0, caster_spr=60)
        formula_specs.set_cronos(False)
        vanilla = formula_specs.compute("monster_damage", 20, attack)
        formula_specs.set_cronos(True)
        cronos = formula_specs.compute("monster_damage", 20, attack)
    finally:
        formula_specs.set_cronos(False)
        formula_specs.PARAM_VALUES.update(saved)
    assert vanilla["params"] == ("monster_mag",) and vanilla["value"] == 20 * 30
    assert cronos["params"] == ("caster_spr", "monster_mag")
    assert cronos["value"] == formula_specs.mainly_spirit_heal(20, 40, 60)
