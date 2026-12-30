"""Ifrit takes kernel.bin as a complementary file: when one is open (in Ifrit or any tool sharing
it), the spell, item and enemy-attack names it holds are the ones Ifrit shows - the Draw / Mug /
Drop lists of the Stat tab first of all. Opening or removing it refreshes the shown file without
re-reading it from disk, so unsaved edits stay.

Needs the real (copyright, gitignored) files under extracted_files/.
"""
import os
import pathlib

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication, QMessageBox

PROJECT_ROOT = pathlib.Path(__file__).parent.parent
KERNEL = PROJECT_ROOT / "extracted_files" / "main" / "kernel.bin"
MODEL = PROJECT_ROOT / "extracted_files" / "battle" / "c0m071.dat"
pytestmark = pytest.mark.ff8data("extracted_files/main/kernel.bin", "extracted_files/battle/c0m071.dat")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def renamed_kernel(tmp_path):
    """A copy of kernel.bin where spell 1 (Fire) is called Blaze."""
    from FF8GameData import kernelnames
    from FF8GameData.gamedata import GameData
    from FF8GameData.kernel.kernelmanager import KernelManager
    game_data = GameData(str(PROJECT_ROOT / "FF8GameData"))
    game_data.load_kernel_data()
    manager = KernelManager(game_data)
    manager.load_file(str(KERNEL))
    sections = {section.id: section for section in manager.section_list if section}
    texts = sections[kernelnames._text_section_id(game_data, 2)].get_text_list()
    texts[1 * kernelnames._texts_per_entry(game_data, 2)].set_str("Blaze")
    path = tmp_path / "kernel.bin"
    manager.save_file(str(path))
    return str(path)


def _draw_combo_text(pane, spell_id):
    combo = pane._stat_widget._loot_widgets['low_lvl_mag'][0][0]
    return combo.itemText(combo.findData(spell_id))


def test_kernel_bin_names_the_draws_and_goes_away_with_it(app, renamed_kernel, monkeypatch):
    from PyQt6.QtCore import QSettings
    from Common.fileregistry import FileRegistry
    from Ifrit.ifritmonsterwidget import IfritMonsterWidget
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: QMessageBox.StandardButton.Ok)
    registry = FileRegistry()
    ifrit = IfritMonsterWidget(QSettings("FF8UltimateEditorTest", "KernelNames"),
                               game_data_folder=str(PROJECT_ROOT / "FF8GameData"),
                               file_registry=registry)
    ifrit.file_registry.cronos_mode.set_enabled(False)
    # kernel.bin is one of its complementary files (scene.out, for linked parts, is another)
    assert ifrit.kernel_binding.read_only and ifrit.kernel_binding in ifrit.file_bindings()
    ifrit.load_file(str(MODEL))
    pane = ifrit._files[0]['pane']
    stats = pane._stat_widget
    draw = stats._loot_widgets['low_lvl_mag'][0][0]
    mug = stats._loot_widgets['low_lvl_mug'][0][0]

    # No kernel.bin: no built-in spell or item names either - the id only, greyed out, and the
    # group's notice says to open one. The quantities stay editable.
    stats._data['low_lvl_mag'][0]['ID'] = 1           # an unsaved edit, kept through it all
    stats.load_data()
    assert not draw.isEnabled() and draw.count() == 1 and draw.currentData() == 1
    assert "kernel.bin" in draw.currentText() and "Fire" not in draw.currentText()
    assert not mug.isEnabled()
    assert not stats._loot_notices['low_lvl_mag'].isHidden()
    assert stats._loot_widgets['low_lvl_mag'][0][1].isEnabled()

    registry.open_file("kernel.bin", renamed_kernel)   # e.g. opened in SolomonRing
    assert stats._data['low_lvl_mag'][0]['ID'] == 1
    stats.load_data()
    assert draw.isEnabled() and _draw_combo_text(pane, 1) == "1: Blaze" and draw.currentData() == 1
    assert mug.isEnabled() and mug.itemText(mug.findData(1)) == "1: Potion"
    assert stats._loot_notices['low_lvl_mag'].isHidden()

    registry.close_file("kernel.bin")                  # removed: back to no names at all
    stats.load_data()
    assert not draw.isEnabled() and draw.count() == 1 and draw.currentData() == 1
    assert stats._data['low_lvl_mag'][0]['ID'] == 1
    ifrit.deleteLater()


