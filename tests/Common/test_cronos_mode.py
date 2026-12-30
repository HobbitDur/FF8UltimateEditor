"""The editor's one Cronos box (Common/cronosmode.py): remembered, and followed by every tool."""
import pytest
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication, QCheckBox

from Common.cronosmode import CronosMode
from Common.fileregistry import FileRegistry


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


def test_off_by_default_and_without_settings(tmp_path):
    assert not CronosMode(_settings(tmp_path)).enabled
    alone = FileRegistry().cronos_mode
    alone.set_enabled(True)
    assert alone.enabled and not FileRegistry().cronos_mode.enabled


@pytest.mark.parametrize("enabled", [True, False])
def test_remembered_after_closing(tmp_path, enabled):
    mode = FileRegistry(_settings(tmp_path)).cronos_mode
    mode.set_enabled(not enabled)
    mode.set_enabled(enabled)
    assert FileRegistry(_settings(tmp_path)).cronos_mode.enabled is enabled


@pytest.mark.parametrize("old_key", CronosMode.OLD_KEYS)
def test_a_box_ticked_in_one_tool_before_is_kept(tmp_path, old_key):
    settings = _settings(tmp_path)
    settings.setValue(old_key, 2 if old_key.startswith("ifrit") else True)   # Ifrit stored a Qt.CheckState
    mode = CronosMode(settings)
    assert mode.enabled
    mode.set_enabled(False)
    assert not CronosMode(_settings(tmp_path)).enabled                       # the new box has the last word


def test_changed_only_when_it_changes():
    mode, seen = CronosMode(), []
    mode.changed.connect(seen.append)
    mode.set_enabled(False)
    mode.set_enabled(True)
    mode.set_enabled(True)
    mode.set_enabled(False)
    assert seen == [True, False]


def test_one_box_for_every_tool(qapp):
    from ff8ultimateeditorwidget import FF8UltimateEditorWidget
    from SolomonRing import formula_specs
    window = FF8UltimateEditorWidget("Resources", "FF8GameData")
    assert [box for box in window.findChildren(QCheckBox) if "cronos" in box.text().lower()] == [window.cronos_checkbox]

    def tools():
        return {
            "Ifrit": window._ifrit_widget._game_data.is_cronos,
            "SolomonRing": window._solomonring_widget.registry.cronos_effects,
            "SolomonRing formulas": bool(formula_specs.PARAM_VALUES["cronos_formula"]),
            "Kadowaki": window._kadowaki_widget.manager.cronos,
            "Siren": window._siren_widget.manager.cronos,
            "Junkshop": window._junkshop_widget.manager.cronos,
            "CC Group": not window._ccgroup_widget.add_card_button.isHidden(),
            "Hyne": not window._hyne_widget.battle_page.duel_group.isHidden(),
        }
    assert not any(tools().values())
    window.cronos_checkbox.setChecked(True)
    assert all(tools().values()), tools()
    assert FileRegistry(QSettings("HobbitDur", "FF8UltimateEditor")).cronos_mode.enabled   # remembered
    window.cronos_checkbox.setChecked(False)
    assert not any(tools().values()), tools()
    window.deleteLater()
