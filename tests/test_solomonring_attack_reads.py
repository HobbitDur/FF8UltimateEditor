"""The values an entry's attack type never reads: greyed in SolomonRing, and shown as unused by the f(x) previews.

What each type reads comes from Damage_DispatchByAttackType (0x4922B0) and its routines; with the Cronos box, from the
Cronos DLLs (MissingHpPower, AttackTypes, MoogleCharm, RevivePercent, EvaFormula, RepeatHitDamage)."""
import json
import pathlib

import pytest
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication

from SolomonRing import attack_reads, formula_latex, formula_specs
from SolomonRing.formula_popup import _LiveEntry
from SolomonRing.kernelentry import KernelEntry
from SolomonRing.solomonringwidget import SolomonRingWidget

PROJECT_ROOT = pathlib.Path(__file__).parent.parent
KERNEL = PROJECT_ROOT / "extracted_files" / "main" / "kernel.bin"
GAME_DATA_FOLDER = str(PROJECT_ROOT / "FF8GameData")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _vanilla_previews_and_closed_windows():
    """The Cronos box is a module-level switch of the formulas; each window is deleted (see test_solomonring_kernel)."""
    saved = dict(formula_specs.PARAM_VALUES)
    yield
    formula_specs.set_cronos(False)
    formula_specs.SECTION_ENTRY = None
    formula_specs.PARAM_VALUES.update(saved)
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, SolomonRingWidget):
            widget.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


class _Entry(dict):
    """Like a KernelEntry: a field the section does not have raises, and get takes no default."""

    def has_field(self, name):
        return name in self

    def get(self, name):
        return self[name]


@pytest.fixture
def widget(qapp, tmp_path):
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    tool = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    tool.file_registry.cronos_mode.set_enabled(False)
    tool.load_file(str(work))
    return tool


def _editor(tab, name):
    return tab._field_widgets[name][2]


def _set_type(tab, attack_type):
    combo = _editor(tab, "attack_type")
    assert combo.findData(attack_type) >= 0, attack_type
    combo.setCurrentIndex(combo.findData(attack_type))


# --- the table -----------------------------------------------------------------------------------------------
def test_crit_is_only_read_by_the_physical_types():
    crits = {t for t in range(256) if attack_reads.reads(attack_reads.CRIT, t)}
    assert crits == {1, 7, 9, 18, 34, 36}
    assert {t for t in range(256) if attack_reads.reads(attack_reads.CRIT, t, cronos=True)} == crits | {37}


def test_hit_rate_is_also_read_by_healing_items_lv_and_fixed_damage():
    assert {t for t in range(256) if attack_reads.reads(attack_reads.HIT_RATE, t)} \
        == {1, 7, 9, 18, 34, 36, 4, 25, 32, 26, 27}


def test_cronos_types_read_what_their_dll_reads():
    reads = attack_reads.reads
    for role in (attack_reads.POWER, attack_reads.ACCURACY):
        for attack_type in (30, 37, 38):
            assert not reads(role, attack_type) and reads(role, attack_type, cronos=True), (role, attack_type)
    assert not reads(attack_reads.POWER, 24) and reads(attack_reads.POWER, 24, cronos=True)          # MoogleCharm
    assert reads(attack_reads.POWER_MOD, 20, cronos=True) and not reads(attack_reads.POWER_MOD, 38, cronos=True)
    assert [t for t in range(256) if reads(attack_reads.REVIVE_PERCENT, t, cronos=True)] == [5]
    assert not reads(attack_reads.REVIVE_PERCENT, 5)


def test_every_listed_field_exists():
    with open(PROJECT_ROOT / "FF8GameData" / "Resources" / "json" / "kernel_section_fields.json", encoding="utf-8") as f:
        sections = json.load(f)
    for section_id, roles in attack_reads.FIELD_ROLES.items():
        assert set(roles) <= {field["name"] for field in sections[str(section_id)]["fields"]}, section_id


