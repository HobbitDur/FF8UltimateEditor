"""The Gunblade tool on copies of the vanilla files: versions listed, a window moved and saved, read back."""
import pathlib
import shutil

import pytest
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from FF8GameData.dat import exeanimset
from FF8GameData.dat.gunbladetrigger import UNITS_PER_FRAME

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXE = ROOT / "extracted_files" / "FF8_EN.exe"
BATTLE = ROOT / "extracted_files" / "battle"

pytestmark = pytest.mark.skipif(not (EXE.exists() and (BATTLE / "d0w000.dat").exists()
                                     and (BATTLE / "d0c000.dat").exists()),
                                reason="extracted_files (FF8_EN.exe, battle/d0c000.dat, d0w000.dat) are missing")


@pytest.fixture
def answers(monkeypatch):
    """QMessageBox answers Yes and records what was asked or said."""
    said = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(
        lambda *args, **kwargs: (said.append(args[2]), QMessageBox.StandardButton.Yes)[1]))
    for name in ("warning", "information"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(lambda *args, **kwargs: said.append(args[2])))
    return said


@pytest.fixture
def widget(tmp_path, answers):
    from Common.fileregistry import FileRegistry
    from Gunblade.gunbladewidget import GunbladeWidget
    QApplication.instance() or QApplication([])
    for name in ("d0c000.dat", "d0w000.dat", "d0w001.dat"):
        shutil.copy(BATTLE / name, tmp_path / name)
    tool = GunbladeWidget(game_data_folder=str(ROOT / "FF8GameData"), file_registry=FileRegistry())
    tool.source.exe_binding.open_path(str(EXE))
    tool.body_binding.open_path(str(tmp_path / "d0c000.dat"))
    tool.weapon_bindings[0].open_path(str(tmp_path / "d0w000.dat"))
    tool.weapon_bindings[1].open_path(str(tmp_path / "d0w001.dat"))
    yield tool
    tool.deleteLater()


def select(tool, key):
    keys = [tool.version_selector.itemData(row) for row in range(tool.version_selector.count())]
    tool.version_selector.setCurrentIndex(keys.index(key))


def test_versions_and_hits_are_listed(widget):
    keys = [widget.version_selector.itemData(row) for row in range(widget.version_selector.count())]
    assert "attack" in keys and 160 in keys and 343 in keys
    assert "double_cut" not in keys                       # vanilla weapon files have no 2x Cut
    select(widget, 333)
    assert widget.table.rowCount() == 8
    assert widget.table.cellWidget(0, 2).value() == 2     # closes 2 frames into the hit's animation


def test_renzokuken_window_saved_as_animset(widget, tmp_path, monkeypatch, answers):
    select(widget, 160)
    assert widget.move_window(0, UNITS_PER_FRAME)         # needs a timing animation: added (answered Yes)
    assert any("timing animation" in text for text in answers)
    assert widget.has_unsaved_changes()
    target = tmp_path / "effect_160.animset"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *args, **kwargs: (str(target), "")))
    assert widget.save_files() is not False
    assert not widget.has_unsaved_changes()
    saved = exeanimset.AnimSet.parse(target.read_bytes(), exeanimset.anim_set_info(160))
    vanilla = exeanimset.read_exe_anim_sets(EXE.read_bytes())[exeanimset.anim_set_info(160)]
    animations = exeanimset.split_animation_section(saved.body)
    assert animations[:-1] == exeanimset.split_animation_section(vanilla.body)   # the same bytes
    assert animations[-1][0] == 1                          # then the timing animation (1 frame)
    widget._load_version()
    hit = widget.timing.hits[0]
    assert hit.close - hit.anim_start == 3 * UNITS_PER_FRAME


def test_attack_saved_in_every_weapon(widget, tmp_path):
    select(widget, "attack")
    before = (tmp_path / "d0w001.dat").read_bytes()
    close = widget.timing.hits[0].close
    assert widget.move_window(0, -UNITS_PER_FRAME)
    assert widget.save_files() is not False
    after = (tmp_path / "d0w001.dat").read_bytes()
    assert after != before
    # only the sequence section changed: the sections before it are the same bytes
    import struct
    sequences = struct.unpack_from("<I", before, 4 + 4 * 3)[0]
    assert after[4 + 4 * 9:sequences] == before[4 + 4 * 9:sequences]
    for index in (0, 1):
        widget.weapon_bindings[index].reload_from_disk()
    select(widget, "attack")
    assert widget.timing.hits[0].close == close - UNITS_PER_FRAME
