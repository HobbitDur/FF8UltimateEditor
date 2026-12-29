"""The import and export dialogs of Shiva reopen in the folder last used, also after the editor is restarted.

They used to open with no folder at all, so each import or export started from the system's default.
Export and import of a tab share their folder; the Refine, SeeD tests and Magazine pictures tabs
each keep their own.
"""
import os
import pathlib
import shutil
import sys

import pytest
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from Common.fileregistry import FileRegistry
from FF8GameData.gamedata import GameData
from FF8GameData.menu.mngrp.mngrpmanager import MngrpManager
from Shiva.ShivaMagazinePicture.shivamagazinepicturewidget import ShivaMagazinePictureWidget
from Shiva.ShivaRefine.shivarefinewidget import ShivaRefineWidget
from Shiva.ShivaSeedTest.shivaseedtestwidget import ShivaSeedTestWidget
from Shiva.shivawidget import ShivaWidget

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
MENU = PROJECT_ROOT / "extracted_files" / "menu"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture(scope="module")
def game_data():
    data = GameData(str(PROJECT_ROOT / "FF8GameData"))
    data.load_sysfnt_data()
    data.load_mngrp_data()
    data.load_item_data()
    data.load_magic_data()
    data.load_card_data()
    return data


def new_registry(tmp_path):
    """A new registry on the same settings file, as after a restart of the editor."""
    return FileRegistry(QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat))


def test_shiva_gives_its_tabs_the_shared_registry(qapp):
    registry = FileRegistry()
    shiva = ShivaWidget(game_data_folder=str(PROJECT_ROOT / "FF8GameData"), file_registry=registry)
    assert shiva.refine_tab.file_registry is registry
    assert shiva.seed_test_tab.file_registry is registry
    assert shiva.magazine_tab.file_registry is registry


@pytest.mark.ff8data("extracted_files/menu/mngrp.bin", "extracted_files/menu/mngrphd.bin")
@pytest.mark.parametrize("tab_class, other_class, csv_name", [
    (ShivaRefineWidget, ShivaSeedTestWidget, "refine.csv"),
    (ShivaSeedTestWidget, ShivaRefineWidget, "seed_test.csv")])
def test_csv_dialogs_reopen_in_the_last_folder(qapp, game_data, tmp_path, monkeypatch, tab_class, other_class, csv_name):
    for name in ("mngrp.bin", "mngrphd.bin"):
        shutil.copy(MENU / name, tmp_path / name)
    manager = MngrpManager(game_data=game_data)
    manager.load_file(str(tmp_path / "mngrphd.bin"), str(tmp_path / "mngrp.bin"))

    def open_tab():
        tab = tab_class(game_data, file_registry=new_registry(tmp_path))
        tab.load_from_mngrp(manager)
        return tab

    exported, moved = tmp_path / "exported", tmp_path / "moved"
    exported.mkdir()
    moved.mkdir()
    started, answer = [], []

    def dialog(parent=None, caption="", directory="", filter=""):
        started.append(os.path.normpath(directory) if directory else "")
        return answer[-1], filter

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(dialog))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(dialog))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *args: None))
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(lambda *args: pytest.fail(args[-1])))

    tab = open_tab()
    answer.append((exported / csv_name).as_posix())  # Qt gives forward slashes
    tab.export_csv()
    assert started[-1] == csv_name  # nothing remembered yet
    shutil.copy(exported / csv_name, moved / csv_name)

    tab = open_tab()
    answer.append((moved / csv_name).as_posix())
    tab.import_csv()
    assert started[-1] == str(exported)

    answer.append("")  # cancelled: the folder stays
    tab.export_csv()
    tab.import_csv()
    assert started[-2:] == [str(moved / csv_name), str(moved)]

    assert new_registry(tmp_path).last_folder(other_class.CSV_FOLDER_KEY) == ""  # the other tab has its own


@pytest.mark.ff8data("extracted_files/menu/mngrp.bin", "extracted_files/menu/mngrphd.bin",
                     "extracted_files/menu/mag00.TEX")
def test_magazine_picture_dialogs_reopen_in_the_last_folder(qapp, game_data, tmp_path, monkeypatch):
    for name in ("mngrp.bin", "mngrphd.bin", "mag00.TEX"):
        shutil.copy(MENU / name, tmp_path / name)
    exported, moved = tmp_path / "exported", tmp_path / "moved"
    exported.mkdir()
    moved.mkdir()
    manager = MngrpManager(game_data=game_data)
    manager.load_file(str(tmp_path / "mngrphd.bin"), str(tmp_path / "mngrp.bin"))
    started, answer = [], []

    def dialog(parent=None, caption="", directory="", filter=""):
        started.append(os.path.normpath(directory) if directory else "")
        return answer[-1], filter

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(dialog))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(dialog))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *args: pytest.fail(args[-1])))

    def open_tab():
        tab = ShivaMagazinePictureWidget(file_registry=new_registry(tmp_path))
        tab.load_from_mngrp(manager)
        tab.slot_list.setCurrentRow(0)
        return tab

    answer.append((exported / "picture.png").as_posix())
    open_tab()._export()
    suggested = started[-1]
    assert suggested.endswith(".png") and os.path.dirname(suggested) == ""  # nothing remembered yet
    shutil.copy(exported / "picture.png", moved / "picture.png")

    tab = open_tab()
    answer.append((moved / "picture.png").as_posix())
    tab._replace()
    assert started[-1] == str(exported)

    answer.append("")  # cancelled: the folder stays
    tab._export()
    tab._replace()
    assert started[-2:] == [str(moved / suggested), str(moved)]