# --- the previews --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("formula", ["weapon_crit", "monster_crit"])
@pytest.mark.parametrize("cronos", [False, True])
def test_the_crit_preview_agrees_with_the_table(formula, cronos):
    formula_specs.set_cronos(cronos)
    for attack_type in range(40):
        result = formula_specs.compute(formula, 50, _Entry(attack_type=attack_type))["result"]
        assert result.startswith("0%") != attack_reads.reads(attack_reads.CRIT, attack_type, cronos), (attack_type, result)


def test_healing_items_roll_their_hit_rate():
    """hit rate > rand(0..255) % 100 + 1: 1-56 come up 3 times in 256, 57-100 twice."""
    def chance(hit_rate, attack_type=4):
        return formula_specs.compute("monster_hit", hit_rate, _Entry(attack_type=attack_type, hit_rate=hit_rate))["result"]
    assert chance(255).startswith("≈ 100.0%") and chance(101).startswith("≈ 100.0%")
    assert chance(50).startswith("≈ 57.4%")                        # 49 values x 3 / 256
    assert chance(1).startswith("≈ 0.0%")
    assert "not used" in chance(50, attack_type=2)


def test_gf_damage_follows_the_attack_type():
    formula_specs.PARAM_VALUES.update(gf_level=50, target_maxhp=8000, target_spr=100, gf_boost=100, gf_summon_mag=0)
    gf = dict(gf_power=60, level_mod=0, power_mod=0, hit_count=1)
    assert formula_specs.compute("gf_damage", 60, _Entry(attack_type=20, **gf))["value"] == 4000     # Diablos: level %
    assert formula_specs.compute("gf_damage", 60, _Entry(attack_type=29, **gf))["value"] == 4000     # 1000 x (3000/1000 + 1)
    normal = formula_specs.compute("gf_damage", 60, _Entry(attack_type=11, **gf))
    ignoring = formula_specs.compute("gf_damage", 60, _Entry(attack_type=15, **gf))
    assert "target_spr" in normal["params"] and "target_spr" not in ignoring["params"]
    formula_specs.PARAM_VALUES["target_spr"] = 0
    assert formula_specs.compute("gf_damage", 60, _Entry(attack_type=11, **gf))["result"] == ignoring["result"]


def test_a_magic_weapon_shows_the_magic_formula():
    weapon = dict(attack_power=30, str_bonus=0, crit_bonus=9, hit_rate=97, weapon_tier=0)
    edea = _Entry(attack_type=2, character_id=7, **weapon)
    assert "MAG" in formula_specs.compute("physical_damage", 30, edea)["symbolic"]
    assert formula_specs.compute("weapon_crit", 9, edea)["result"].startswith("0%")
    squall = _Entry(attack_type=2, character_id=0, **weapon)          # always the gunblade, whatever the byte says
    assert "STR₊" in formula_specs.compute("physical_damage", 30, squall)["symbolic"]


def test_ignore_vit_ignores_the_vit():
    formula_specs.PARAM_VALUES.update(attacker_str=100, target_vit=200)
    item = dict(attack_power=20, hit_count=1)
    assert formula_specs.compute("item_damage", 20, _Entry(attack_type=36, **item))["value"] \
        > 2 * formula_specs.compute("item_damage", 20, _Entry(attack_type=1, **item))["value"]


