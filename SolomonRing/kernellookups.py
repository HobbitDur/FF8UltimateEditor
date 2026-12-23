import json
import os
from SolomonRing.commandtypes import command_type_options


# The effect table's free slots (no effect of the game): a mod's new effects go there - Fujin's programs, run by
# FujinEffects.dll (the game's dispatcher falls back to effect 0 for an empty one)
FREE_EFFECTS = (224, 225, *range(346, 401))
CRONOS_EFFECTS_FILE = "attack_animation_cronos.json"
# Attack types the Cronos mod gives a routine of its own (vanilla: no case in Damage_DispatchByAttackType, no effect),
# named this way in the attack type lists while the Cronos box is ticked. 0x1E: Cronos's MissingHpPower.dll.
# Past the game's last type (36): Cronos's AttackTypes.dll; these are added to the lists, only with the Cronos box.
MISSING_HP_POWER_TYPE = 30
PHYSICAL_ITEM_TYPE = 37
PERCENT_MAX_HP_TYPE = 38
CRONOS_ATTACK_TYPES = {MISSING_HP_POWER_TYPE: "Magic Attack, power + missing HP bonus (Cronos)",
                       PHYSICAL_ITEM_TYPE: "Physical Item (Cronos)",
                       PERCENT_MAX_HP_TYPE: "% Max HP Damage (Cronos)"}


