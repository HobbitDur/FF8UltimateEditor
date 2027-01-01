"""Generator for kernel_section_fields.json (all 30 kernel data sections).

Fields are listed in payload order; the offset of each is computed from the
section's payload start (= nb_text_offsets * 2). Every section asserts its
computed end offset against the known sub_section_size, catching any drift.

Sources: FF8ModdingWiki 'Section Structure' tables, cross-checked against the
doomtrain KernelWorker.cs structs. Section 3 (GFs) reuses the proven
`junctionable_gf_data` offsets from kernel_bin_data.json. Section numbers are
1-based; field offsets are relative to one entry. Historical field keys stay
stable while labels follow the wiki/IDA kernel naming convention.
"""
import json
import os

_JSON_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "..", "FF8GameData", "Resources", "json")
DEST = os.path.join(_JSON_DIR, "kernel_section_fields.json")
KERNEL = os.path.join(_JSON_DIR, "kernel_bin_data.json")

sections = {}


def sec(section_id, nb_text, text_labels, groups, sub_size, entry_names=None):
    offset = nb_text * 2
    fields = []
    for gname, items in groups:
        for it in items:
            name, size, lookup = it[0], it[1], it[2]
            label = it[3] if len(it) > 3 else None
            f = {"name": name, "offset": offset, "size": size}
            if lookup:
                f["lookup"] = lookup
            if label:
                f["label"] = label
            if gname:
                f["group"] = gname
            fields.append(f)
            offset += size
    assert offset == sub_size, f"section {section_id}: end {offset:#x} != sub_size {sub_size:#x}"
    cfg = {"section_id": section_id, "fields": fields}
    if text_labels:
        cfg["text_labels"] = text_labels
    if entry_names:
        cfg["entry_names"] = entry_names
    sections[str(section_id)] = cfg


# common ---------------------------------------------------------------------
NAMEDESC = ["Name", "Description"]
COMPAT = ["quezacotl", "shiva", "ifrit", "siren", "brothers", "diablos", "carbuncle",
          "leviathan", "pandemona", "cerberus", "alexander", "doomtrain", "bahamut",
          "cactuar", "tonberry", "eden"]
COMPAT_LABELS = ["Quezacotl", "Shiva", "Ifrit", "Siren", "Brothers", "Diablos", "Carbuncle",
                 "Leviathan", "Pandemona", "Cerberus", "Alexander", "Doomtrain", "Bahamut",
                 "Cactuar", "Tonberry", "Eden"]


def status_pair_1_then_2():
    return [("status_1", 2, "status_1", "Status 1"),
            ("status_2", 4, "status_2", "Status 2")]


# 1: Battle commands ---------------------------------------------------------
# Menu flags (0x05) is a bitfield: bits 7-5 are 3 independent flags, bits 4-0 are
# the submenu id - both share the same byte, so they're two field defs at the
# same offset distinguished by "mask" (KernelEntry does read-modify-write so
# neither field clobbers the other on save).
# Byte 7 is padding on the vanilla 39 commands (shown greyed like any unused byte, and
# editable once unused fields are unlocked). FFNx's AddMoreCommand reads it for commands
# added after them: the engine has no code of its own for a new command, so it runs
# through the code of one of the ten commands whose effect comes entirely from their
# command ability data - there the same byte is "Behaves like" (0 = Mad Rush). Two field
# defs on one byte, each shown only on its own entries; both sit next to Ability data.
sections["1"] = {"section_id": 1, "text_labels": NAMEDESC, "fields": [
    {"name": "ability_data_id", "offset": 4, "size": 1, "group": "Data",
     "lookup": "command_ability_ref", "label": "Ability data ID", "row": "ability_data"},
    {"name": "unused_0x07", "offset": 7, "size": 1, "group": "Data", "row": "ability_data",
     "label": "Unused 0x07", "readonly": True, "visible_below_index": 39,
     "help": "Unused padding on the vanilla commands (always 0).\n"
             "On a command added after the vanilla 39, this byte becomes \"Execution type\"."},
    {"name": "behaves_like", "offset": 7, "size": 1, "group": "Data", "row": "execution_type",
     "lookup": "command_family", "label": "Execution type", "visible_from_index": 39,
     "help": "FFNx uses this ID for added commands. The three built-in choices are named by\n"
             "their Seq anim / initial cam anim combination; existing aliases keep their IDs.\n"
             "+ Add ID allocates a new ID for an independent DLL to implement in the game's\n"
             "command switch. Standard FFNx rejects those custom IDs: the DLL must also handle\n"
             "dispatch and loader compatibility. This editor does not provide the DLL handler."},
    {"name": "menu_bits", "offset": 5, "size": 1, "group": "Data", "mask": 0xE0,
     "lookup": "command_menu_bits", "label": "Menu flags"},
    {"name": "menu_submenu", "offset": 5, "size": 1, "group": "Data", "mask": 0x1F,
     "lookup": "command_menu_submenu", "label": "Submenu",
     "enabled_unless_bit": {"field": "menu_bits", "mask": 0x20}},
    {"name": "target_info", "offset": 6, "size": 1, "group": "Data", "lookup": "target_info"},
]}
# Battle commands (section 1) and their command ability data (section 11) may grow
# with FFNx's AddMoreCommand patch. "max_count" is the loader's own limit: command ids
# from 0xB0 up belong to the engine, and 0xFF is the "no data" value.
sections["1"]["growable"] = True
sections["1"]["max_count"] = 0xB0

# 2: Magic (built earlier - keep identical) ----------------------------------
JSTATS = ["hp", "str", "vit", "mag", "spr", "spd", "eva", "hit", "luck"]
sec(2, 2, NAMEDESC, [
    ("General", [
        ("magic_id", 2, "attack_animation", "Attack animation"),
        ("animation", 1, None, "Animation category"),
        ("attack_type", 1, "attack_type"),
        ("spell_power", 1, None, "Spell power"),
        ("status_window_flags", 1, "status_window_flags", "Status window"),
        ("target_info", 1, "target_info"),
        ("attack_flags", 1, "attack_flags"),
        ("draw_resist", 1, None, "Draw resist"),
        ("hit_count", 1, None, "Hit count"),
        ("element", 1, "element"),
        ("unknown_0x0f", 1, None, "Unknown 0x0F"),
        ("status_2", 4, "status_2", "Status 2"),
        ("status_1", 2, "status_1", "Status 1"),
        ("status_accuracy", 1, None, "Status attack accuracy"),
    ]),
    ("Junction (stats)", [(f"j_{s}", 1, None, f"J-{s.upper()}") for s in JSTATS] + [
        ("j_elem_attack", 1, "element", "J-Elem attack"),
        ("j_elem_attack_value", 1, None, "J-Elem attack value"),
        ("j_elem_defense", 1, "element", "J-Elem defense"),
        ("j_elem_defense_value", 1, None, "J-Elem defense value"),
        ("j_status_attack_value", 1, None, "J-Status attack value"),
        ("j_status_defense_value", 1, None, "J-Status defense value"),
        ("j_status_attack", 2, "j_status", "J-Status attack"),
        ("j_status_defend", 2, "j_status", "J-Status defend"),
    ]),
    ("GF Compatibility", [(f"compat_{c}", 1, None, COMPAT_LABELS[i]) for i, c in enumerate(COMPAT)]),
    ("Misc", [("unknown_0x3a", 2, None, "Unknown 0x3A")]),
], sub_size=60)
# Magic is the one section KernelManager treats as variable-length (kernel_bin_data.json
# "growable": true) - the "Add Magic" button in the tab appends new entries. Flag it here
# so KernelSectionTab knows to show that button.
sections["2"]["growable"] = True
# Ids 64-79 are hard-reserved for GFs by the exe's own classification logic (every magic-
# id consumer does `cmp id, 0x40` and routes id>=64 to GF handling) - real magic data can
# never live there, so the tab hides them from the entry list entirely rather than just
# labelling them (matches kernel_bin_data.json's gf_reserved_start/gf_reserved_count).
sections["2"]["hidden_id_start"] = 64
sections["2"]["hidden_id_count"] = 32   # reserve ids 64-95 for GFs (16 used + 16 future); extended magic starts at 96

# 3: Junctionable GFs (reuse proven offsets from junctionable_gf_data) --------
gf_general = [
    ("attack_animation", 2, "attack_animation", "Attack animation"),
    ("attack_type", 1, "attack_type"),
    ("gf_power", 1, None, "GF power"),
    ("status_window_flags", 1, "status_window_flags", "Status window"),
    ("target_info", 1, "target_info"),
    ("attack_flags", 1, "attack_flags"),
    ("target_animation", 1, None, "Target hit animation"),
    ("hit_count", 1, None, "Hit count"),
    ("element", 1, "element"),
    ("status_1", 2, "status_1", "Status 1"),
    ("status_2", 4, "status_2", "Status 2"),
    ("gf_hp_modifier_1", 1, None, "GF HP modifier 1"),
    ("gf_hp_modifier_2", 1, None, "GF HP modifier 2"),
    ("gf_hp_modifier_3", 1, None, "GF HP modifier 3"),
    ("gf_level_modifier_1", 1, None, "GF level modifier 1"),
    ("gf_level_modifier_2", 1, None, "GF level modifier 2"),
    ("status_attack_enabler", 1, None, "Status attack accuracy"),
    ("power_mod", 1, None, "Power mod"),
    ("level_mod", 1, None, "Level mod"),
]
# explicit offsets for the general block (non-contiguous: modifiers/tail)
gf_offsets = {
    "attack_animation": 0x04, "attack_type": 0x06, "gf_power": 0x07, "status_window_flags": 0x08,
    "target_info": 0x09,
    "attack_flags": 0x0A, "target_animation": 0x0B, "hit_count": 0x0C, "element": 0x0D,
    "status_1": 0x0E, "status_2": 0x10, "gf_hp_modifier_1": 0x14, "gf_hp_modifier_2": 0x15,
    "gf_hp_modifier_3": 0x16, "gf_level_modifier_1": 0x18, "gf_level_modifier_2": 0x19,
    "status_attack_enabler": 0x1A, "power_mod": 0x82, "level_mod": 0x83,
}
gf_fields = []
for it in gf_general:
    name, size, lookup = it[0], it[1], it[2]
    label = it[3] if len(it) > 3 else None
    f = {"name": name, "offset": gf_offsets[name], "size": size, "group": "General"}
    if lookup:
        f["lookup"] = lookup
    if label:
        f["label"] = label
    gf_fields.append(f)
# The two bytes the GF struct pads with. Confirmed dead in IDA: 0 xrefs to
# FF8KernelJunctionableGF.padding1 (0x17) and .padding2 (0x6F).
gf_fields.append({"name": "unknown_0x17", "offset": 0x17, "size": 1, "group": "General",
                  "label": "Padding", "readonly": True,
                  "help": "Unused padding - no code references this byte (IDA: 0 xrefs to "
                          "FF8KernelJunctionableGF.padding1). Always 0x00 in vanilla."})
gf_fields.append({"name": "unknown_0x6f", "offset": 0x6F, "size": 1, "group": "Abilities",
                  "label": "Padding", "readonly": True,
                  "help": "Unused padding - no code references this byte (IDA: 0 xrefs to "
                          "FF8KernelJunctionableGF.padding2). Sits between the 21-entry ability "
                          "array (ends 0x6E) and the GF compatibility block (starts 0x70)."})
for i in range(1, 22):
    base = 0x1B + 4 * (i - 1)
    row = f"ability{i}"
    # BuildGFAbilityList (0x4ACB70) is the decisive reader: it walks these 21 slots
    # to build the Junction menu's "learnable abilities" list. Byte+3 is used
    # directly as the ability id (indexed into a 128-slot seen-flags buffer sized
    # for the ability list) - that is the REAL ability, not byte+2 (which is always
    # 0xFF in vanilla and reads as raw garbage in a plain "ability" picker).
    # dynamic_lookup: the ability list is rebuilt from the loaded kernel.bin (names as the
    # file spells them, and any ability a mod added), and adding or removing one renumbers
    # every ability behind it - so these combos have to be repopulated, not just relabelled.
    # "gf_learn": the G-Forces tab shows each slot as one row of its learn panel (ability +
    # what unlocks it, beside the learn tree) instead of three loose fields - gf_learn_panel.py.
    gf_fields.append({"name": f"ability{i}", "offset": base + 3, "size": 1,
                      "lookup": "junctionable_ability", "dynamic_lookup": True,
                      "label": f"Ability {i}", "group": "Abilities", "row": row,
                      "gf_learn": {"slot": i - 1, "role": "ability"}})
    # Byte+0: unused, except slot 1's, which is the summon's status accuracy (the
    # sid == 3 pass below moves that one to the General group's "Summon status" box).
    gf_fields.append({"name": f"ability{i}_unlocker", "offset": base, "size": 1,
                      "label": "Unlocker", "group": "Abilities", "row": row})
    gf_fields.append({"name": f"ability{i}_level_or_prereq", "offset": base + 1, "size": 1,
                      "label": "Level/prereq", "group": "Abilities", "row": row,
                      "gf_learn": {"slot": i - 1, "role": "unlock"},
                      "help": "What this ability needs to unlock (read by BuildGFAbilityList, "
                              "the Junction-menu ability list builder):\n"
                              "0-100 = minimum GF level (0 means no level requirement).\n"
                              "101-121 = instead of a level, ability slot (value-101) on this "
                              "same GF must already be fully learned first - i.e. \"finish "
                              "that ability before this one becomes available\" (a same-GF "
                              "unlock chain, e.g. SumMag+20% requires SumMag+10% first)."})
    gf_fields.append({"name": f"ability{i}_alt_prereq", "offset": base + 2, "size": 1,
                      "label": "Excluded slot", "group": "Abilities", "row": row,
                      "gf_learn": {"slot": i - 1, "role": "hidden"},
                      "help": "Only checked for a prerequisite unlock (Level/prereq 101-121). "
                              "Points at another ability slot (0-20) on this same GF: this "
                              "ability is no longer offered after that slot's ability is "
                              "fully learned. 0xFF = no excluded slot (the normal case).\n"
                              "Always 0xFF in the vanilla kernel - a working feature the engine "
                              "supports (BuildGFAbilityList) but the shipped data never turns "
                              "on. (This is the byte that used to display as raw 0xFF for "
                              "every ability before the fields were remapped - it was never "
                              "the ability id.)"})
