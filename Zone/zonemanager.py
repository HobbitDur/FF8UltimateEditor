import os
import re
import struct

from FF8GameData.gamedata import GameData
# The 68-byte entry format and the shared mngrp render source live in FF8GameData,
# so both the Zone (mmag.bin) and Moomba (mmag2.bin) editors build on them.
from FF8GameData.menu.magpage import MagPageEntry, OverlaySlot, UNUSED_ID
from FF8GameData.menu.magpagemanager import TEXTURE_CATEGORIES, MagPageManager
from FF8GameData.menu.magpicture import (ADDED_FIRST_SLOT, ADDED_LAST_SLOT, PC_PICTURE_FILES, TEMPLATE_SLOT,
                                         encode_picture_tim, is_added_slot, is_page_picture_tim, pc_picture_file_name,
                                         picture_from_indices, quantize_picture, replace_picture_tim,
                                         slot_picture, write_picture_tex)
from FF8GameData.menu.mngrp.string.sectionstring import SectionString
from FF8GameData.menu.mngrp.tkmnmes.sectiontkmnmes import SectionTkmnmes
from Zone.zoneexevalues import ZoneExeValues

BOOK_TEXT_FIRST_RAW_FILE = 87  # text file index n loads mngrp.bin raw file 87 + n

# kernel.bin Duel (Zell limit break) section: the header is a flat table of u32
# section offsets, and the Duel one lives in the slot at 0x5C. Each of the 10
# moves is a 32-byte FF8KernelZellLimitDuell whose button sequence is 5 u16 at
# offset 16, terminated by 0xFFFF (Menu_ItemMagazine_DrawPage walks it that way).
DUEL_SECTION_OFFSET_SLOT = 0x5C
DUEL_ENTRY_SIZE = 32
DUEL_NB_MOVE = 10
DUEL_SEQUENCE_OFFSET = 16
DUEL_SEQUENCE_MAX = 5
DUEL_SEQUENCE_END = 0xFFFF

# A Duel button code is a pad bitmask. The engine masks out bits 8-11 (Select,
# L3, R3, Start - never part of a combo), takes the lowest bit still set, and
# adds 128 to get the icon.sp1 id: 128-131 = L2/R2/L1/R1, 132-135 = the four face
# buttons, 140-143 = the four d-pad directions.
BUTTON_CODE_MASK = 0xF0FF
BUTTON_ICON_FIRST = 128

# The item's type icon: byte_B88024 in the exe maps the mitem.bin row's item type
# to one of 7 icons, and the draw adds 223 to reach the icon.sp1 id.
ITEM_TYPE_ICON_TABLE = (0, 0, 0, 1, 1, 1, 2, 3, 4, 5, 6, 1,
                        3, 3, 3, 3, 6, 1, 1, 6, 6, 0, 0, 0)
ITEM_TYPE_ICON_FIRST = 223

# The footer line both readers draw when the entry's footer flag is set, the scroll hint of the
# multi-page books, a tkmnmes3.bin string: Menu_Magazine_Draw (the Tutorial menu's books) draws
# getMenuString(1, 13, 28) "... to go to Tutorial", Menu_ItemMagazine_Draw (a magazine used from
# the Item menu) getMenuString(1, 9, 22) "... to go to Item screen".
FOOTER_RAW_FILE = 2  # tkmnmes3.bin
FOOTER_SECTION = 13
FOOTER_INDEX = 28
ITEM_FOOTER_SECTION = 9
ITEM_FOOTER_INDEX = 22
# mitem.bin: an item of type 9 is a magazine, bytes 2-3 its first and last mmag.bin page
MAGAZINE_ITEM_TYPE = 9
LAST_VANILLA_MAGAZINE_PAGE = 42  # Occult Fan IV: the pages after it are the Tutorial menu's

# Inline {Icon} codes (0x05 + code), as Text_IconCodeToSpriteId (0x49F930) resolves them:
# 0x20-0x2F are the pad buttons, through the player's key config (by default icon.sp1 id
# 128 + code - 0x20, the PlayStation pad set), 0x30-0x3F the icon id code + 80, and from 0x40
# a table of the exe (not loaded here).
BUTTON_ICON_CODES = range(0x20, 0x30)
DIRECT_ICON_CODES = range(0x30, 0x40)
DIRECT_ICON_SHIFT = 80

