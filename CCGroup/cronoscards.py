"""
The Cronos new cards table (cards.csv of Cronos' MoreCards.dll, <mod>/cronos/cards.csv), read and written
here the way the DLL reads it (Cronos DllCreator/MoreCards/src/cardtable.cpp).

The Cards menu is one ordered list cut into levels of 11 cards; vanilla order = ids 0-109. Each line of the
file adds a new card (id 110-254) or moves a vanilla card (id 0-109) right after the card named in "after"
(a card id, or "start"): everything after it shifts by one place. A vanilla card's line may also give it a
category (the Cards menu's label and total), a picture of its own, a name and a source. Columns:

    id ; after ; top ; down ; left ; right ; element ; power ; rarity ; category ; art ; name ; source ;
    refine_item ; refine_amount ; refine_cost ; pictures

A side is 1-10 (A = 10), S (11, stronger than A), or a range such as 5-8: the game draws it for each match,
and shows "?" until then.
pictures: more picture numbers (110-254, cronos/cardart) for a card with its own one, the game shows one of them
all; for a new card each may have the card's element while it shows ("145:earth").

Nothing of a file is lost when it is written back: the comments, those at the end of a line too, and the lines
that cannot be read (reported in errors) stay as they were, at their place.

No Qt here: the table, its order and levels, and the new cards' own pictures (cronos/cardart/art_NN.tim
next to the cronos folder holding cards.csv, see own_pictures).
"""
import os
import re
import struct
from dataclasses import dataclass, field
from typing import Optional

VANILLA_CARDS = 110        # ids 0-109
VANILLA_NORMAL = 77        # ids 0-76 counted, 77-109 rare
FIRST_NEW = 110
SIDE_LETTERS = {10: "A", 11: "S"}  # a side stronger than 9; S only with Cronos's MoreCards.dll
HIGHEST_SIDE = 11
MAX_ID = 254               # card ids are bytes; 255 = no card
CARDS_PER_LEVEL = 11
NAME_MAX = 20
LEVEL_TITLE = re.compile(r"\s*#\s*-+\s*Level (\d+)")  # "# --- Level 5", above its first card
SOURCE_MAX = 40

ELEMENTS = ["none", "fire", "ice", "thunder", "earth", "poison", "wind", "water", "holy"]
RARITIES = ["normal", "rare"]
CATEGORIES = ["monster", "boss", "gf", "player"]
CATEGORY_LABELS = {"monster": "Monster", "boss": "Boss", "gf": "GF", "player": "Player"}
NAME_CHARACTERS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 !-.,':()")
NAME_HELP = "letters, digits, space and ! - . , ' : ( )"
SIDES = ("top", "down", "left", "right")
NB_COLUMNS = 17

PICTURES_ERROR = ("pictures must be numbers 110-254 separated by commas, none twice, for a card with its own picture;"
                  " a new card's can have an element (145:earth)")

DEFAULT_HEADER = """# MoreCards.dll card table: <game folder>\\cronos\\cards.csv (written by FF8UltimateEditor, CC Group)
#
# The game's Cards menu is one ordered list cut into levels of 11 cards. Vanilla order = ids 0-109.
# Each line adds a new card (id 110-254) or moves a vanilla card (id 0-109) right after the card named in
# "after" (a card id, or "start" for the very first place). Everything after it shifts by one place.
#
# id ; after ; top ; down ; left ; right ; element ; power ; rarity ; category ; art ; name ; source ; refine_item ; refine_amount ; refine_cost ; pictures
"""


def element_bits(element: str) -> int:
    index = ELEMENTS.index(element)
    return 0 if index == 0 else 1 << (index - 1)


def element_of_bits(bits: int) -> str:
    for index, name in enumerate(ELEMENTS):
        if (0 if index == 0 else 1 << (index - 1)) == bits:
            return name
    return "none"


def vanilla_category(card_id: int) -> str:
    if card_id < 55:
        return "monster"
    if card_id < VANILLA_NORMAL:
        return "boss"
    if card_id < 99:
        return "gf"
    return "player"


def valid_name(text: str, max_length: int = NAME_MAX) -> bool:
    return 0 < len(text) <= max_length and all(character in NAME_CHARACTERS for character in text)


