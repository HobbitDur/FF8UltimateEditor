"""Field font kanji (FF8GameData.font.fieldkanji): the Japanese game writes the rare kanji of a field as
0x1C NN, glyph NN - 0x20 of the field's own .tdw. With the field's characters in use they read and write
as kanji; {JpNNN} keeps working for every glyph."""
import csv
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def game_data():
    from FF8GameData.gamedata import GameData
    data = GameData(str(ROOT / "FF8GameData"))
    data.load_sysfnt_data()
    data.set_character_table("japanese")
    return data


class FakeTdw:
    """The three things glyph_chars reads from a .tdw."""

    def __init__(self, pictures):
        self.pictures = pictures

    def char_count(self, _table):
        return len(self.pictures)

    def has_letter(self, glyph):
        return self.pictures[glyph] is not None

    def levels(self, glyph):
        return self.pictures[glyph]


def _picture_of(game_data, char):
    """The levels of a known picture of that character (field_kanji.json)."""
    from FF8GameData.font.fieldkanji import kanji_table
    key = next(k for k, v in kanji_table(game_data).items() if v == char)
    data = bytes.fromhex(key)
    return [(byte >> shift) & 3 for byte in data for shift in (6, 4, 2, 0)]


def test_picture_key_round_trip(game_data):
    from FF8GameData.font.fieldkanji import kanji_table, picture_key
    table = kanji_table(game_data)
    assert len(table) > 1000
    levels = _picture_of(game_data, "赦")
    assert table[picture_key(FakeTdw([levels]), 0)] == "赦"


def test_glyph_chars(game_data):
    from FF8GameData.font.fieldkanji import glyph_chars
    blank = [0] * 144
    tdw = FakeTdw([_picture_of(game_data, "赦"), _picture_of(game_data, "張"), [1] * 144,
                   _picture_of(game_data, "「"), _picture_of(game_data, "赦"), blank, None])
    # unknown picture, a character of the game font, a second 赦, a blank glyph, no picture: None
    assert glyph_chars(game_data, tdw) == ["赦", "張", None, None, None, None, None]
    # readable: the game font's characters too (texts only read)
    assert glyph_chars(game_data, tdw, readable=True) == ["赦", "張", None, "「", None, None, None]


def test_codes_read_and_written_as_kanji(game_data):
    raw = bytes([0x1c, 0x20, 0x1c, 0x21, 0x1c, 0x22, 0x1c, 0x30])
    assert game_data.translate_hex_to_str(list(raw)) == "{Jp000}{Jp001}{Jp002}{Jp016}"
    with game_data.using_field_glyphs(["赦", "張", None]):
        text = game_data.translate_hex_to_str(list(raw))
        assert text == "赦張{Jp002}{Jp016}"
        assert bytes(game_data.translate_str_to_hex(text)) == raw
        # {JpNNN} still works, for a glyph with a kanji too
        assert bytes(game_data.translate_str_to_hex("{Jp000}{Jp001}")) == raw[:4]
    assert game_data.field_glyphs is None
    with pytest.raises(ValueError):
        game_data.translate_str_to_hex("赦")  # outside its field: no code for it


def test_game_font_character_keeps_its_code(game_data):
    # a field glyph the game font also has (「): the text's own code is kept, else the game font's
    game_font = bytes(game_data.translate_str_to_hex("「"))
    field = bytes([0x1c, 0x20])
    with game_data.using_field_glyphs(["「"]):
        assert bytes(game_data.translate_str_to_hex("「", jp_prefer=field)) == field
        assert bytes(game_data.translate_str_to_hex("「")) == game_font


def test_deling_csv_uses_each_field_font(game_data, tmp_path):
    from FF8GameData.fs.delingjp import convert_csv, japanese_to_latin
    rows = [["Text", "Comment"], ["#roomA", "1"], [japanese_to_latin(game_data, "容{Jp000}なく"), ""],
            ["#roomB", "1"], [japanese_to_latin(game_data, "{Jp000}"), ""]]
    source = tmp_path / "deling.csv"
    with open(source, "w", encoding="utf-8", newline="") as f:
        csv.writer(f, quoting=csv.QUOTE_ALL, lineterminator="\r\n").writerows(rows)
    converted = tmp_path / "jp.csv"
    convert_csv(game_data, str(source), str(converted), from_deling_csv=True,
                field_fonts={"rooma": ["赦"], "roomb": ["張"]})
    with open(converted, encoding="utf-8", newline="") as f:
        texts = [row[0] for row in csv.reader(f)]
    assert texts[2] == "容赦なく" and texts[4] == "張"
    back = tmp_path / "back.csv"
    convert_csv(game_data, str(converted), str(back), from_deling_csv=False,
                field_fonts={"rooma": ["赦"], "roomb": ["張"]})
    assert back.read_text(encoding="utf-8") == source.read_text(encoding="utf-8")
