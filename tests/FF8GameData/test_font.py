"""Tests for the shared FF8 font code (FF8GameData/font/).

The pen walk and the atlas cell maths run without any game file; the exact
widths and the real glyph images need sysfnt.tdw / sysfnt.TEX and are ff8data.
"""
import pathlib

import pytest

from FF8GameData.font.atlas import ATLAS_COLUMNS, GLYPH_SIZE, FontAtlas
from FF8GameData.font.textlayout import (DEFAULT_COLOR, MENU_TEXT_LINE_HEIGHT,
                                         SEED_TEST_LINE_HEIGHT, FontMetrics, layout_text)
from FF8GameData.gamedata import GameData

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
MENU_DIR = PROJECT_ROOT / "extracted_files" / "menu"


@pytest.fixture(scope="module")
def game_data():
    gd = GameData(str(PROJECT_ROOT / "FF8GameData"))
    gd.load_all()
    return gd


def test_line_height_is_the_callers_choice(game_data):
    """menu_draw_text adds 13 per line break, the SeeD test parser adds 16."""
    metrics = FontMetrics(widths=None)
    text = "A\\nB"
    menu = layout_text(text, game_data, metrics, line_height=MENU_TEXT_LINE_HEIGHT)
    seed = layout_text(text, game_data, metrics, line_height=SEED_TEST_LINE_HEIGHT)
    assert menu.glyphs[1].y == MENU_TEXT_LINE_HEIGHT == 13
    assert seed.glyphs[1].y == SEED_TEST_LINE_HEIGHT == 16
    assert menu.line_count == seed.line_count == 2


def test_glyphs_carry_their_code_and_advance(game_data):
    metrics = FontMetrics(widths=None)  # uniform 8px
    layout = layout_text("AB", game_data, metrics)
    assert [glyph.char for glyph in layout.glyphs] == ["A", "B"]
    assert layout.glyphs[0].x == 0 and layout.glyphs[1].x == 8
    # The code is what indexes the atlas, and it is not ASCII
    assert layout.glyphs[0].code == game_data.translate_hex_to_str_table.index("A")


def test_colour_code_switches_and_sticks(game_data):
    metrics = FontMetrics(widths=None)
    # {Blue} = colour index 5, {White} = 7; the code carries no advance
    layout = layout_text("A{Blue}BC{White}D", game_data, metrics)
    colors = {glyph.char: glyph.color for glyph in layout.glyphs}
    assert colors["A"] == DEFAULT_COLOR
    assert colors["B"] == colors["C"] == 5
    assert colors["D"] == 7
    # The colour codes take no horizontal space
    assert [glyph.x for glyph in layout.glyphs] == [0, 8, 16, 24]


def test_overflows_uses_the_callers_envelope(game_data):
    metrics = FontMetrics(widths=None)
    layout = layout_text("AAA", game_data, metrics)  # 24px, 1 line
    assert layout.overflows(max_width=10, max_lines=8) is True
    assert layout.overflows(max_width=100, max_lines=8) is False