def side_text(value: int, most: int = 0) -> str:
    """A side as written in the file: 7, A, S, or 5-8 when it is drawn up to `most` (0 = a fixed side)."""
    text = SIDE_LETTERS.get(value, str(value))
    return f"{text}-{side_text(most)}" if most else text


def parse_side(text: str):
    """(value, most) of a side: "7" -> (7, 0), "5-8" -> (5, 8). None when the game would refuse it."""
    def number(part):
        part = part.strip()
        letters = {letter: value for value, letter in SIDE_LETTERS.items()}
        value = letters.get(part.upper()) or (int(part) if part.isdigit() else 0)
        return value if 1 <= value <= HIGHEST_SIDE else None

    low, dash, high = text.partition("-")
    value, most = number(low), number(high) if dash else 0
    if value is None or most is None or (dash and value >= most):
        return None
    return value, most


# An original card's side is one byte of the exe's tables (a .hext): its value, or a side drawn for each match, with the centre
# in the low half and how far it goes up and down in the high one: 0x27 = 7, 2 each way = 5 to 9, kept within 1 and S.
ANY_SIDE = 0xFF  # any value, written ?


def side_byte_range(byte: int):
    """(lowest, highest) of a side's byte: the same twice for a fixed side."""
    spread, centre = byte >> 4, byte & 15
    if not spread:
        return byte, byte
    return tuple(min(max(value, 1), HIGHEST_SIDE) for value in (centre - spread, centre + spread))


def side_byte(low: int, high: int):
    """The byte of a side drawn from low to high. None when there is none: the middle falls between two values (5-8)."""
    for spread in range(1, 16):
        for centre in range(1, HIGHEST_SIDE + 1):
            if side_byte_range(spread << 4 | centre) == (low, high):
                return spread << 4 | centre
    return None


def side_byte_text(byte: int) -> str:
    if byte == ANY_SIDE:
        return "?"
    low, high = side_byte_range(byte)
    return side_text(low, high if byte >> 4 and high > low else 0)


def parse_side_byte(text: str):
    """The byte of "7", "S", "5-9" or "?"; None when it cannot be written."""
    if text.strip() == "?":
        return ANY_SIDE
    side = parse_side(text)
    if side is None:
        return None
    return side_byte(*side) if side[1] else side[0]


def valid_side_byte(byte: int) -> bool:
    return byte <= HIGHEST_SIDE or byte >> 4 != 0


def parse_pictures(text: str, with_elements: bool = True):
    """[(picture number, element or "")] of "144:water, 145": None when the game would refuse it."""
    pictures = []
    for part in text.split(",") if text.strip() else []:
        number, colon, element = (piece.strip() for piece in part.partition(":"))
        element = element.lower()
        if (not number.isdigit() or not FIRST_NEW <= int(number) <= MAX_ID
                or int(number) in [picture for picture, _element in pictures]
                or (colon and (not with_elements or element not in ELEMENTS))):
            return None
        pictures.append((int(number), element))
    return pictures


def pictures_text(pictures) -> str:
    return ", ".join(f"{picture}:{element}" if element else str(picture) for picture, element in pictures)


def join_columns(columns) -> str:
    """id ; after ; ... with the trailing empty columns dropped and an empty one written ' ;'."""
    columns = list(columns)
    while columns and columns[-1] == "":
        columns.pop()
    return columns[0] + "".join(" ;" + (" " + column if column else "") for column in columns[1:])


