"""The Cronos new cards table (CCGroup/cronoscards.py): read like Cronos' MoreCards.dll reads cards.csv
(same order, levels, rejected lines), written back unchanged, edited, and the new cards' own pictures."""
import struct

from CCGroup import cronoscards
from CCGroup.cronoscards import CardTable, NewCard, VanillaMove

SAMPLE = """# header line
#
110 ; 10 ; 2 ; 3 ; 2 ; A ; none ; 20 ; normal ; ; 0 ; G-Soldier ; G-Soldier, Elite Soldier
111 ; start ; 1 ; 1 ; 1 ; 1 ; fire ; 5 ; normal ; ; 3 ; Esthar Soldier
# a comment kept above Omega
112 ; 76 ; 8 ; 7 ; 4 ; 6 ; holy ; 100 ; rare ; ; 76 ; Omega Weapon   # trailing comment
5 ; 110
113 ; 999 ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; normal ; ; 0 ; Bad
113 ; 200 ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; normal ; ; 0 ; Bad
114 ; 1 ; 0 ; 1 ; 1 ; 1 ; none ; 1 ; normal ; ; 0 ; Bad
115 ; 1 ; 1 ; 1 ; 1 ; 1 ; lava ; 1 ; normal ; ; 0 ; Bad
116 ; 1 ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; epic ; 0 ; Bad
117 ; 1 ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; normal ; ; 110 ; Bad
118 ; 1 ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; normal ; ; 0 ; Bad@
110 ; 1 ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; normal ; ; 0 ; Twice
6 ; 1 ; 1 ; ; ; ; fire
119 ; 119 ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; normal ; ; 0 ; Self
"""


def test_reads_like_morecards():
    """The same table and checks as MoreCards' own unit test (DllCreator/MoreCards/tests)."""
    table = CardTable.from_text(SAMPLE)
    assert len(table.errors) == 10
    assert len(table.new_cards()) == 3 and table.count() == 113 and table.levels() == 11
    assert table.order[0] == 111 and table.order[1] == 0
    assert table.order.index(110) == 11 and table.order.index(5) == 12
    assert table.level_of(10) == 1 and table.level_of(110) == 2 and table.level_of(5) == 2
    assert table.order.index(112) == table.order.index(76) + 1
    assert table.is_rare(112) and not table.is_rare(110) and table.is_rare(77) and not table.is_rare(76)
    assert table.new_card(110).right == 10 and table.new_card(111).element == "fire"
    assert table.new_card(110).source == "G-Soldier, Elite Soldier"
    assert table.order[112] == 109 and table.level_cards(10) == [107, 108, 109]


def test_categories():
    table = CardTable.from_text("110 ; 76 ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; normal ; ; 0 ; Plain\n"
                                "111 ; 110 ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; rare ; ; 0 ; Rare\n"
                                "112 ; 111 ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; rare ; gf ; 0 ; Rare GF\n"
                                "113 ; 112 ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; normal ; PLAYER ; 0 ; Player\n"
                                "3 ; 2 ; ; ; ; ; ; ; ; boss\n"
                                "114 ; 113 ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; normal ; hero ; 0 ; Bad\n"
                                "4 ; 3 ; ; ; ; ; ; ; ; boss ; 4\n")
    assert len(table.errors) == 2
    assert table.category_of(110) == "monster" and table.category_of(111) == "boss"
    assert table.category_of(112) == "gf" and table.category_of(113) == "player"
    assert table.category_of(3) == "boss" and table.order.index(3) == 3
    assert table.category_of(4) == "monster" and table.category_of(77) == "gf" and table.category_of(99) == "player"


def test_written_back_unchanged():
    text = ("# MoreCards header\n#\n# id ; after ; ...\n"
            "# Test level\n"
            "110 ; 76 ; 8 ; 3 ; 7 ; 6 ; thunder ; 84 ; normal ; monster ; 28 ; GIM52A\n"
            "113 ; 110 ; 7 ; 6 ; 8 ; 4 ; none ; 85 ; normal ; monster ; 73 ; Esthar Soldier II ; Esthar Soldier\n"
            "120 ; 113 ; 8 ; 6 ; 3 ; A ; wind ; 86 ; rare ; ; 16 ; Paratrooper ; ; 118 ; 5 ; 2\n"
            "0 ; start ; ; ; ; ; ; ; ; boss\n"
            "12 ; 5\n")
    table = CardTable.from_text(text)
    assert not table.errors
    assert table.to_text() == text
    again = CardTable.from_text(table.to_text())
    assert again.order == table.order


def test_edit_add_move_remove():
    table = CardTable()
    gim = table.add_new_card(43, name="GIM52A", top=8, down=3, left=7, right=6, element="thunder", power=84)
    assert gim.card_id == 110 and table.level_of(110) == 5 and table.order[44] == 110
    faculty = table.add_new_card(110, name="Garden Faculty")
    assert faculty.card_id == 111 and table.order[45] == 111
    table.move(110, 76)  # GIM52A to the end of level 7: Garden Faculty now follows card 43
    assert table.order.index(110) == table.order.index(76) + 1
    assert table.order[44] == 111
    table.move(111, 110)
    assert table.order.index(111) == table.order.index(110) + 1
    table.remove_new_card(110)  # Garden Faculty takes its place, after 76
    assert table.order.index(111) == table.order.index(76) + 1
    again = CardTable.from_text(table.to_text())
    assert not again.errors and again.order == table.order


