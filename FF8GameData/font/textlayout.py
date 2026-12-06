"""FF8 text layout: reproduce the engine's pen walk so a tool can place every
character exactly where the game does.

The character advances come from the game's own font width file, sysfnt.tdw
(1 nibble per glyph, glyph index = FF8 code - 0x20), the same table the exe
loads into font_char_width_table and reads through get_character_width
(0x4A0CD0).

The walk mirrors menu_draw_text (0x4BDE30): code 0x02 starts a new line (pen x
back to the left margin, y += line height), code 0x05 draws an inline icon and
advances past it, 0x0B records the pen position (the SeeD test reads those back
as its choice cursor stops), 0x06 switches the text colour, the other control
codes carry one parameter byte, and every printable glyph advances x by its
width. A lead byte 0x19-0x1B makes the next byte a glyph of the extended tables 1-3
(glyph 224 * table + code - 0x20, the Japanese font's); its width is in the same file. A lead
byte 0x1C-0x1F makes it a glyph of a second font sheet the editor has not (see lead_glyph): the
pair shows nothing and does not move the pen (the game has no width for it).

The line height is a caller decision because the engine has no single value:
menu_draw_text adds 13 per line break, while Menu_SeedTest_ParseCursorStops
(0x4D4A80) adds 16. Pass the one that matches the screen being previewed.
"""
import os

MENU_TEXT_LINE_HEIGHT = 13  # menu_draw_text (0x4BDE30) adds 13 on code 0x02
SEED_TEST_LINE_HEIGHT = 16  # Menu_SeedTest_ParseCursorStops (0x4D4A80) adds 16

DEFAULT_COLOR = 7  # sysfnt colour index 7 = White, the engine's default text colour

# Control codes that consume one parameter byte after the code byte.
_TWO_BYTE_CODES = (0x03, 0x04, 0x05, 0x06, 0x09, 0x0B, 0x0C, 0x0E)
LEAD_BYTES = range(0x19, 0x20)  # the next byte is a glyph: tables 1-3 (0x19-0x1B), second sheet (0x1C-0x1F)
TABLE_SIZE = 224
SECOND_SHEET_FLAG = 0x400  # glyph bit of the second font sheet (lead 0x1C-0x1F) in Text_RenderGlyphs

_FALLBACK_WIDTH = 8  # Used per glyph when sysfnt.tdw is not available
_ICON_WIDTH = 12  # Rough advance for an inline {Icon} whose sprite the caller cannot size


