"""areames.dc1 (the location names) in ShumiTranslator: read, edited and saved as the game reads it."""
import pathlib
import struct

import pytest
from PyQt6.QtWidgets import QApplication

from FF8GameData.gamedata import FileType, GameData

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def game_data():
    data = GameData(str(PROJECT_ROOT / "FF8GameData"))
    data.load_all()
    return data


def _build(game_data, names):
    """A count, the offsets from the start of the file, then the 0-terminated texts."""
    texts = [bytes(game_data.translate_str_to_hex(name)).rstrip(b"\0") + b"\0" for name in names]
    offsets, position = [], 2 + 2 * len(names)
    for text in texts:
        offsets.append(position)
        position += len(text)
    return struct.pack(f"<H{len(names)}H", len(names), *offsets) + b"".join(texts)


def _name(game_data, data, location_id):
    """The name the game finds (sub_4C0660): 0 for an id past the count, then the offset table."""
    count = struct.unpack_from("<H", data, 0)[0]
    offset = struct.unpack_from("<H", data, 2 + 2 * (location_id if location_id < count else 0))[0]
    return game_data.translate_hex_to_str(data[offset:data.index(0, offset)])


def test_a_longer_name_moves_the_offsets_after_it(qapp, game_data, tmp_path):
    from ShumiTranslator.shumifilepane import ShumiFilePane
    work = tmp_path / "areames.dc1"
    names = ["???", "{Balamb}- Alcauld Plains", "Fire Cavern", "Queen"]
    work.write_bytes(_build(game_data, names))
    original = work.read_bytes()
    pane = ShumiFilePane(game_data, FileType.AREAMES, str(work))
    section = pane.section_widget_list[0]
    assert [text.get_str() for text in section.section.get_text_list()] == names

    pane.save(None)
    assert work.read_bytes() == original  # nothing edited: the same file

    section.set_text_from_id(1, "{Balamb}- The plains around the town")
    pane.save(None)
    saved = work.read_bytes()
    assert [_name(game_data, saved, i) for i in range(5)] == [
        "???", "{Balamb}- The plains around the town", "Fire Cavern", "Queen", "???"]


@pytest.mark.ff8data("extracted_files/menu/areames.dc1")
def test_the_game_file_is_the_same_after_every_name_is_written_again(game_data, tmp_path):
    from FF8GameData.menu.areames import load_areames
    source = PROJECT_ROOT / "extracted_files" / "menu" / "areames.dc1"
    section = load_areames(game_data, str(source))
    texts = section.get_text_list()
    assert len(texts) == 251 and texts[92].get_str() == "Fire Cavern"
    for text in texts:
        text.set_str(text.get_str())
    section.save_file(str(tmp_path / "areames.dc1"))
    assert (tmp_path / "areames.dc1").read_bytes() == source.read_bytes()
