"""
The Cronos new cards table (cards.csv of Cronos' MoreCards.dll, <mod>/cronos/cards.csv), read and written
here the way the DLL reads it (Cronos DllCreator/MoreCards/src/cardtable.cpp).

The Cards menu is one ordered list cut into levels of 11 cards; vanilla order = ids 0-109. Each line of the
file adds a new card (id 110-254) or moves a vanilla card (id 0-109) right after the card named in "after"
(a card id, or "start"): everything after it shifts by one place. A vanilla card's line may also give it a
category (the Cards menu's label and total). Columns:

    id ; after ; top ; down ; left ; right ; element ; power ; rarity ; category ; art ; name ; source ;
    refine_item ; refine_amount ; refine_cost

No Qt here: the table, its order and levels, and the new cards' own pictures (cronos/cardart/art_NN.tim
next to the cronos folder holding cards.csv, see own_pictures).
"""
import os
import struct
from dataclasses import dataclass, field
from typing import Optional

VANILLA_CARDS = 110        # ids 0-109
VANILLA_NORMAL = 77        # ids 0-76 counted, 77-109 rare
FIRST_NEW = 110
MAX_ID = 254               # card ids are bytes; 255 = no card
CARDS_PER_LEVEL = 11
NAME_MAX = 20
SOURCE_MAX = 40

ELEMENTS = ["none", "fire", "ice", "thunder", "earth", "poison", "wind", "water", "holy"]
RARITIES = ["normal", "rare"]
CATEGORIES = ["monster", "boss", "gf", "player"]
CATEGORY_LABELS = {"monster": "Monster", "boss": "Boss", "gf": "GF", "player": "Player"}
NAME_CHARACTERS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 !-.,':")

DEFAULT_HEADER = """# MoreCards.dll card table: <game folder>\\cronos\\cards.csv (written by FF8UltimateEditor, CC Group)
#
# The game's Cards menu is one ordered list cut into levels of 11 cards. Vanilla order = ids 0-109.
# Each line adds a new card (id 110-254) or moves a vanilla card (id 0-109) right after the card named in
# "after" (a card id, or "start" for the very first place). Everything after it shifts by one place.
#
# id ; after ; top ; down ; left ; right ; element ; power ; rarity ; category ; art ; name ; source ; refine_item ; refine_amount ; refine_cost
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


def side_text(value: int) -> str:
    return "A" if value == 10 else str(value)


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
    comments: list = field(default_factory=list)  # comment lines right above it in the file

    def effective_category(self) -> str:
        return self.category or ("boss" if self.rarity == "rare" else "monster")

    def is_rare(self) -> bool:
        return self.rarity == "rare"

    def line(self) -> str:
        after = "start" if self.after is None else str(self.after)
        columns = [str(self.card_id), after, side_text(self.top), side_text(self.down), side_text(self.left),
                   side_text(self.right), self.element, str(self.power), self.rarity, self.category,
                   str(self.art), self.name, self.source]
        if self.refine_item is not None:
            columns += [str(self.refine_item), str(self.refine_amount), str(self.refine_cost)]
        return join_columns(columns)


@dataclass
class VanillaMove:
    """A vanilla card's line: moved right after `after`, and/or given a category."""
    card_id: int
    after: Optional[int]
    category: str = ""
    comments: list = field(default_factory=list)

    def line(self) -> str:
        after = "start" if self.after is None else str(self.after)
        return join_columns([str(self.card_id), after] + [""] * 7 + [self.category])


class CardTable:
    """cards.csv: its lines (entries, in file order), the header comment, and the resulting display order."""

    def __init__(self):
        self.header = DEFAULT_HEADER
        self.entries = []        # NewCard / VanillaMove, file order
        self.trailing = []       # comment lines after the last entry
        self.errors = []         # "line N: why" of the lines skipped on load
        self.order = list(range(VANILLA_CARDS))
        self.__new = {}
        self.__vanilla_category = {}

    # ---- reading -------------------------------------------------------------------------------------
    @classmethod
    def from_text(cls, text: str):
        table = cls()
        table.entries, table.errors = [], []
        header, pending, seen_entry = [], [], False
        for line_number, raw in enumerate(text.splitlines(), 1):
            code = raw.split("#", 1)[0].strip()
            if not code:  # a comment or blank line: the header before the first line, else the next line's
                (pending if seen_entry else header).append(raw)
                continue
            entry, error = table.__parse(code, line_number)
            if error:
                table.errors.append(f"line {line_number}: {error}")
                continue
            seen_entry = True
            entry.comments, pending = pending, []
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
        fields += [""] * (16 - len(fields))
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
            if any(fields[index] for index in range(2, 16) if index != 9):
                return None, "a vanilla card (0-109) can only be moved and given a category"
            category = fields[9].lower()
            if category and category not in CATEGORIES:
                return None, "category must be monster, boss, gf or player"
            return VanillaMove(card_id, after, category), None
        if card_id in self.__new:
            return None, f"card {card_id} defined twice"
        sides = []
        for text in fields[2:6]:
            value = 10 if text.upper() == "A" else (int(text) if text.isdigit() else 0)
            if not 1 <= value <= 10:
                return None, "top, down, left, right must be 1-10 or A"
            sides.append(value)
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
            return None, "name must be 1-20 characters among letters, digits, space and ! - . , ' :"
        if fields[12] and not valid_name(fields[12], SOURCE_MAX):
            return None, "source must be up to 40 characters among letters, digits, space and ! - . , ' :"
        card = NewCard(card_id, after, *sides, element=element, power=int(fields[7]), rarity=rarity,
                       category=category, art=int(fields[10]), name=fields[11], source=fields[12])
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
        self.__new, self.__vanilla_category = {}, {}
        for entry in self.entries:
            if isinstance(entry, NewCard):
                self.__new[entry.card_id] = entry
            elif entry.category:
                self.__vanilla_category[entry.card_id] = entry.category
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
        return self.__vanilla_category.get(card_id) or vanilla_category(card_id)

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
        for card_id in range(FIRST_NEW, MAX_ID + 1):
            if card_id not in self.__new:
                return card_id
        return None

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

    def remove_new_card(self, card_id: int):
        """Drop a new card; the lines placed after it follow the card it came after."""
        card = self.__new.get(card_id)
        if card is None:
            return
        for entry in self.entries:
            if entry.after == card_id:
                entry.after = card.after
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
            if not entry.category and self.__is_in_vanilla_place(entry):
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


def own_pictures(csv_path: str):
    """{card id: 64x64 PIL image} of the new cards that have their own picture next to cards.csv."""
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
    return pictures
