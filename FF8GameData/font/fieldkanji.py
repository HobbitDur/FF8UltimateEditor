"""The kanji of the Japanese game's field fonts.

Besides the game font (sysfnt, about 650 kanji), each field of the Japanese game has its own small
font, ``field/mapdata/.../<field>.tdw``, with pictures of the rarer kanji its texts use. A text writes
one of them as the code 0x1C followed by 0x20 + its number in that field's font, which the tools show
as {Jp000}. The .tdw has only the pictures, no character, so the same {Jp003} is a different kanji in
each field.

Resources/json/field_kanji.json gives the kanji of each picture (keyed by the picture itself, so a
field of any version, or a modded .tdw, is read as long as its pictures are known): 1,025 of the 1,027
different pictures of the Japanese PC game's 935 field fonts, identified from their texts and checked
against the pictures (a few are letters or symbols of signs and gauges; one is blank).

glyph_chars(game_data, tdw) lists the character of each glyph of a field font, for
GameData.using_field_glyphs. A glyph stays a {JpNNN} code (None) when its picture is unknown, when
the game font can already write that kanji (a field font does not need it, and reading it would make
the text save back with the game font's code; readable=True gives it for texts that are only read), or
when an earlier glyph of the same font is that kanji. {JpNNN} is still read and written for every glyph.
"""
import json
import os
import struct
from typing import List, Optional

from FF8GameData.font.tdwfile import TdwFile

_KANJI = {}


def picture_key(tdw: TdwFile, glyph: int) -> str:
    """A glyph's 12x12 picture (4 levels per pixel) as 72 hex digits."""
    levels = tdw.levels(glyph)
    packed = bytearray()
    for i in range(0, len(levels), 4):
        value = 0
        for level in levels[i:i + 4]:
            value = (value << 2) | (level & 3)
        packed.append(value)
    return packed.hex()


def kanji_table(game_data) -> dict:
    """{picture key: kanji} from Resources/json/field_kanji.json (read once)."""
    path = os.path.join(game_data.resource_folder, "json", "field_kanji.json")
    if path not in _KANJI:
        with open(path, encoding="utf-8") as kanji_file:
            _KANJI[path] = json.load(kanji_file)["pictures"]
    return _KANJI[path]


def glyph_chars(game_data, tdw: TdwFile, readable=False) -> List[Optional[str]]:
    """The character of each glyph of a field font (None: stays {JpNNN}).

    readable: also give the characters the game font has (the quotes 「 」 of most field fonts), for texts
    that are only read: written back, they would take the game font's code."""
    table = kanji_table(game_data)
    chars = []
    for glyph in range(tdw.char_count(0)):
        char = table.get(picture_key(tdw, glyph)) if tdw.has_letter(glyph) else None
        if char is not None and (char in chars or (not readable and game_data.encode_jp_char(char) is not None)):
            char = None
        chars.append(char)
    return chars


def glyph_chars_of_file(game_data, path: str, readable=False) -> List[Optional[str]]:
    """glyph_chars of a .tdw file; an empty list when there is none (the field has no font) or it cannot be
    read (the Japanese field.fs has a damaged field, tvglen2): its codes stay {JpNNN}."""
    if not path or not os.path.exists(path):
        return []
    try:
        tdw = TdwFile.read(path)
    except (ValueError, IndexError, OSError, struct.error):
        return []
    return glyph_chars(game_data, tdw, readable)