def test_devour_effects_are_named_only_by_a_kernel_bin(app, monkeypatch):
    from PyQt6.QtCore import QSettings
    from Common.fileregistry import FileRegistry
    from Ifrit.ifritmonsterwidget import IfritMonsterWidget
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: QMessageBox.StandardButton.Ok)
    registry = FileRegistry()
    ifrit = IfritMonsterWidget(QSettings("FF8UltimateEditorTest", "KernelDevour"),
                               game_data_folder=str(PROJECT_ROOT / "FF8GameData"),
                               file_registry=registry)
    ifrit.load_file(str(MODEL))
    stats = ifrit._files[0]['pane']._stat_widget
    devour_ids = list(stats.ifrit_manager.enemy.info_stat_data['devour'])

    # No kernel.bin: no built-in names at all - the id only, greyed out, and a notice to open one.
    assert ifrit._game_data.devour_data_json['devour'] == []
    stats.load_data()
    assert not stats._devour_notice.isHidden() and "kernel.bin" in stats._devour_notice.text()
    for combo, devour_id in zip(stats._devour_combos, devour_ids):
        assert not combo.isEnabled() and combo.count() == 1
        assert combo.currentData() == devour_id and combo.currentText().startswith(f"{devour_id}:")

    # With the kernel.bin: its 16 devour texts, in id order, and the boxes are editable.
    registry.open_file("kernel.bin", str(KERNEL))
    stats.load_data()
    names = ifrit._game_data.devour_data_json['devour']
    assert len(names) == 16 and names[0] == {"id": 0, "name": "Tastes okay..."}
    assert stats._devour_notice.isHidden()
    for combo, devour_id in zip(stats._devour_combos, devour_ids):
        assert combo.isEnabled() and combo.count() >= 16 and combo.currentData() == devour_id
    assert stats.ifrit_manager.enemy.info_stat_data['devour'] == devour_ids   # nothing rewritten

    registry.close_file("kernel.bin")
    stats.load_data()
    assert ifrit._game_data.devour_data_json['devour'] == []
    assert not stats._devour_notice.isHidden()
    ifrit.deleteLater()


def test_without_a_kernel_bin_saving_keeps_the_loot_ids(app, monkeypatch, tmp_path):
    """No kernel.bin, so no devour, spell or item names: the boxes only SHOW the ids of the .dat, and a save
    writes them back exactly as they were."""
    import shutil
    from PyQt6.QtCore import QSettings
    from Common.fileregistry import FileRegistry
    from Ifrit.ifritmonsterwidget import IfritMonsterWidget
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: QMessageBox.StandardButton.Ok)
    work = tmp_path / MODEL.name
    shutil.copy(MODEL, work)
    ifrit = IfritMonsterWidget(QSettings("FF8UltimateEditorTest", "KernelDevourSave"),
                               game_data_folder=str(PROJECT_ROOT / "FF8GameData"),
                               file_registry=FileRegistry())
    ifrit.load_file(str(work))
    f = ifrit._files[0]
    f['pane']._stat_widget.load_data()
    loot_keys = ('devour', 'low_lvl_mag', 'med_lvl_mag', 'high_lvl_mag', 'low_lvl_mug',
                 'med_lvl_mug', 'high_lvl_mug', 'low_lvl_drop', 'med_lvl_drop', 'high_lvl_drop')
    info = f['manager'].enemy.info_stat_data
    before = {key: [dict(e) if isinstance(e, dict) else e for e in info[key]] for key in loot_keys}
    assert any(before['devour'])             # c0m071 has real devour effects to lose
    f['manager'].save_file(str(work))
    saved = f['manager'].parse_file(str(work), free_animation=True)
    assert {key: saved.info_stat_data[key] for key in loot_keys} == before
    ifrit.deleteLater()


def test_status_defense_shows_values_below_neutral(app, monkeypatch, tmp_path):
    """A status defense byte under 100 (more vulnerable than neutral: retail has 80) must show as
    its real value (-20), not clamped to 0, and survive a save untouched."""
    import shutil
    from PyQt6.QtCore import QSettings
    from Common.fileregistry import FileRegistry
    from FF8GameData.monsterdata import AIData
    from Ifrit.ifritmonsterwidget import IfritMonsterWidget
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: QMessageBox.StandardButton.Ok)
    assert AIData.STATUS_DEF_MIN_VAL == -100 and AIData.STATUS_DEF_MAX_VAL == 155   # bytes 0..255
    work = tmp_path / MODEL.name
    shutil.copy(MODEL, work)
    ifrit = IfritMonsterWidget(QSettings("FF8UltimateEditorTest", "StatusDef"),
                               game_data_folder=str(PROJECT_ROOT / "FF8GameData"),
                               file_registry=FileRegistry())
    ifrit.load_file(str(work))
    f = ifrit._files[0]
    stats = f['pane']._stat_widget
    stats._data['status_def'][0] = -20
    stats.load_data()
    assert stats._status_spins[0].value() == -20
    f['manager'].save_file(str(work))
    assert f['manager'].parse_file(str(work), free_animation=True).info_stat_data['status_def'][0] == -20
    ifrit.deleteLater()


