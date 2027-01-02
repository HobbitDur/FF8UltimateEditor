"""
Moving cards in the Cards menu's order (Cronos's cards.csv): what a move gives, which cards change level. Pure logic on a
list of card ids, 11 to a level; CardTable.set_order writes the result.
"""
CARDS_PER_LEVEL = 11


def level_of_slot(slot: int) -> int:
    """1-based level of a place in the order."""
    return slot // CARDS_PER_LEVEL + 1


def level_slots(order, level: int) -> range:
    """The places of a level."""
    first = (level - 1) * CARDS_PER_LEVEL
    return range(first, min(first + CARDS_PER_LEVEL, len(order)))


def moved(order, card_id: int, slot: int) -> list:
    """The order with the card at this place: the cards between its old and new places shift by one."""
    result = [other for other in order if other != card_id]
    result.insert(slot, card_id)
    return result


def swapped(order, card_id: int, other_id: int) -> list:
    """The order with the two cards exchanged, nothing else moved."""
    exchange = {card_id: other_id, other_id: card_id}
    return [exchange.get(other, other) for other in order]


def slot_for_gap(order, card_id: int, level: int, gap: int) -> int:
    """The place a card takes dropped in a gap of a level: 0 before its first card, 1 after it... It always ends in that
    level: dropped at its very start from a lower level, the level's first card is the one that leaves it."""
    slots = level_slots(order, level)
    slot = slots.start + gap
    if order.index(card_id) < slot:  # taken out from before: what follows comes one place back
        slot -= 1
    return min(max(slot, slots.start), slots.stop - 1)


def places(order, card_id: int, level: int) -> list:
    """The places a card can take in a level, for a menu: [(slot, the card it will come after there, None = first)]. The
    card's own present place is left out."""
    slots = level_slots(order, level)
    result = []
    for slot in slots:
        if order[slot] == card_id:
            continue
        after = moved(order, card_id, slot)
        result.append((slot, after[slot - 1] if slot > slots.start else None))
    return result


def level_changes(before, after) -> list:
    """[(card id, old level, new level)] of the cards that change level, in the new order."""
    old = {card_id: level_of_slot(slot) for slot, card_id in enumerate(before)}
    return [(card_id, old[card_id], level_of_slot(slot)) for slot, card_id in enumerate(after)
            if card_id in old and old[card_id] != level_of_slot(slot)]