# GF Boost timing @0x80-0x81: first safe-phase duration, then total input-window
# duration; each byte is multiplied by 15 ticks (pre_computeGFBoost).
gf_fields.append({"name": "boost_param_1", "offset": 0x80, "size": 1, "group": "General",
                  "label": "Boost phase 1 length (x15)",
                  "help": "Initial length (x15 = ticks) of the FIRST 'safe' Boost phase\n"
                          "where pressing Square raises Boost.\n"
                          "NOT a min/max value - the Boost figure itself runs 75..250\n"
                          "(100 if untouched).\n"
                          "Later phases are re-rolled to 15*(1..3 + 1..3).\n"
                          "(pre_computeGFBoost / computeGFBoost)"})
gf_fields.append({"name": "boost_param_2", "offset": 0x81, "size": 1, "group": "General",
                  "label": "Boost total window (x15)",
                  "help": "Initial length (x15 = ticks) of the overall Boost input window\n"
                          "(word_209CEF4), counted down while you mash.\n"
                          "NOT a min/max value.\n"
                          "(pre_computeGFBoost / computeGFBoost)"})
# IDA FF8KernelJunctionableGF: padding at 0x6F, compatibility block starts at 0x70
# (the old junctionable_gf_data json was off by one, leaving 0x7F unmapped).
for i, c in enumerate(COMPAT):
    gf_fields.append({"name": f"compat_{c}", "offset": 0x70 + i, "size": 1,
                      "label": COMPAT_LABELS[i], "group": "GF Compatibility",
                      "help": (f"When THIS GF is summoned in battle, how much the casting "
                               f"character's compatibility with {COMPAT_LABELS[i]} changes.\n"
                               f"100 = no change; >100 raises it, <100 lowers it "
                               f"(delta = value - 100).\n"
                               f"The stored total is clamped to 1000-6000; higher compatibility "
                               f"fills that GF's summon (Boost) gauge faster, so it appears sooner.\n"
                               f"Player characters only. (BattleAction_ExecuteCommand)")})
sections["3"] = {"section_id": 3, "text_labels": NAMEDESC, "fields": gf_fields}

# 4: Enemy attacks -----------------------------------------------------------
sec(4, 1, ["Name"], [("Data", [
    ("magic_id", 2, "attack_animation", "Attack animation"),
    ("camera_change", 1, None, "Camera"),
    ("animation", 1, None, "Target hit animation"),
    ("attack_type", 1, "attack_type"),
    ("attack_power", 1, None, "Attack power"),
    ("attack_flags", 1, "attack_flags"),
    ("hit_count_and_name_flag", 1, None, "Hit count / name flag"),
    ("element", 1, "element"),
    ("crit_bonus", 1, None, "Attack crit bonus"),
    ("status_attack_enabler", 1, None, "Status attack accuracy"),
    ("hit_rate", 1, None, "Hit rate"),
    ("status_1", 2, "status_1", "Status 1"),
    ("status_2", 4, "status_2", "Status 2"),
])], sub_size=20)
# Enemy attacks may grow with FFNx's AddMoreEnemyAttack patch: a monster's ability list
# stores the attack id on 16 bits, and the loader takes up to 0x8000 attacks.
sections["4"]["growable"] = True
sections["4"]["max_count"] = 0x8000

# 5: Weapons -----------------------------------------------------------------
sec(5, 1, ["Name"], [("Data", [
    ("renzokuken_finishers", 1, "renzokuken_finisher", "Renzokuken finishers"),
    ("unknown_0x03", 1, None, "Unknown 0x03"),
    ("character_id", 1, "weapon_character", "Character"),
    ("attack_type", 1, "attack_type"),
    ("attack_power", 1, None, "Attack power"),
    ("hit_rate", 1, None, "Hit rate"),
    ("str_bonus", 1, None, "STR bonus"),
    ("weapon_tier", 1, None, "Weapon tier"),
    ("crit_bonus", 1, None, "Crit bonus"),
    ("melee", 1, None, "Melee weapon"),
])], sub_size=12)

# 6: Renzokuken finishers ----------------------------------------------------
sec(6, 2, NAMEDESC, [("Data", [
    ("magic_id", 2, "attack_animation", "Attack animation"),
    ("attack_type", 1, "attack_type"),
    ("unknown_0x07", 1, None, "Unknown 0x07"),
    ("attack_power", 1, None, "Attack power"),
    ("target_animation", 1, None, "Target hit animation"),
    ("target_info", 1, "target_info"),
    ("attack_flags", 1, "attack_flags"),
    ("hit_count", 1, None, "Hit count"),
    ("element", 1, "element", "Element attack"),
    ("element_percent", 1, None, "Element attack %"),
    ("status_attack_enabler", 1, None, "Status attack accuracy"),
    ("unknown_0x10", 2, None, "Unknown 0x10"),
    ("status_1", 2, "status_1", "Status 1"),
    ("status_2", 4, "status_2", "Status 2"),
])], sub_size=24)

# 7: Characters --------------------------------------------------------------
char_stats = []
for st in ["hp", "str", "vit", "mag", "spr", "spd", "luck"]:
    for k in range(1, 5):
        char_stats.append((f"{st}_{k}", 1, None, f"c{k}"))
sec(7, 1, ["Name"], [
    ("General", [
        ("crisis_level_hp_mult", 1, None, "Crisis level HP multiplier"),
        ("gender", 1, "gender"),
        ("limit_break_id", 1, None, "Limit break ID"),
        ("limit_break_param", 1, None, "Limit break param"),
        ("exp_linear", 1, None, "c1"),
        ("exp_quadratic", 1, None, "c2"),
    ]),
    ("Stat coefficients", char_stats),
], sub_size=36,
    entry_names=["Squall", "Zell", "Irvine", "Quistis", "Rinoa", "Selphie",
                 "Seifer", "Edea", "Laguna", "Kiros", "Ward"])

# 8: Battle items ------------------------------------------------------------
sec(8, 2, NAMEDESC, [("Data", [
    ("magic_id", 2, "attack_animation", "Attack animation"),
    ("attack_type", 1, "attack_type"),
    ("attack_power", 1, None, "Attack power"),
    ("battle_flag", 1, "battle_item_category", "Category (unused)"),
    ("target_info", 1, "target_info"),
    ("attack_flags", 1, "attack_flags"),
    ("target_animation", 1, None, "Target hit animation"),
    ("padding_0x0c", 1, None, "Padding"),
    ("status_attack_enabler", 1, None, "Status attack accuracy"),
    ("status_1", 2, "status_1", "Status 1"),
    ("status_2", 4, "status_2", "Status 2"),
    ("hit_rate", 1, None, "Hit rate"),
    ("random_select_flag", 1, None, "Random-select flag"),
    ("hit_count", 1, None, "Hit count"),
    ("element", 1, "element"),
])], sub_size=24)

# 9: Non-battle item name/description offsets --------------------------------
sec(9, 2, NAMEDESC, [], sub_size=4)

# Both item sections may grow with FFNx's AddMoreItems patch (FF8GameData/itemids.py): the
# names gain ids 199-255, the battle records ids 199-254. An item id is a position, used by
# every inventory, shop, drop and script, so only the last item may go ("remove_last_only").
# "first_entry_id" / "appended_first_id" label each entry with its item id: section 9 row 0 is
# item 33, and section 8's added records jump to 199 after the original 33. Every added item
# (up to 254) has a battle record; one whose data is all zero is a placeholder - that item has
# no battle use - shown greyed until "Usable in battle" is switched on ("placeholder_from_index").
sections["8"]["growable"] = True
sections["8"]["max_count"] = 89
sections["8"]["vanilla_count"] = 33
sections["8"]["appended_first_id"] = 199
sections["8"]["placeholder_from_index"] = 33
sections["8"]["remove_last_only"] = True
sections["9"]["growable"] = True
sections["9"]["max_count"] = 223
sections["9"]["first_entry_id"] = 33
sections["9"]["remove_last_only"] = True

# 10: Non-junctionable GF attacks --------------------------------------------
sec(10, 1, ["Name"], [("Data", [
    ("attack_animation", 2, "attack_animation", "Attack animation"),
    ("attack_type", 1, "attack_type"),
    ("gf_power", 1, None, "GF power"),
    ("status_attack_enabler", 1, None, "Status attack accuracy"),
    ("target_info", 1, "target_info"),
    ("attack_flags", 1, "attack_flags"),
    ("target_hit_animation", 1, None, "Target hit animation"),
    ("hit_count", 1, None, "Hit count"),
    ("element", 1, "element"),
    ("status_group_1", 1, "nonjgf_status_1", "Status 2 low byte (Sleep..Reflect)"),
    ("status_group_2", 1, "nonjgf_status_2", "Status 2 byte 1 (Aura..Drain)"),
    ("status_group_3", 1, "nonjgf_status_3", "Status 2 byte 2 (Eject..Back attack)"),
    ("status_group_4", 1, "nonjgf_status_4", "Status 2 byte 3 (Vit0..Summon GF)"),
    ("status_group_5", 1, "nonjgf_status_5", "Status 1 low byte (Death..Zombie)"),
    ("unknown_0x11", 1, None, "Unknown 0x11"),
    ("power_mod", 1, None, "Power mod"),
    ("level_mod", 1, None, "Level mod"),
])], sub_size=20)

# 11: Command ability data (in battle) ---------------------------------------
sec(11, 0, [], [("Data", [
    ("magic_id", 2, "attack_animation", "Attack animation"),
    ("unknown_0x02", 1, None, "Padding"),
    ("animation", 1, None, "Target hit animation"),
    ("attack_type", 1, "attack_type"),
    ("attack_power", 1, None, "Attack power"),
    ("attack_flags", 1, "attack_flags"),
    ("hit_count", 1, None, "Hit count"),
    ("element", 1, "element"),
    ("status_attack_enabler", 1, None, "Status attack accuracy"),
    ("status_1", 2, "status_1", "Status 1"),
    ("status_2", 4, "status_2", "Status 2"),
])], sub_size=16)
sections["11"]["growable"] = True
sections["11"]["max_count"] = 0xFF

# 12: Junction abilities -----------------------------------------------------
sec(12, 2, NAMEDESC, [("Data", [
    ("ap", 1, None, "AP to learn"),
    ("junction_flag", 3, "junction_ability_flags", "Junction ability flag"),
])], sub_size=8)

# 13: Command abilities (GF) -------------------------------------------------
sec(13, 2, NAMEDESC, [("Data", [
    ("ap", 1, None, "AP to learn"),
    ("battle_command_index", 1, "battle_command", "Battle command"),
    ("unknown_0x06", 2, None, "Unknown / Unused"),
])], sub_size=8)

# 14: Stat percentage increasing abilities -----------------------------------
sec(14, 2, NAMEDESC, [("Data", [
    ("ap", 1, None, "AP to learn"),
    ("chara_stat_to_increase", 1, "chara_stat_index", "Stat to increase"),
    ("increase_value", 1, None, "Increase value"),
    ("unknown_0x07", 1, None, "Unknown / Unused"),
])], sub_size=8)

# 15: Character abilities -----------------------------------------------------
sec(15, 2, NAMEDESC, [("Data", [
    ("ap", 1, None, "AP to learn"),
    ("chara_flag", 3, "character_ability_flags", "Character ability flag"),
])], sub_size=8)

# 16: Party abilities ---------------------------------------------------------
sec(16, 2, NAMEDESC, [("Data", [
    ("ap", 1, None, "AP to learn"),
    ("party_flag", 1, "party_ability_flags", "Party ability flag"),
    ("unused_0x06", 2, None, "Unused"),
])], sub_size=8)

# 17: GF abilities ------------------------------------------------------------
sec(17, 2, NAMEDESC, [("Data", [
    ("ap", 1, None, "AP to learn"),
    ("enable_boost", 1, None, "Enable boost"),
    ("stat_to_increase", 1, "gf_ability_stat", "Stat to increase"),
    ("increase_value", 1, None, "Increase value"),
])], sub_size=8)

# 18: Menu abilities ----------------------------------------------------------
sec(18, 2, NAMEDESC, [("Data", [
    ("ap", 1, None, "AP to learn"),
    ("menu_index", 1, "refine_table", "Refine table"),
    ("start_offset", 1, None, "Start offset"),
    ("end_offset", 1, None, "End offset"),
])], sub_size=8)

# Sections 12-18 are ONE ability id space to the engine: seven 8-byte entry
# arrays laid out back to back, which getAbilityName() and friends index as a
# single array, so an entry added to one renumbers every group behind it.
# FFNx's AddMoreAbility patch rewrites those group boundaries from the file's
# own section sizes, which makes all seven growable - the shared budget is
# kernel_bin_data.json's "ability_id_max" (255: ids are bytes and 255 means
# "no ability"; FFNx saves learned ids 128+ in its own save block). "ability_pool" marks the tabs that share it, so the tab
# can show what is left next to its Add button.
for _ability_section in range(12, 19):
    sections[str(_ability_section)]["growable"] = True
    sections[str(_ability_section)]["ability_pool"] = True

# 19: Temporary character limit breaks ---------------------------------------
sec(19, 2, NAMEDESC, [("Data", [
    ("magic_id", 2, "attack_animation", "Attack animation"),
    ("attack_type", 1, "attack_type"),
    ("attack_power", 1, None, "Attack power"),
    ("target_animation", 1, None, "Target hit animation"),
    ("status_window_flags", 1, "status_window_flags", "Status window"),
    ("target_info", 1, "target_info"),
    ("attack_flags", 1, "attack_flags"),
    ("hit_count", 1, None, "Hit count"),
    ("element", 1, "element", "Element attack"),
    ("element_percent", 1, None, "Element attack %"),
    ("status_attack_enabler", 1, None, "Status attack accuracy"),
    ("status_1", 2, "status_1", "Status 1"),
    ("unknown_0x12", 2, None, "Unknown 0x12"),
    ("status_2", 4, "status_2", "Status 2"),
])], sub_size=24)

# 20: Blue magic (Quistis) ----------------------------------------------------
sec(20, 2, NAMEDESC, [("Data", [
    ("attack_animation", 2, "attack_animation", "Attack animation"),
    ("target_animation", 1, None, "Target hit animation"),
    ("attack_type", 1, "attack_type"),
    ("status_window_flags", 1, "status_window_flags", "Status window"),
    ("target_info", 1, "target_info"),
    ("attack_flags", 1, "attack_flags"),
    ("hit_count", 1, None, "Hit count"),
    ("element", 1, "element"),
    ("status_attack", 1, None, "Status attack accuracy"),
    ("crit_bonus", 1, None, "Crit bonus"),
    ("unknown_0x0f", 1, None, "Unknown 0x0F"),
])], sub_size=16)

