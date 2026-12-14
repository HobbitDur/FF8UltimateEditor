"""
Triple Triad card locations and deck building, as the FF8 engine does them.

A CARDGAME "Deck ID" is a location code: the NPC's pocket for rare cards. It only
decides which rare cards (IDs 77-109) the NPC can play; the NPC's normal cards come
from the allowed-level mask alone. On a new game rare card N starts at location
N + 123 (200-232), the Deck ID of the NPC that holds it at the start.

Reference: FF8ModdingWiki, Field Opcodes 13A_CARDGAME (BuildOpponentDeck @0x537640,
Savemap_InitTripleTriadNewGame @0x8DFF20 in FF8_EN.exe).
"""
import random

NB_CARDS = 110
RARE_CARD_FIRST_ID = 77
RARE_CARD_LAST_ID = 109
NB_LEVELS = 7
NB_CARDS_PER_LEVEL = 11
NB_CARDS_IN_HAND = 5
# The opponent deck builder re-rolls this card (PuPu), so no NPC ever deals it.
CARD_NEVER_DEALT = 47

RARE_START_LOCATION_OFFSET = 123
LOCATION_NO_RARE = 0
LOCATION_QUEEN = 1
LOCATION_PLAYER = 240
# CARDGAME keeps only the low byte of the rare chance (256 would become 0). The roll is
# rand % 100 < chance, and once a rare has joined the hand the later ones use chance >> 1:
# 100 makes the first rare certain, 200 makes every rare certain; 201-255 act like 200.
MAX_RARE_CHANCE = 200

# Cronos (MoreCards.dll), with the Cronos options: its cards.csv (cronoscards.CardTable) gives the cards' order,
# so each level's cards, and the NPC levels go one further: level 8 (bit 7, which vanilla ignores; MoreCards
# deals from a level past 7 only when it holds a normal card). None / False = vanilla.
_card_table = None
_cronos_levels = False
CRONOS_NB_LEVELS = NB_LEVELS + 1


def set_cronos(card_table=None, cronos_levels: bool = False):
    """Follow a Cronos cards.csv (None = vanilla order) and offer level 8 (Cronos options)."""
    global _card_table, _cronos_levels
    _card_table = card_table
    _cronos_levels = cronos_levels


def card_table():
    return _card_table


def nb_levels():
    """How many levels an NPC can be given: 7, 8 with the Cronos options."""
    return CRONOS_NB_LEVELS if _cronos_levels else NB_LEVELS


def level_mask_all():
    return (1 << nb_levels()) - 1


def is_normal_card(card_id: int):
    """A card dealt from the levels: not rare, existing (new cards too with a Cronos table)."""
    if _card_table is not None:
        return _card_table.exists(card_id) and not _card_table.is_rare(card_id)
    return 0 <= card_id < RARE_CARD_FIRST_ID


def is_rare_card(card_id: int):
    return RARE_CARD_FIRST_ID <= card_id <= RARE_CARD_LAST_ID


def starting_location(rare_card_id: int):
    """Location of a rare card on a new game."""
    return rare_card_id + RARE_START_LOCATION_OFFSET


def starting_rare_card(location: int):
    """The rare card that starts the game at this location, or None."""
    card_id = location - RARE_START_LOCATION_OFFSET
    return card_id if is_rare_card(card_id) else None


def effective_level_mask(level_mask: int):
    """The engine reads one byte, uses bits 0-6 and falls back to level 1 when the byte is 0."""
    level_mask &= 0xFF
    return level_mask if level_mask else 1


def checked_levels(level_mask: int):
    """Level indexes (0 = Lv1) the mask names, among the levels an NPC can be given (nb_levels)."""
    mask = effective_level_mask(level_mask)
    return [level for level in range(nb_levels()) if mask & (1 << level)]


def enabled_levels(level_mask: int):
    """Level indexes (0 = Lv1) the normal cards are drawn from: past level 7 (Cronos) only a level that
    holds a normal card, like MoreCards; none left = level 1."""
    levels = [level for level in checked_levels(level_mask)
              if level < NB_LEVELS or any(is_normal_card(card_id) and card_id != CARD_NEVER_DEALT
                                          for card_id in level_cards(level))]
    if not levels and _cronos_levels and level_mask & 0xFF:
        return [0]
    return levels


