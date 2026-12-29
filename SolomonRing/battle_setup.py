"""Battle setup for the damage formula popups: a real character and a real monster instead of
typed stats.

A character comes from the loaded kernel.bin (its stat curves, section Characters) at a level,
plus the bonuses the curves do not cover - junctioned magic, weapon, abilities - typed per stat.
A monster comes from the monsters opened in Ifrit (their .dat stat curves) at a level. Their
stats then replace the typed assumptions of the formula being shown, on the side each one is
on: the character attacks in a spell's / weapon's / GF's formula, the monster in an enemy
attack's.
"""
import inspect
import weakref

from PyQt6 import sip

from FF8GameData.dat.monsterstatcurve import monster_stat, monster_hp  # noqa: F401 (re-exported)

from . import formula_specs as fs

# Formulas where the character attacks the monster, and where the monster attacks.
# Blue Magic is Quistis's: her stats, the monster's defence, and the Cronos formula switch.
CHARACTER_ATTACKS = {"magic_damage", "item_damage", "physical_damage", "weapon_hit", "weapon_crit", "gf_damage",
                     "blue_magic_power", "blue_magic_hit", "ability_damage", "nonj_gf_damage", "nonj_level_mod", "item_hit",
                     "renzokuken_power", "junction_status_attack"}
MONSTER_ATTACKS = {"monster_damage", "monster_hit", "monster_crit"}
SETUP_FORMULAS = CHARACTER_ATTACKS | MONSTER_ATTACKS

BONUS_STATS = ("str", "vit", "mag", "spr")


def _held(provider):
    """How SETUP keeps a provider: a widget's bound method weakly - this module-level object must
    not keep a closed SolomonRing / Ifrit window alive (every window ever opened, with its
    popups, stayed in memory and slowed each new one) - anything else as it is. A window already
    deleted, its Python half still around, no longer provides anything."""
    if provider is None:
        return None
    if inspect.ismethod(provider):
        held = weakref.WeakMethod(provider)

        def alive():
            method = held()
            owner = method.__self__ if method is not None else None
            return None if isinstance(owner, sip.simplewrapper) and sip.isdeleted(owner) else method
        return alive
    return lambda: provider


def _cap(value):
    return max(0, min(255, value))


class BattleSetup:
    """The chosen character and monster, shared by every formula popup."""

    def __init__(self):
        # () -> [(name, KernelEntry of the Characters section)]
        self.characters_provider = None
        # () -> [{"name": str, "curves": {"hp"|"str"|...: [4 bytes]}}]
        self.monsters_provider = None
        self.character = None      # index into characters(), None: typed stats
        self.character_level = 30
        self.bonus = {stat: 0 for stat in BONUS_STATS}
        self.monster = None        # index into monsters(), None: typed stats
        self.monster_level = 30

    @property
    def characters_provider(self):
        return self._characters_provider() if self._characters_provider else None

    @characters_provider.setter
    def characters_provider(self, provider):
        self._characters_provider = _held(provider)

    @property
    def monsters_provider(self):
        return self._monsters_provider() if self._monsters_provider else None

    @monsters_provider.setter
    def monsters_provider(self, provider):
        self._monsters_provider = _held(provider)

    def characters(self):
        provider = self.characters_provider
        return provider() if provider else []

    def monsters(self):
        provider = self.monsters_provider
        return provider() if provider else []

    def character_stats(self):
        """{stat: value} of the chosen character with its bonuses, or None."""
        characters = self.characters()
        if self.character is None or self.character >= len(characters):
            return None
        name, entry = characters[self.character]
        level = {"char_level": self.character_level}
        stats = {"name": name, "level": self.character_level}
        for stat in ("hp", "str", "vit", "mag", "spr", "spd", "luck"):
            base = fs.FORMULAS[f"char_{stat}"][1](0, level, entry)["value"]
            stats[stat] = _cap(base + self.bonus[stat]) if stat in self.bonus else base
        return stats

    def monster_stats(self):
        """{stat: value} of the chosen monster, or None."""
        monsters = self.monsters()
        if self.monster is None or self.monster >= len(monsters):
            return None
        monster = monsters[self.monster]
        curves, level = monster["curves"], self.monster_level
        stats = {"name": monster["name"], "level": level, "hp": monster_hp(curves["hp"], level)}
        for stat in ("str", "vit", "mag", "spr", "spd", "eva"):
            stats[stat] = monster_stat(stat, curves[stat], level)
        return stats

    def overrides(self, formula_key):
        """The params the chosen character and monster supply for that formula, and who
        supplies each: ({param: value}, {param: name})."""
        values, sources = {}, {}
        if formula_key not in SETUP_FORMULAS:
            return values, sources
        char, mon = self.character_stats(), self.monster_stats()

        def put(param, stats, stat):
            if stats is not None:
                values[param] = stats[stat]
                sources[param] = stats["name"]

        if formula_key in CHARACTER_ATTACKS:
            put("attacker_str", char, "str")
            put("caster_mag", char, "mag")
            put("caster_spr", char, "spr")
            put("attacker_luck", char, "luck")
            put("target_vit", mon, "vit")
            put("target_spr", mon, "spr")
            put("target_eva", mon, "eva")
            put("target_hp", mon, "hp")
            put("target_maxhp", mon, "hp")
        else:
            put("monster_str", mon, "str")
            put("monster_mag", mon, "mag")
            put("caster_mag", mon, "mag")
            put("caster_spr", mon, "spr")
            put("attacker_maxhp", mon, "hp")
            put("target_vit", char, "vit")
            put("target_spr", char, "spr")
            put("target_luck", char, "luck")
            put("target_hp", char, "hp")
            put("target_maxhp", char, "hp")
        return values, sources


SETUP = BattleSetup()
fs.PARAM_OVERRIDES = lambda formula_key: SETUP.overrides(formula_key)[0]