@dataclass
class NewCard:
    """A new card (id 110-254), every column of its line."""
    card_id: int
    after: Optional[int]               # None = start
    top: int = 1
    down: int = 1
    left: int = 1
    right: int = 1
    element: str = "none"
    power: int = 0
    rarity: str = "normal"
    category: str = ""                 # "" = default: monster for normal, boss for rare
    art: int = 0                       # the vanilla card whose picture it shows, until it has its own
    name: str = "New card"
    source: str = ""                   # "" = its name
    refine_item: Optional[int] = None  # Card Mod recipe, None = cannot be refined
    refine_amount: int = 0
    refine_cost: int = 1
    top_most: int = 0                  # a side drawn for each match, from its value up to this one; 0 = fixed
    down_most: int = 0
    left_most: int = 0
    right_most: int = 0
    pictures: list = field(default_factory=list)  # [(picture number, element or "")], besides its own (its id)
    comments: list = field(default_factory=list)  # comment lines right above it in the file
    note: str = ""                     # what ends its line: "   # a comment"

    def most(self, side: str) -> int:
        return getattr(self, f"{side}_most")

    def shown_side(self, side: str) -> str:
        """The side as the game shows it before a match."""
        return "?" if self.most(side) else side_text(getattr(self, side))

    def effective_category(self) -> str:
        return self.category or ("boss" if self.rarity == "rare" else "monster")

    def is_rare(self) -> bool:
        return self.rarity == "rare"

    def line(self) -> str:
        after = "start" if self.after is None else str(self.after)
        columns = [str(self.card_id), after]
        columns += [side_text(getattr(self, side), self.most(side)) for side in SIDES]
        columns += [self.element, str(self.power), self.rarity, self.category, str(self.art), self.name, self.source]
        if self.refine_item is not None:
            columns += [str(self.refine_item), str(self.refine_amount), str(self.refine_cost)]
        else:
            columns += [""] * 3
        return join_columns(columns + [pictures_text(self.pictures)]) + self.note


@dataclass
class VanillaMove:
    """A vanilla card's line: moved right after `after`, and/or given a category, a picture, a name, a source."""
    card_id: int
    after: Optional[int]
    category: str = ""
    art: Optional[int] = None          # its own picture's number (110-254), None = the game's
    name: str = ""                     # "" = the game's
    source: str = ""                   # "" = its new name, or the game's
    pictures: list = field(default_factory=list)  # [(picture number, "")], more pictures besides art
    comments: list = field(default_factory=list)
    note: str = ""

    def only_moves(self) -> bool:
        return not (self.category or self.art is not None or self.name or self.source or self.pictures)

    def line(self) -> str:
        after = "start" if self.after is None else str(self.after)
        art = "" if self.art is None else str(self.art)
        return join_columns([str(self.card_id), after] + [""] * 7 + [self.category, art, self.name, self.source]
                            + [""] * 3 + [pictures_text(self.pictures)]) + self.note