# 21: Blue magic params (16 moves x 4 crisis levels) -------------------------
BLUE_MAGIC_MOVES = ["Laser Eye", "Ultra Waves", "Electrocute", "LV?Death", "Degenerator",
                    "Aqua Breath", "Micro Missiles", "Acid", "Gatling Gun", "Fire Breath",
                    "Bad Breath", "White Wind", "Homing Laser", "Mighty Guard", "Ray-Bomb",
                    "Shockwave Pulsar"]
BLUE_MAGIC_ENTRY_NAMES = [f"{m} CL{cl}" for m in BLUE_MAGIC_MOVES for cl in range(1, 5)]
sec(21, 0, [], [("Data", [
    ("status_2", 4, "status_2", "Status 2"),
    ("status_1", 2, "status_1", "Status 1"),
    ("attack_power", 1, None, "Attack power"),
    ("hit_rate", 1, None, "Hit rate"),
])], sub_size=8, entry_names=BLUE_MAGIC_ENTRY_NAMES)

# 22: Shot (Irvine) ----------------------------------------------------------
sec(22, 2, NAMEDESC, [("Data", [
    ("magic_id", 2, "attack_animation", "Attack animation"),
    ("attack_type", 1, "attack_type"),
    ("attack_power", 1, None, "Attack power"),
    ("target_animation", 1, None, "Target hit animation"),
    ("status_window_flags", 1, "status_window_flags", "Status window"),
    ("target_info", 1, "target_info"),
    ("attack_flags", 1, "attack_flags"),
    ("hit_count", 1, None, "Hit count"),
    ("element", 1, "element", "Element attack"),
    ("element_percent", 1, None, "Element attack %"),
    ("status_attack_enabler", 1, None, "Status attack accuracy"),
    ("status_1", 2, "status_1", "Status 1"),
    ("used_item_index", 1, "item", "Used item"),
    ("crit_increase", 1, None, "Crit increase"),
    ("status_2", 4, "status_2", "Status 2"),
])], sub_size=24)

# 23: Duel (Zell) ------------------------------------------------------------
sec(23, 2, NAMEDESC, [("Data", [
    ("magic_id", 2, "attack_animation", "Attack animation"),
    ("attack_type", 1, "attack_type"),
    ("attack_power", 1, None, "Attack power"),
    ("target_animation", 1, None, "Target hit animation"),
    ("unknown_0x09", 1, None, "Unknown 0x09"),
    ("target_info", 1, "target_info"),
    ("attack_flags", 1, "attack_flags"),
    ("hit_count", 1, None, "Hit count"),
    ("element", 1, "element", "Element attack"),
    ("element_percent", 1, None, "Element attack %"),
    ("status_attack_enabler", 1, None, "Status attack accuracy"),
    ("button_1", 2, "duel_button", "Sequence button 1"),
    ("button_2", 2, "duel_button", "Sequence button 2"),
    ("button_3", 2, "duel_button", "Sequence button 3"),
    ("button_4", 2, "duel_button", "Sequence button 4"),
    ("button_5", 2, "duel_button", "Sequence button 5"),
    ("status_1", 2, "status_1", "Status 1"),
    ("status_2", 4, "status_2", "Status 2"),
])], sub_size=32)

# 24: Duel params (25 sequence entries x [start, next1, next2, next3]) --------
# Built with explicit "row" so each sequence entry is one line of 4 spinboxes.
duel_fields = []
for g in range(25):
    base = g * 4
    row = f"duel_seq_{g}"
    duel_fields.append({"name": f"start_move_{g}", "offset": base, "size": 1,
                        "label": f"Seq {g}: start", "group": "Duel move graph", "row": row})
    for j in (1, 2, 3):
        duel_fields.append({"name": f"next_seq_{g}_{j}", "offset": base + j, "size": 1,
                            "label": f"→ next {j}", "group": "Duel move graph", "row": row})
sections["24"] = {"section_id": 24, "fields": duel_fields, "entry_names": ["Duel move graph"]}

# 25: Rinoa limit breaks part 1 ----------------------------------------------
sec(25, 2, NAMEDESC, [("Data", [
    ("status_window_flags", 1, "status_window_flags", "Status window"),
    ("target", 1, "target_info", "Target"),
    ("ability_data_id", 1, None, "Ability data ID"),
    ("unknown_0x07", 1, None, "Unknown / Unused"),
])], sub_size=8)

# 26: Rinoa limit breaks part 2 (name only) ----------------------------------
sec(26, 1, ["Name"], [("Data", [
    ("magic_id", 2, "attack_animation", "Attack animation"),
    ("attack_type", 1, "attack_type"),
    ("attack_power", 1, None, "Attack power"),
    ("target_animation", 1, None, "Target hit animation"),
    ("unknown_0x07", 1, None, "Unknown 0x07"),
    ("target_info", 1, "target_info"),
    ("attack_flags", 1, "attack_flags"),
    ("hit_count", 1, None, "Hit count"),
    ("element", 1, "element", "Element attack"),
    ("element_percent", 1, None, "Element attack %"),
    ("status_attack_enabler", 1, None, "Status attack accuracy"),
    ("status_1", 2, "status_1", "Status 1"),
    ("status_2", 4, "status_2", "Status 2"),
])], sub_size=20)

# 27: Slot array -------------------------------------------------------------
# One 60-byte table (was 60 x 1-byte subsections). Each byte is the slot-set id
# used for that roll position: 5 rows of 12 columns (slot_array_panel.py draws them).
# Cronos's SlotColumns.hext reads the same 12 bytes a row as 18 columns, two in each byte.
slot_fields = []
for i in range(60):
    f = {"name": f"slot_{i}", "offset": i, "size": 1,
         "label": f"Row {i // 12}, column {i % 12}", "group": "Slot sets by row and column",
         "lookup": "slot_set_summary", "dynamic_lookup": True,
         "help": "Slot-set id (0-15) - index into the Selphie limit-break sets (section 28) "
                 "selected for this row and column. The dropdown is built live from whatever "
                 "kernel.bin is currently loaded, listing each set's actual 8 spells (a static "
                 "list can't work here - a different file could have different spells in each "
                 "set). Use the button above to jump to Slot Sets and edit a set's contents."}
    f["hidden_with_cronos"] = True
    if i == 0:
        f["jump_to_section"] = (28, "Slot Sets")
    slot_fields.append(f)
for row in range(5):
    for column in range(18):
        high = column % 2 == 0
        slot_fields.append({
            "name": f"slot_r{row}_c{column}", "offset": 12 * row + column // 2, "size": 1,
            "mask": 0xF0 if high else 0x0F, "shift": 4 if high else 0,
            "label": f"Row {row}, column {column}", "group": "Slot sets by row and column",
            "lookup": "slot_set_summary", "dynamic_lookup": True, "cronos_only": True,
            "vanilla_field": f"slot_{12 * row + column}" if column < 12 else "",
            "help": "Cronos (SlotColumns.hext): slot-set id (0-15) of this row and column, in the "
                    f"{'high' if high else 'low'} half of the byte."})
sections["27"] = {"section_id": 27, "fields": slot_fields}

# 28: Selphie limit break sets (8 magic/count pairs) -------------------------
# Exception to the usual spins-then-combos layout: each magic's Id/Count belong
# together, so they share a "row" and render as one line (magic combo + count spin).
slot_set_items = []
for i in range(1, 9):
    slot_set_items.append((f"magic_{i}", 1, "magic", f"Magic {i}"))
    slot_set_items.append((f"magic_{i}_count", 1, None, f"Magic {i} count"))
sec(28, 0, [], [("Data", slot_set_items)], sub_size=16)
for f in sections["28"]["fields"]:
    if f["name"].startswith("magic_"):
        idx = f["name"].split("_")[1]
        f["row"] = f"slot_{idx}"
    # Real cross-reference to the Magic section's own (possibly modded, possibly grown)
    # entries - not the static vanilla list - so a newly-added spell shows up here too.
    if f.get("lookup") == "magic":
        f["dynamic_lookup"] = True

# 29: Devour (description only) ----------------------------------------------
sec(29, 1, ["Description"], [("Data", [
    ("heal_dmg", 1, "heal_dmg", "Damage or heal"),
    ("hp_quantity", 1, None, "HP heal/dmg quantity (sixteenths of max HP)"),
    ("status_2", 4, "status_2", "Status 2"),
    ("status_1", 2, "status_1", "Status 1"),
    ("raised_stat", 1, "devour_raised_stat", "Raised stat"),
    ("raised_stat_hp", 1, None, "Raised stat HP quantity"),
])], sub_size=12)

# 30: Misc (single 60-byte block) --------------------------------------------
TIMERS = ["Sleep", "Haste", "Slow", "Stop", "Regen", "Protect", "Shell", "Reflect",
          "Aura", "Curse", "Doom", "Invincible", "Petrifying", "Float"]
LIMIT_EFFECTS = ["Death", "Poison", "Petrify", "Darkness", "Silence", "Berserk", "Zombie",
                 "Unused (Status-1 bit 7)", "Sleep", "Haste", "Slow", "Stop", "Regen", "Protect",
                 "Shell", "Reflect", "Aura", "Curse", "Doom", "Invincible", "Petrifying",
                 "Float", "Confusion", "Drain", "Eject", "Double", "Triple", "Defend",
                 "Immune Physical attack", "Immune Magic attack", "Charged", "Back Attack"]
misc_timers = [(f"timer_{t.lower()}", 1, None, f"{t} timer") for t in TIMERS]
misc_timers += [("atb_speed_multiplier", 1, None, "ATB speed multiplier"),
                ("dead_timer", 1, None, "Gilgamesh/Angelo\nsummon interval")]
_LIMIT_EFFECT_HELP = (
    "How much having this status active contributes to a character's crisis/Limit-Break "
    "gauge, read by Battle_ComputeCrisisLevelAndLimitFlag. Every one of a character's "
    "active statuses (from both Status 1 and Status 2) adds its byte here into one running "
    "total each frame:\n"
    "crisis = (10*(statusSum + 4*(5*deadAllies + 40)) - 10*crisisLevelHPMultiplier*curHP/"
    "maxHP) / (rand(0..255)+160) - 4, clamped 0-4.\n"
    "Higher values push the crisis level (and so Limit Break availability) up faster; 0 "
    "means that status doesn't affect it at all. Death/Poison/etc. push it up because "
    "you're worse off; there's no term that lowers it.")
misc_limits = [(f"limit_{n.lower().replace(' ', '_')}_{i}", 1, None, f"{n} limit effect")
               for i, n in enumerate(LIMIT_EFFECTS)]
misc_duel = []
for cl in range(1, 5):
    misc_duel.append((f"duel_timer_cl{cl}", 1, None, f"Duel duration CL{cl}"))
    misc_duel.append((f"duel_start_seq_cl{cl}", 1, None, f"Duel initial sequence CL{cl}"))
misc_shot = [(f"shot_timer_cl{cl}", 1, None, f"Shot duration CL{cl}") for cl in range(1, 5)]
sec(30, 0, [], [
    ("Status timers", misc_timers),
    ("Status limit effects", misc_limits),
    ("Duel timers", misc_duel),
    ("Shot timers", misc_shot),
], sub_size=60, entry_names=["Misc"])

# 31: Misc text pointers (128 text entries) ----------------------------------
sec(31, 1, ["Text"], [], sub_size=2)


# ---- entry_names pulled from existing json ---------------------------------
kd = json.load(open(KERNEL, encoding="utf-8"))
JSON_DIR = os.path.dirname(KERNEL)
# command ability data (section 11) names + GF names for the G-Forces list
try:
    gforce = json.load(open(os.path.join(JSON_DIR, "gforce.json"), encoding="utf-8"))
    sections["11"]["entry_names"] = [c["Ability"] for c in gforce["command_abilities_data"]]
    # Section 3's text is the GF *attack* name; show the GF name in the list instead.
    sections["3"]["entry_names"] = [g["name"] for g in gforce["gforce"]]
    sections["3"]["entry_name_primary"] = True
except Exception as e:
    print("warn:", e)
# enemy attacks (section 4): the 384 entries are the enemy abilities; use their
# canonical names as a fallback for entries whose kernel text name is blank.
try:
    enemy_abilities = json.load(open(os.path.join(JSON_DIR, "enemy_abilities.json"), encoding="utf-8"))
    sections["4"]["entry_names"] = [a["name"] for a in enemy_abilities["abilities"]]
except Exception as e:
    print("warn:", e)

# ---- help text (hover) applied by field name across all sections ----------
_TARGET_SCOPE_HELP = (
    "How many units the action reaches (bits 4-5, target_info & 0x30) - one unit, the whole "
    "side, or everything. Distinct from 'Cursor sides', which is about where the cursor "
    "may go, not how many it hits; and unlike that field this one IS read by the AI. Like "
    "it, though, it is a 2-bit value never read as separate flags - getTargetMaskFromInfo, "
    "getMagicTargetMask, sub_483D20, sub_483D60 and Battle_PickRandomActionConfusedBerserk all "
    "switch on (target_info & 0x30), and sub_4AB190 / sub_4AA1D0 on (target_info >> 4) & 3:\n"
    "  0x00  every unit of the side the Enemy flag names (getTargetMaskAllChara / ...AllEnemy).\n"
    "  0x10  ONE unit of that side, picked at random on the auto-resolve path\n"
    "        (getRandomTargetCharaMask / ...MonsterMask); the cursor's single target for a player.\n"
    "  0x20  getMaskEveryone() - all EIGHT slots, i.e. both sides at once, NOT one side. The old\n"
    "        'Everyone on one side' name was wrong. BUT IT DOES NOT WORK: see below.\n"
    "  0x30  falls through every branch and returns the raw 0x30 - no meaningful target.\n"
    "Vanilla uses only 0x00 (74 entries) and 0x10 (135). Nothing ships with 0x20 or 0x30.\n"
    "0x20 works for an ENEMY attack but NOT for a player command. At damage time "
    "processMultiHitAttackExecution routes any mask carrying 0x8000 through "
    "expandTargetMaskToValidSide (0x48EE50), which throws away the slot bits and re-derives "
    "one side: == 0xFF -> everyone, <= 0x07 -> the party, anything else -> the monsters. "
    "That 0xFF needs bit 7, and bit 7 is a PHANTOM SLOT: the engine has only 7 battle slots "
    "(0-2 party, 3-6 monsters - four monsters maximum), so both live-slot mask builders "
    "produce at most 0x7F.\n"
    "  Enemy / auto-resolved actions: getMaskEveryone returns the hardcoded constant 0x00FF "
    "| 0x8000 - phantom bit included - so it matches == 0xFF exactly and everyone is hit.\n"
    "  Player commands: sub_4AA1D0 builds the mask from the live slot set, which can never "
    "be 0xFF, so it always falls through to monsters-only. The cursor still highlights "
    "everyone (the menu draws from the unexpanded mask), so the selection looks right and "
    "only the damage is one-sided. No data combination fixes this - not even a maximally "
    "full battlefield, since bit 7 is unreachable; it needs an exe patch at 0x48EE50."
)

