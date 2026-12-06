"""Xu: battle_scans.msd (FFNx scan texts, entry = com_id) model and the Scan text layout."""
import struct

import pytest

from FF8GameData.gamedata import GameData
from Xu.xutext import XuTextManager

NL = chr(92) + "n"  # how FF8Text writes a line break


@pytest.fixture(scope="module")
def game_data():
    return GameData("FF8GameData")


def _msd(game_data, texts):
    blobs = [bytes(game_data.translate_str_to_hex(text)) + b"\x00" for text in texts]
    offsets, position = [], 4 * len(blobs)
    for blob in blobs:
        offsets.append(position)
        position += len(blob)
    return struct.pack(f"<{len(blobs)}I", *offsets) + b"".join(blobs)


def test_round_trip_and_growth(game_data, tmp_path):
    data = _msd(game_data, ["Dummy", "", "G-Soldier" + NL + "with a sword."])
    manager = XuTextManager(game_data)
    manager.load_bytes(data)
    assert manager.to_bytes() == data
    assert manager.get_str(2) == "G-Soldier" + NL + "with a sword."
    assert manager.get_str(1) == "" and manager.text(5) is None

    manager.set_str(162, "Medic")  # a c0m146 text: the file grows to reach com_id 162
    assert len(manager.texts) == 163 and manager.is_modified(162) and not manager.is_modified(2)
    path = tmp_path / "battle_scans.msd"
    manager.save_file(str(path))
    reread = XuTextManager(game_data)
    reread.load_file(str(path))
    assert reread.get_str(162) == "Medic" and reread.get_str(100) == ""
    # every entry has its own terminator: empty texts never share the next one's offset
    offsets = struct.unpack_from("<163I", path.read_bytes(), 0)
    assert len(set(offsets)) == 163


def test_bad_files(game_data):
    manager = XuTextManager(game_data)
    with pytest.raises(ValueError):
        manager.load_bytes(b"\x00")
    with pytest.raises(ValueError):
        manager.load_bytes(struct.pack("<I", 0x1000))


def test_scan_text_layout(game_data):
    from Xu.xuhud import ScanHud, visible_lines
    hud = ScanHud(game_data)
    assert visible_lines() == 7  # (128 - 12) / 16
    text = NL.join(f"line {i}" for i in range(9))
    assert hud.hidden_lines(text) == 2  # the scan text has no pages: lines 8-9 are never seen
    assert not hud.has_page_break(text)
    assert hud.too_wide_lines("short" + NL + "W" * 40) == [2]
    # Text_RenderGlyphs stops at a page break: what follows is never drawn
    broken = "line 0{NewPage}" + "W" * 40
    assert hud.has_page_break(broken) and hud.too_wide_lines(broken) == [] and hud.hidden_lines(broken) == 0
    assert not hud.has_page_break("line 0{NewPage}")
    image = hud.render("G-Soldier", text)
    assert image.size == (320, 240) and image.getbbox() is not None


def test_scan_text_drawn_at_2x_with_the_hires_font(game_data, tmp_path):
    """With menu/hires next to sysfnt.TEX the overlay is 640x480 with the 24 px glyphs, at twice the
    game's pen positions."""
    from FF8GameData.font.atlas import ATLAS_COLUMNS, GLYPH_SIZE
    from FF8GameData.font.hiresfont import HiresFont
    from tests.FF8GameData.test_font import _lowres_tex
    from tests.FF8GameData.test_hiresfont import make_latin
    from Xu.xuhud import NAME_RECT, ScanHud, text_origin
    _lowres_tex(tmp_path / "sysfnt.TEX", 256, 128, 8)
    (tmp_path / "hires").mkdir()
    make_latin(tmp_path / "hires")
    glyph = game_data.translate_hex_to_str_table.index("G") - 0x20
    hires = HiresFont.from_path(str(tmp_path / "hires" / "sysfld00.TEX"))
    hires.set_level(glyph, 0, 0, 1)
    hires.write()
    hud = ScanHud(game_data)
    hud.set_font_folder(str(tmp_path))
    assert hud.scale == 2
    image = hud.render("G", "")
    assert image.size == (640, 480)
    x, y = (coordinate * 2 for coordinate in text_origin(NAME_RECT))
    assert image.getpixel((x, y))[3] and image.getbbox() == (x, y, x + 1, y + 1)
    hud.set_font_folder(None)
    assert hud.scale == 1 and hud.render("G", "").size == (320, 240)


def test_scan_text_starts_where_the_game_draws_it():
    # Rect + 6 padding, + 2 pen offset (Text_RenderGlyphs), + 8 rows (the PSX 320x224 screen in
    # the PC's 320x240 frame): the Steam capture has the name's first glyph at (178, 46)
    from Xu.xuhud import NAME_RECT, INFO_RECT, text_origin
    assert text_origin(NAME_RECT) == (178, 46)
    assert text_origin(INFO_RECT) == (24, 196)