class CardTable:
    """cards.csv: its lines (entries, in file order), the header comment, and the resulting display order."""

    def __init__(self):
        self.header = DEFAULT_HEADER
        self.entries = []        # NewCard / VanillaMove, file order
        self.trailing = []       # comment lines after the last entry
        self.errors = []         # "line N: why" of the lines skipped on load (kept as they are in the file)
        self.order = list(range(VANILLA_CARDS))
        self.__new = {}
        self.__vanilla = {}      # card id -> its VanillaMove

    # ---- reading -------------------------------------------------------------------------------------
    @classmethod
    def from_text(cls, text: str):
        table = cls()
        table.entries, table.errors = [], []
        header, pending, seen_entry = [], [], False
        for line_number, raw in enumerate(text.splitlines(), 1):
            code, hash_mark, comment = raw.partition("#")
            note = code[len(code.rstrip()):] + hash_mark + comment if hash_mark else ""
            code = code.strip()
            if not code:  # a comment or blank line: the header before the first line, else the next line's
                (pending if seen_entry else header).append(raw)
                continue
            entry, error = table.__parse(code, line_number)
            if error:
                table.errors.append(f"line {line_number}: {error}")
                (pending if seen_entry else header).append(raw)  # not lost: written back where it was
                continue
            seen_entry = True
            entry.comments, pending, entry.note = pending, [], note
            table.entries.append(entry)
            table.rebuild()
        table.header = "\n".join(header).rstrip("\n") + "\n" if header else DEFAULT_HEADER
        table.trailing = pending
        table.rebuild()
        return table

    @classmethod
    def read(cls, path: str):
        with open(path, encoding="utf-8") as handle:
            return cls.from_text(handle.read())

    def __parse(self, code: str, line_number: int):
        fields = [part.strip() for part in code.split(";")]
        fields += [""] * (NB_COLUMNS - len(fields))
        try:
            card_id = int(fields[0])
        except ValueError:
            return None, "id must be 0-254"
        if not 0 <= card_id <= MAX_ID:
            return None, "id must be 0-254"
        if fields[1].lower() == "start":
            after = None
        else:
            try:
                after = int(fields[1])
            except ValueError:
                return None, "after must be a card id or start"
            if not 0 <= after <= MAX_ID:
                return None, "after must be a card id or start"
            if after == card_id:
                return None, "a card cannot come after itself"
            if not self.exists(after):
                return None, f"after names card {after}, not defined above this line"
        if card_id < VANILLA_CARDS:
            if any(fields[index] for index in (2, 3, 4, 5, 6, 7, 8, 13, 14, 15)):
                return None, ("a vanilla card (0-109) can only be moved and given a category, a picture, a name and a"
                              " source")
            category = fields[9].lower()
            if category and category not in CATEGORIES:
                return None, "category must be monster, boss, gf or player"
            art = int(fields[10]) if fields[10].isdigit() else None
            if fields[10] and (art is None or not FIRST_NEW <= art <= MAX_ID):
                return None, "a vanilla card's art must be a picture number 110-254"
            if fields[11] and not valid_name(fields[11]):
                return None, f"name must be 1-20 characters among {NAME_HELP}"
            if fields[12] and not valid_name(fields[12], SOURCE_MAX):
                return None, f"source must be up to 40 characters among {NAME_HELP}"
            pictures = parse_pictures(fields[16], with_elements=False)
            if pictures is None or (pictures and art is None):
                return None, PICTURES_ERROR
            return VanillaMove(card_id, after, category, art, fields[11], fields[12], pictures), None
        if card_id in self.__new:
            return None, f"card {card_id} defined twice"
        sides = []
        for text in fields[2:6]:
            side = parse_side(text)
            if side is None:
                return None, "top, down, left, right must be 1-10, A or S, or a range such as 5-8"
            sides.append(side)
        element = fields[6].lower()
        if element not in ELEMENTS:
            return None, "element must be none fire ice thunder earth poison wind water holy"
        if not fields[7].isdigit() or int(fields[7]) > 255:
            return None, "power must be 0-255"
        rarity = fields[8].lower()
        if rarity not in RARITIES:
            return None, "rarity must be normal or rare"
        category = fields[9].lower()
        if category and category not in CATEGORIES:
            return None, "category must be monster, boss, gf or player"
        if not fields[10].isdigit() or int(fields[10]) >= VANILLA_CARDS:
            return None, "art must be a vanilla card id 0-109"
        if not valid_name(fields[11]):
            return None, f"name must be 1-20 characters among {NAME_HELP}"
        if fields[12] and not valid_name(fields[12], SOURCE_MAX):
            return None, f"source must be up to 40 characters among {NAME_HELP}"
        pictures = parse_pictures(fields[16])
        if pictures is None:
            return None, PICTURES_ERROR
        card = NewCard(card_id, after, *(value for value, _most in sides), element=element, power=int(fields[7]),
                       rarity=rarity, category=category, art=int(fields[10]), name=fields[11], source=fields[12],
                       pictures=pictures, **{f"{side}_most": most for side, (_value, most) in zip(SIDES, sides)})
        if fields[13] or fields[14] or fields[15]:
            try:
                item, amount = int(fields[13]), int(fields[14])
                cost = int(fields[15]) if fields[15] else 1
            except ValueError:
                return None, "Card Mod: refine_item 1-255, refine_amount 1-255, refine_cost 1-100 (default 1)"
            if not (1 <= item <= 255 and 1 <= amount <= 255 and 1 <= cost <= 100):
                return None, "Card Mod: refine_item 1-255, refine_amount 1-255, refine_cost 1-100 (default 1)"
            card.refine_item, card.refine_amount, card.refine_cost = item, amount, cost
        return card, None

    # ---- the order ------------------------------------------------------------------------------------
    def rebuild(self):
        """The display order and the lookups, from the entries (applied in file order, like the DLL)."""
        order = list(range(VANILLA_CARDS))
        self.__new, self.__vanilla = {}, {}
        for entry in self.entries:
            if isinstance(entry, NewCard):
                self.__new[entry.card_id] = entry
            else:
                self.__vanilla[entry.card_id] = entry
            if entry.card_id in order:
                order.remove(entry.card_id)
            if entry.after is None:
                order.insert(0, entry.card_id)
            elif entry.after in order:
                order.insert(order.index(entry.after) + 1, entry.card_id)
            else:  # its "after" card is not placed (bad table): at the end, like nothing better
                order.append(entry.card_id)
        self.order = order

    def exists(self, card_id: int) -> bool:
        return 0 <= card_id < VANILLA_CARDS or card_id in self.__new

    def new_card(self, card_id: int) -> Optional[NewCard]:
        return self.__new.get(card_id)

    def new_cards(self):
        return [entry for entry in self.entries if isinstance(entry, NewCard)]

    def is_rare(self, card_id: int) -> bool:
        card = self.__new.get(card_id)
        if card is not None:
            return card.is_rare()
        return VANILLA_NORMAL <= card_id < VANILLA_CARDS

    def category_of(self, card_id: int) -> str:
        card = self.__new.get(card_id)
        if card is not None:
            return card.effective_category()
        line = self.__vanilla.get(card_id)
        return (line.category if line is not None else "") or vanilla_category(card_id)

    def vanilla_line(self, card_id: int) -> Optional[VanillaMove]:
        """The line of a vanilla card, None when the file has none."""
        return self.__vanilla.get(card_id)

    def name_of(self, card_id: int) -> str:
        """The name the table gives a card, "" for a vanilla card that keeps the game's."""
        line = self.__new.get(card_id) or self.__vanilla.get(card_id)
        return line.name if line is not None else ""

    def picture_of(self, card_id: int) -> Optional[int]:
        """The number of the card's own picture (110-254): a new card's id, what a vanilla card's line gives, or None."""
        if card_id in self.__new:
            return card_id
        line = self.__vanilla.get(card_id)
        return line.art if line is not None else None

    def pictures_of(self, card_id: int) -> list:
        """[(number, element or "")] of the other pictures the game also shows for this card."""
        line = self.__new.get(card_id) or self.__vanilla.get(card_id)
        return line.pictures if line is not None else []

    def count(self) -> int:
        return len(self.order)

    def levels(self) -> int:
        return (len(self.order) + CARDS_PER_LEVEL - 1) // CARDS_PER_LEVEL

    def level_cards(self, level: int):
        """Card ids of level `level` (0 = level 1), in display order."""
        return self.order[level * CARDS_PER_LEVEL:(level + 1) * CARDS_PER_LEVEL]

    def level_of(self, card_id: int) -> int:
        """1-based level of a card, 0 when it does not exist."""
        if card_id not in self.order:
            return 0
        return self.order.index(card_id) // CARDS_PER_LEVEL + 1

    def free_id(self) -> Optional[int]:
        """The first id no new card has and no card shows as a picture (a new card's own picture has its id)."""
        used = {card.card_id for card in self.new_cards()}
        for entry in self.entries:
            used.update(picture for picture, _element in entry.pictures)
            if isinstance(entry, VanillaMove):
                used.add(entry.art)
        return next((card_id for card_id in range(FIRST_NEW, MAX_ID + 1) if card_id not in used), None)

    # ---- editing ---------------------------------------------------------------------------------------
    def add_new_card(self, after: Optional[int], **values) -> NewCard:
        """A new card right after `after` (None = start), with the first free id."""
        card_id = self.free_id()
        if card_id is None:
            raise ValueError("no free card id left (110-254 are all used)")
        card = NewCard(card_id, after, **values)
        self.entries.append(card)
        self.rebuild()
        return card

    def move(self, card_id: int, after: Optional[int]):
        """Put a card right after `after` (None = start): a new card's own line changes; a vanilla card gets
        (or updates) its move line. The entries are re-sorted so every "after" is defined above its line."""
        if after == card_id:
            raise ValueError("a card cannot come after itself")
        place = self.order.index(card_id)
        previous = self.order[place - 1] if place else None
        for other in self.entries:  # the cards placed right after it stay where they are
            if other.after == card_id and other.card_id != card_id:
                other.after = previous
        entry = next((entry for entry in self.entries if entry.card_id == card_id), None)
        if entry is None:
            if card_id >= VANILLA_CARDS:
                raise ValueError(f"no card {card_id}")
            entry = VanillaMove(card_id, after)
            self.entries.append(entry)
        entry.after = after
        self.__sort_entries()
        self.rebuild()

    def set_order(self, order, names=None):
        """Give the cards this order (every card of the present one): one line for each card, after the one above, as Cronos's
        cards.csv is written. A level's title ("# --- Level 5") stays at the level's first card; a card's other comments follow
        it. names (id -> name) comments the line of a vanilla card that had none."""
        order = list(order)
        if sorted(order) != sorted(self.order):
            raise ValueError("the same cards, in another order")
        if order == self.order:
            return
        # The first level's title is above the first line: read as the end of the header, where it stays.
        in_header = any(LEVEL_TITLE.match(line) for line in self.header.splitlines())
        titles = {}
        for entry in self.entries:
            for comment in entry.comments:
                title = LEVEL_TITLE.match(comment)
                if title:
                    titles[int(title.group(1))] = comment
            entry.comments = [comment for comment in entry.comments if not LEVEL_TITLE.match(comment)]
        by_id = {entry.card_id: entry for entry in self.entries}
        self.entries, previous = [], None
        for slot, card_id in enumerate(order):
            entry = by_id.get(card_id)
            if entry is None:
                name = (names or {}).get(card_id, "")
                entry = VanillaMove(card_id, previous, note=f"   # {name}" if name else "")
            entry.after = previous
            level = slot // CARDS_PER_LEVEL + 1
            if (titles or in_header) and slot % CARDS_PER_LEVEL == 0 and not (in_header and level == 1):
                entry.comments = [titles.get(level, f"# --- Level {level}")] + entry.comments
            self.entries.append(entry)
            previous = card_id
        self.rebuild()

    def remove_new_card(self, card_id: int):
        """Drop a new card; the lines placed after it follow the card it came after."""
        card = self.__new.get(card_id)
        if card is None:
            return
        for entry in self.entries:
            if entry.after == card_id:
                entry.after = card.after
        place = self.entries.index(card)
        below = self.entries[place + 1].comments if place + 1 < len(self.entries) else self.trailing
        below[:0] = card.comments  # a level's title, a line that could not be read: not the card's
        self.entries.remove(card)
        self.__sort_entries()
        self.rebuild()

    def set_category(self, card_id: int, category: str):
        """A card's category ("" = its default). For a vanilla card it is kept on its move line (made at
        its current place when it has none, dropped again when it neither moves nor has a category)."""
        card = self.__new.get(card_id)
        if card is not None:
            card.category = category
        else:
            entry = next((entry for entry in self.entries if entry.card_id == card_id), None)
            if entry is None:
                if not category or category == vanilla_category(card_id):
                    return
                place = self.order.index(card_id)
                entry = VanillaMove(card_id, self.order[place - 1] if place else None)
                self.entries.append(entry)
            entry.category = "" if category == vanilla_category(card_id) else category
            if entry.only_moves() and self.__is_in_vanilla_place(entry):
                self.entries.remove(entry)
            self.__sort_entries()
        self.rebuild()

    def __is_in_vanilla_place(self, entry: VanillaMove) -> bool:
        return entry.after == (entry.card_id - 1 if entry.card_id else None)

    def __sort_entries(self):
        """Keep the file order valid: each line's "after" card is a vanilla one or defined above. Lines keep
        their relative order otherwise."""
        placed, ordered, waiting = set(range(VANILLA_CARDS)), [], list(self.entries)
        while waiting:
            for entry in waiting:
                if entry.after is None or entry.after in placed or entry.after < VANILLA_CARDS:
                    ordered.append(entry)
                    placed.add(entry.card_id)
                    waiting.remove(entry)
                    break
            else:  # a loop of "after": keep the rest as they were
                ordered += waiting
                break
        self.entries = ordered

    # ---- writing ---------------------------------------------------------------------------------------
    def to_text(self) -> str:
        lines = [self.header.rstrip("\n")]
        for entry in self.entries:
            lines += entry.comments
            lines.append(entry.line())
        lines += self.trailing
        return "\n".join(lines).rstrip("\n") + "\n"

    def write(self, path: str):
        with open(path, "w", encoding="utf-8", newline="\r\n") as handle:
            handle.write(self.to_text())