_TARGET_SIDE_HELP = (
    "Whether the PLAYER'S TARGET CURSOR may cross to the other side (bits 2-3, target_info "
    "& 0x0C). This is about cursor freedom only - it does not name a side (that is the 0x40 "
    "Enemy flag) and it does not say how many units are hit (that is Target scope). It is "
    "also the one part of this byte the AI never reads: the auto-resolve decoders ignore "
    "bits 2-3 entirely, so it has no effect on monster attacks. The two bits are never read "
    "separately - every reader tests the pair - so they are one setting, not two flags:\n"
    "  0x00 / 0x08 / 0x0C  the cursor is locked to the side the 'Enemy' flag names.\n"
    "  0x04                both target name windows open and a direction press swaps sides.\n"
    "0x08 ('Single Side') has NO effect of its own: its only role is to veto 0x04, so 0x00, "
    "0x08 and 0x0C all behave identically - the three 'one side only' options exist purely "
    "so the 53 vanilla entries carrying 0x08 can be displayed and saved unchanged rather than "
    "silently rewritten to 0x00. Setup is "
    "sub_4AB190 (v10 = 3 -> both windows, consumed by sub_4AB4F0); the swap itself is "
    "sub_4AA1D0 at 0x4AA644 ('and al,0Ch / cmp al,4'), which flips the side mask between 7 "
    "(party) and 0x78 (monsters) and remembers a cursor slot per side. The AI auto-resolve "
    "decoders ignore bits 2-3 entirely. Vanilla: 0x00 on 56 entries, 0x04 on 100 (only battle "
    "commands, magic and battle items), 0x08 on 53, 0x0C on none."
)
_COMMAND_SKIP_TARGET_HELP = (
    "Target byte bit 0x80, read only on the \"Instant (no submenu)\" path: "
    "BattleMenu_ExecuteSelectedCommand checks menu bit 0x20 first, and only then tests the target "
    "byte as a SIGNED char. Ticked: no target cursor - the game picks the target itself (the first "
    "enemy when \"Opposing side\" is ticked, otherwise the acting character) and queues the "
    "command at once. Unticked: the target cursor opens.\n"
    "Without Instant the command opens its Submenu and the byte is never read: the spell, item or "
    "GF chosen there brings its own targeting. Vanilla has the bit on Magic, GF, Item, #8 (Monster "
    "Attack) and Stock, but only #8 and Stock are Instant, so it is dormant on Magic, GF and Item.")

_TARGET_INFO_HELP = (
    "Default targeting behaviour for the bits that are plain flags. Bits 2-3 and 4-5 are the "
    "separate Cursor sides and Target scope fields.\n"
    "0x01 Dead - adds the revive bit 0x4000 to an auto-resolved target mask. In the player "
    "battle menu it only takes effect when the entry also has Attack flag 0x80, which is what "
    "opens the cursor to KO'd units in the first place.\n"
    "0x02 Multi-target spread - adds mask bit 0x2000.\n"
    "0x40 Enemy - the ONLY bit that decides which side is targeted. In the player menu "
    "sub_4AB190 sets the cursor's starting side straight from it: (target_info & 0x40) ? 0x78 "
    "(monster slots) : 7 (party slots). The Cursor sides field does NOT name a side - it only "
    "says whether the player may leave the one this bit picked.\n"
    "On the AI auto-resolve path the bit is relative to WHOEVER IS ACTING, and the two "
    "decoders mirror each other: getMagicTargetMask (called only by MonsterAI) maps 0x40 -> "
    "the party, while getTargetMaskFromInfo (player commands) maps 0x40 -> the monsters. The "
    "helpers are absolute (all-chara = slots 0-2, all-enemy = slots 3-7), so the bit means "
    "'the side opposing the actor' and the same byte points at different slots for a "
    "character than for a monster. (MonsterAI_DispatchSection uses the player decoder, but "
    "only for the non-junctionable GF table - the player-side auto-summons - so that is "
    "consistent: Moogle Dance and the three Angelo support moves lack 0x40 and target the "
    "party, every attacking summon has it and targets monsters.)\n"    "0x80 Skip target selection - the command takes NO target: BattleMenu_ExecuteSelectedCommand "
    "tests the byte as a SIGNED char (`if (targetInfo >= 0)`), and when 0x80 is set it skips "
    "BattleMenu_OpenTargetSelection entirely, computes a target mask itself (first enemy slot "
    "when 0x40 Enemy is set, otherwise the acting character) and pushes the selection straight "
    "into BattleMenu_PendingSelections. The same sign test suppresses the cursor UI in "
    "sub_4A9DF0 (no cursor finger) and sub_4AA1D0 (no open animation). Vanilla sets it on five "
    "battle commands - Magic, GF, Item, nomsg(#8) and Stock - but it is only REACHED by nomsg "
    "and Stock, the two that also have menu bit 0x20 (direct targeting); Magic/GF/Item take the "
    "sub-list branch instead, so their copy of the bit is dormant. Stock is the clear case: "
    "stocking a drawn spell has no target to pick."
)

# Round 31: Hit count, confirmed end to end in IDA. computeCommandAction copies the
# byte into CURRENT_ATTACK_HIT_COUNT; processMultiHitAttackExecution (0x48E830) is its
# ONLY reader. Nothing about it is animation-specific - the old "works with meteor
# animation, not sure about others" reading was wrong.
_HIT_COUNT_HELP = (
    "How many times the attack runs. computeCommandAction copies this byte into "
    "CURRENT_ATTACK_HIT_COUNT, and processMultiHitAttackExecution (0x48E830) - its only reader - "
    "uses it for two things:\n"
    "1. It computes one target mask per hit into TARGET_MASK_FOR_EACH_HIT[]. If the resolved target "
    "mask has the spread bit 0x2000 (from Target info 0x02 'Multi-target spread'), EVERY hit re-rolls "
    "its own random target (getRandomTargetCharaMask / getRandomTargetMonsterMask); without that bit "
    "all hits reuse the same mask and land on the same target.\n"
    "2. It then runs Battle_applyDamage + computeTargetData once per hit per targeted slot, so damage, "
    "status rolls and the elemental/defence maths are all re-evaluated per hit. "
    "calculateHitDistributionPerSlot stores the per-slot tally in hit_count_to_receive for the damage "
    "numbers.\n"
    "Nothing here is animation-specific: vanilla uses it on Meteor and Meteor Stone (10 hits, spread bit "
    "set -> 10 random targets), Lion Heart (17), Terra Break (16), Wishing Star (8) and Blood Pain (6). "
    "0 means the hit loop never runs and the attack does nothing at all.")

HELP = {
    "j_elem_defense_value": "Elemental resistance this spell gives, when junctioned to Elem-Def, to every element "
                            "ticked in J-Elem defense. Applied as value x stock / 100 (100 held = full value) "
                            "on top of the neutral 800 (shown 0%); +100 = immune, above +100 = absorb (vanilla "
                            "uses up to 200: Holy, Quake, Aero). Unsigned: vanilla has no weakness. With the "
                            "Cronos NegativeElemDef DLL, a spell listed in the elemental defense table (Cronos "
                            "extension button) uses the table's per-element values instead, weaknesses included.",
    "attack_animation": "Battle effect / animation dispatched at runtime (attack-animation id).",
    "magic_id": "Battle effect / animation dispatched at runtime (attack-animation id).",
    "camera_change": (
        "Opening camera shot of this attack, taken from the attacking\n"
        "monster's own camera section (section 6 of its c0mNNN.dat),\n"
        "not from the battle stage. Only monster attacks read this\n"
        "byte; for player commands it is unused.\n"
        "\n"
        "- Set (bits 4-6) and Slot (bits 0-2): which shot.\n"
        "- Bit 0x08: not used for the shot. It only adds 8 to\n"
        "  Camera var 0.\n"
        "- Force (bit 0x80): see below.\n"
        "- No opening shot (0xFF): no shot at all, and Camera var 0\n"
        "  is -1, so the effect cameras that test it (Fire, Fira...)\n"
        "  do not play either.\n"
        "\n"
        "Camera var 0 (read only, at the bottom of the box): the\n"
        "number the attack effect's own camera may read. The byte\n"
        "without bit 0x80 when the shot plays, -1 when it does not.\n"
        "A character's shot gives 0-5, a monster's Magic 8; Fire,\n"
        "Fira and many other spell cameras frame the action like a\n"
        "monster's Magic when it is 8 or more.\n"
        "\n"
        "The shot plays when:\n"
        "- Always needed: the byte is not 0xFF, the monster has a\n"
        "  camera section, and the set exists in it.\n"
        "- Without Force, also: Random(0..192) >= Threshold[Camera\n"
        "  Movement] (bar full 0 = always ... bar empty 256 = never),\n"
        "  and the finger is not on the models.\n"
        "- With Force: nothing more.\n"
        "\n"
        "Same shot and effect camera as a monster casting Magic:\n"
        "0x08 (Set 0, Slot 0, Bit 0x08 checked).\n"
        "Vanilla: 0xFF on 125 attacks, 1-5 on 113, 0x81-0x87 on 144,\n"
        "0x90-0x91 on 2 (BGH251F2, the only monster with 2 sets).\n"
        "Code: BattleCam_PlayOpeningShot @0x506190,\n"
        "BattleCam_ShouldPlayOpeningShot @0x505F00,\n"
        "updateBattleCamera."
    ),
    "attack_type": (
        "Selects the damage formula or effect routine: physical damage, magic/GF damage, "
        "healing, revival, fixed damage, etc. The routine determines the relevant stats, "
        "hit/critical rules and protection checks.\n"
        "Separate from Reaction category, which controls interaction rules and the "
        "category reported to enemy AI. A physical damage calculation can have Magical "
        "reaction category: No Mercy, Desperado, Blood Pain, Massive Anchor and Irvine's "
        "Shot do this in the original data. They still use physical damage and Protect, "
        "not Shell."),
    "spell_power": "Base power fed into the damage formula.",
    "attack_power": "Base power fed into the damage formula.",
    "gf_power": "GF base power (the `Power` term of the GF damage formula, appearing 3× in it). "
                "Click f(x) for the full GF damage.",
    "power_mod": "Flat power modifier added inside the GF damage formula "
                 "(levelMod×GFLvl/10 + Power + powerMod). Click f(x) on Level mod for the full "
                 "formula.",
    "level_mod": "Scales the GF-level term of the GF damage formula "
                 "(levelMod×GFLvl/10 + Power + powerMod). Click f(x) for the full GF damage.",
    "gf_hp_modifier_1": "Linear (per-level) term of the GF HP curve: "
                        "HP = HPMod3 + level×HPMod1 + 10×level²/HPMod2 (getGFhpForLvl). Click f(x).",
    "gf_hp_modifier_2": "Quadratic divisor of the GF HP curve (10×level²/HPMod2) - larger = flatter "
                        "growth; must be non-zero. Click f(x) on GF HP modifier 3 for the curve.",
    "gf_hp_modifier_3": "Flat base of the GF HP curve. Click f(x) for the whole level→HP curve.",
    "gf_level_modifier_1": "Linear term of the GF EXP curve: total EXP for level L = "
                           "10×mod1×(L−1) + mod2×(L−1)²/256 (GetGFLevelFromExperience). Click f(x) "
                           "on GF level modifier 2.",
    "gf_level_modifier_2": "Quadratic (÷256) acceleration of the GF EXP curve. Click f(x) for the "
                           "level→EXP curve.",
    "hit_count": _HIT_COUNT_HELP,
    "draw_resist": "How hard the spell is to draw (higher = harder).",
    "element": "Elemental type(s) of the attack. Bitfield: combine flags.",
    "target_info": _TARGET_INFO_HELP,
    "status_attack_enabler": "Accuracy for inflicting/curing the statuses below - what it actually "
                             "does depends on this entry's Attack Type: an STR/VIT or MAG/SPR "
                             "inflict roll for physical/magic attacks, a cure chance without stats for "
                             "the Curative Item family, an action-success gate for LV Up/Down, the "
                             "status chance against a Zombie for Revive, and unused (greyed) for "
                             "Curative Magic, Fixed Damage and the types that roll no status. Click f(x) for the exact mechanic.",
    "status_accuracy": "Accuracy for inflicting/curing the statuses below - what it actually "
                       "does depends on this entry's Attack Type: an STR/VIT or MAG/SPR "
                       "inflict roll for physical/magic attacks, a cure chance without stats for "
                       "the Curative Item family, an action-success gate for LV Up/Down, the "
                       "status chance against a Zombie for Revive, and unused (greyed) for "
                       "Curative Magic, Fixed Damage and the types that roll no status. Click f(x) for the exact mechanic.",
    "status_attack": "Accuracy for inflicting/curing the statuses below - what it actually "
                     "does depends on this entry's Attack Type: an STR/VIT or MAG/SPR "
                     "inflict roll for physical/magic attacks, a cure chance without stats for "
                     "the Curative Item family, an action-success gate for LV Up/Down, the "
                     "status chance against a Zombie for Revive, and unused (greyed) for "
                     "Curative Magic, Fixed Damage and the types that roll no status. Click f(x) for the exact mechanic.",
    "status_1": "Statuses 0-15 inflicted / affected. Bitfield: tick each status.",
    "status_2": "Statuses 16-47 inflicted / affected. Bitfield: tick each status.",
    "ap": "Ability Points required to learn this ability.",
    "crit_bonus": "Bonus to the critical-hit rate. Damage_RollCrit: crit if rand(0-255) <= this "
                  "+ attacker LUCK; a crit doubles physical damage. Only the physical attack types roll it: greyed for the others (magic, GF, healing, fixed damage never crit). Click f(x) for detail.",
    "crit_increase": "Bonus to the critical-hit rate. Damage_RollCrit: crit if rand(0-255) <= "
                     "this + attacker LUCK; a crit doubles physical damage. Only the physical attack types roll it: greyed for the others (magic, GF, healing, fixed damage never crit). Click f(x) for detail.",
    "element_percent": "Elemental percentage of the attack. 100 = fully elemental, but the "
                       "byte can exceed 100 (e.g. 200 = double elemental weight); full range 0-255.",
    "character_id": "Which playable character wields this weapon.",
    "renzokuken_finishers": "Which Renzokuken finishers this weapon can trigger. Bitfield.",
    "str_bonus": "Flat STR bonus granted by the weapon.",
    "weapon_tier": "Weapon tier (affects some formulas / upgrade order).",
    "melee": "Melee-weapon flag: bit 0 set marks the character a melee attacker "
             "(sets BATTLE_FLAG_MELEE_CHARA in initializeBattleSlotData).",
    "hit_rate": "Physical hit rate — accuracy rolled against the target's Evade to decide "
                "hit vs. miss. 0xFF (255) = always hits (with Cronos it still rolls). Curative Item, White Wind and Give % HP "
                "roll it too (without Evade), LV? Attack reads it as the level divisor and Fixed Damage "
                "subtracts it from the damage; greyed for the types that do not read it (magic, GF...). "
                "Battle_applyDamage loads it into "
                "HIT_ATTACK_HITPERCENT, the same slot a character's Hit% stat fills; separate "
                "from status attack accuracy (which governs status infliction).",
    "attack_param": "Secondary value read by Battle_applyDamage; its exact role depends on "
                    "the attack type.",
    "crisis_level_hp_mult": "Multiplier turning missing HP into the limit / crisis gauge.",
    "limit_break_id": "Which limit-break routine this character uses.",
    "limit_break_param": "Per-hit power used before the Renzokuken finisher.",
    "gender": "Character gender (used by some status targeting).",
    "battle_command_index": "Battle command granted when this ability is learned.",
    "stat_to_increase": "Which GF stat this ability raises (SumMag/GFHP - the GF-specific counterpart "
                        "of a character stat).",
    "used_item_index": "Ammo item consumed by this Shot attack.",
}