def test_status_defense_rows_are_named_in_the_engine_order():
    """The 20 status-defense bytes of a monster .dat are copied by setMonsterInfoFromDatInfoSection
    @0x48bbd0 into FF8BattleMentalStatus: byte 16 -> Confuse (offset 22, STATUS2 0x4000), byte 17 ->
    Drain (offset 23, 0x8000). The labels used to swap those two."""
    import json
    names = [s["name"] for s in json.load(open(PROJECT_ROOT / "FF8GameData" / "Resources" / "json" /
                                                "status.json", encoding="utf8"))["status"]]
    assert names[16] == "Confusion" and names[17] == "Drain"
    assert names[12:16] == ["Reflect", "Doom", "Sub-petrify", "Float"] and names[18] == "Ejection"


def test_gravity_resistance_with_the_cronos_box(app, monkeypatch, tmp_path):
    """Byte 0x17B is read by nothing in the game: with the Cronos box it is the monster's Gravity
    (GravityElement.dll), shown with the elements as the damage taken %; without, the unused status."""
    import shutil
    from PyQt6.QtCore import QSettings
    from Common.fileregistry import FileRegistry
    from FF8GameData.monsterdata import AIData
    from Ifrit.ifritmonsterwidget import IfritMonsterWidget
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: QMessageBox.StandardButton.Ok)
    # every byte has its value in the range, and comes back
    assert [AIData.gravity_status_def(byte - 100) for byte in (0, 100, 150, 200, 255)] == [200, 100, 50, 0, -55]
    assert all(AIData.gravity_status_def(AIData.gravity_status_def(value)) == value for value in range(-100, 156))
    work = tmp_path / MODEL.name
    shutil.copy(MODEL, work)
    ifrit = IfritMonsterWidget(QSettings("FF8UltimateEditorTest", "GravityDef"),
                               game_data_folder=str(PROJECT_ROOT / "FF8GameData"),
                               file_registry=FileRegistry())
    ifrit.file_registry.cronos_mode.set_enabled(False)
    ifrit.load_file(str(work))
    unused = AIData.GRAVITY_DEF_INDEX

    def rows(stats):
        return (stats._elem_form.isRowVisible(stats._gravity_spin),
                stats._status_form.isRowVisible(stats._status_spins[unused]))

    def shown_stats():
        """The Stat tab brought to the front: a tab behind another is refreshed when it is shown."""
        pane = ifrit._files[0]['pane']
        pane._tabs.setCurrentWidget(pane._stat_container)
        assert pane._tabs.currentWidget() is pane._stat_container
        return pane._stat_widget

    assert rows(shown_stats()) == (False, True)
    ifrit.file_registry.cronos_mode.set_enabled(True)          # reloads the file
    f = ifrit._files[0]
    stats = shown_stats()
    assert rows(stats) == (True, False)
    assert stats._gravity_spin.value() == 100        # byte 100 = normal
    before = [list(stats._data[key]) for key in ('elem_def', 'status_def')]
    stats._gravity_spin.setValue(50)
    f['manager'].save_file(str(work))
    saved = f['manager'].parse_file(str(work), free_animation=True).info_stat_data
    assert saved['status_def'][unused] == 50         # byte 150: resists 50%
    assert saved['elem_def'] == before[0] and saved['status_def'][:unused] == before[1][:unused]
    ifrit.file_registry.cronos_mode.set_enabled(False)
    stats = shown_stats()
    assert rows(stats) == (False, True) and stats._status_spins[unused].value() == 50

    # The box is every tool's: ticked with an unsaved edit in Ifrit, the edit stays, still unsaved
    f = ifrit._files[0]
    stats = shown_stats()
    on_disk = work.read_bytes()
    spin = stats._status_spins[0]
    edited = spin.value() + 7 if spin.value() < 90 else spin.value() - 7
    spin.setValue(edited)
    assert f['pane'].dirty
    ifrit.file_registry.cronos_mode.set_enabled(True)
    stats = shown_stats()
    assert rows(stats) == (True, False) and stats._status_spins[0].value() == edited
    assert f['pane'].dirty and work.read_bytes() == on_disk
    ifrit.file_registry.cronos_mode.set_enabled(False)
    assert shown_stats()._status_spins[0].value() == edited and f['pane'].dirty
    f['pane'].save()
    assert f['manager'].parse_file(str(work), free_animation=True).info_stat_data['status_def'][0] == edited
    ifrit.deleteLater()