class FontMetrics:
    """Character widths from sysfnt.tdw, with a uniform fallback when absent.

    The game (sub_49F600, called by readFilesKernelNamedicIconSysfnt) copies GAME_WIDTH_BYTES
    from the offset in the file's first u32 into font_char_width_table, whatever the file holds
    there, and keeps its widths when the picture offset (second u32) is 0. A glyph past those
    bytes reads the variables that follow (the packcode pair table at 0x1D2B9DC, the digit table at
    0x1D2BA5C), not a width: 0 here, an approximation."""
    GAME_WIDTH_BYTES = 0x1C4  # 452 bytes = 904 glyphs: 4 tables of 224 + 8
    GAME_WIDTH_COUNT = 2 * GAME_WIDTH_BYTES

    def __init__(self, widths=None, game_widths=None):
        self._widths = widths  # list[int] indexed by glyph (code - 0x20): the file's own widths, or None
        if widths is not None and game_widths is None:
            game_widths = (list(widths) + [0] * self.GAME_WIDTH_COUNT)[:self.GAME_WIDTH_COUNT]
        self._game_widths = game_widths  # the game's table: what it advances by, even past the file's widths

    @property
    def exact(self):
        """True when real sysfnt.tdw widths are in use (False = uniform fallback)."""
        return self._widths is not None

    @classmethod
    def from_folder(cls, folder):
        """Load sysfnt.tdw sitting in the given menu folder; fall back to uniform widths."""
        if folder:
            tdw_path = os.path.join(folder, "sysfnt.tdw")
            if os.path.exists(tdw_path):
                with open(tdw_path, "rb") as tdw_file:
                    return cls.from_tdw_bytes(tdw_file.read())
        return cls(widths=None)

    @classmethod
    def from_tdw_bytes(cls, data):
        """The width tables: from the offset in the header's u32 at 0 (8 in every game file) up to
        the picture (u32 at 4), 224 glyphs per table of 112 bytes, so a glyph's nibble index is its
        number (224 * table + cell). The game reads GAME_WIDTH_BYTES from that offset, picture
        bytes included when the tables are shorter, and nothing past them."""
        if len(data) < 8:
            return cls(widths=None)
        offset = int.from_bytes(data[0:4], "little")
        picture = int.from_bytes(data[4:8], "little")
        if picture == 0:  # the game ignores the file
            return cls(widths=None)
        game = bytes(data[offset:offset + cls.GAME_WIDTH_BYTES]).ljust(cls.GAME_WIDTH_BYTES, b"\0")
        own_end = picture if offset < picture <= len(data) else len(data)
        own = min(max(own_end - offset, 0), cls.GAME_WIDTH_BYTES)
        game_widths = _nibbles(game)
        return cls(widths=game_widths[:2 * own], game_widths=game_widths)

    def has_glyph(self, code, table=0):
        """Whether the width file has that glyph (False for a table it has not: the Latin font)."""
        return self._widths is not None and 0 <= TABLE_SIZE * table + code - 0x20 < len(self._widths)

    def glyph_width(self, code, table=0):
        """Advance in pixels of the printable glyph with the given FF8 code byte (of that table), as
        the game reads it: a glyph of a table the file has not advances by the bytes the game copied
        there (its picture's) or by 0."""
        glyph = code - 0x20
        if glyph < 0:
            return 0
        glyph += TABLE_SIZE * table
        if glyph == 173:  # Hardcoded in get_character_width
            return 9
        if glyph == 174:
            return 10
        return self._game_width(glyph)

    def second_sheet_width(self, code, table=0):
        """Advance of a glyph of the second font sheet (lead 0x1C-0x1F, table 0-3): Text_RenderGlyphs and
        calculateTextDimension read width 0x400 + glyph, past the widths the game loads: 0 here."""
        return self._game_width(SECOND_SHEET_FLAG + TABLE_SIZE * table + code - 0x20) if code >= 0x20 else 0

    def _game_width(self, glyph):
        if self._game_widths is None:
            return _FALLBACK_WIDTH
        return self._game_widths[glyph] if glyph < len(self._game_widths) else 0


def _nibbles(packed):
    """The 4-bit widths of a width block: the even glyph in the low nibble."""
    return [(packed[glyph >> 1] >> 4) & 0xF if glyph & 1 else packed[glyph >> 1] & 0xF
            for glyph in range(len(packed) * 2)]


def lead_glyph(lead, code, game_data, metrics):
    """(table or None, advance) of the 2-byte glyph lead + code, lead 0x19-0x1F.

    0x19-0x1B: a glyph of the extended tables 1-3 (the Japanese font's); its table is None when the
    font has not that table (the game draws then from outside its texture: nothing to show).
    0x1C-0x1F: a glyph of tables 0-3 of a second font sheet (Text_RenderGlyphs, calculateTextDimension:
    bit 0x400, another texture page), which the editor has not: table None. menu_draw_text reads those
    leads as tables 4-7 of the same sheet instead. Both read past the loaded widths (but for the
    first 8 glyphs of table 4 in menu_draw_text), so the advance is 0 here, an approximation."""
    if lead <= 0x1B:
        table = lead - 0x18
        width = metrics.glyph_width(code, table)
        return (table if game_data.jp_encoding or metrics.has_glyph(code, table) else None), width
    return None, metrics.second_sheet_width(code, lead - 0x1C)


class Glyph:
    """One printable character at its pen position.

    `code` is the FF8 code byte (the atlas cell is code - 0x20) of font table `table`
    (0, or 1-3 after a lead byte 0x19-0x1B), `char` the display character for tools that
    draw with a system font instead."""
    __slots__ = ("char", "code", "x", "y", "width", "color", "table")

    def __init__(self, char, code, x, y, width, color=DEFAULT_COLOR, table=0):
        self.char = char
        self.code = code
        self.table = table
        self.x = x
        self.y = y
        self.width = width
        self.color = color


class InlineIcon:
    """An inline {Icon} (code 0x05 + `code`) at its pen position: the caller draws the sprite."""
    __slots__ = ("code", "x", "y", "width")

    def __init__(self, code, x, y, width):
        self.code = code
        self.x = x
        self.y = y
        self.width = width