# Enemy attacks (section 4) override the generic crit_bonus help: the attacker is a monster and
# monsters have no LUCK stat (charaStat[5] is zeroed by setMonsterInfoFromDatInfoSection @0x48bbd0
# and never written again), so the LUCK term of Damage_RollCrit is always 0 here.
_CRIT_BONUS_MONSTER_HELP = (
    "Bonus to the critical-hit rate. Damage_RollCrit: crit if rand(0-255) <= this + attacker "
    "LUCK - but a MONSTER has no LUCK stat (always 0), so here the chance is exactly this/256 "
    "and this byte is the only source of crits for the monster. 255 = always crits. A crit "
    "doubles physical damage. Only the physical attack types read it (1, 7, 9, 18, 34, 36): "
    "greyed for the others, magic never crits. Click f(x) for detail.")

# ---- IDA field-xref findings for previously-unknown bytes -------------------
# (section_id, field_name) -> (new_label or None, help)
_STATUS_WIN = (None,
    "Status-window flags for battle target selection (same bits as the top of a battle "
    "command's Menu flags). 'Hide ally status panel' CLEAR = while the target cursor is up, "
    "the party HP/status panel opens (heal spells use 0x00); 'shows ailments' switches that "
    "panel to list status ailments instead of HP (Esuna/Dispel/support use 0x40). Offensive "
    "entries use 0x80 (panel hidden).\n"
    "(Confirm path: list entry -> target cursor +36 -> sub_4B1E70 -> "
    "BattleHUD_StatusWinOpenRequest/DetailMode.)")
FINDINGS = {
    (2, "unknown_0x0f"): ("Unused (padding)", "No code references this byte (IDA: 0 xrefs)."),
    (2, "unknown_0x3a"): ("Unused (padding)", "No code references these 2 bytes (IDA: 0 xrefs)."),
    (5, "unknown_0x03"): ("Unused (padding)", "No code references this byte (IDA: 0 xrefs)."),
    (4, "hit_count_and_name_flag"): ("Hit count / name flag",
                          "Bits 0-6 = hit count; bit 7 = show attack name (if clear, the "
                          "attack-name text is suppressed). Read in computeCommandAction.\n"
                          + _HIT_COUNT_HELP),
    (2, "status_window_flags"): _STATUS_WIN,
    (3, "status_window_flags"): _STATUS_WIN,
    (19, "status_window_flags"): _STATUS_WIN,
    (20, "status_window_flags"): _STATUS_WIN,
    (22, "status_window_flags"): _STATUS_WIN,
    (8, "attack_flags"): (None,
        "Dual-purpose byte (IDA attackFlagsAndSelectability). In battle it is the item's "
        "ATTACK FLAGS: Battle_applyDamage loads it into ATTACK_FLAG (low 2 bits = damage-type "
        "pair - vanilla curatives use 2 = Item/Medicine so MedData doubles their healing, "
        "offensive stones use 1 = Magical so Shell halves them; 0x80 also gates the revive "
        "path for Phoenix Down-likes).\n"
        "In the MENU the same byte feeds updateBattleItemData: bit 0x80 set = item selectable/"
        "usable in battle, bit 0x20 clear = marks the entry dimmed (all vanilla items have 0x20 "
        "set)."),
    (8, "padding_0x0c"): ("Padding",
        "Unused - 0x00 for all 33 items; its only xref is pointer arithmetic in "
        "getTextBattleItem's non-battle-item branch, not a semantic read."),
    (8, "battle_flag"): (None,
        "NOT a bitfield - the vanilla values (0x00/0x40/0x80) never combine, they're 3 mutually "
        "exclusive category codes that line up cleanly with item type: 0x00 = pure curatives "
        "(Potion..Megalixir), 0x40 = status-cure/support items (Antidote, Remedy, Hero, Holy "
        "War, Shell/Protect/Aura Stone), 0x80 = offensive/special items (the 6 elemental stones, "
        "Gysahl Greens, Phoenix Pinion, Friendship).\n"
        "It IS copied into the runtime battle-item inventory by updateBattleItemData - but "
        "nothing then reads that copy, and nothing reads this kernel byte directly either "
        "(exhaustive xref sweep: item-use AI keys on item id, the item-menu draw path only uses "
        "the selectability byte, and the item-effect dispatcher (computeCommandAction) resolves "
        "everything from attackType/specialActionID). The category grouping is real, deliberate "
        "design data - it's just inert in the shipped PC engine."),
}

# Verified via IDA get_xrefs_to_field (round 2). Padding = 0 xrefs (renamed to
# "padding*" in the FF8Kernel* structs); used = has xrefs but purpose still TBD.
_PADDING = [(6, "unknown_0x07"), (6, "unknown_0x10"), (10, "unknown_0x11"),
            (11, "unknown_0x02"), (13, "unknown_0x06"), (14, "unknown_0x07"),
            (16, "unused_0x06"), (19, "unknown_0x12"), (20, "unknown_0x0f"),
            (23, "unknown_0x09"), (25, "unknown_0x07"),
            (26, "unknown_0x07"), (1, "unknown_0x07")]
for _k in _PADDING:
    FINDINGS[_k] = ("Padding", "Unused padding - no code references this byte (IDA: 0 xrefs).")

# Round 30: these 5 padding bytes hold the SAME constant across every entry of their
# section (not 0, not random garbage) - suspicious enough, after the attack_flags 0x20
# precedent, to re-check beyond the original 0-xref pass. A deeper sweep cross-referenced
# every sibling field's reader function per struct (11 functions total, incl.
# BuildLimitCommandMenu's shifted-pointer/HIBYTE path that caught the earlier attack_flags
# miss) - every other field of each struct has a confirmed reader; these offsets alone
# have none. Confirmed genuinely unused; the constant values are most likely a leftover
# stamp from the original kernel-authoring tool, not engine-consumed data.
_PADDING_RECHECKED = {
    (6, "unknown_0x07"): "Renzokuken finishers: vanilla value 100 (0x64) in all 4 entries.",
    (19, "unknown_0x12"): "Temp-character limits: vanilla value 200 (0xC8, as a WORD) in all 5 entries.",
    (20, "unknown_0x0f"): "Blue Magic: vanilla value 200 (0xC8) in only 1/16 entries (Laser Eye) - "
                          "likely stray authoring noise rather than even a constant stamp.",
    (23, "unknown_0x09"): "Duel (Zell): vanilla value 128 (0x80) in all 10 entries.",
    (26, "unknown_0x07"): "Rinoa limit breaks part 2: vanilla value 128 (0x80) in all 5 entries.",
}
for _k, _note in _PADDING_RECHECKED.items():
    FINDINGS[_k] = ("Padding", "Unused padding - re-checked beyond the original 0-xref pass "
                    "(every sibling field of this struct has a confirmed reader; this offset has "
                    "none in any of them, including the menu-building code). " + _note)

# Resolved in IDA (round 3): concrete meanings from decompiling the accessing code.
_ANIM = ("Target hit animation",
         "Index of the reaction/impact animation the TARGET plays when the ability lands "
         "(HIT_TYPE_TARGET_ANIMATION_TO_PLAY) - a flinch, knock-back, blown-away pose, etc. "
         "A plain animation index, not a bitfield.\n"
         "(What used to look like a 2-byte value in Shot/T.Char limits was really this byte "
         "plus the separate Status window byte next to it.)\n"
         "Runtime can override the stored value: e.g. a crit forces 6, a miss forces 0/9, a "
         "monster death forces 3 (Battle_applyDamage / computeTargetData).")
_FLAGS = ("Attack flags (swapped)",
          "Attack flags - low 2 bits become the last-attacker flag (ATTACK_FLAG). In this "
          "command type the flags/animation byte order is swapped vs other attacks. (Battle_applyDamage)")
_MEANING = {
    (4, "animation"): _ANIM, (11, "animation"): _ANIM,
    (2, "animation"): _ANIM, (6, "target_animation"): _ANIM, (22, "target_animation"): _ANIM,
    (20, "target_animation"): _ANIM, (19, "target_animation"): _ANIM, (10, "target_hit_animation"): _ANIM,
    (23, "target_animation"): _ANIM, (26, "target_animation"): _ANIM,
    (8, "target_animation"): _ANIM,
    (8, "random_select_flag"): ("Random-select flag",
                          "Bit 0 marks the item eligible for random battle-item selection "
                          "(sub_483CA0 picks a random inventory item with this bit set)."),
    (5, "hit_rate"): (None,
        "The character's base Hit% stat while this weapon is equipped (Stat_ComputeCharaHit): "
        "HIT% = weapon.hitRate + (junctioned HIT magic bonus), capped at 255 - no level term. "
        "In battle: 255 = never misses (with Cronos it still rolls); otherwise hit = HIT% + LUCK/2 - target EVA (monsters have "
        "no LUCK). Ignored for Squall's gunblades (Attack Type 10): they never roll to hit (with Cronos they do). "
        "Click f(x) for detail."),
    (5, "crit_bonus"): (None,
        "Bonus to the critical-hit rate. Damage_RollCrit: crit if rand(0-255) <= this + attacker "
        "LUCK; a crit doubles physical damage. Only the physical attack types roll it: greyed for the others (magic, GF, healing, fixed damage never crit). Ignored for Squall's gunblades (Attack Type 10): "
        "they never roll a crit - the trigger replaces it. Click f(x) for detail."),
    (4, "hit_rate"): (None,
        "Physical hit rate of this enemy attack. 255 = always hits (with Cronos it still rolls); otherwise hit = this - "
        "target EVA - target LUCK (the monster attacker has no LUCK, so no LUCK/2 bonus). Only "
        "physical-type attacks roll it; separate from the status attack accuracy. Click f(x) "
        "for detail."),
    (1, "ability_data_id"): (None,
        "Index into kernel section 11 (Command ability data in battle) giving this command's "
        "fixed built-in effect - magic/effect id, attack type, power, hit count, element, status "
        "and animation all come from that section-11 entry (computeCommandAction).\n"
        "0xFF (255) = no fixed effect: the command's action is chosen at runtime from the player's "
        "selection. Attack, Magic, Draw, GF and Item all use 0xFF (they resolve to the spell/GF/item "
        "you pick). Fixed-effect commands (Card, Devour, Defend, Mad Rush, Treatment, Recover, Revive, "
        "Doom, Absorb, LV Up/Down) carry a real index. Also checked at setup: if the linked entry's "
        "attack flags have the Revive bit, the command is flagged as a revive."),
    (17, "enable_boost"): (None,
        "Whether learning this ability enables the GF Boost minigame. In the vanilla kernel only "
        "the 'Boost' entry itself sets this (the 8 stat-percentage abilities - SumMag/GFHP+10-"
        "40% - all leave it clear); Stat to increase is the 0xFF sentinel on that same entry, "
        "since Boost isn't a stat-increase ability."),
    (12, "junction_flag"): (None,
        "A genuine 24-bit bitfield - the 19 non-dummy junction abilities each have their own "
        "dedicated bit (vanilla data: each non-dummy entry sets exactly one bit; the None entry "
        "sets none - HP-J is bit 0, Abilityx4 is bit 18).\n"
        "ResetAndParseBattleAndFieldCharacter ORs this value into the character's "
        "FF8CharaAbilities bitmask for every junction ability the character has equipped, so "
        "these bits are what other systems actually test at runtime (e.g. the Double/Triple-cast "
        "check in BattleAction_ExecuteCommand reads the Abilityx3/Abilityx4 bits directly).\n"
        "Because it's a real bitfield you can combine bits on a custom ability to grant several "
        "effects from one learned ability."),
    (14, "chara_stat_to_increase"): (None,
        "NOT a bitfield, despite sharing a kernel array slot with the (real bitfield) Junction "
        "ability flag - this is a plain index picking ONE of the 9 standard stats (vanilla: one "
        "ability per stat, values never combine). sub_4962C0 tests it with a straight equality "
        "compare (not bitwise) against the stat being computed, one comparison per owned Stat% "
        "ability; matching abilities' Increase Value bytes just sum onto a 100 base (e.g. owning "
        "both HP+20% and HP+40% gives a combined 100+20+40=160% multiplier). Applied in "
        "Stat_RefreshCharaBattleStats: stat = multiplier * baseStat / 100."),
    (15, "chara_flag"): (None,
        "A genuine 24-bit bitfield, same JFlag mechanism as Junction ability flag - each ability "
        "is assigned its own dedicated bit (vanilla data: every entry sets exactly one bit). "
        "ResetAndParseBattleAndFieldCharacter ORs it into the character's FF8CharaAbilities "
        "bitmask for every character ability equipped; other systems test individual bits at "
        "runtime (e.g. the Expendx2-1/Expendx3-1 bits gate not consuming a spell charge on "
        "Double/Triple)."),
    (16, "party_flag"): (None,
        "A genuine 8-bit bitfield, same JFlag mechanism as Junction/Character ability flags "
        "(only the low byte is used here). ResetAndParseBattleAndFieldCharacter ORs it into "
        "PASSIF_ABILITIES_ACTIVE for every party ability any active character has equipped."),
    (18, "menu_index"): (None,
        "Which Refine data table this ability's item list is drawn from. The Refine screen "
        "handler (Menu_Prog19_RefineMenu_Init) switches on this byte to load a pair of mngrp "
        "resource files holding that table's item/magic records: 0=Magic Refine, 1=Tool/Medicine "
        "Refine, 2=Mid/High Magic Refine, 3=LV Up Refine. 4 (Card Mod) is special-cased - instead "
        "of loading a fixed file it dynamically lists every card type the player owns. "
        "255/128/129 (Haggle, Sell-High, Familiar, Call Shop, Junk Shop) aren't Refine abilities "
        "at all and ignore Start/End offset."),
    (18, "start_offset"): (None,
        "Start of this ability's INCLUSIVE slice of its Refine table's records - "
        "Menu_Prog19_RefineMenu_Init computes `count = End offset - Start offset + 1` and offsets "
        "the table pointer by `8 * Start offset` (each record is 8 bytes). Abilities sharing the "
        "same Refine table use non-overlapping slices, e.g. T Mag-RF (table 0, 0-6) and I Mag-RF "
        "(table 0, 7-13) split the same loaded item list by element."),
    (18, "end_offset"): (None,
        "End of this ability's INCLUSIVE slice of its Refine table's records - see Start offset. "
        "Must be >= Start offset."),
    (1, "menu_bits"): (None,
        "Battle-menu descriptor bits - purely UI, never read by battle logic. Shares its byte "
        "with Submenu (the low 5 bits); each is saved independently, the other's bits are "
        "preserved.\n"
        "'Hide ally status panel' clear (only Recover/Revive/Treatment) makes targeting an ally "
        "open the party HP/status panel; 'Status panel shows ailments' switches that panel to "
        "list ailments instead of HP (Treatment); 'Instant' skips the Submenu entirely and goes "
        "straight to target selection.\n"
        "(BattleMenu_ExecuteSelectedCommand; copied per-slot by "
        "ResetAndParseBattleAndFieldCharacter)"),
    (1, "menu_submenu"): (None,
        "Which submenu opens on this command - only takes effect when Menu flags' 'Instant' bit "
        "is CLEAR (greyed out here otherwise, since the game never reads it in that case).\n"
        "Shares its byte with Menu flags (the top 3 bits); each is saved independently, the "
        "other's bits are preserved.\n"
        "(BattleMenu_ExecuteSelectedCommand)"),
    (25, "status_window_flags"): (None, _STATUS_WIN[1] + "\n"
        "BuildLimitMenuEntry_Rinoa (0x48CFB0) writes this byte into the same slot of the 5-byte "
        "limit-menu record that the Quistis (Blue magic +0x08) and Seifer/Edea (Temp-char +0x09) "
        "builders fill from their own Status window byte, and that the Shot builder hardcodes to "
        "0x80. Both vanilla entries hold 0xA0: bit 0x80 (panel hidden) plus a 0x20 bit that no code "
        "reads and that no other kernel entry sets."),
    (25, "ability_data_id"): (None,
        "Rinoa 'Combine' (Angelo) entry field. NOT the same as the battle-command Ability data ID: "
        "it does NOT index section 11, and nothing reads it - IDA reports 0 cross-references to this "
        "struct member, and BuildLimitMenuEntry_Rinoa (0x48CFB0), the one function that touches this "
        "section, only consumes Status window and Target. Vanilla holds 0xFF in both entries. Left "
        "as a raw value rather than a section-11 picker."),
}
FINDINGS.update(_MEANING)