def test_cronos_previews_follow_the_dlls():
    spell = dict(spell_power=20, hit_count=3, unknown_0x3a=20, unknown_0x0f=35, status_accuracy=120)
    formula_specs.PARAM_VALUES.update(target_maxhp=2000, target_luck=40, target_eva=10, caster_mag=100)
    enemy = _Entry(attack_type=1, hit_rate=90)
    assert "tgtLUCK" in formula_specs.compute("monster_hit", 90, enemy)["symbolic"]
    assert "2000 / 8" in formula_specs.compute("magic_damage", 20, _Entry(attack_type=5, **spell))["substituted"]
    assert formula_specs.compute("status_accuracy", 120, _Entry(attack_type=30, **spell))["result"].startswith("This")
    formula_specs.set_cronos(True)
    assert formula_specs.PARAM_VALUES["cronos_formula"] == 1               # the damage formula follows the box
    formula_specs.reset_params()
    assert formula_specs.PARAM_VALUES["cronos_formula"] == 1
    formula_specs.PARAM_VALUES.update(target_maxhp=2000)
    hit = formula_specs.compute("monster_hit", 90, enemy)
    assert "LUCK" not in hit["symbolic"].replace("atkLUCK", "") and "target_luck" not in hit["params"]   # EvaFormula
    assert "≈ 700 HP" in formula_specs.compute("magic_damage", 20, _Entry(attack_type=5, **spell))["result"]
    assert "chance to inflict" in formula_specs.compute("status_accuracy", 120, _Entry(attack_type=30, **spell))["result"]
    # RepeatHitDamage: 100, 80, 60 % of one hit
    formula_specs.PARAM_VALUES.update(caster_mag=100, target_spr=50)
    one = formula_specs.compute("magic_damage", 20, _Entry(attack_type=2, **{**spell, "hit_count": 1}))["value"]
    three = formula_specs.compute("magic_damage", 20, _Entry(attack_type=2, **spell))["value"]
    assert one > 100 and three == one + one * 80 // 100 + one * 60 // 100
    assert [formula_specs.repeat_hit_percent(110, hit) for hit in range(1, 7)] == [100, 90, 70, 40, 10, 10]


def _shown_formula(field, cronos):
    """The f(x) key of the field as the form shows it (a byte only a Cronos DLL reads has one with the Cronos box)."""
    return {**field, **field.get("cronos", {})}.get("formula") if cronos else field.get("formula")


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
@pytest.mark.parametrize("cronos", [False, True])
@pytest.mark.parametrize("live", [False, True])
def test_every_preview_works_on_the_real_entries(widget, cronos, live):
    """Every f(x) of every section, for every attack type, on the entries the previews really get: a KernelEntry (raises
    on a field its section does not have) and the popup's live entry (answers 0 for it) - and as math."""
    widget.file_registry.cronos_mode.set_enabled(cronos)
    rendered = set()
    for section_id, tab in widget._section_tabs.items():
        fields = [(field, _shown_formula(field, cronos)) for field in tab.fields if _shown_formula(field, cronos)]
        if not fields or not tab._entries:
            continue
        tab.list_widget.setCurrentRow(0)
        entry = _LiveEntry(tab, tab._entries[0]) if live else tab._entries[0]
        combo = widget._section_tabs[20 if section_id == 21 else section_id]._field_widgets.get("attack_type")
        typed = section_id in attack_reads.FIELD_ROLES
        if typed and section_id == 21:
            widget._section_tabs[20].list_widget.setCurrentRow(0)
        for attack_type in range(39 if cronos else 37) if typed else (None,):
            if typed:
                combo[2].setCurrentIndex(combo[2].findData(attack_type))
                widget._section_tabs[20 if section_id == 21 else section_id].commit()
            for field, key in fields:
                if typed and key == "gf_compat" or key.startswith("junction_") and attack_type:
                    continue
                out = formula_specs.compute(key, tab._entries[0].get(field["name"]) & 0xFF, entry)
                assert out["result"], (section_id, field["name"], attack_type)
                rendered.update(out[tex] for tex in ("latex", "latex_sub") if out.get(tex))
    if formula_latex.AVAILABLE:
        assert [tex for tex in sorted(rendered) if formula_latex.render(tex, "#000000") is None] == []


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_the_popup_entry_is_not_taken_for_a_weapon(widget):
    """The live entry answers 0 for the character of a section without one: Squall, whose attack is always the gunblade."""
    shots = widget._section_tabs[22]
    shots.list_widget.setCurrentRow(0)
    _set_type(shots, 1)
    out = formula_specs.compute("weapon_crit", 40, _LiveEntry(shots, shots._entries[0]))
    assert "critical-hit chance" in out["result"] and "%" in out["result"] and "Gunblade" not in out["symbolic"]