def levels_text(level_mask: int):
    """Readable level list of a mask, e.g. 'Lv1-3' or 'Lv2, Lv3, Lv5'."""
    levels = [level + 1 for level in checked_levels(level_mask)]
    if len(levels) > 2 and levels == list(range(levels[0], levels[-1] + 1)):
        return f"Lv{levels[0]}-{levels[-1]}"
    return ", ".join(f"Lv{level}" for level in levels)


def level_cards(level: int):
    """The cards of a level (0 = Lv1): ids in display order (a Cronos table's, or 11 vanilla ids)."""
    if _card_table is not None:
        return _card_table.level_cards(level)
    first = level * NB_CARDS_PER_LEVEL
    return list(range(first, first + NB_CARDS_PER_LEVEL))


def normal_card_pool(level_mask: int):
    """Every normal card the NPC can be dealt (card 47 excluded)."""
    return [card_id for level in enabled_levels(level_mask) for card_id in level_cards(level)
            if card_id != CARD_NEVER_DEALT and is_normal_card(card_id)]


def rare_pick_chances(nb_candidates: int, rare_chance: int):
    """Overall chance (%) that each rare candidate (in card order) ends up in the NPC's hand.
    The game tests each candidate at the full chance until one is picked, then every later one at
    half the original chance (not halved again), and stops after 5 picks. So a later card's odds
    depend on what happened before it: at 60 % with 3 cards it is 60, 42, 34.8, not 60, 30, 30."""
    rare_chance &= 0xFF
    full = min(rare_chance, 100) / 100  # the roll is rand % 100 < chance
    half = min(rare_chance >> 1, 100) / 100
    picked_count = [1.0] + [0.0] * NB_CARDS_IN_HAND  # probability of having picked k cards so far
    chances = []
    for _ in range(nb_candidates):
        next_count = [0.0] * (NB_CARDS_IN_HAND + 1)
        picked = 0.0
        for count, probability in enumerate(picked_count):
            if count >= NB_CARDS_IN_HAND:  # hand full of rares: no more tests
                next_count[count] += probability
                continue
            pick = full if count == 0 else half
            picked += probability * pick
            next_count[count + 1] += probability * pick
            next_count[count] += probability * (1 - pick)
        picked_count = next_count
        chances.append(picked * 100)
    return chances


def roll_opponent_hand(level_mask: int, rare_chance: int, rare_candidates, rng: random.Random = None):
    """Deal a hand the way BuildOpponentDeck does. rare_candidates = the rare cards currently at
    the NPC's Deck ID. Returns the list of 5 card ids (rare cards first)."""
    rng = rng or random.Random()
    rare_chance &= 0xFF
    hand = []
    pick_chance = rare_chance
    for card_id in sorted(rare_candidates):
        if rng.randrange(100) < pick_chance:
            hand.append(card_id)
            pick_chance = rare_chance >> 1
            if len(hand) >= NB_CARDS_IN_HAND:
                break
    levels = enabled_levels(level_mask)
    while len(hand) < NB_CARDS_IN_HAND:
        for _ in range(10000):  # MoreCards gives up after 10000 tries (a level with too few normal cards)
            cards = level_cards(levels[rng.randrange(len(levels))])
            place = rng.randrange(NB_CARDS_PER_LEVEL)
            card_id = cards[place] if place < len(cards) else None
            if card_id is not None and card_id != CARD_NEVER_DEALT and card_id not in hand and is_normal_card(card_id):
                break
        else:
            card_id = 0  # Geezard, like the game when nothing fits
        hand.append(card_id)
    return hand


def deals_rare_cards(deck_id: int):
    """BuildOpponentDeck only looks for rare cards when the Deck ID is not 0: with 0 the rare chance is
    never used (any other Deck ID may hold rare cards later, e.g. one the player loses to the NPC)."""
    return deck_id != LOCATION_NO_RARE


RARE_CHANCE_UNUSED_TEXT = "not used: Deck ID 0 never deals rare cards"


def is_reserved_location(location: int):
    """Locations the game gives a meaning: no rare, Queen, rare card starting owners, player."""
    return location in (LOCATION_NO_RARE, LOCATION_QUEEN, LOCATION_PLAYER) or starting_rare_card(location) is not None


def location_label(location: int, card_names):
    """Short description of a location code for the UI."""
    if location == LOCATION_NO_RARE:
        return "no rare cards"
    if location == LOCATION_QUEEN:
        return "Queen of Cards"
    if location == LOCATION_PLAYER:
        return "the player's own cards"
    card_id = starting_rare_card(location)
    if card_id is not None:
        return f"starting owner of {card_names[card_id]}"
    return "NPC pocket (no rare card at the start)"