class CursorStop:
    """A pen position recorded by code 0x0B (the SeeD test's choice cursors)."""
    __slots__ = ("index", "x", "y")

    def __init__(self, index, x, y):
        self.index = index
        self.x = x
        self.y = y


class TextLayout:
    """Result of walking one string: glyph positions, cursor stops, extent."""

    def __init__(self, glyphs, stops, line_widths, line_height, icons=None):
        self.glyphs = glyphs  # [Glyph]
        self.icons = icons if icons is not None else []  # [InlineIcon]
        self.stops = stops  # [CursorStop], one per cursor stop, in text order
        self.line_widths = line_widths  # px width of each rendered line
        self.line_height = line_height

    @property
    def line_count(self):
        return len(self.line_widths)

    @property
    def max_width(self):
        return max(self.line_widths) if self.line_widths else 0

    @property
    def height(self):
        return self.line_count * self.line_height

    def overflows(self, max_width, max_lines):
        """True when the text leaves the given envelope (see the caller's limits)."""
        return self.max_width > max_width or self.line_count > max_lines


def _glyph_char(game_data, code, font_table=0):
    """The display character for an FF8 code (codes are not ASCII)."""
    if game_data.jp_encoding or font_table:
        char = game_data.table_char(font_table, code - 0x20)
        return char if len(char) == 1 else "?"
    table = game_data.translate_hex_to_str_table
    if code < len(table):
        char = table[code]
        if len(char) == 1:  # A real glyph, not a {control} placeholder
            return char
    return "?"


def layout_text(text_str, game_data, metrics: FontMetrics,
                line_height=MENU_TEXT_LINE_HEIGHT, first_page_only=False, icon_advance=None) -> TextLayout:
    """Lay out a decoded FF8 string exactly as the engine would, pen starting at (0, 0).
    first_page_only: stop at a page break (0x01/0x07) like Text_RenderGlyphs, for a text layer
    that is never paged (e.g. the Scan description).
    icon_advance(code): how far an inline icon moves the pen (the sprite's width + 1), None when
    the caller cannot size it (then about an icon's width)."""
    text_hex = bytes(game_data.translate_str_to_hex(text_str))
    glyphs = []
    stops = []
    icons = []
    line_widths = []
    color = DEFAULT_COLOR
    x = 0
    y = 0
    i = 0
    size = len(text_hex)
    while i < size:
        code = text_hex[i]
        if code == 0x00 or (first_page_only and code in (0x01, 0x07)):
            break
        if code in (0x01, 0x02):  # New page / new line
            line_widths.append(x)
            x = 0
            y += line_height
            i += 1
        elif code == 0x0B:  # Cursor stop: records the pen position of a choice
            stop_index = text_hex[i + 1] - 0x20 if i + 1 < size else len(stops)
            stops.append(CursorStop(stop_index, x, y))
            i += 2
        elif code == 0x05:  # Inline icon: skips the param, advances by an icon width
            icon_code = text_hex[i + 1] if i + 1 < size else 0
            width = icon_advance(icon_code) if icon_advance is not None else None
            width = _ICON_WIDTH if width is None else width
            icons.append(InlineIcon(icon_code, x, y, width))
            x += width
            i += 2
        elif code == 0x06:  # Colour: param 0x20 + index, blink variants reuse the base colour
            if i + 1 < size:
                color = (text_hex[i + 1] - 0x20) & 0x7
            i += 2
        elif code in LEAD_BYTES:  # 2-byte glyph: always one glyph, the pen moves by its width
            if i + 1 < size:
                glyph_code = text_hex[i + 1]
                table, width = lead_glyph(code, glyph_code, game_data, metrics)
                if table is not None:
                    glyphs.append(Glyph(_glyph_char(game_data, glyph_code, table), glyph_code, x, y, width,
                                        color, table))
                x += width
            i += 2
        elif code in _TWO_BYTE_CODES:  # Wait/name/... : carry a param, no advance
            i += 2
        else:  # Printable glyph
            width = metrics.glyph_width(code)
            glyphs.append(Glyph(_glyph_char(game_data, code), code, x, y, width, color))
            x += width
            i += 1
    line_widths.append(x)  # The final (or only) line
    return TextLayout(glyphs, stops, line_widths, line_height, icons)
