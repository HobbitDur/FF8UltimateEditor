"""The chances of Selphie's Slot, as Battle_RollSelphieSlotSpell (0x48CBB0) rolls it.

Four random numbers of 0 to 255, in this order:
    column = first % 5 + level / 10 + crisis level - 1
    row    = second under 39, 159, 209, 249, or above
    spell  = third % 8, one of the 8 spells of the set at this row and column
    casts  = fourth % (the spell's count) + 1
The vanilla game reads its random numbers from a fixed list (RANDOM_NUMBER_LIST, 0xB697F8), so a roll starts at one of 256
places of it. Cronos has true random numbers (GameplayCustomizer's TrueRandomness): every combination can come."""

ROW_WEIGHTS = (39, 120, 50, 40, 7)      # out of 256
ROW_LIMITS = (39, 159, 209, 249)        # the second number: the first of rows 1 to 4
CRISIS_LEVELS = (1, 2, 3, 4)
MAX_LEVEL = 100
RANDOM_COLUMNS = 5                      # first % 5
LEVEL_STEP = 10                         # level / 10
SPELLS = 8                              # in a set
SETS = 16
OUTSIDE = None                          # the "spell" of a roll that reads past the 16 sets

RANDOM_NUMBER_LIST = (
    99, 6, 240, 35, 248, 229, 168, 1, 193, 174, 127, 72, 123, 177, 220, 9, 34, 109, 125, 238, 157, 88, 213, 85, 36, 57,
    122, 223, 142, 84, 108, 27, 192, 11, 208, 67, 216, 154, 71, 93, 33, 2, 23, 75, 219, 17, 175, 112, 205, 77, 52, 73,
    114, 145, 45, 98, 151, 89, 69, 247, 110, 70, 170, 10, 163, 200, 49, 146, 56, 250, 212, 230, 203, 243, 222, 107, 187,
    241, 28, 60, 214, 173, 178, 169, 221, 87, 66, 149, 12, 121, 37, 31, 188, 231, 172, 91, 131, 40, 118, 242, 24, 218,
    135, 161, 97, 111, 190, 90, 94, 81, 239, 176, 201, 21, 116, 137, 189, 209, 162, 117, 215, 153, 133, 76, 79, 210,
    191, 74, 32, 8, 86, 160, 80, 58, 103, 38, 65, 51, 183, 186, 251, 48, 207, 124, 132, 44, 50, 233, 29, 22, 130, 120,
    164, 128, 101, 95, 14, 39, 185, 25, 195, 167, 182, 0, 59, 252, 136, 225, 198, 147, 254, 139, 217, 184, 19, 105, 47,
    100, 18, 55, 253, 119, 226, 181, 4, 224, 26, 140, 143, 180, 204, 249, 96, 235, 41, 227, 144, 165, 104, 61, 129, 115,
    63, 171, 126, 179, 15, 206, 196, 53, 148, 150, 134, 113, 211, 42, 228, 159, 156, 236, 78, 20, 245, 234, 64, 166,
    246, 3, 152, 197, 7, 244, 43, 194, 62, 232, 155, 54, 83, 46, 141, 13, 82, 16, 102, 30, 237, 138, 68, 158, 5, 255,
    92, 199, 106, 202)


def first_column(level, crisis):
    """The lowest of the 5 columns this level and crisis level can give."""
    return level // LEVEL_STEP + crisis - 1


def level_bands():
    """(lowest, highest) level of each group of levels with the same chances."""
    return [(max(1, low), min(MAX_LEVEL, low + LEVEL_STEP - 1)) for low in range(0, MAX_LEVEL + 1, LEVEL_STEP)]


def column_chances(level, crisis):
    """{column: % of the rolls}."""
    start = first_column(level, crisis)
    return {start + part: 100 * len(range(part, 256, RANDOM_COLUMNS)) / 256 for part in range(RANDOM_COLUMNS)}


def _rolls(true_random):
    """(random column, row, spell of the set, % chance) of every possible roll."""
    if not true_random:
        numbers = RANDOM_NUMBER_LIST
        for at, first in enumerate(numbers):
            second, third = numbers[(at + 1) % 256], numbers[(at + 2) % 256]
            yield first % RANDOM_COLUMNS, sum(second >= limit for limit in ROW_LIMITS), third % SPELLS, 100 / 256
        return
    for part, column in column_chances(0, 1).items():
        for row, weight in enumerate(ROW_WEIGHTS):
            for place in range(SPELLS):
                yield part, row, place, column * weight / 256 / SPELLS


ROLLS = {true_random: tuple(_rolls(true_random)) for true_random in (False, True)}


def chances(cells, columns, sets, level, crisis, true_random):
    """({spell id: (% chance, most casts)}, [% chance of each set]).

    ``cells`` = the set ids, row after row of ``columns``; ``sets`` = 16 lists of 8 (spell id, count). A column past the end
    of its row reads on, as the game does: the next row, then the bytes of the sets, which follow the table."""
    table = list(cells) + [byte for spells in sets for spell in spells for byte in spell]
    start = first_column(level, crisis)
    spells, by_set = {}, [0.0] * len(sets)
    for part, row, place, chance in ROLLS[bool(true_random)]:
        chosen = table[columns * row + start + part]
        if chosen < len(sets):
            spell, most = sets[chosen][place]
            by_set[chosen] += chance
        else:
            spell, most = OUTSIDE, 0
        before = spells.get(spell, (0.0, 0))
        spells[spell] = before[0] + chance, max(before[1], most)
    return spells, by_set