# Numbers the game or the DLLs read as they are: an id, a count, a flag, a price in AP, an index, padding - or a value
# shown with another field's f(x), in the same box.
NO_FORMULA = {
    "ap", "hit_count", "hit_count_and_name_flag", "animation", "target_animation", "target_hit_animation", "camera_change",
    "weapon_tier", "limit_break_id", "raised_stat_hp", "start_offset", "end_offset", "ability_data_id",
    "gf_hp_modifier_1", "gf_hp_modifier_2", "gf_level_modifier_1", "power_mod", "str_bonus", "exp_linear", "eva_base",
}


@pytest.mark.parametrize("cronos", [False, True])
def test_every_value_that_feeds_a_formula_has_its_button(cronos):
    with open(PROJECT_ROOT / "FF8GameData" / "Resources" / "json" / "kernel_section_fields.json", encoding="utf-8") as f:
        sections = json.load(f)
    missing = []
    for section_id, section in sections.items():
        for field in section["fields"]:
            shown = {**field, **field.get("cronos", {})} if cronos else field
            if shown.get("lookup") or shown.get("bool") or shown.get("readonly") or shown.get("seconds_factor") \
                    or shown.get("formula") or field["name"] in NO_FORMULA:
                assert not shown.get("formula") or shown["formula"] in formula_specs.FORMULAS
                continue
            name = field["name"]
            if section_id == "7" and name[-2:] in ("_1", "_2", "_3") or section_id == "24" or name.startswith("duel_start_seq") \
                    or section_id == "3" and name.startswith("ability"):
                continue                                       # the curve's f(x) sits on its last coefficient
            missing.append((section_id, name))
    assert missing == []


def test_draw_quantity_follows_the_exe_and_the_cronos_hext():
    amount = formula_specs.draw_amount
    # ((30 - 20 + 10) / 2 - 8 + 16 + 40) / 5 = 58 / 5 = 11 -> 9 ; - 3 before or after the / 5
    assert amount(8, 30, 20, 40, 0, 16, False) == 9
    assert amount(30, 30, 20, 40, 3, 16, False) == 36 // 5 - 3 == 4
    assert amount(30, 30, 20, 40, 3, 16, True) == (36 - 3) // 5 == 6
    assert amount(200, 10, 60, 5, 0, 1, False) == 0
    vanilla = formula_specs.compute("draw_resist", 30, None)
    formula_specs.set_cronos(True)
    cronos = formula_specs.compute("draw_resist", 30, None)
    assert "/ 5 − quantity" in vanilla["symbolic"] and "resist + quantity" in cronos["symbolic"]
    assert vanilla["value"] == cronos["value"]                 # same draw while the monster's quantity is 0


def test_cronos_eva_follows_the_dll():
    """EvaFormula_Compute: base + isqrt(level / scaling) + (6 SPD + 4 Luck + 50) / 100 + Eva-J, at most 255."""
    assert formula_specs.cronos_eva(3, 1, 100, 50, 40, 5) == 3 + 10 + (300 + 160 + 50) // 100 + 5
    assert formula_specs.cronos_eva(0, 0, 30, 0, 0, 0) == 5 and formula_specs.cronos_eva(0, 4, 100, 0, 0, 0) == 5
    formula_specs.PARAM_VALUES.update(char_level=100, chara_spd=0, chara_luck=0, eva_junction=0)
    for scaling in (4, 0x40):                                  # as the form shows it, and as the byte stores it
        assert formula_specs.compute("cronos_eva", 4, _Entry(eva_base=2, eva_scaling=scaling))["value"] == 7