# Fields that IDA proved unused/padding are marked read-only in the editor.
# (Magic 0x09 was here as "vestigial menu copy" - wrong: it is the status-window
# flag byte, read through the battle-menu list-confirm template path.)
_READONLY = set(_PADDING) | {
    (2, "unknown_0x0f"), (2, "unknown_0x3a"), (5, "unknown_0x03"), (8, "padding_0x0c"),
    (30, "limit_unused_(status-1_bit_7)_7"),  # Status 1 bit 7 has no real status - dead slot
}

# Fields confirmed to only ever be 0/1 across every entry of a genuinely multi-entry
# section (not a single-entry table where "one value observed" is meaningless), with
# an established single-bit/truthy semantic - not just a magnitude/id/count byte that
# happens to be 0 or 1 in this particular kernel.bin. Rendered as a plain checkbox.
_BOOL_FIELDS = {
    (5, "melee"),          # Weapon melee flag (33 weapons, real 0/1 split)
    (8, "random_select_flag"),   # Battle item random-select flag (33 items, real 0/1 split)
    (17, "enable_boost"),  # GF ability "enables Boost" (9 abilities: 1 only on "Boost" itself)
}

for sid_s, cfg in sections.items():
    sid = int(sid_s)
    for f in cfg["fields"]:
        if f["name"] in HELP and "help" not in f:
            f["help"] = HELP[f["name"]]
        key = (sid, f["name"])
        if key in FINDINGS:
            new_label, help_text = FINDINGS[key]
            if new_label:
                f["label"] = new_label
            f["help"] = help_text
        if key in _READONLY:
            f["readonly"] = True
        if key in _BOOL_FIELDS:
            f["bool"] = True
        # Only bits 7-6 of the status-window byte are live; mask them so saving the
        # flags widget never clobbers the (always-zero, dead) low 6 bits.
        if f["name"] == "status_window_flags":
            f["mask"] = 0xC0
        if sid == 30 and f["name"].startswith("limit_"):
            f["help"] = _LIMIT_EFFECT_HELP
        # Duel: the 5 sequence-button pickers belong together, not scattered among the
        # rest of the Data fields.
        if sid == 23 and f["name"].startswith("button_"):
            f["subgroup"] = "Sequence buttons"
        # Characters: each stat's 4 curve coefficients belong together on one line, in
        # their own labelled sub-box, with an f(x) button (on the last coef) that shows
        # the level-to-stat curve those 4 numbers define.
        # The former 2-byte "EXP modifier" is really two independent parameters (verified in
        # Stat_ComputeLevelFromExp @0x4961d0): c1 (low byte) drives a linear EXP/level term, c2
        # (high byte) a quadratic acceleration term. Presented like the stat curves - their own
        # "EXP" sub-box with c1/c2 on one row and the f(x) curve preview on c2.
        if sid == 7 and f["name"] in ("exp_linear", "exp_quadratic"):
            f["row"] = "exp_curve"
            f["subgroup"] = "EXP"
        if sid == 7 and f["name"] == "exp_quadratic":
            f["formula"] = "char_exp"  # one f(x) button for the EXP curve, on the last byte
        if sid == 7 and f["name"] == "exp_linear":
            f["help"] = ("Low byte of the EXP curve: the linear EXP-per-level factor (×10). "
                         "Cumulative EXP to reach level L = 10×(L−1)×this + the quadratic term. "
                         "Vanilla 100 → a flat 1000 EXP/level. (Stat_ComputeLevelFromExp @0x4961d0.)")
        if sid == 7 and f["name"] == "exp_quadratic":
            f["help"] = ("High byte of the EXP curve: a quadratic acceleration factor (÷256), "
                         "adding floor((L−1)²×this/256) to the cumulative EXP for level L. Vanilla 0 "
                         "= a flat (non-accelerating) curve. Click ƒ(x) for the full level→EXP curve.")
        if sid == 7:
            _st = f["name"].rsplit("_", 1)[0]
            if _st in ("hp", "str", "vit", "mag", "spr", "spd", "luck"):
                f["subgroup"] = _st.upper()
                f["row"] = f"charstat_{_st}"
                # One f(x) button per stat, on the last USED coefficient. HP uses only
                # c1..c3 (c4 confirmed unused - Stat_ComputeCharaMaxHP @0x496310 reads
                # struct offsets 0x08/0x09/0x0A only, never 0x0B; triple-checked incl. the
                # DWORD/HIBYTE trap, and c4 is 0 for all 11 vanilla chars), so HP's button
                # sits on c3 and c4 stays greyed; the other stats' button sits on c4.
                if _st == "hp" and f["name"] == "hp_4":
                    f["readonly"] = True
                    f["label"] = "c4 (unused)"
                elif f["name"] == ("hp_3" if _st == "hp" else f"{_st}_4"):
                    f["formula"] = f"char_{_st}"
        # Menu abilities: the Refine reference load button sits at the top of the main Data
        # group (it loads menu.fs data shared by EVERY menu ability, so it's tab-wide, not
        # per-entry); the table selector + slice offsets + the per-entry decoded panel go in
        # a nested "Refine" sub-box.
        if sid == 18 and f["name"] == "ap":
            f["menu_refine_button"] = True
        if sid == 18 and f["name"] in ("menu_index", "start_offset", "end_offset"):
            f["subgroup"] = "Refine"
        # Start/End offset (and the Refine button/panel, owned by start_offset) only apply
        # to the Refine tables 0-4; grey them out for shop/plain-menu abilities (128/129/255).
        if sid == 18 and f["name"] in ("start_offset", "end_offset"):
            f["enabled_when"] = {"field": "menu_index", "values": [0, 1, 2, 3, 4]}
        if sid == 18 and f["name"] == "start_offset":
            f["menu_refine_reference"] = True
        if sid == 18 and f["name"] == "menu_index":
            f["help"] = (
                "Which Refine data table this ability draws its item list from - this value "
                "picks the table, the Start/End offset (below) pick the slice of rows within it "
                "(each row is one 'N source -> M output' recipe).\n"
                "0 = Magic Refine, 1 = Tool/Medicine Refine, 2 = Mid/High Magic Refine, "
                "3 = LV Up Refine, 4 = Card Mod (card -> item; the menu only lists cards you "
                "own, but the recipe table is still sliced by Start/End). 128/129 = Call/Junk "
                "Shop and 255 = plain menu abilities (Haggle/Sell-High/Familiar) are not Refine "
                "abilities and ignore Start/End offset.\n"
                "The recipes themselves live in menu.fs, not kernel.bin - use the button below "
                "to view them.")
        # The 14 status timers (Misc 0x00-0x0D) are loaded as a battle countdown of
        # 4 * (battleSpeed + 1) * value ticks (setupStatus2Timer). At the PC battle tick
        # rate (~15/s) and the default battle speed, seconds ~= value * 16/15. The editor
        # shows a live "~ N s" hint below the spinbox using this factor.
        if sid == 30 and f["name"].startswith("timer_") and f["name"] != "timer_atb":
            f["seconds_factor"] = 12.0 / 30.0  # 4×(battleSpeed+1)/30 at battleSpeed 2 (config midpoint)
            f["seconds_note"] = ("Loaded as 4×(battleSpeed+1)×value ticks (setupStatus2Timer), then "
                                 "consumed 2 ticks per idle battle frame (computeTimerStatus) at ~15 fps. "
                                 "battleSpeed is the config 0 (fast) … 4 (slow); ~ shown at the midpoint "
                                 "(2), so it scales ×0.4 (fast 0) … ×1.0 (slow 4) of the value in seconds. "
                                 "Haste ticks 1.5× faster, Slow 2× slower, Stop freezes it. Click ƒ(x).")
            f["formula"] = "status_timer"
        # ATB speed multiplier: a genuine, IDA-verified formula input (Battle_TickAtbGaugesAndGf
        # Countdown @0x4842b0), NOT a percent - vanilla value is 10.
        if sid == 30 and f["name"] == "atb_speed_multiplier":
            f["formula"] = "atb_speed"
            f["help"] = ("Multiplies how fast ALL battlers' ATB gauges fill: "
                         "cur_atb += 10 x this x (SPD+30) / 100, applied 3x per rendered frame "
                         "(Battle_TickAtbGaugesAndGfCountdown). Vanilla value is 10, not a %-of-normal "
                         "multiplier despite the name - click f(x) for the full picture.")
        # "Dead timer" is really the interval between the random Gilgamesh/Angelo/Phoenix
        # auto-summon checks. Battle_TickAutoSummonRolls (called once per battle tick from
        # FFBattleDirector_battleLoop) decrements it; at 0 it rolls to summon Gilgamesh
        # (12/255) or trigger an Angelo/Phoenix auto-action, then reloads this value.
        if sid == 30 and f["name"] == "dead_timer":
            f["seconds_factor"] = 1.0 / 15.0
            f["formula"] = "dead_timer"
            f["seconds_note"] = ("Decremented once per battle tick (~15 ticks/s), so ~ value/15 s "
                                 "between summon-checks.")
            f["help"] = ("Interval between the random Gilgamesh / Angelo / Phoenix auto-summon "
                         "checks during battle (NOT a character-death countdown). "
                         "Battle_TickAutoSummonRolls decrements it once per battle tick; when it "
                         "reaches 0 the game rolls to summon Gilgamesh (12/255 chance, if you own "
                         "him and he hasn't come this fight) or fire an Angelo/Phoenix auto-action, "
                         "then reloads this value. Loaded into AUTO_SUMMON_ROLL_TIMER. Lower = "
                         "checks happen more often.")
        # Devour's HP heal/dmg quantity is sixteenths of max HP, confirmed linear across
        # every vanilla entry (0->0%, 1->6.25%, 2->12.5%, 8->50%, 12->75%, 16->100%). Not
        # an enum - earlier tool builds wrongly snapped it to power-of-2 percentages only,
        # which showed later, perfectly-valid values (e.g. 12 = 75%) as unresolved "raw".
        if sid == 29 and f["name"] == "hp_quantity":
            f["percent_factor"] = 100.0 / 16.0
            f["formula"] = "devour_hp"
            f["percent_note"] = "Value is in sixteenths of max HP (value/16 * 100%); linear, not an enum."
        # GF compatibility feeds the summon-gauge fill; spell power feeds the magic damage
        # formula; the crisis/limit-effect bytes feed the crisis-level formula. Each gets an
        # f(x) preview button.
        # Weapons (section 5): attack power + STR bonus BOTH feed the physical damage formula,
        # so they share one "Physical damage" sub-box on a single row with ONE f(x) button
        # (on attack_power). Crit bonus feeds the crit-chance roll; hit rate feeds accuracy.
        if sid == 5 and f["name"] in ("attack_power", "str_bonus"):
            f["subgroup"] = "Physical damage"
            f["row"] = "phys_dmg"
        if sid == 5 and f["name"] == "attack_power":
            f["formula"] = "physical_damage"
        if sid == 5 and f["name"] == "crit_bonus":
            f["formula"] = "weapon_crit"
        if sid == 5 and f["name"] == "hit_rate":
            f["formula"] = "weapon_hit"
        # Crit chance: the SAME roll (Damage_RollCrit) also reads Enemy attacks' crit_bonus,
        # Blue Magic's crit_bonus and Shot's crit_increase - confirmed via their
        # RELATED_TO_CRIT_BONUS write sites in Battle_applyDamage.
        if (sid, f["name"]) in ((20, "crit_bonus"), (22, "crit_increase")):
            f["formula"] = "weapon_crit"
        # Enemy attacks (section 4): same roll, but the attacker is a monster and monsters have
        # NO LUCK stat - setMonsterInfoFromDatInfoSection @0x48bbd0 zeroes charaStat[5] (LUCK) at
        # load and nothing writes it again, so the LUCK term is a hard 0 and this byte alone
        # decides the chance. Own formula key = no misleading "Attacker LUCK" input in the popup.
        if sid == 4 and f["name"] == "crit_bonus":
            f["formula"] = "monster_crit"
            f["help"] = _CRIT_BONUS_MONSTER_HELP
        # Enemy attacks' hit rate: same physical roll, attacker LUCK = 0 (monster).
        if sid == 4 and f["name"] == "hit_rate":
            f["formula"] = "monster_hit"
        # Enemy attacks' power: damage from a monster attacker (monster STR/MAG, magic halved).
        if sid == 4 and f["name"] == "attack_power":
            f["formula"] = "monster_damage"
        # Battle items' power: damage from the party member who throws it (the Item command).
        if sid == 8 and f["name"] == "attack_power":
            f["formula"] = "item_damage"
        # Status inflict chance: every "status attack accuracy" byte across the kernel feeds
        # Battle_ApplyStatusWithResistRoll: STR/VIT for physical-dispatch Attack Types, MAG/SPR
        # for the magic/GF-dispatch ones (picked live from this entry's own Attack Type field).
        if f["name"] in ("status_attack_enabler", "status_accuracy", "status_attack"):
            f["formula"] = "status_accuracy"
        if sid in (2, 3) and f["name"].startswith("compat_"):
            f["formula"] = "gf_compat"
        # Enemy attack Camera byte -> composite editor (default/none checkbox + force bit +
        # animation index). Verified: BattleCam_PlayOpeningShot @0x506190 uses value & 0x7F as the
        # battle-stage camera-animation index, bit 0x80 = force; 0xFF = default/none.
        if sid == 4 and f["name"] == "camera_change":
            f["camera_selector"] = True
        # G-Forces (section 3): three coupled groups, each rendered as a nested sub-box with one
        # shared f(x) button (like a character HP stat curve), plus a standalone GF power button.
        if sid == 3:
            # HP curve (getGFhpForLvl): the 3 HP modifiers on one row, one button on the last.
            if f["name"] in ("gf_hp_modifier_1", "gf_hp_modifier_2", "gf_hp_modifier_3"):
                f["subgroup"] = "GF HP curve"
                f["row"] = "gf_hp"
            if f["name"] == "gf_hp_modifier_3":
                f["formula"] = "gf_hp"
            # Next-level EXP curve (GetGFLevelFromExperience): the 2 level modifiers, one button.
            if f["name"] in ("gf_level_modifier_1", "gf_level_modifier_2"):
                f["subgroup"] = "Next-level EXP"
                f["row"] = "gf_next_exp"
            if f["name"] == "gf_level_modifier_2":
                f["formula"] = "gf_next_exp"
            # GF damage tail bytes (ComputeMagicAndGFDamage): Level mod + Power mod, one button.
            if f["name"] in ("power_mod", "level_mod"):
                f["subgroup"] = "GF damage mods"
                f["row"] = "gf_dmg_mods"
            if f["name"] == "level_mod":
                f["formula"] = "gf_damage"
            # GF power feeds the same GF-damage formula (it's in the General block, away from the
            # Level/Power mod pair, so it carries its own button).
            if f["name"] == "gf_power":
                f["formula"] = "gf_damage"
            # Byte 0x1A (IDA unusedStatusAttackAccuracy) is DEAD:
            # get_xrefs_to_field returns 0. The GF summon's real status-attack accuracy is at
            # 0x1B - abilityData[0].summonStatusAccuracyOrUnused (GF case @0x490043).
            # So move the status formula
            # off 0x1A and onto ability1_unlocker, and mark 0x1A unused.
            # The summon's statuses and their accuracy read as one unit.
            if f["name"] in ("status_1", "status_2", "status_attack_enabler", "ability1_unlocker"):
                f["subgroup"] = "Summon status"
            if f["name"] == "status_attack_enabler":
                f.pop("formula", None)
                f["label"] = "Unused status attack accuracy"
                f["readonly"] = True
                f["help"] = ("Byte 0x1A (IDA unusedStatusAttackAccuracy) is unused, read by "
                             "nothing. Deep-audited: 0 field xrefs, 0 direct-address xrefs, AND all "
                             "register-relative accesses checked (the case that hid the attack-flag "
                             "0x20 bug) - the 3 functions that hold a GF-entry pointer (incl. the GF/"
                             "junction menu and ability-learn code) touch only offset 0 or 0x1B, "
                             "never 0x1A; no aliases or bulk copies read it. The GF summon's real "
                             "status-attack accuracy lives at 0x1B: the 'Status accuracy' field beside this one.")
            # The per-ability "unlocker" (byte+0 of each 4-byte slot) is NOT what unlocks the
            # ability - BuildGFAbilityList never reads it (the real condition is the next byte,
            # Level/prereq). It is 0 in every vanilla GF. The ONE exception is the first slot's
            # byte (ability1_unlocker, 0x1B), which the engine reuses as the GF summon's status
            # accuracy.
            if f["name"] == "ability1_unlocker":
                f["group"] = "General"
                f.pop("row", None)
                f["label"] = "Status accuracy"
                f["order"] = -1     # ahead of the dead 0x1A byte in the Summon status box
                f["formula"] = "status_accuracy"
                f["help"] = ("GF summon status accuracy (0x1B; IDA "
                             "abilityData[0].summonStatusAccuracyOrUnused). "
                             "Battle_applyDamage's GF case reads it as HIT_ATTACK_ACCURACY "
                             "(the dedicated 0x1A 'Status attack accuracy' field is dead). "
                             "0 = the summon inflicts no status (e.g. Ifrit); it only matters "
                             "for GFs whose summon carries a Status 1/2 (vanilla: 254 on Siren, "
                             "Carbuncle, Cerberus and Doomtrain). 255 always lands; 250-254 land "
                             "whenever the chance is above 0. It physically sits in the first "
                             "learn slot's unused byte, which the ability-learning code "
                             "(BuildGFAbilityList) never reads. Click f(x).")
            elif f["name"].endswith("_unlocker"):
                # Slots 2-21: five per line in a box of their own under the learn panel.
                slot = int(f["name"][len("ability"):-len("_unlocker")])
                f["label"] = f"Slot {slot}"
                f["subgroup"] = "Unused slot bytes"
                f["row"] = f"unused_slot_bytes_{(slot - 2) // 5}"
                f["readonly"] = True
                f["help"] = ("Byte+0 of this ability slot. The ability-learning code "
                             "(BuildGFAbilityList) never reads it - the REAL unlock condition is "
                             "the next byte, 'Level/prereq'. Always 0 in vanilla. (Only the FIRST "
                             "slot's byte+0 is used, and for something unrelated: the GF summon's "
                             "status-attack accuracy.)")
            if f["name"] == "unknown_0x6f":
                f["subgroup"] = "Unused slot bytes"
                f["row"] = "unused_slot_bytes_4"
        # Magic damage reads spell power, attack type and hit count, but they're not a tightly-
        # coupled pair like Weapon's STR bonus (each is independently meaningful elsewhere -
        # attack_type also drives status accuracy's stat pair, hit_count is just hit count) - one
        # shared button on spell_power avoids 3 redundant buttons opening the identical popup.
        if sid == 10 and f["name"] == "level_mod":
            f["help"] = f["help"].replace(" Click f(x) for the full GF damage.", "") + (
                " The game also loads it as the hit rate (Battle_applyDamage 0x48FFDC): a physical, curative item or "
                "fixed damage type reads it as that.")
        if sid == 10 and f["name"] == "power_mod":
            f["help"] = f["help"].replace(" Click f(x) on Level mod for the full formula.", "")
        if sid == 2 and f["name"] == "spell_power":
            f["formula"] = "magic_damage"
        if sid == 30 and f["name"].startswith("limit_"):
            f["formula"] = "crisis"

