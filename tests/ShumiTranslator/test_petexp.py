"""pet_exp.msg + pet_exp.bin (Angelo's moves in the Status menu) in ShumiTranslator: both files are saved
together, and the points to learn each move stay."""
import pathlib
import shutil
import struct

import pytest
from PyQt6.QtWidgets import QApplication, QMessageBox

from FF8GameData.gamedata import FileType, GameData
from FF8GameData.menu.petexp import PetExp

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
MENU = PROJECT_ROOT / "extracted_files" / "menu"
TEXTS = ["{Angelo} Rush", "Damage one enemy", "Angel Wing", "Release sorceress power"]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="module")
def game_data():
    data = GameData(str(PROJECT_ROOT / "FF8GameData"))
    data.load_all()
    return data


def _files(folder, game_data, texts=TEXTS):
    msg, offsets = bytearray(), []
    for text in texts:
        offsets.append(len(msg))
        msg += bytes(game_data.translate_str_to_hex(text)) + b"\0"
    (folder / "pet_exp.msg").write_bytes(msg)
    (folder / "pet_exp.bin").write_bytes(b"".join(struct.pack("<HHB3x", offsets[2 * i], offsets[2 * i + 1], 10 + i)
                                                  for i in range(len(texts) // 2)))
    return folder / "pet_exp.msg", folder / "pet_exp.bin"


def _as_the_game_reads(game_data, msg_path, bin_path):
    """[(name, description, points)] through the offsets (0x4CDA60, 0x4CECB0, 0x4CDA40)."""
    msg, data = msg_path.read_bytes(), bin_path.read_bytes()

    def text(offset):
        return game_data.translate_hex_to_str(msg[offset:msg.index(0, offset)])
    return [(text(name), text(description), points) for name, description, points in struct.iter_unpack("<HHB3x", data)]


def test_a_longer_text_moves_the_offsets_and_keeps_the_points(qapp, game_data, tmp_path):
    from ShumiTranslator.shumitranslator import ShumiTranslator
    msg_path, bin_path = _files(tmp_path, game_data)
    original = msg_path.read_bytes(), bin_path.read_bytes()
    shumi = ShumiTranslator(game_data_folder=str(PROJECT_ROOT / "FF8GameData"))
    shumi.petexp_binding.open_path(str(msg_path))
    pane = shumi.tab_widget.currentWidget()
    assert pane.file_type == FileType.PET_EXP
    section = pane.section_widget_list[0]
    assert [text.get_str() for text in section.section.get_text_list()] == TEXTS

    pane.save(None)
    assert (msg_path.read_bytes(), bin_path.read_bytes()) == original  # nothing edited: the same files

    section.set_text_from_id(1, "Damage one enemy a lot")
    assert "pet_exp.bin" in pane.save(None)
    assert _as_the_game_reads(game_data, msg_path, bin_path) == [
        ("{Angelo} Rush", "Damage one enemy a lot", 10), ("Angel Wing", "Release sorceress power", 11)]


def test_moves_sharing_a_text_can_be_given_their_own(game_data, tmp_path):
    msg_path, bin_path = _files(tmp_path, game_data)
    data = bytearray(bin_path.read_bytes())
    data[8 + 2:8 + 4] = data[2:4]  # Angel Wing shows Rush's description
    msg = msg_path.read_bytes()
    msg_path.write_bytes(msg[:struct.unpack_from("<H", bin_path.read_bytes(), 8 + 2)[0]])  # ...and its own is gone
    bin_path.write_bytes(data)
    original = msg_path.read_bytes(), bin_path.read_bytes()
    moves = PetExp.from_files(game_data, msg_path)
    assert moves.build() == original
    moves.get_text_list()[3].set_str("Its own")
    moves.save_file(msg_path)
    assert [move[1] for move in _as_the_game_reads(game_data, msg_path, bin_path)] == ["Damage one enemy", "Its own"]


def test_the_msg_alone_is_refused(qapp, game_data, tmp_path, monkeypatch):
    from ShumiTranslator.shumitranslator import ShumiTranslator
    msg_path, bin_path = _files(tmp_path, game_data)
    bin_path.unlink()
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: shown.append(args[2]))
    shumi = ShumiTranslator(game_data_folder=str(PROJECT_ROOT / "FF8GameData"))
    shumi.petexp_binding.open_path(str(msg_path))
    assert shumi.tab_widget.count() == 0 and "pet_exp.bin" in shown[0]


def test_files_that_do_not_go_together_are_refused(game_data, tmp_path):
    msg_path, _bin_path = _files(tmp_path, game_data)
    msg_path.write_bytes(msg_path.read_bytes()[:20])
    with pytest.raises(ValueError, match="past the end"):
        PetExp.from_files(game_data, msg_path)


@pytest.mark.ff8data("extracted_files/menu/pet_exp.msg", "extracted_files/menu/pet_exp.bin")
def test_the_game_files_are_the_same_after_every_text_is_written_again(game_data, tmp_path):
    for name in ("pet_exp.msg", "pet_exp.bin"):
        shutil.copy(MENU / name, tmp_path / name)
    moves = PetExp.from_files(game_data, tmp_path / "pet_exp.msg")
    texts = moves.get_text_list()
    assert len(texts) == 18 and texts[14].get_str() == "Wishing Star"
    for text in texts:
        text.set_str(text.get_str())
    moves.save_file(tmp_path / "pet_exp.msg")
    for name in ("pet_exp.msg", "pet_exp.bin"):
        assert (tmp_path / name).read_bytes() == (MENU / name).read_bytes()