def test_junction_values():
    formula_specs.PARAM_VALUES["junction_stock"] = 50
    assert formula_specs.compute("junction_hp", 20, None)["value"] == 1000                 # not divided by 100
    assert formula_specs.compute("junction_str", 25, None)["value"] == 12
    assert "takes 60%" in formula_specs.compute("junction_elem_defense", 80, None)["result"]
    assert "immune" in formula_specs.compute("junction_status_defense", 200, None)["result"]
    assert "100 + 60 × 50 / 100 = 130" in formula_specs.compute("junction_status_attack", 60, None)["substituted"]
    vanilla = formula_specs.compute("junction_elem_defense", 80, None)["note"]
    formula_specs.set_cronos(True)
    assert "NegativeElemDef" in formula_specs.compute("junction_elem_defense", 80, None)["note"] and "NegativeElemDef" not in vanilla


def test_the_other_new_previews():
    compute, params = formula_specs.compute, formula_specs.PARAM_VALUES
    params.update(elem_defense=200, base_stat=150, hp_ratio=100, dead_allies=0)
    assert compute("element_percent", 50, _Entry(attack_type=1))["value"] == 150
    assert compute("element_percent", 50, _Entry(attack_type=2))["result"].startswith("No effect")
    assert compute("stat_percent", 40, _Entry(chara_stat_to_increase=1))["value"] == 210
    assert compute("stat_percent", 80, _Entry(chara_stat_to_increase=1))["value"] == 255
    assert compute("gf_percent", 20, _Entry(stat_to_increase=1))["value"] == 180
    assert compute("crisis_hp", 250, None)["value"] == 0       # full HP: never a limit break
    params["hp_ratio"] = 5
    assert compute("crisis_hp", 250, None)["value"] > 50
    assert compute("slot_casts", 3, None)["result"].startswith("1 to 3 casts, 2.0")
    assert "breaks" in compute("slot_casts", 6, None)["result"]
    # a non-junctionable GF: Boost 100 and no SumMag, whatever the GF popup was left at
    params.update(gf_boost=250, gf_summon_mag=100, gf_level=50, target_spr=0)
    odin = _Entry(attack_type=11, gf_power=30, power_mod=50, level_mod=254, hit_count=1)
    out = compute("nonj_gf_damage", 30, odin)
    params.update(gf_boost=100, gf_summon_mag=0)
    assert out["result"] == compute("gf_damage", 30, odin)["result"] and "gf_boost" not in out["params"]
    phoenix = _Entry(attack_type=32, gf_power=10, power_mod=1, level_mod=255, hit_count=1)
    assert "always" in compute("nonj_level_mod", 255, phoenix)["result"]                       # its level mod is a hit rate
    finisher = _Entry(attack_type=9, attack_power=20, hit_count=1)
    assert compute("ability_damage", 20, finisher)["result"] == compute("item_damage", 20, finisher)["result"]
    formula_specs.set_cronos(True)
    assert "285" in compute("ability_damage", 20, finisher)["symbolic"]
    assert "285" in compute("renzokuken_power", 9, None)["symbolic"]
    assert "breaks" not in compute("slot_casts", 6, None)["result"]                            # SlotMoreCasts
    assert compute("repeat_hits", 20, None)["result"].startswith("80% on average over 3 hits")