WEAPONS_MONTHLY_ISSUES = ["1st", "March", "April", "May", "June", "July", "August"]
OCCULT_FAN_ISSUES = ["I", "II", "III", "IV"]

# Kernel Duel move list order (byte 0x1A) and savemap Angelo move order (byte 0x1B).
DUEL_MOVE_NAMES = ["Punch Rush", "Booya", "Heel Drop", "Mach Kick", "Dolphin Blow",
                   "Meteor Strike", "Burning Rave", "Meteor Barret", "Different Beat",
                   "My Final Heaven"]
ANGELO_MOVE_NAMES = ["Angelo Rush", "Angelo Recover", "Angelo Reverse", "Angelo Search",
                     "Angelo Cannon", "Angelo Strike", "Invincible Moon", "Wishing Star"]


class ZoneManager(MagPageManager):
    """mmag.bin editor logic (in-menu magazine page definitions).

    Named after Zone, the Forest Owls member and devoted collector of "The Girl
    Next Door" magazine — no one in FF8 cares more about magazine pages.

    mmag.bin is an array of 68-byte entries with no header (69 entries in the
    English PC release): each entry is one page view of the item-menu magazines
    (Weapons Monthly, Combat King, Pet Pals, Occult Fan) or the tutorial-menu
    books (whose entry ranges come from mtmag.bin, see the Piet tool).

    The full magazine page is drawn, so every DRAWS_* layer stays on (inherited)."""

    FILE_LABEL = "mmag.bin"

    # The pages of the English PC release: the items, mtmag.bin and the menu code point at them by
    # number, so only the pages added after them can be removed.
    VANILLA_ENTRY_COUNT = 69
    # A page number is one byte everywhere: mitem.bin's first/last page of a magazine, mtmag.bin's
    # ranges and the reader's current page (Menu_ItemMagazine_Draw). The game sizes its copy of
    # mmag.bin by the file (Menu_LoadFile, 0x4B9530), so up to 256 pages work.
    MAX_ENTRY_COUNT = 256

    def __init__(self, game_data: GameData):
        super().__init__(game_data)
        # The weapon names come only from a kernel.bin (set_weapon_names) - none built in.
        self.weapon_name_list = []
        self._book_text_cache = {}
        # mngrp.bin as an editable model (book text, page pictures), loaded with it - see load_mngrp
        self.mngrp_model = None
        self.mngrp_edited = False
        self._pictures = {}  # slot -> (palette, indices, TIM bytes) of a picture replaced, not saved yet
        # The unlock block only draws with these: kernel.bin gives Zell's Duel button
        # sequences, mwepon.bin the weapon remodel item lists. Loaded on demand.
        self._duel_sequences = None
        self._weapon_upgrades = None
        # icon.sp1 (+ icon.TEX) draws the unlock block's icons, mitem.bin says
        # which type icon an item uses.
        self._icons = None
        self._icon_tex = None
        self._icon_cache = {}
        self._menu_items = None
        # The values the readers hardcode in FF8_EN.exe (footer, line height, Duel and remodel
        # spacing): vanilla, or edited and saved as a .hext - see Zone.zoneexevalues
        self.exe_values = ZoneExeValues()

    def load_exe(self, exe_path):
        """Read the hardcoded values from an FF8_EN.exe (ValueError for another exe): edits are dropped."""
        with open(exe_path, "rb") as exe_file:
            exe = exe_file.read()
        try:
            self.exe_values.load_exe(exe)
        except (struct.error, IndexError) as error:
            raise ValueError(f"not an FF8 exe ({error})") from error

    def set_weapon_names(self, names):
        """Name the weapons from a kernel.bin (an empty list: none open)."""
        self.weapon_name_list = list(names)

    def _on_mngrp_loaded(self):
        self._book_text_cache = {}

    # --- editing mngrp.bin: the book text and the page pictures --------------------------------
    #
    # The render reads mngrp.bin as raw bytes (MagPageManager); the edits go through a full
    # MngrpManager model of the same file, which save_mngrp writes back (only the sections changed,
    # the others as loaded). An edited slot's bytes are served from the model, so the preview
    # shows the edit straight away.

    def load_mngrp(self, mngrp_path, mngrphd_path=""):
        from FF8GameData.menu.mngrp.mngrpmanager import MngrpManager
        MagPageManager.load_mngrp(self, mngrp_path, mngrphd_path)
        if not mngrphd_path:
            mngrphd_path = os.path.join(os.path.dirname(mngrp_path), "mngrphd.bin")
        if not self.game_data.mngrp_data_json:
            self.game_data.load_mngrp_data()
        model = MngrpManager(self.game_data)
        model.load_file(mngrphd_path, mngrp_path)
        self.mngrp_model = model
        self.mngrp_edited = False
        self._pictures = {}

    @property
    def menu_folder(self):
        return os.path.dirname(self.mngrp_model.mngrp_path) if self.mngrp_model else ""

    def get_raw_file(self, raw_file):
        if raw_file in self._pictures:
            return self._pictures[raw_file][2]
        return MagPageManager.get_raw_file(self, raw_file)

    def _book_text_section(self, text_file_index):
        """The model's string section of book text file `text_file_index` (None if not one)."""
        from FF8GameData.menu.mngrp.string.sectionstring import SectionString
        if self.mngrp_model is None:
            return None
        sections = self.mngrp_model.mngrp.get_section_list()
        raw_file = BOOK_TEXT_FIRST_RAW_FILE + text_file_index
        if not 0 <= raw_file < len(sections) or not isinstance(sections[raw_file], SectionString):
            return None
        return sections[raw_file]

    def can_add_book_text(self, text_file_index=0):
        section = self._book_text_section(text_file_index)
        return section is not None and len(section.get_text_list()) < section.get_max_text_count()

    def add_book_text(self, text="", text_file_index=0):
        """Append a line to a book text section; returns its id (what a text overlay points at),
        None when the section is full or mngrp.bin is not loaded."""
        if not self.can_add_book_text(text_file_index):
            return None
        section = self._book_text_section(text_file_index)
        section.get_text_section().add_text(bytearray())
        section.get_text_list()[-1].set_str(self.to_game_text(text))
        self._book_text_edited(text_file_index)
        return len(section.get_text_by_slot()) - 1 + self._missing_slots(section)

    @staticmethod
    def _missing_slots(section):
        """An added line has no offset slot until the section is saved: it is the next id."""
        return len(section.get_text_list()) - section.get_text_section().section_data_linked.get_nb_offset_not_empty()

    def set_book_text(self, text_id, text, text_file_index=0):
        """Change the line with id `text_id` (every page showing it shows the new text). False when
        there is no such line."""
        section = self._book_text_section(text_file_index)
        if section is None:
            return False
        text_list = section.get_text_list()
        position = self._text_position(section, text_id)
        if position is None or position >= len(text_list):
            return False
        game_text = self.to_game_text(text)
        if text_list[position].get_str() == game_text:
            return True
        text_list[position].set_str(game_text)
        self._book_text_edited(text_file_index)
        return True

    @staticmethod
    def _text_position(section, text_id):
        """Index in the text list of the line with id `text_id` (ids count the empty slots, the
        text list skips them; the lines added since the load come after every slot)."""
        offsets = section.get_text_section().section_data_linked.get_all_offset()
        if 0 <= text_id < len(offsets):
            if offsets[text_id] == 0:
                return None
            return sum(1 for offset in offsets[:text_id] if offset != 0)
        return text_id - (len(offsets) - section.get_text_section().section_data_linked.get_nb_offset_not_empty())

    def _book_text_edited(self, text_file_index):
        self._book_text_cache.pop(text_file_index, None)
        self.mngrp_edited = True

    @staticmethod
    def to_game_text(text):
        """Editor text -> FF8 text: a real line break is the game's {\\n}."""
        return text.replace("\r\n", "\n").replace("\n", "\\n")

    @staticmethod
    def to_editor_text(text):
        return text.replace("\\n", "\n")

    def has_slot(self, raw_file):
        """Whether mngrp.bin holds something in that raw slot (an added picture not saved yet too)."""
        if self.mngrp_model is None:
            return False
        entries = self.mngrp_model.mngrphd.get_entry_list()
        return 0 <= raw_file < len(entries) and not entries[raw_file].invalid_value

    def has_added_picture(self, raw_file):
        """Whether slot `raw_file` holds a picture added for FFNx's AddMorePictures: a 256x192 page
        picture past the game's ones. The game's own 188-205 hold other data, not pictures."""
        if not (is_added_slot(raw_file) and self.has_slot(raw_file)):
            return False
        return is_page_picture_tim(self.mngrp_model.mngrp.get_section_list()[raw_file].get_data_hex())

    def can_replace_picture(self, raw_file):
        """A picture the PC game shows: one of its 30, or an added one (FFNx's AddMorePictures)."""
        if raw_file in PC_PICTURE_FILES:
            return self.mngrp_model is not None
        return self.has_added_picture(raw_file)

    def free_picture_slots(self):
        """The slots a new picture can take: empty, past the game's pictures and after every slot
        mngrp.bin uses, so no other section moves."""
        if self.mngrp_model is None:
            return []
        return [slot for slot in self.mngrp_model.free_slots_after(ADDED_FIRST_SLOT) if slot <= ADDED_LAST_SLOT]

    def add_picture(self, image):
        """Add a new picture (256x192) in the first free slot, its TIM in mngrp.bin now and its
        menu/magNNN.TEX at save_mngrp; returns the slot. In game it needs FFNx's AddMorePictures.
        Raises ValueError when no slot is free or the image cannot be a page picture."""
        free = self.free_picture_slots()
        if not free:
            raise ValueError(f"mngrp.bin has no free slot left for a picture (slots {ADDED_FIRST_SLOT}-"
                             f"{ADDED_LAST_SLOT} after the last one it uses)")
        palette, indices = quantize_picture(image)
        template = bytes(self.mngrp_model.mngrp.get_section_list()[TEMPLATE_SLOT].get_data_hex())
        tim = encode_picture_tim(palette, indices, template)
        slot = free[0]
        self.mngrp_model.add_raw_section(slot, tim)
        self._pictures[slot] = (palette, indices, tim)
        self.mngrp_edited = True
        return slot

    def replace_picture(self, raw_file, image):
        """Replace the picture of slot `raw_file` (one the PC game shows) with a 256x192 image: the
        mngrp copy now, the .TEX at save_mngrp. Raises ValueError for a slot or image that cannot be."""
        if not self.can_replace_picture(raw_file):
            raise ValueError(f"mngrp slot {raw_file} has no picture on PC: the game's are mag00-19.TEX "
                             f"and mc00-09.TEX, an added one is made with Add new picture")
        palette, indices = quantize_picture(image)
        tim = replace_picture_tim(self.mngrp_model, raw_file, palette, indices)
        self._pictures[raw_file] = (palette, indices, tim)
        self.mngrp_edited = True

    def picture(self, raw_file):
        """(image, where it comes from) of a picture slot: a replacement not saved yet, else what
        the PC game shows (the .TEX), else the mngrp copy."""
        if raw_file in self._pictures:
            palette, indices, _tim = self._pictures[raw_file]
            return picture_from_indices(palette, indices), "replacement, written at the next Save"
        return slot_picture(self.menu_folder, raw_file, bytes(MagPageManager.get_raw_file(self, raw_file)))

    def save_mngrp(self):
        """Write the book text and picture edits: mngrp.bin + mngrphd.bin, and each replaced
        picture's .TEX. Returns the problems (a .TEX that could not be written), [] when all went.
        Nothing is written when nothing was edited here, so a mngrp.bin another tool saved since
        is never overwritten with this older copy."""
        if self.mngrp_model is None or not self.mngrp_edited:
            return []
        problems = []
        model = self.mngrp_model
        model.save_file(model.mngrp_path, model.mngrphd_path)
        for raw_file, (palette, indices, _tim) in sorted(self._pictures.items()):
            if not write_picture_tex(self.menu_folder, raw_file, palette, indices):
                problems.append(f"{pc_picture_file_name(raw_file)}: no .TEX next to mngrp.bin to take the "
                                f"header from, only the mngrp copy was written")
        # Re-read what was written, so the render and the next edits start from the saved file
        MagPageManager.load_mngrp(self, model.mngrp_path, model.mngrphd_path)
        self._pictures = {}
        self.mngrp_edited = False
        return problems

    @staticmethod
    def book_text_raw_file(entry: MagPageEntry):
        """mngrp.bin raw file index of the entry's book-text string section."""
        return BOOK_TEXT_FIRST_RAW_FILE + entry.text_file_index

    @staticmethod
    def entry_name(index):
        """Magazine map of the English PC release (unmodded entry layout)."""
        if 0 <= index <= 27:
            issue = WEAPONS_MONTHLY_ISSUES[index // 4]
            return f"Weapons Monthly {issue} Issue {index % 4 + 1}/4"
        if 28 <= index <= 32:
            return f"Combat King {index - 27:03d}"
        if 33 <= index <= 38:
            return f"Pet Pals Vol.{index - 32}"
        if 39 <= index <= 42:
            return f"Occult Fan {OCCULT_FAN_ISSUES[index - 39]}"
        if 43 <= index <= 50:
            return f"Battle tutorial {index - 42}/8"
        if 51 <= index <= 63:
            return f"Card rules {index - 50}/13"
        if 64 <= index <= 67:
            return f"Card icon explanation {index - 63}/4"
        if index == 68:
            return "Empty terminator"
        if index >= ZoneManager.VANILLA_ENTRY_COUNT:
            return "Added page"
        return f"Entry {index}"

    def can_add_entry(self):
        return bool(self.file_path) and len(self.entries) < self.MAX_ENTRY_COUNT

    def can_remove_entry(self):
        return len(self.entries) > self.VANILLA_ENTRY_COUNT

    def add_entry(self, copy_of=None):
        """Append a page, a copy of page `copy_of` (its layout, picture and texts to start from) or a
        blank one (every overlay and unlock unused). Returns its index, None when the file is full.

        A magazine shows a range of consecutive pages (mitem.bin's first and last page), so a new
        book's pages are added one after the other at the end. A copy's text overlays get new empty
        lines (see new_text_lines), so editing the new page never changes the page it came from."""
        if not self.can_add_entry():
            return None
        index = len(self.entries)
        if copy_of is not None and 0 <= copy_of < len(self.entries):
            entry = MagPageEntry.from_bytes(index, self.entries[copy_of].to_bytes())
        else:
            entry = MagPageEntry(index)
        self.entries.append(entry)
        self.new_text_lines(entry)
        return index

    def new_text_lines(self, entry: MagPageEntry):
        """Point each used text overlay of `entry` at a new empty line of its book text, so the page
        shows at once which lines are its own. The unused slots stay unused. Returns the slots (0-3)
        left on their old line: mngrp.bin not loaded, or the book text full."""
        kept = []
        for slot, overlay in enumerate(entry.text_overlays):
            if overlay.id == UNUSED_ID:
                continue
            new_id = self.add_book_text("", entry.text_file_index)
            if new_id is None or new_id == UNUSED_ID:  # 255 is the unused id, never a line
                kept.append(slot)
                continue
            overlay.id = new_id
        return kept

    # Characters a word processor puts in copied text, for the ones the game's font draws.
    PASTE_SPACES = "     \t"
    PASTE_DROPPED = "­​‌‍⁠﻿"
    PASTE_REPLACEMENTS = {"’": ("'",), "‘": ("'",), "“": ("“", "”"),
                          "”": ("”",), '"': ("”",), "–": ("-",), "—": ("-",),
                          "−": ("-",), "…": ("...",), "•": ("-",)}

    def clean_pasted_text(self, text):
        """Text pasted from Word or a web page, as the book text can hold it: plain line breaks,
        plain spaces, typographic quotes and dashes the font lacks turned into ones it has, and the
        characters it cannot draw left out. Returns (text, the characters left out)."""
        for line_break in ("\r\n", "\r", " ", " ", "\v", "\f"):
            text = text.replace(line_break, "\n")
        out, dropped = [], []
        for char in text:
            if char in self.PASTE_SPACES:
                char = " "
            if char in self.PASTE_DROPPED:
                continue
            if char == "\\":  # the game text's escape (\n): a pasted one would eat the next character
                dropped.append(char)
                continue
            if char == "\n" or self._font_has(char):
                out.append(char)
                continue
            replacement = next((r for r in self.PASTE_REPLACEMENTS.get(char, ()) if all(map(self._font_has, r))),
                               None)
            if replacement is None:
                dropped.append(char)
            else:
                out.append(replacement)
        return "".join(out).rstrip("\n "), sorted(set(dropped))

    def unwritable_chars(self, text):
        """The characters of editor text the book text cannot hold: outside the {tags}, the ones
        the game's font cannot draw, and a { not closed yet (a tag being typed)."""
        bad = []
        for part in re.split(r"(\{[^{}]*\})", text):
            if part.startswith("{") and part.endswith("}"):
                continue
            bad += [char for char in part if char != "\n" and not self._font_has(char)]
        return sorted(set(bad))

    def _font_has(self, char):
        """Whether the game's character table writes `char` (the Japanese one through its own tables)."""
        game_data = self.game_data
        if char in game_data.translate_hex_to_str_table:
            return True
        return bool(game_data.jp_encoding) and game_data.encode_jp_char(char) is not None

    def remove_last_entry(self):
        """Drop the last page, only one added after the vanilla ones. False when there is none."""
        if not self.can_remove_entry():
            return False
        self.entries.pop()
        return True

    def get_weapon_name(self, weapon_index):
        if weapon_index == UNUSED_ID:
            return "None"
        if 0 <= weapon_index < len(self.weapon_name_list) and self.weapon_name_list[weapon_index]:
            return self.weapon_name_list[weapon_index]
        return f"Weapon {weapon_index}"

    @staticmethod
    def get_duel_move_name(move_id):
        if move_id == UNUSED_ID:
            return "None"
        if 0 <= move_id < len(DUEL_MOVE_NAMES):
            return DUEL_MOVE_NAMES[move_id]
        return f"Duel move {move_id}"

    @staticmethod
    def get_angelo_move_name(move_id):
        if move_id == UNUSED_ID:
            return "None"
        if 0 <= move_id < len(ANGELO_MOVE_NAMES):
            return ANGELO_MOVE_NAMES[move_id]
        return f"Angelo move {move_id}"

    @staticmethod
    def get_texture_category_name(category):
        if category in TEXTURE_CATEGORIES:
            return TEXTURE_CATEGORIES[category][0]
        return f"Direct raw file (category {category})"

    @staticmethod
    def pc_picture_file(entry: MagPageEntry):
        """The menu texture ("mag00.TEX"...) the PC game shows as the entry's page picture, None
        when its slot is one the PC port never uploads (see FF8GameData.menu.magpicture)."""
        return pc_picture_file_name(MagPageManager.texture_raw_file(entry))

    def load_kernel(self, kernel_path):
        """Read Zell's Duel button sequences out of kernel.bin.

        Only the Duel section is parsed: the magazine draw needs nothing else from
        the kernel, and SolomonRing is the editor for the rest of it."""
        with open(kernel_path, "rb") as in_file:
            data = in_file.read()
        section_offset = int.from_bytes(
            data[DUEL_SECTION_OFFSET_SLOT:DUEL_SECTION_OFFSET_SLOT + 4], byteorder='little')
        end = section_offset + DUEL_ENTRY_SIZE * DUEL_NB_MOVE
        if not 0 < section_offset < len(data) or end > len(data):
            raise ValueError(f"Not a kernel.bin file: the Duel section offset "
                             f"({section_offset}) does not fit in {len(data)} bytes")
        sequences = []
        for move_id in range(DUEL_NB_MOVE):
            entry = data[section_offset + DUEL_ENTRY_SIZE * move_id:]
            sequence = []
            for i in range(DUEL_SEQUENCE_MAX):
                offset = DUEL_SEQUENCE_OFFSET + i * 2
                code = int.from_bytes(entry[offset:offset + 2], byteorder='little')
                if code == DUEL_SEQUENCE_END:
                    break
                sequence.append(code)
            sequences.append(sequence)
        self._duel_sequences = sequences

    @property
    def kernel_loaded(self):
        return self._duel_sequences is not None

    def duel_sequence(self, move_id):
        """The button codes of a Duel move (empty when kernel.bin is not loaded)."""
        if not self.kernel_loaded or not 0 <= move_id < len(self._duel_sequences):
            return []
        return self._duel_sequences[move_id]

    def load_mwepon(self, mwepon_path):
        """Read the weapon remodel item lists out of mwepon.bin (Junkshop owns the format)."""
        from Junkshop.junkshopmanager import JunkshopManager
        junkshop = JunkshopManager(self.game_data)
        junkshop.load_file(mwepon_path)
        self._weapon_upgrades = junkshop.weapon_upgrades

    @property
    def mwepon_loaded(self):
        return self._weapon_upgrades is not None

    def weapon_items(self, weapon_index):
        """The [item_id, quantity] pairs of a weapon's remodel line, empty ones dropped."""
        if not self.mwepon_loaded or not 0 <= weapon_index < len(self._weapon_upgrades):
            return []
        return [(item_id, quantity)
                for item_id, quantity in self._weapon_upgrades[weapon_index].items if item_id]

    def load_icons(self, icon_sp1_path):
        """Load the menu icon table (icon.sp1) and its texture (icon.TEX, read from
        the same folder). Minimog owns both formats."""
        from FF8GameData.tex.texfile import TexFile
        from Minimog.minimogmanager import MinimogManager
        tex_path = os.path.join(os.path.dirname(icon_sp1_path), "icon.TEX")
        if not os.path.exists(tex_path):
            raise FileNotFoundError(f"icon.TEX holds the pixels icon.sp1 points at, "
                                    f"not found at: {tex_path}")
        minimog = MinimogManager(self.game_data)
        minimog.load_file(icon_sp1_path)
        self._icons = minimog
        self._icon_tex = TexFile.read(tex_path)
        self._icon_cache = {}

    @property
    def icons_loaded(self):
        return self._icons is not None

    def icon_image(self, icon_id):
        """(image, dx, dy) of a menu icon, the offsets being where its top-left
        sits relative to the position the engine draws it at. None when there is
        no such icon, or icon.sp1 is not loaded."""
        if not self.icons_loaded or not 0 <= icon_id < len(self._icons.icons):
            return None
        if icon_id not in self._icon_cache:
            image = self._icons.render_icon(icon_id, self._icon_tex)
            box = self._icons.icons[icon_id].bounding_box()
            self._icon_cache[icon_id] = None if image is None else (image, box[0], box[1])
        return self._icon_cache[icon_id]

    @staticmethod
    def button_icon_id(button_code):
        """The icon.sp1 id of a Duel button code, the way the engine picks it."""
        masked = button_code & BUTTON_CODE_MASK
        for bit in range(16):
            if masked & (1 << bit):
                return BUTTON_ICON_FIRST + bit
        return None

    @staticmethod
    def text_icon_id(code, buttons=True):
        """The icon.sp1 id of an inline {Icon} code, None when this tool cannot know it (a code of
        the exe's table, or a pad button when ``buttons`` is False: those follow the key config)."""
        if code in BUTTON_ICON_CODES:
            return BUTTON_ICON_FIRST + code - BUTTON_ICON_CODES.start if buttons else None
        if code in DIRECT_ICON_CODES:
            return code + DIRECT_ICON_SHIFT
        return None

    def icon_advance(self, icon_id):
        """How far an inline icon moves the text pen: the sprite's width (Menu_GetSp1IconSize:
        the largest quad dx + width) + 1. None without icon.sp1 or for an unknown icon."""
        if icon_id is None or not self.icons_loaded or not 0 <= icon_id < len(self._icons.icons):
            return None
        return max([0] + [quad.dx + quad.width for quad in self._icons.icons[icon_id].quads]) + 1

    def load_mitem(self, mitem_path):
        """Load mitem.bin for the items' types (Kadowaki owns the format)."""
        from Kadowaki.kadowakimanager import KadowakiManager
        if not self.game_data.item_data_json:
            self.game_data.load_item_data()  # KadowakiManager names its rows as it loads
        kadowaki = KadowakiManager(self.game_data)
        kadowaki.load_file(mitem_path)
        self._menu_items = kadowaki.menu_items

    @property
    def mitem_loaded(self):
        return self._menu_items is not None

    def item_icon_id(self, item_id):
        """The icon.sp1 id of an item's type icon (None without mitem.bin)."""
        if not self.mitem_loaded or not 0 <= item_id < len(self._menu_items):
            return None
        type_id = self._menu_items[item_id].type_id
        if not 0 <= type_id < len(ITEM_TYPE_ICON_TABLE):
            return None
        return ITEM_TYPE_ICON_FIRST + ITEM_TYPE_ICON_TABLE[type_id]

    def get_item_name(self, item_id):
        """The item's display name. It gets drawn as FF8 text, so it has to be
        spelled with characters the game's font table has (the engine reads these
        names out of kernel.bin itself, getTextBattleItem at 0x47EA30; item.json
        is the tools' copy of them)."""
        if not self.game_data.item_data_json:
            self.game_data.load_item_data()
        for item in self.game_data.item_data_json["items"]:
            if item["id"] == item_id:
                return item["name"]
        return f"Item {item_id}"

    def read_from_item_menu(self, index):
        """Whether page ``index`` is a magazine's, read from the Item menu (else a Tutorial menu
        book): a magazine item of mitem.bin covers it, or without mitem.bin, it is one of the
        vanilla magazine pages."""
        if not self.mitem_loaded:
            return 0 <= index <= LAST_VANILLA_MAGAZINE_PAGE
        return any(item.type_id == MAGAZINE_ITEM_TYPE and item.param1 <= index <= item.param2
                   for item in self._menu_items)

    def get_footer_text(self, item_menu=False):
        """The footer line of the multi-page books, the "{CrossLeft} {CrossRight} to scroll" hint
        (empty when mngrp is not loaded): menu string 1/13/28 of the Tutorial menu's books
        (Menu_Magazine_Draw, 0x4C9507), 1/9/22 with ``item_menu`` (Menu_ItemMagazine_Draw, 0x4FCB0D).
        Edited exe values pick another section / index."""
        data = self.get_raw_file(FOOTER_RAW_FILE)
        if not data:
            return ""
        prefix = "item" if item_menu else "tutorial"
        section = self.exe_values[f"{prefix}_footer_section"]
        index = self.exe_values[f"{prefix}_footer_index"]
        subsection = SectionTkmnmes(game_data=self.game_data,
                                    data_hex=bytearray(data)).get_text_section_by_slot(section)
        if not subsection:
            return ""
        texts = subsection.get_text_by_slot()
        entry = 2 * index  # variant 0
        return texts[entry] if entry < len(texts) else ""

    def footer_text(self, entry: MagPageEntry):
        """The footer line the reader of that page draws."""
        index = next((i for i, page in enumerate(self.entries) if page is entry), -1)
        return self.get_footer_text(item_menu=self.read_from_item_menu(index))

    def get_book_texts(self, text_file_index):
        """Decoded strings of the book-text string section raw file 87 + text_file_index
        (empty list when no mngrp is loaded or the raw file is invalid)."""
        if not self.mngrp_loaded:
            return []
        section = self._book_text_section(text_file_index)
        if section is not None and text_file_index not in self._book_text_cache:
            # The edited model, with the lines added since the load at the next ids
            texts = section.get_text_by_slot()
            text_list = section.get_text_list()
            texts += [str(text) for text in text_list[len(text_list) - self._missing_slots(section):]]
            self._book_text_cache[text_file_index] = texts
        if text_file_index not in self._book_text_cache:
            raw_file = BOOK_TEXT_FIRST_RAW_FILE + text_file_index
            section_data = self.get_raw_file(raw_file)
            texts = []
            if section_data:
                texts = SectionString(game_data=self.game_data,
                                      data_hex=bytearray(section_data)).get_text_by_slot()
            self._book_text_cache[text_file_index] = texts
        return self._book_text_cache[text_file_index]

    def get_overlay_text(self, entry: MagPageEntry, overlay: OverlaySlot):
        """Resolve a text overlay slot to its string (needs load_mngrp first)."""
        if overlay.unused:
            return ""
        texts = self.get_book_texts(entry.text_file_index)
        if 0 <= overlay.id < len(texts):
            return texts[overlay.id]
        return f"(no string {overlay.id} in mngrp raw file {self.book_text_raw_file(entry)})"