def test_lines_written_so_every_after_is_defined_above():
    table = CardTable()
    first = table.add_new_card(76, name="First")
    second = table.add_new_card(first.card_id, name="Second")
    table.move(first.card_id, second.card_id)  # a loop would be refused by the game; here: second after 76
    table.move(second.card_id, 76)
    table.move(first.card_id, second.card_id)
    again = CardTable.from_text(table.to_text())
    assert not again.errors and again.order == table.order


def test_vanilla_category_kept_on_its_line():
    table = CardTable()
    table.set_category(0, "boss")
    assert table.category_of(0) == "boss" and table.order[:2] == [0, 1]
    assert CardTable.from_text(table.to_text()).category_of(0) == "boss"
    table.set_category(0, "monster")  # back to its own: the line goes away
    assert table.entries == []


def _art_page(slot_colours):
    """A TIM like make_card_art.py writes: 8 bpp, palette of 256, 256x192, slots of 64x64, 4 a row."""
    clut = struct.pack("<IHHHH", 12 + 512, 0, 216, 256, 1) + struct.pack("<256H", *([0] + [0x7FFF] * 255))
    pixels = bytearray(256 * 192)
    for slot, colour in slot_colours.items():
        x0, y0 = (slot % 4) * 64, (slot // 4) * 64
        for y in range(64):
            pixels[(y0 + y) * 256 + x0:(y0 + y) * 256 + x0 + 64] = bytes([colour]) * 64
    image = struct.pack("<IHHHH", 12 + len(pixels), 896, 0, 128, 192) + bytes(pixels)
    data = struct.pack("<II", 0x10, 9) + clut + image
    return data + bytes(51200 - len(data))


def test_own_pictures_next_to_cards_csv(tmp_path):
    cronos = tmp_path / "cronos"
    (cronos / "cardart").mkdir(parents=True)
    (cronos / "cards.csv").write_text("")
    (cronos / "cardart" / "art_00.tim").write_bytes(_art_page({0: 5, 3: 7}))
    (cronos / "cardart" / "art_01.tim").write_bytes(_art_page({10: 1}))
    pictures = cronoscards.own_pictures(str(cronos / "cards.csv"))
    assert sorted(pictures) == [110, 113, 131]
    assert pictures[110].size == (64, 64) and pictures[110].getpixel((10, 10))[3] == 255
    assert cronoscards.own_pictures(str(tmp_path / "elsewhere.csv")) == {}


def test_element_bits():
    assert [cronoscards.element_bits(name) for name in cronoscards.ELEMENTS] == [0, 1, 2, 4, 8, 16, 32, 64, 128]
    assert cronoscards.element_of_bits(32) == "wind" and cronoscards.element_of_bits(3) == "none"


TODAY = ("# header\n"
         "# Level 1\n"
         "55 ; 54 ; ; ; ; ; ; ; ; boss ; 143 ; Fujin ; Balamb Garden\n"
         "110 ; 76 ; 5-8 ; 5-8 ; 2-A ; 7 ; none ; 87 ; normal ; monster ; 76 ; Dummy   # drawn for each match\n"
         "111 ; 110 ; 7 ; 3 ; A ; 4 ; none ; 78 ; rare ; boss ; 47 ; U.F.O. ; ; ; ; ; 144:water, 145\n"
         "112 ; 111 ; 6 ; 5 ; 8 ; 5 ; none ; 85 ; rare ; ; 48 ; Sorceress (1)\n")


def test_ranges_pictures_and_vanilla_names():
    """What the table can say since 2027: a side drawn for each match, more pictures with their element, a name and
    a picture for a vanilla card, parentheses in a name."""
    table = CardTable.from_text(TODAY)
    assert not table.errors and table.to_text() == TODAY
    dummy = table.new_card(110)
    assert (dummy.top, dummy.top_most, dummy.left, dummy.left_most, dummy.right, dummy.right_most) == (5, 8, 2, 10, 7, 0)
    assert dummy.shown_side("top") == "?" and dummy.shown_side("right") == "7"
    assert table.new_card(111).pictures == [(144, "water"), (145, "")]
    assert table.name_of(55) == "Fujin" and table.picture_of(55) == 143 and table.picture_of(54) is None
    assert table.picture_of(111) == 111 and table.name_of(112) == "Sorceress (1)"


def test_refused_ranges_and_pictures():
    def errors(line):
        return CardTable.from_text(line).errors
    card = "110 ; 76 ; {} ; 1 ; 1 ; 1 ; none ; 1 ; normal ; ; 0 ; Card ; ; ; ; ; {}"
    assert not errors(card.format("5 - 8", "")) and not errors(card.format("9-a", "144 : FIRE ,145"))
    for side in ("8-5", "5-5", "5-", "-5", "0-5", "5-12", "5-6-7"):
        assert errors(card.format(side, "")), side
    for pictures in ("109", "255", "144,144", "144:lava", "144:", "144,"):
        assert errors(card.format("5", pictures)), pictures
    vanilla = "55 ; 54 ; ; ; ; ; ; ; ; ; {} ; ; ; ; ; ; {}"
    assert not errors(vanilla.format("143", "144"))
    assert errors(vanilla.format("143", "144:fire")) and errors(vanilla.format("", "144"))
    assert errors(vanilla.format("109", "")) and errors("55 ; 54 ; 5-8")


def test_unreadable_lines_are_kept():
    text = ("# header\n"
            "110 ; 76 ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; normal ; ; 0 ; First\n"
            "111 ; 110 ; 1 ; 1 ; 1 ; 1 ; lava ; 1 ; normal ; ; 0 ; Bad\n"
            "# above the last\n"
            "112 ; 110 ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; normal ; ; 0 ; Last\n"
            "113 ; 999\n")
    table = CardTable.from_text(text)
    assert len(table.errors) == 2 and table.to_text() == text
    table.remove_new_card(112)  # what was above its line stays
    assert "lava" in table.to_text() and "113 ; 999" in table.to_text() and "# above the last" in table.to_text()


def test_vanilla_name_and_picture_survive_edits():
    table = CardTable.from_text(TODAY)
    table.set_category(55, "monster")  # its default, in its own place: the line still names it
    assert table.name_of(55) == "Fujin" and "143 ; Fujin" in table.to_text()
    table.move(55, 60)
    assert table.picture_of(55) == 143 and "55 ; 60" in table.to_text()


def test_a_new_card_does_not_take_a_picture_number():
    lines = [f"{card_id} ; start ; 1 ; 1 ; 1 ; 1 ; none ; 1 ; normal ; ; 0 ; Card" for card_id in range(110, 143)]
    table = CardTable.from_text("\n".join(lines) + " ; ; ; ; ; 144, 145\n55 ; 54 ; ; ; ; ; ; ; ; ; 143\n")
    assert not table.errors
    assert table.add_new_card(10, name="Next").card_id == 146


def _match_tim(colour):
    clut = struct.pack("<I4H", 12 + 256, 768, 192, 128, 1) + struct.pack("<128H", *([0x7FFF] * 128))
    pixels = bytes([0]) * 64 + bytes([colour]) * (64 * 63)  # a transparent first line
    return struct.pack("<II", 0x10, 9) + clut + struct.pack("<I4H", 12 + 4096, 896, 256, 32, 64) + pixels


def test_the_match_picture_comes_first(tmp_path):
    """The match's picture (no background) is shown like the vanilla cards', the menu page's only without it."""
    from PIL import Image
    art = tmp_path / "cronos" / "cardart"
    art.mkdir(parents=True)
    path = str(tmp_path / "cronos" / "cards.csv")
    (art / "art_00.tim").write_bytes(_art_page({0: 5, 3: 7}))
    (art / "game_110.tim").write_bytes(_match_tim(4))
    (art / "game_111.tim").write_bytes(b"not a picture")
    pictures = cronoscards.own_pictures(path)
    assert sorted(pictures) == [110, 113]
    assert pictures[110].getpixel((3, 0))[3] == 0 and pictures[110].getpixel((3, 3)) == (248, 248, 248, 255)
    assert pictures[113].getpixel((3, 0))[3] == 255
    hd = tmp_path / "mods" / "Textures" / "morecards"
    hd.mkdir(parents=True)
    Image.new("RGBA", (512, 512), (9, 8, 7, 255)).save(hd / "card_110_00.png")
    assert cronoscards.hd_picture(path, 110).getpixel((5, 5)) == (9, 8, 7, 255)
    assert cronoscards.hd_picture(path, 111) is None


def test_s_is_a_side_stronger_than_a():
    assert cronoscards.parse_side("S") == cronoscards.parse_side("s") == cronoscards.parse_side("11") == (11, 0)
    assert cronoscards.parse_side("9-S") == (9, 11) and cronoscards.parse_side("12") is None
    assert cronoscards.side_text(11) == "S" and cronoscards.side_text(10, 11) == "A-S"


def test_sides_of_an_original_card():
    table = cronoscards.CardTable.from_text("# header\n0 ; start   # Geezard\n109 ; 108 ; S ; ; 9 ; A\n5 ; 4 ; 5-8\n6 ; 5 ; 12\n")
    assert table.sides_of(109) == {"top": 11, "left": 9, "right": 10} and table.sides_of(1) == {}
    assert len(table.errors) == 2  # no range, no 12
    table.set_side(0, "down", 11)
    assert "0 ; start ; ; S   # Geezard" in table.to_text()
    table.set_side(0, "down", None)
    assert "0 ; start   # Geezard" in table.to_text()  # a line with a comment stays