# --- the form -----------------------------------------------------------------------------------------------
@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_unused_values_are_greyed_live(widget):
    attacks = widget._section_tabs[4]
    attacks.list_widget.setCurrentRow(1)
    crit, power = _editor(attacks, "crit_bonus"), _editor(attacks, "attack_power")
    hit, accuracy = _editor(attacks, "hit_rate"), _editor(attacks, "status_attack_enabler")

    def enabled():
        return [editor.isEnabled() for editor in (power, crit, hit, accuracy)]
    _set_type(attacks, 1)
    assert enabled() == [True, True, True, True] and "Not used" not in crit.toolTip()
    _set_type(attacks, 2)
    assert enabled() == [True, False, False, True] and "never rolls a critical hit" in " ".join(crit.toolTip().split())
    _set_type(attacks, 27)
    assert enabled() == [True, False, True, False]                 # Fixed Damage subtracts the hit rate
    _set_type(attacks, 0)
    assert enabled() == [False, False, False, False]
    widget.unlock_check.setChecked(True)
    assert enabled() == [True, True, True, True]
    _set_type(attacks, 28)
    assert enabled() == [True, True, True, True]                   # still open while the box is ticked
    widget.unlock_check.setChecked(False)
    assert enabled() == [False, False, False, False]


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_greying_follows_the_entry_and_the_cronos_box(widget):
    spells = widget._section_tabs[2]
    names = [entry.get_text(0).strip() for entry in spells._entries]

    def pick(name):
        spells.list_widget.setCurrentRow(spells._visible_indices.index(names.index(name)))
    pick("Scan")
    assert not _editor(spells, "spell_power").isEnabled()
    pick("Fire")
    assert _editor(spells, "spell_power").isEnabled()
    _set_type(spells, 30)
    assert not _editor(spells, "spell_power").isEnabled() and not _editor(spells, "status_accuracy").isEnabled()
    widget.file_registry.cronos_mode.set_enabled(True)
    assert _editor(spells, "spell_power").isEnabled() and _editor(spells, "status_accuracy").isEnabled()
    revive = _editor(spells, "unknown_0x0f")
    assert not revive.isEnabled()                                  # RevivePercent: only a Revive reads it
    pick("Life")
    assert revive.isEnabled()
    widget.file_registry.cronos_mode.set_enabled(False)
    assert not revive.isEnabled()
    attacks = widget._section_tabs[4]
    attacks.list_widget.setCurrentRow(1)
    widget.file_registry.cronos_mode.set_enabled(True)
    _set_type(attacks, 37)                                         # Physical Item crits
    assert _editor(attacks, "crit_bonus").isEnabled()


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_weapons_gfs_and_blue_magic_rows(widget):
    weapons = widget._section_tabs[5]
    weapons.list_widget.setCurrentRow(0)                           # Squall: the gunblade never crits
    assert not _editor(weapons, "crit_bonus").isEnabled()
    assert _editor(weapons, "hit_rate").isEnabled()                # shown by the Status menu and the Junk Shop
    weapons.list_widget.setCurrentRow(7)                           # Zell
    assert _editor(weapons, "crit_bonus").isEnabled()

    gforces = widget._section_tabs[3]
    gforces.list_widget.setCurrentRow(0)
    assert _editor(gforces, "level_mod").isEnabled()
    gforces.list_widget.setCurrentRow(13)                          # Cactuar: power and level only
    assert _editor(gforces, "gf_power").isEnabled()
    assert not _editor(gforces, "level_mod").isEnabled() and not _editor(gforces, "power_mod").isEnabled()

    blue, rows = widget._section_tabs[20], widget._section_tabs[21]
    blue.list_widget.setCurrentRow(0)
    rows.list_widget.setCurrentRow(0)
    _set_type(blue, 1)
    assert _editor(rows, "hit_rate").isEnabled() and _editor(rows, "attack_power").isEnabled()
    _set_type(blue, 2)                                             # the row follows its spell's type at once
    assert not _editor(rows, "hit_rate").isEnabled() and _editor(rows, "attack_power").isEnabled()


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_greying_changes_no_byte(widget, tmp_path):
    before = {s: [[e.get(f["name"]) for f in widget._section_tabs[s].fields] for e in widget._section_tabs[s]._entries]
              for s in attack_reads.FIELD_ROLES}
    for section_id in attack_reads.FIELD_ROLES:
        tab = widget._section_tabs[section_id]
        for row in range(0, tab.list_widget.count(), 5):
            tab.list_widget.setCurrentRow(row)
        tab.commit()
    assert before == {s: [[e.get(f["name"]) for f in widget._section_tabs[s].fields]
                          for e in widget._section_tabs[s]._entries] for s in attack_reads.FIELD_ROLES}


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_the_cronos_bytes_have_their_button_only_with_cronos(widget):
    spells = widget._section_tabs[2]
    assert len(spells._cronos_formula_buttons) == 2                # Revive HP %, damage lost on repeat hits
    assert all(button.isHidden() for button in spells._cronos_formula_buttons)
    widget.file_registry.cronos_mode.set_enabled(True)
    assert not any(button.isHidden() for button in spells._cronos_formula_buttons)
    spells._cronos_formula_buttons[1].click()
    assert spells._formula_popup._title.text() == "Damage of repeat hits (Cronos)"
    spells._formula_popup.close()
    limits = widget._section_tabs[22]
    limits.list_widget.setCurrentRow(0)
    _set_type(limits, 2)
    assert not _editor(limits, "element_percent").isEnabled()      # magic takes the element in full