class LookupRegistry:
    """Resolves a named option list to a uniform ``{type, entries}`` structure.

    ``type`` is ``"enum"`` (entries have ``value``) or ``"flags"`` (entries have
    ``mask``). Small enums / bitfields live in ``kernel_lookups.json``; large
    reference lists (spells, items, GFs, abilities...) are pulled live from the
    already-loaded ``GameData`` json so they stay in sync with the rest of the app.
    """

    def __init__(self, game_data, game_data_folder="FF8GameData"):
        self.game_data = game_data
        self.game_data_folder = game_data_folder
        self.cronos_effects = False   # the effect lists name Cronos's own effects (set_cronos_effects)
        path = os.path.join(game_data_folder, "Resources", "json", "kernel_lookups.json")
        with open(path, encoding="utf-8") as f:
            self._lookups = json.load(f)
        self._cache = {}
        # Placeholder for dynamic lookups so any combo built from one (before a kernel.bin
        # is loaded) still renders as a combo, not a plain spinbox; set_dynamic() replaces
        # this with real per-file content once available, and the widget refreshes in place.
        self.set_dynamic("slot_set_summary", [{"value": i, "name": f"Set {i}"} for i in range(16)])
        self.set_dynamic("command_family", command_type_options())

    @staticmethod
    def _enum(items, value_key, name_key):
        return {"type": "enum",
                "entries": [{"value": it[value_key], "name": str(it[name_key])} for it in items]}

    def _extend(self, name: str, lookup: dict):
        """Build a lookup declared as ``extends`` another one plus ``overrides``.

        The same kernel byte is edited on several tabs, and a checkbox for a given bit
        must read identically everywhere so the tabs can be compared at a glance. Where
        one tab genuinely differs - today only attack-flags 0x20, which is read for
        battle items and inert everywhere else - the deriving lookup overrides just that
        entry instead of restating the whole list and letting the shared wording drift.
        An override replaces the base entry outright (so it can also drop ``disabled``);
        it must name a mask the base already defines, since a lookup that adds bits isn't
        the same field any more.
        """
        base = self.resolve(lookup["extends"])
        if not base:
            raise KeyError(f"lookup {name!r} extends unknown lookup {lookup['extends']!r}")
        overrides = {o["mask"]: o for o in lookup.get("overrides", [])}
        unknown = overrides.keys() - {e["mask"] for e in base["entries"]}
        if unknown:
            raise KeyError(f"lookup {name!r} overrides mask(s) "
                           f"{[hex(m) for m in sorted(unknown)]} absent from "
                           f"{lookup['extends']!r}")
        return {"type": base["type"],
                "entries": [overrides.get(e["mask"], e) for e in base["entries"]]}

    def resolve(self, name: str):
        if name in self._cache:
            return self._cache[name]
        if name == "attack_type" and self.cronos_effects:
            entries = [{**entry, "name": CRONOS_ATTACK_TYPES.get(entry["value"], entry["name"])}
                       for entry in self._lookups[name]["entries"]]
            known = {entry["value"] for entry in entries}
            entries += [{"value": value, "name": label} for value, label in sorted(CRONOS_ATTACK_TYPES.items())
                        if value not in known]
            self._cache[name] = {"type": "enum", "entries": entries}
            return self._cache[name]
        if name in self._lookups:
            lookup = self._lookups[name]
            if "extends" not in lookup:
                return lookup
            self._cache[name] = self._extend(name, lookup)
            return self._cache[name]
        gd = self.game_data
        result = None
        if name == "magic":
            result = self._enum(gd.magic_data_json["magic"], "id", "name")
        elif name == "item":
            result = self._enum(gd.item_data_json["items"], "id", "name")
        elif name == "gforce":
            result = self._enum(gd.gforce_data_json["gforce"], "id", "name")
        elif name == "battle_command":
            result = self._enum(gd.gforce_data_json["battle_command"], "id", "Ability")
        elif name == "command_ability_data":
            result = self._enum(gd.gforce_data_json["command_abilities_data"], "id", "Ability")
        elif name == "command_ability_ref":
            # Section 11 (Command ability data in battle) as a picker, plus the 0xFF
            # sentinel meaning "no fixed effect - action chosen at runtime".
            entries = [{"value": it["id"], "name": str(it["Ability"])}
                       for it in gd.gforce_data_json["command_abilities_data"]]
            entries.append({"value": 255, "name": "None (chosen at runtime)"})
            result = {"type": "enum", "entries": entries}
        elif name == "attack_animation":
            result = self._attack_animations()
        elif name == "stat":
            result = self._enum(gd.stat_data_json["stat"], "id", "name")
        elif name == "card":
            result = self._enum(gd.card_data_json["card_info"], "id", "name")
        self._cache[name] = result
        return result

    def cronos_effect_names(self):
        """{effect id: name} of the Cronos mod's own effects (attack_animation_cronos.json)."""
        path = os.path.join(self.game_data_folder, "Resources", "json", CRONOS_EFFECTS_FILE)
        with open(path, encoding="utf-8") as f:
            return {item["id"]: item["name"] for item in json.load(f)["attack_animation"]}

    def _attack_animations(self):
        """The battle effects a spell, item or attack can play: the game's (attack_animation.json), then the free
        slots of the effect table up to 400 - named "Free slot N", or, with the Cronos box, by Cronos's own
        effect there ("Smoke Grenade (Cronos)")."""
        names = {item["id"]: str(item["name"]) for item in self.game_data.attack_animation_data_json["attack_animation"]}
        for effect in FREE_EFFECTS:
            if names.get(effect, "Unknown") == "Unknown":
                names[effect] = f"Free slot {effect}"
        if self.cronos_effects:
            for effect, name in self.cronos_effect_names().items():
                names[effect] = f"{name} (Cronos)"
        return {"type": "enum", "entries": [{"value": effect, "name": names[effect]} for effect in sorted(names)]}

    def set_cronos_effects(self, enabled: bool):
        """Name Cronos's own effects in the effect lists (or show their slots as free) and Cronos's own attack
        types in the attack type lists (CRONOS_ATTACK_TYPES); the caller refreshes the combos built from
        "attack_animation" and "attack_type"."""
        self.cronos_effects = bool(enabled)
        self._cache.pop("attack_animation", None)
        self._cache.pop("attack_type", None)

    def set_dynamic(self, name: str, entries: list):
        """Inject/replace a lookup computed from the currently-loaded kernel.bin itself
        (as opposed to static kernel_lookups.json data or the reference GameData jsons) -
        e.g. the Slot array's per-set summaries, built from Slot Sets' own loaded content.
        Callers must also refresh any already-built combo widgets using this name."""
        self._cache[name] = {"type": "enum", "entries": entries}