# Duel pairs store duration first, then sequence: linkedToZellDuel (0x48E5A0)
# reads 46 + 2*CL; computeCommandAction (0x48D200) reads 47 + 2*CL.
# BattleMenu_ZellDuel_Open (0x4B03B0) and RelatedToUpdateShotIrvineLimit
# (0x4AD7D0) load 4*raw ticks. Duel's HUD (0x4AFD10) divides by 60.
_LIMIT_TIMER_SECONDS_NOTE = (
    "Duration = raw value / 15 seconds at normal game speed. The game loads "
    "4 × raw countdown ticks, with 60 ticks per displayed second.\n"
    "This is the limit input timer, separate from the status timers' Battle Speed conversion. "
    "The countdown can pause while its input window is inactive."
)
for _f in sections["30"]["fields"]:
    _n = _f["name"]
    if _n.startswith("duel_start_seq_cl"):
        _cl = _n[-1]
        _f["help"] = (f"Zell 'Duel' limit break - starting index into the Duel move table "
                      f"(section 24 'Duel Params') at crisis level {_cl}. `computeCommandAction` reads "
                      f"this to seed the move sequence; the per-tick driver `sub_4852B0` then plays "
                      f"`duelMoves[seq].StartMove` and the player's button input branches via that "
                      f"entry's Next Sequence bytes. Higher crisis level -> different opening chain.")
    elif _n.startswith("duel_timer_cl"):
        _cl = _n[-1]
        _f["help"] = (f"Zell 'Duel' limit break - duration of the Duel input window at crisis "
                      f"level {_cl} (higher crisis = longer).\n"
                      f"Paired with 'Duel initial sequence CL{_cl}'.\n" + _LIMIT_TIMER_SECONDS_NOTE)
        _f["seconds_factor"] = 1.0 / 15.0
        _f["seconds_note"] = _LIMIT_TIMER_SECONDS_NOTE
    elif _n.startswith("shot_timer_cl"):
        _cl = _n[-1]
        _f["help"] = (f"Irvine 'Shot' limit break - duration of the shooting window at crisis "
                      f"level {_cl}.\n" + _LIMIT_TIMER_SECONDS_NOTE)
        _f["seconds_factor"] = 1.0 / 15.0
        _f["seconds_note"] = _LIMIT_TIMER_SECONDS_NOTE
for _f in sections["24"]["fields"]:
    if _f["name"].startswith("start_move_"):
        _f["help"] = ("Zell Duel move table: the Duel move performed when this sequence is the "
                      "current one (values >= 6 end the Duel with a finisher). Section 24 = the "
                      "move graph; the Misc 'Duel initial sequence' bytes pick the entry point per crisis level.")
    elif _f["name"].startswith("next_seq_"):
        _f["help"] = ("Zell Duel move table: which sequence index to jump to for the next move, "
                      "selected by the player's button input from this move.")

# IDA-driven normalization: every kernel "Magic ID" EFFECT field is typed
# AttackAnimationID (value 2 = Fire, 102 = Thundara) and indexes the effect
# table, NOT the spell-name list (where 2 = Fira). Point them at special_action.
# Fields flagged dynamic_lookup are exempt: they are real cross-references to the
# Magic section's own entries, not effect ids. Today that means Selphie's Slot sets
# (section 28), whose bytes really are spell ids - vanilla set 0 reads Fire/Blizzard/
# Thunder/Cure as magic, and unrelated animations if typed as SpecialActionID.
for cfg in sections.values():
    for f in cfg["fields"]:
        if f.get("lookup") == "magic" and not f.get("dynamic_lookup"):
            f["lookup"] = "attack_animation"
            if f.get("label", "").startswith("Magic ID"):
                f["label"] = "Attack animation"

# Every consumer compares ATTACK_FLAG & 3 as one category, not independent bits.
# The names describe conventional interaction categories, not the formula selector:
# physical-formula temporary-character limits and Shot use category 1, while
# some magic-formula enemy attacks use category 0. Keep the picker separate from
# the damage calculation and upper behaviour bits (KernelEntry preserves sibling masks).
_ATTACK_DT_HELP = (
    "Interaction category (ATTACK_FLAG & 3), separate from Damage calculation's formula/effect. "
    "Enemy AI opcode 0x02 (IF), subject 10, parameter 0 reads this exact value as "
    "LAST ACTION DAMAGE TYPE, regardless of the formula.\n"
    "Physical (0): clears Sleep/Confusion and Back Attack. The only category eligible "
    "for the player's Counter ability and Cover on incoming enemy attacks (other "
    "conditions still apply). Enemy counter scripts can run for any category.\n"
    "Magical (1): enables Shell halving in the magic/GF damage routine. With a physical "
    "damage calculation, damage still uses the physical routine and Protect; Shell has no effect.\n"
    "Item/Medicine (2): enables Med Data doubling in the curative-item/special healing routine.\n"
    "Special (3): does not match categories 0, 1 or 2. Skips their classification-specific "
    "gates, but still follows the selected formula's rules. Curative magic, for example, "
    "checks Shell independently of classification.\n"
    "Original limit conventions: temporary-character limits and Shot use 1, Duel uses 0, "
    "Blue Magic and Renzokuken finishers use 3. These categories do not select physical "
    "versus magical damage. Gargantua's Counter Twist checks exactly 0, so a physical "
    "formula classified as 1 does not qualify for that counter.")