def test_reaper_follows_missing_hp_power():
    """Cronos's Reaper (type 30, power 22): MissingHpPower.dll, power + min(18, 18 x missing% / 90), rounded down."""
    formula_specs.set_cronos(True)
    formula_specs.PARAM_VALUES.update(caster_mag=100, target_spr=50, elem_defense=100)
    reaper = _Entry(attack_type=30, spell_power=22, hit_count=1, unknown_0x3a=0)
    for hp, power in ((100, 22), (55, 31), (10, 40), (1, 40)):
        formula_specs.PARAM_VALUES["target_hp_percent"] = hp
        out = formula_specs.compute("magic_damage", 22, reaper)
        assert out["value"] == power * ((285 - 50) * 2 * 100 // 4) // 256, hp
    assert "monster casters halve" not in out["note"]          # DamageFormulaUpdate removes that halving


# --- GameplayCustomizer's options that Cronos turns on (Cronos's mod.xml, <Setting>) ---------------------------
def test_cronos_cure_heals_with_spirit():
    """HealWithSpirit.dll, Mainly Spirit: power x (48 MAG + 55 SPR) x 67 / 10000 + 15, then the roll / 256."""
    formula_specs.PARAM_VALUES.update(caster_mag=100, monster_mag=100, caster_spr=60)
    cure = _Entry(attack_type=3, spell_power=25, hit_count=1)
    vanilla = formula_specs.compute("magic_damage", 25, cure)
    assert vanilla["value"] == 25 * ((25 + 100) // 2) and "caster_spr" not in vanilla["params"]
    formula_specs.set_cronos(True)
    cronos = formula_specs.compute("magic_damage", 25, cure)
    heal = 25 * (48 * 100 + 55 * 60) * 67 // 10000 + 15
    assert cronos["value"] == heal == 1371 and set(cronos["params"]) == {"caster_mag", "caster_spr"}
    assert f"{heal * 246 // 256}–{heal * 266 // 256}" in cronos["result"]
    formula_specs.PARAM_VALUES["cronos_formula"] = 0           # the popup's switch: DamageFormulaUpdate's roll alone
    alone = formula_specs.compute("magic_damage", 25, cure)
    assert alone["value"] == heal and f"{heal * 240 // 256}–{heal * 272 // 256}" in alone["result"]
    # every place a Curative Magic can be: enemy attack, battle item, Blue Magic
    enemy = _Entry(attack_type=3, attack_power=25, hit_count=1)
    for formula in ("monster_damage", "item_damage", "ability_damage"):
        assert formula_specs.compute(formula, 25, enemy)["value"] == heal, formula
    assert "55 × SPR" in formula_specs.compute("magic_damage", 1, _Entry(attack_type=5, spell_power=1, hit_count=1))["note"]


def test_cronos_junctions_count_the_level():
    formula_specs.PARAM_VALUES.update(junction_stock=100, char_level=20)
    for cronos, count in ((False, 100), (True, 20)):
        formula_specs.set_cronos(cronos)
        assert formula_specs.compute("junction_hp", 20, None)["value"] == 20 * count
        for stat in ("str", "vit", "mag", "spr", "spd", "luck"):
            out = formula_specs.compute(f"junction_{stat}", 55, None)
            assert out["value"] == 55 * count // 100 and ("char_level" in out["params"]) == cronos, stat
        for stat in ("hit", "eva"):                            # not limited by the level
            assert formula_specs.compute(f"junction_{stat}", 55, None)["value"] == 55
    formula_specs.PARAM_VALUES.update(junction_stock=10)       # the stock when it is the lower one
    assert formula_specs.compute("junction_hp", 20, None)["value"] == 200


def test_cronos_gunblades_and_a_hit_of_255_can_miss():
    formula_specs.PARAM_VALUES.update(attacker_luck=0, hit_junction_bonus=0, target_eva=200, target_luck=0)
    squall = _Entry(attack_type=1, hit_rate=93, character_id=0, weapon_tier=0)
    zell = _Entry(attack_type=1, hit_rate=255, character_id=2, weapon_tier=0)
    assert formula_specs._weapon_attack_type(squall) == 10
    for weapon in (squall, zell):
        assert "Always hits" in formula_specs.compute("weapon_hit", weapon["hit_rate"], weapon)["result"]
    grudge = _Entry(attack_type=34, hit_rate=255)
    formula_specs.set_cronos(True)
    for weapon in (squall, zell):
        assert "chance to land" in formula_specs.compute("weapon_hit", weapon["hit_rate"], weapon)["result"]
    assert "chance to land" in formula_specs.compute("monster_hit", 255, _Entry(attack_type=1, hit_rate=255))["result"]
    # Damage_ComputePhysicalWithHitCritRoll keeps its own test of 255
    assert "Always hits" in formula_specs.compute("monster_hit", 255, grudge)["result"]
    assert attack_reads.reads(attack_reads.HIT_RATE, 10, True) and not attack_reads.reads(attack_reads.HIT_RATE, 10)
    assert not attack_reads.reads(attack_reads.CRIT, 10, True)


def test_cronos_draws_more_than_nine_and_raises_the_damage_cap():
    assert formula_specs.draw_amount(0, 100, 1, 255, 0, 32, False) == 9
    assert formula_specs.draw_amount(0, 100, 1, 255, 0, 32, True) == (54 + 32 + 255) // 5 == 68
    kamikaze = _Entry(attack_type=18, attack_power=1)
    assert "9999 cap" in formula_specs.compute("monster_damage", 1, kamikaze)["result"]
    formula_specs.set_cronos(True)
    assert "65535 cap" in formula_specs.compute("monster_damage", 1, kamikaze)["result"]


def test_the_battle_setup_gives_the_healer_its_spr(monkeypatch):
    from SolomonRing.battle_setup import BattleSetup
    stats = dict.fromkeys(("hp", "str", "vit", "mag", "spr", "spd", "eva", "luck"), 1)
    setup = BattleSetup()
    monkeypatch.setattr(setup, "character_stats", lambda: {**stats, "spr": 77, "name": "Selphie", "level": 1})
    monkeypatch.setattr(setup, "monster_stats", lambda: {**stats, "spr": 33, "name": "Bomb", "level": 1})
    assert setup.overrides("magic_damage")[0]["caster_spr"] == 77
    assert setup.overrides("monster_damage")[0]["caster_spr"] == 33


def test_the_notes_follow_the_other_cronos_options():
    """Limit break not refreshable, GF level cap, DoubleTripleImmune and the steady Draw -> Cast."""
    spell = _Entry(attack_type=2, spell_power=20, hit_count=1, status_accuracy=100)
    gf = _Entry(gf_level_modifier_1=50, gf_level_modifier_2=0)
    shown = (("crisis_hp", None, "once a turn only"), ("gf_next_exp", gf, "earns no EXP"),
             ("status_accuracy", spell, "DoubleTripleImmune"), ("magic_damage", spell, "138 / 150"))
    for cronos in (False, True):
        formula_specs.set_cronos(cronos)
        for formula, entry, words in shown:
            assert (words in formula_specs.compute(formula, 100, entry)["note"]) == cronos, formula