# ---- the new cards' own pictures (cronos/cardart/art_NN.tim, see Cronos DllCreator/MoreCards/tools) -----
ART_PAGE_SIZE = 51200    # a mngrp 48-57 page picture: TIM 8 bpp, 256x192 (11 pictures + the card back)


def art_folder(csv_path: str) -> str:
    """<mod>/cronos/cardart, next to <mod>/cronos/cards.csv."""
    return os.path.join(os.path.dirname(csv_path), "cardart")


def read_art_page(data: bytes):
    """The 11 pictures of an art page (PIL RGBA images, 64x64), None for an empty slot (all colour 0)."""
    from PIL import Image
    if len(data) < 20 + 512 + 12 + 256 * 192:
        return [None] * CARDS_PER_LEVEL
    magic, flags = struct.unpack_from("<II", data, 0)
    if magic != 0x10 or flags & 7 != 1:
        return [None] * CARDS_PER_LEVEL
    clut_length = struct.unpack_from("<I", data, 8)[0]
    colours = struct.unpack_from("<256H", data, 20)
    palette = []
    for colour in colours:
        red, green, blue = (colour & 31) << 3, ((colour >> 5) & 31) << 3, ((colour >> 10) & 31) << 3
        palette.append((red, green, blue, 255))
    image_start = 8 + clut_length + 12
    width = struct.unpack_from("<H", data, 8 + clut_length + 8)[0] * 2
    pixels = data[image_start:image_start + width * 192]
    pictures = []
    for slot in range(CARDS_PER_LEVEL):
        x0, y0 = (slot % 4) * 64, (slot // 4) * 64
        indexes = [pixels[(y0 + y) * width + x0 + x] for y in range(64) for x in range(64)]
        if not any(indexes):
            pictures.append(None)
            continue
        image = Image.new("RGBA", (64, 64))
        image.putdata([palette[index] for index in indexes])
        pictures.append(image)
    return pictures


def read_match_picture(data: bytes):
    """A card's picture in a match (TIM 8 bpp 64x64, colour 0 transparent): PIL RGBA, None when it is not one."""
    from PIL import Image
    if len(data) < 20 or struct.unpack_from("<I", data, 0)[0] != 0x10 or struct.unpack_from("<I", data, 4)[0] & 15 != 9:
        return None
    clut_length = struct.unpack_from("<I", data, 8)[0]
    image_start = 8 + clut_length + 12
    if len(data) < image_start + 64 * 64 or struct.unpack_from("<HH", data, image_start - 4) != (32, 64):
        return None
    colours = struct.unpack_from(f"<{(clut_length - 12) // 2}H", data, 20)
    palette = [((colour & 31) << 3, ((colour >> 5) & 31) << 3, ((colour >> 10) & 31) << 3, 255 if index else 0)
               for index, colour in enumerate(colours)]
    pixels = data[image_start:image_start + 64 * 64]
    if max(pixels) >= len(palette):
        return None
    image = Image.new("RGBA", (64, 64))
    image.putdata([palette[pixel] for pixel in pixels])
    return image


def hd_picture(csv_path: str, number: int):
    """The HD picture of a card in a match (<mod>/mods/Textures/morecards/card_NNN_00.png), None when it has none."""
    from PIL import Image
    mod = os.path.dirname(os.path.dirname(csv_path))
    path = os.path.join(mod, "mods", "Textures", "morecards", f"card_{number}_00.png")
    try:
        with Image.open(path) as image:
            return image.convert("RGBA").resize((256, 256), Image.LANCZOS)
    except OSError:
        return None


def own_pictures(csv_path: str):
    """{picture number: 64x64 PIL image} next to cards.csv. A new card's picture has its id for number. The picture is
    the match's (game_NNN.tim: its frame, no background), like the vanilla cards'; else the Cards menu's (art_NN.tim)."""
    folder = art_folder(csv_path)
    pictures = {}
    if not os.path.isdir(folder):
        return pictures
    for name in sorted(os.listdir(folder)):
        if not (name.lower().startswith("art_") and name.lower().endswith(".tim")):
            continue
        try:
            page = int(name[4:-4])
            with open(os.path.join(folder, name), "rb") as handle:
                slots = read_art_page(handle.read())
        except (ValueError, OSError):
            continue
        for slot, picture in enumerate(slots):
            if picture is not None:
                pictures[FIRST_NEW + page * CARDS_PER_LEVEL + slot] = picture
    for number in range(FIRST_NEW, MAX_ID + 1):
        try:
            with open(os.path.join(folder, f"game_{number}.tim"), "rb") as handle:
                picture = read_match_picture(handle.read())
        except OSError:
            continue
        if picture is not None:
            pictures[number] = picture
    return pictures