_ATTACK_BITS_HELP = ("Attack behaviour flags (upper 6 bits; the low 2 are the separate Reaction category "
                     "field). Only 0x08 Break Damage Limit, 0x10 Reflectable and 0x80 Revive are "
                     "actually read by the engine - the complete set of masks tested anywhere is 0x03, "
                     "0x08, 0x10, 0x20 (items only) and 0x80. 0x80 does NOT make the action "
                     "revive on hit - "
                     "that is the Damage calculation field (Revive / Revive at full HP). What it does is "
                     "let the menu cursor land on a KO'd unit: setMenuFlagMagicOnCharaData / "
                     "linkedStockFieldCharData turn it into menu-status bit 0, which makes target "
                     "selection use the all-units mask instead of the living-only one. In vanilla "
                     "only Life and Full-life have it. 0x04 and 0x40 have NO reader anywhere. 0x40 "
                     "varies a lot between entries, but it is only an authoring marker for "
                     "'restores HP or cures an ailment': it tracks the curative Attack types "
                     "(plus the percentage-heal items, with Float the lone oddity) and so "
                     "duplicates what the Damage calculation field already says. 0x20 "
                     "is set on virtually every player ability as an authoring convention, but is "
                     "only READ for battle items (see the Battle items tab) - here it is inert.")
_ATTACK_BITS_HELP_ITEM = ("Attack behaviour flags (upper 6 bits; the low 2 are the separate Reaction "
                          "category field). This byte is read differently here than anywhere else: "
                          "`updateBattleItemData` turns 0x80 and 0x20 into the item's 2-bit battle-"
                          "menu status. 0x80 set -> status bit 0, which lets the target cursor land "
                          "on a KO'd unit (it is NOT 'revive on hit' - that is the Damage calculation "
                          "field). Vanilla sets it on all 32 real items, because the Item cursor is "
                          "always allowed to point at a KO'd ally. 0x20 CLEAR -> status bit 1, which "
                          "draws the row in the greyed palette and makes OK buzz instead of opening "
                          "target selection; vanilla sets 0x20 on all 32 real items, so only the "
                          "blank entry 0 is greyed. 0x08 Break Damage Limit and 0x10 Reflectable "
                          "behave as elsewhere; 0x04 and 0x40 have NO reader anywhere.")
# Zell's Duel sequence words are NOT a plain button id: the engine masks them with 0xF0FF
# everywhere it uses them, and bit 0x100 of button 1 is a separate "this move ends the Duel"
# flag. Without the mask the three vanilla entries that carry that bit (0x0110, 0x1100,
# 0x4100) match no enum value and fall through to a raw number in the UI.
_DUEL_BUTTON_HELP = (
    "One input of Zell's Duel sequence. The stored word is masked with 0xF0FF before the "
    "engine uses it, so bits 8-11 are NOT part of the button: BattleMenu_ZellDuel_Update "
    "(0x4AF840) compares the recorded input against (stored & 0xF0FF), and BuildZellDuelMenu "
    "(0x4B0280) picks the on-screen icon from the index of the lowest set bit of "
    "(stored & 0xF0FF). Bits 0-7 come from the engine pad mask (read_pad_pressed_raw, truncated "
    "to its low byte by the caller), bits 12-15 from the D-pad. In vanilla every slot holds exactly "
    "one bit after masking, so this is a single choice and not a combination. The matcher "
    "compares the whole masked word, so two buttons pressed in the same input poll would match a "
    "word holding both.\n"
    "Bit 0x800 means \"two buttons\": with it, the limit page of the status menu (0x4CD190) draws "
    "a second icon next to the first. On a word holding one button that second icon is a stray "
    "double arrow (icon 127), so the bit is only written with two buttons.\n"
    "0xFFFF marks an unused slot. The matcher counts a move's inputs by walking BACK from "
    "button 5 while the slot reads 0xFFFF, so the used slots must be packed from button 1 "
    "with no gap in the middle.\n"
    "WHAT THE PLAYER ACTUALLY PRESSES: each bit is a remappable SLOT, not a fixed key, so the "
    "names give the slot's default gamepad button plus the ff8input.cfg command that rebinds it. "
    "Create_ff8input_cfg (0x498CB0) writes the 14 commands in order and sub_498550 maps each to "
    "its pad bit: 1 Select -> 0x20 (Circle), 2 Exit -> 0x40 (Cross), 3 Misc -> 0x80 (Square), "
    "4 Menu -> 0x10 (Triangle), 5 Toggle -> 0x04 (L1), 6 Trigger -> 0x08 (R1), 7 RotLt -> 0x01 "
    "(L2), 8 RotRt -> 0x02 (R2), 9 Start -> 0x800, 10 Select -> 0x100, and 11-14 Up/Down/Left/"
    "Right -> 0x1000/0x4000/0x8000/0x2000. Rebinding a command changes which key performs that "
    "input; the value stored here does not change.")
_DUEL_FINISHER_HELP = (
    "Bit 0x100 of Sequence button 1 - not part of the button. BuildZellDuelMenu (0x4B0280) "
    "reads it from button 1 ONLY (`v8 = *SequenceButton1 & 0x100`) and turns it into row flag "
    "0x40; BattleMenu_ZellDuel_Update then picks state 10 instead of state 8 when that flag is "
    "set, which closes the Duel window (BattleUI_CloseWindow(6)) instead of returning to the "
    "input loop. It is ONLY the menu half of the finisher logic.\n"
    "The battle-action half (ZellDuel_ActionStep, 0x4852B0) never reads this bit: it ends the "
    "Duel when the performed move's id is >= 6 (hardcoded `StartMove0 >= 6`). Move ids 6-9 "
    "(Burning Rave, Meteor Barret, Different Beat, My Final Heaven) are therefore the only "
    "possible finishers, and this flag must match that rule:\n"
    "- ticked on moves 0-5: the window closes but the action side keeps waiting for the next "
    "pick, so the battle SOFTLOCKS - unless the exe carries DuelFinisherFlag.hext, which makes "
    "the action side honour this flag: the move is played as a normal hit, then the Duel ends "
    "the way the time-out ends it;\n"
    "- unticked on moves 6-9: the Duel ends but the window stays open in its input state (keep "
    "it ticked there).\n"
    "Vanilla sets it on exactly moves 6-9 - Burning Rave (0x4100), Meteor Barret "
    "(0x1100), Different Beat (0x0110) and My Final Heaven (0x1100).\n"
    "An unused (0xFFFF) button 1 has no such flag: it reads as unticked and stays 0xFFFF. Bit "
    "0x0800 of any button means \"two buttons\" to the status menu (see the buttons); "
    "0x0200/0x0400, and 0x0100 of buttons 2-5, are read by nothing.")

for cfg in sections.values():
    new_fields = []
    for f in cfg["fields"]:
        if f.get("lookup") == "attack_type":
            f["label"] = "Damage calculation"
        if f.get("lookup") == "duel_button":
            btn = dict(f)
            btn["mask"] = 0xF0FF
            btn["empty"] = 0xFFFF      # the whole word of an unused slot (KernelEntry._slot_word)
            btn["pair_bit"] = 0x0800   # set with two buttons, clear with one
            btn["order_bit"] = 0x0400  # two buttons, the higher one first (Cronos's DLLs draw them so)
            if f["name"] == "button_1":
                btn["keeps"] = 0x0100  # the "Ends the Duel" checkbox shares this word
            btn["help"] = _DUEL_BUTTON_HELP
            new_fields.append(btn)
            if f["name"] == "button_1":
                # A plain masked checkbox, not a one-entry flags lookup: a single bit does
                # not warrant a titled group box around itself.
                ends = {"name": "duel_is_finisher", "offset": f["offset"], "size": f["size"],
                        "mask": 0x0100, "empty": 0xFFFF, "bool": True,
                        "label": "Ends the Duel (needs hext on moves 0-5)",
                        "help": _DUEL_FINISHER_HELP}
                for key in ("group", "row", "subgroup"):
                    if key in f:
                        ends[key] = f[key]
                new_fields.append(ends)
        elif f.get("lookup") == "target_info":
            # Bits 2-3 are a 2-bit field (see _TARGET_SIDE_HELP), so they get a combo of
            # their own rather than two checkboxes that look like independent opposites.
            side = {"name": "target_side", "offset": f["offset"], "size": f["size"],
                    "mask": 0x0C, "lookup": "target_side", "label": "Cursor sides (player menu)",
                    "embed_in": f["name"], "help": _TARGET_SIDE_HELP}
            # Bits 4-5 are a second 2-bit value in the same byte, for the same reason.
            scope = {"name": "target_scope", "offset": f["offset"], "size": f["size"],
                     "mask": 0x30, "lookup": "target_scope", "label": "Target scope",
                     "embed_in": f["name"], "help": _TARGET_SCOPE_HELP}
            rest = dict(f)
            rest["mask"] = 0xC3
            for key in ("group", "row", "subgroup"):
                if key in f:
                    side[key] = f[key]
                    scope[key] = f[key]
            new_fields.append(side)
            new_fields.append(scope)
            if cfg["section_id"] == 1:
                # On a battle command, 0x80 is only read on the "Instant (no submenu)" path, so it
                # leaves Target info for a checkbox next to Instant, greyed while Instant is off.
                rest["mask"] = 0x43
                new_fields.append({"name": "skip_target_selection", "offset": f["offset"], "size": f["size"],
                                   "mask": 0x80, "bool": True, "label": "Skip target selection (auto-pick)",
                                   "enabled_if_bit": {"field": "menu_bits", "mask": 0x20},
                                   "help": _COMMAND_SKIP_TARGET_HELP})
            new_fields.append(rest)
        elif f.get("lookup") == "attack_flags":
            dt = {"name": f["name"] + "_type", "offset": f["offset"], "size": f["size"],
                  "mask": 0x03, "lookup": "attack_damage_type", "label": "Reaction category",
                  "help": _ATTACK_DT_HELP}
            # Battle items (section 8) are the ONE place 0x20 is actually read
            # (updateBattleItemData -> Item-menu selectability) - every other section's
            # copy of this byte is inert there, so the checkbox label must say so
            # per-section rather than sharing one generic (and, on Items, self-
            # contradictory) "inert" label.
            is_item = cfg["section_id"] == 8
            bits_lookup = "attack_flags_bits_item" if is_item else "attack_flags_bits"
            bits = {"name": f["name"], "offset": f["offset"], "size": f["size"],
                    "mask": 0xFC, "lookup": bits_lookup,
                    "label": f.get("label", "Attack flags"),
                    "help": _ATTACK_BITS_HELP_ITEM if is_item else _ATTACK_BITS_HELP}
            for key in ("group", "row", "subgroup"):
                if key in f:
                    dt[key] = f[key]
                    bits[key] = f[key]
            new_fields.append(dt)
            new_fields.append(bits)
        else:
            new_fields.append(f)
    cfg["fields"] = new_fields

# The f(x) previews of the fields whose formula depends on nothing said above (formula_specs.FORMULAS).
_FORMULA_FIELDS = {2: {'draw_resist': 'draw_resist',
     'j_elem_attack_value': 'junction_elem_attack',
     'j_elem_defense_value': 'junction_elem_defense',
     'j_eva': 'junction_eva',
     'j_hit': 'junction_hit',
     'j_hp': 'junction_hp',
     'j_luck': 'junction_luck',
     'j_mag': 'junction_mag',
     'j_spd': 'junction_spd',
     'j_spr': 'junction_spr',
     'j_status_attack_value': 'junction_status_attack',
     'j_status_defense_value': 'junction_status_defense',
     'j_str': 'junction_str',
     'j_vit': 'junction_vit'},
 3: {'boost_param_1': 'boost_time', 'boost_param_2': 'boost_time'},
 6: {'attack_power': 'ability_damage', 'element_percent': 'element_percent'},
 7: {'crisis_level_hp_mult': 'crisis_hp', 'eva_scaling': 'cronos_eva', 'limit_break_param': 'renzokuken_power'},
 8: {'hit_rate': 'item_hit'},
 10: {'gf_power': 'nonj_gf_damage', 'level_mod': 'nonj_level_mod'},
 11: {'attack_power': 'ability_damage'},
 14: {'increase_value': 'stat_percent'},
 17: {'increase_value': 'gf_percent'},
 19: {'attack_power': 'ability_damage', 'element_percent': 'element_percent'},
 21: {'attack_power': 'blue_magic_power', 'hit_rate': 'blue_magic_hit'},
 22: {'attack_power': 'ability_damage', 'element_percent': 'element_percent'},
 23: {'attack_power': 'ability_damage', 'element_percent': 'element_percent'},
 26: {'attack_power': 'ability_damage', 'element_percent': 'element_percent'},
 28: {'magic_1_count': 'slot_casts',
      'magic_2_count': 'slot_casts',
      'magic_3_count': 'slot_casts',
      'magic_4_count': 'slot_casts',
      'magic_5_count': 'slot_casts',
      'magic_6_count': 'slot_casts',
      'magic_7_count': 'slot_casts',
      'magic_8_count': 'slot_casts'}}
for _sid, _keys in _FORMULA_FIELDS.items():
    for f in sections[str(_sid)]["fields"]:
        if f["name"] in _keys:
            f["formula"] = _keys[f["name"]]

# Battle commands and command ability data may grow (FFNx AddMoreCommand), so the
# pickers naming them are rebuilt from the loaded kernel.bin, not the vanilla lists:
# a command ability's battle command, a battle command's data entry and family.
for cfg in sections.values():
    for f in cfg["fields"]:
        if f.get("lookup") in ("battle_command", "command_ability_ref", "command_family"):
            f["dynamic_lookup"] = True
        # The items too (FFNx AddMoreItems): the picker offers the names the file holds,
        # ids 199-255 included.
        if f.get("lookup") == "item":
            f["dynamic_lookup"] = True

# Texts the game draws with Menu_DrawTextPrims (0x4A1020), which never expands compressed pairs:
# a pair byte 0xE8-0xFF is drawn as a glyph of font rows 9-10, and row 10 (0xF2-0xFF) reads a
# texture page the font never creates (null, crash at 0x49DEFB in hires). Vanilla ships them
# uncompressed: Rinoa's limit (Angelo) descriptions, Devour messages and the misc battle texts
# ("to confirm" on the results screen, ...). Compress skips them and a save uncompresses them.
for section_id in (25, 29, 31):
    sections[str(section_id)]["text_compressible"] = False

with open(DEST, "w", encoding="utf-8") as f:
    json.dump(sections, f, indent=1, ensure_ascii=False)

print("wrote", DEST)
print("sections:", sorted(sections.keys(), key=int))
for k in sorted(sections, key=int):
    print(f"  section {k}: {len(sections[k]['fields'])} fields, text={sections[k].get('text_labels')}")