def test_atlas_cell_maths():
    """menu_draw_text: cell = code - 0x20, U = 12*(cell%21), V = 12*(cell/21)."""
    # A fake 21-column atlas where every cell is a distinct solid colour is
    # overkill; the geometry alone is what the exe pins down.
    assert GLYPH_SIZE == 12
    assert ATLAS_COLUMNS == 21
    cell = ord("A") - 0x20  # only used for the arithmetic, not a real FF8 code
    assert 12 * (cell % 21) < 256 and 12 * (cell // 21) < 128


def test_atlas_missing_folder_is_none(tmp_path):
    assert FontAtlas.from_folder(str(tmp_path)) is None


def test_every_item_name_is_ff8_encodable(game_data):
    """item.json names get drawn as FF8 text (Zone's weapon remodel lists), so
    every character must have a code in the game's table. The apostrophe is code
    67; a backtick has no code at all and used to raise here."""
    for item in game_data.item_data_json["items"]:
        try:
            game_data.translate_str_to_hex(item["name"])
        except ValueError:
            pytest.fail(f"item {item['id']} {item['name']!r} cannot be encoded as FF8 text")


@pytest.mark.ff8data("extracted_files/menu/sysfnt.tdw")
def test_exact_widths_from_tdw(game_data):
    metrics = FontMetrics.from_folder(str(MENU_DIR))
    assert metrics.exact is True

    def width(char):  # glyph_width takes an FF8 code byte, not an ASCII ord
        return metrics.glyph_width(game_data.translate_hex_to_str_table.index(char))

    assert width("i") < width("W")
    assert width("l") < width("M")


@pytest.mark.ff8data("extracted_files/menu/sysfnt.TEX")
def test_atlas_glyphs_are_real_and_coloured(game_data):
    atlas = FontAtlas.from_folder(str(MENU_DIR))
    assert atlas is not None
    code = game_data.translate_hex_to_str_table.index("A")
    glyph = atlas.glyph(code, color=7)
    assert glyph.size == (GLYPH_SIZE, GLYPH_SIZE)

    def opaque_pixels(color):
        image = atlas.glyph(code, color)
        return [pixel for _count, pixel in image.getcolors(maxcolors=256) if pixel[3]]

    assert opaque_pixels(7), "the 'A' cell must not be blank"

    # The palettes are the sysfnt colours in order: 3 = Red, 5 = Blue. This is
    # what pins the .TEX palette channel order down to B,G,R,A.
    def brightest(color):
        return max(opaque_pixels(color), key=lambda pixel: sum(pixel[:3]))

    red = brightest(3)
    blue = brightest(5)
    assert red[0] > red[1] and red[0] > red[2], f"palette 3 must be red, got {red}"
    assert blue[2] > blue[0], f"palette 5 must be blue, got {blue}"


# -- the font tab's decoders behind the atlas: high resolution, Japanese tables ----------------------
def _lowres_tex(path, width, height, palettes, levels=None):
    """A 4 bpp texture whose palette c maps level l to (l, l, c, 255 if l else 0)."""
    from FF8GameData.tex.texfile import TexFile
    palette = bytes(b for p in range(palettes) for i in range(16) for b in (i * 16, i * 16, p, 255 if i else 0))
    pixels = bytearray(width * height)
    for offset, level in (levels or {}).items():
        pixels[offset] = level
    TexFile(bytes(240), palette, pixels, palettes, 16, 4, width, height).write(str(path))


def test_atlas_takes_the_hires_glyph_at_scale_2(tmp_path, game_data):
    from FF8GameData.font.hiresfont import HiresFont
    from tests.FF8GameData.test_hiresfont import make_latin
    code = game_data.translate_hex_to_str_table.index("A")
    glyph = code - 0x20
    x, y = (glyph % ATLAS_COLUMNS) * GLYPH_SIZE, (glyph // ATLAS_COLUMNS) * GLYPH_SIZE
    _lowres_tex(tmp_path / "sysfnt.TEX", 256, 128, 8, {(y + 3) * 256 + x + 2: 5})
    (tmp_path / "hires").mkdir()
    make_latin(tmp_path / "hires")
    hires = HiresFont.from_path(str(tmp_path / "hires" / "sysfld00.TEX"))
    hires.set_level(glyph, 7, 9, 200)
    hires.write()

    atlas = FontAtlas.from_folder(str(tmp_path))
    assert atlas.has_hires and not atlas.japanese
    low = atlas.glyph(code, 7)
    assert low.size == (12, 12) and low.getpixel((2, 3))[3] == 255 and low.getpixel((0, 0))[3] == 0
    high = atlas.glyph(code, 7, scale=2)
    assert high.size == (24, 24) and high.getpixel((7, 9))[1] == 200  # the 24 px picture, not the 12 px zoomed
    assert FontAtlas.from_folder(str(tmp_path), hires=False).glyph(code, 7, scale=2).getpixel((4, 6))[3] == 255

    metrics = FontMetrics(widths=None)  # 8 px
    from PIL import Image
    target = Image.new("RGBA", (64, 32))
    assert atlas.draw_layout(target, layout_text("AA", game_data, metrics), 1, 0, scale=2) == 0
    assert target.getpixel(((1 + 8) * 2 + 7, 9))[1] == 200  # pen and origin doubled


def test_japanese_glyphs_of_the_extended_tables(tmp_path):
    from tests.FF8GameData.test_tdwfile import make_tdw
    japanese = GameData(str(PROJECT_ROOT / "FF8GameData"))
    japanese.load_sysfnt_data()
    japanese.set_character_table("japanese")
    widths = bytearray(3 * 112 + 108)
    widths[(2 * 224 + 0xc8 - 0x20) // 2] = 0x07  # 記 = 0x1a 0xc8: glyph 616, an even (low) nibble
    (tmp_path / "sysfnt.tdw").write_bytes(make_tdw(bytes(widths), palettes=32, height=252))
    metrics = FontMetrics.from_folder(str(tmp_path))
    assert metrics.has_glyph(0xc8, 2) and metrics.glyph_width(0xc8, 2) == 7
    assert len(metrics._widths) == 2 * len(widths)  # the widths stop where the picture starts

    layout = layout_text("記記", japanese, metrics)
    assert [(g.char, g.table, g.code, g.x) for g in layout.glyphs] == [("記", 2, 0xc8, 0), ("記", 2, 0xc8, 7)]

    cell = 616 // 2  # two glyphs a cell, glyph 616 (even) in the low 2 bits, palette 2c
    x, y = (cell % ATLAS_COLUMNS) * GLYPH_SIZE, (cell // ATLAS_COLUMNS) * GLYPH_SIZE
    _lowres_tex(tmp_path / "sysfnt.TEX", 256, 256, 32, {(y + 1) * 256 + x + 4: 0b0011})
    assert FontAtlas.from_folder(str(tmp_path)) is not None  # Latin asked: read as Latin, not guessed
    atlas = FontAtlas.from_folder(str(tmp_path), japanese=True)
    assert atlas.japanese
    image = atlas.glyph(0xc8, 7, table=2)
    assert image.getpixel((4, 1))[3] == 255 and image.getpixel((5, 1))[3] == 0
    assert atlas.glyph(0xc8, 7, table=2) is image  # cached


class _LeadText:
    """A Latin character table and the codes A, lead, B, C."""
    jp_encoding = False
    translate_hex_to_str_table = ["?"] * 256

    def __init__(self, lead):
        self.lead = lead

    def translate_str_to_hex(self, _text):
        return [0x41, self.lead, 0x42, 0x43]

    def table_char(self, table, index):
        return "x"


def test_two_byte_glyphs_advance_as_the_game_reads_them():
    """Every lead 0x19-0x1F + byte is one glyph (Text_RenderGlyphs, calculateTextDimension). A Latin
    width file has one table: 0x19-0x1B + byte advance by the bytes the game copied there (its
    picture's) and show nothing, a Japanese table makes them a glyph; 0x1C-0x1F are glyphs of a second
    sheet the game loads no width for (0 here), never the next byte drawn as a letter of its own."""
    def glyphs(lead, metrics):
        return [(g.code, g.table, g.x) for g in layout_text("", _LeadText(lead), metrics).glyphs]

    latin = FontMetrics(widths=[5] * 224, game_widths=[5] * 224 + [3] * 680)
    four_tables = FontMetrics(widths=[5] * (3 * 224 + 216))
    for lead in (0x19, 0x1A, 0x1B):
        assert glyphs(lead, latin) == [(0x41, 0, 0), (0x43, 0, 5 + 3)]
    assert glyphs(0x1A, four_tables) == [(0x41, 0, 0), (0x42, 2, 5), (0x43, 0, 10)]
    for lead in (0x1C, 0x1D, 0x1E, 0x1F):
        assert glyphs(lead, latin) == [(0x41, 0, 0), (0x43, 0, 5)]
        assert glyphs(lead, four_tables) == [(0x41, 0, 0), (0x43, 0, 5)]
    assert glyphs(0x1C, FontMetrics(widths=None)) == [(0x41, 0, 0), (0x43, 0, 16)]  # no file: about a glyph


def test_widths_read_as_the_game_reads_them():
    """sub_49F600: 452 bytes from the offset in the header's u32 at 0, picture bytes included,
    nothing past them; a picture offset of 0 leaves the file unread."""
    import struct
    data = struct.pack("<II", 12, 12 + 112) + b"\xff" * 4 + bytes([0x21] * 112) + bytes([0x43] * 400)
    metrics = FontMetrics.from_tdw_bytes(data)
    assert metrics.exact and len(metrics._widths) == 224
    assert (metrics.glyph_width(0x20), metrics.glyph_width(0x21)) == (1, 2)
    assert not metrics.has_glyph(0x20, 1)
    assert (metrics.glyph_width(0x20, 1), metrics.glyph_width(0x21, 1)) == (3, 4)  # the picture's bytes
    assert metrics.glyph_width(0x20 + 7, 4) == 4 and metrics.glyph_width(0x20 + 8, 4) == 0  # glyph 903, 904
    assert metrics.second_sheet_width(0x20) == 0
    assert not FontMetrics.from_tdw_bytes(struct.pack("<II", 8, 0) + bytes(200)).exact
    short = FontMetrics.from_tdw_bytes(struct.pack("<II", 8, 8 + 2) + bytes([0x65, 0x87]))
    assert [short.glyph_width(0x20 + g) for g in range(5)] == [5, 6, 7, 8, 0]  # past the file: 0


@pytest.mark.ff8data("extracted_files/menu/hires/sysfld00.TEX", "extracted_files/menu/sysfnt.TEX")
def test_real_hires_glyphs(game_data):
    atlas = FontAtlas.from_folder(str(MENU_DIR))
    assert atlas.has_hires
    code = game_data.translate_hex_to_str_table.index("A")
    high = atlas.glyph(code, 7, scale=2)
    assert high.size == (24, 24)
    opaque = sum(1 for pixel in high.get_flattened_data() if pixel[3])
    assert opaque > 4 * sum(1 for pixel in atlas.glyph(code, 7).get_flattened_data() if pixel[3]) / 2
