"""The AI notes in the Ifrit tool: typed in the rows, the code or the Variables panel, they mark the file
as modified, can be undone, and are saved next to the .dat without changing it."""
import json
import os
import pathlib
import shutil

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QSettings
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
_APP = QApplication.instance() or QApplication([])

from FF8GameData.dat.daterrors import AICodeError
from Ifrit.IfritAI.notespanel import LostCommentsDialog
from Ifrit.ifritmonsterwidget import IfritMonsterWidget

BATTLE = pathlib.Path(__file__).parent.parent / "extracted_files" / "battle"
pytestmark = pytest.mark.skipif(not (BATTLE / "c0m001.dat").is_file(), reason="c0m001.dat not available")

CODE_MODE, ROW_MODE = 3, 0
SECTION = 1


@pytest.fixture
def dat(tmp_path):
    AICodeError.clear_errors()      # the list is global: other tests leave errors in it
    shutil.copy(BATTLE / "c0m001.dat", tmp_path / "c0m001.dat")
    return tmp_path / "c0m001.dat"


def _settle():
    for _ in range(5):
        QApplication.processEvents()


def _open(dat):
    tool = IfritMonsterWidget(settings=QSettings("test", "ifrit_ai_notes"), icon_path="Resources", game_data_folder="FF8GameData")
    tool.resize(1200, 800)
    tool.show()
    tool._build_session([str(dat)])
    _settle()
    pane = tool._files[0]['pane']
    pane._tabs.setCurrentWidget(pane._ai_container)
    _settle()
    return tool, pane, pane._ai_widget


def _set_mode(ai, mode):
    ai.expert_selector.setCurrentIndex(mode)
    ai.expert_selector.activated.emit(mode)
    _settle()


def _commit(tool):
    _settle()
    tool._undo_debounce.stop()
    tool._commit_active_undo()


def _notes(dat):
    return json.loads(dat.with_suffix(".ai-notes.json").read_text(encoding="utf-8"))


def test_comment_in_the_code_is_saved_and_undone(dat):
    tool, pane, ai = _open(dat)
    _set_mode(ai, CODE_MODE)
    area = ai.code_widget.code_area_widget
    area.setPlainText("// What it does\n" + area.toPlainText())
    ai.code_widget.compute_button.click()
    _commit(tool)
    assert pane.dirty and area.toPlainText().startswith("// What it does\n")
    tool.undo()
    _settle()
    assert not pane.dirty and "// What it does" not in area.toPlainText()
    tool.redo()
    _settle()
    assert pane.dirty and area.toPlainText().startswith("// What it does\n")
    tool._save_file()
    assert not pane.dirty
    assert _notes(dat)["comments"]["Enemy turn"][0]["text"] == "What it does"
    untouched = dat.parent / "untouched.dat"
    shutil.copy(BATTLE / "c0m001.dat", untouched)
    manager = tool._files[0]['manager']
    manager.save_enemy(manager.parse_file(str(untouched)), str(untouched))
    assert dat.read_bytes() == untouched.read_bytes()          # the .dat has no trace of the comment
    _, _, again = _open(dat)
    assert again.code_widget.code_area_widget.toPlainText().startswith("// What it does\n")


def test_comment_in_a_row(dat):
    tool, pane, ai = _open(dat)
    _set_mode(ai, ROW_MODE)
    row = ai.command_line_widget[2]
    QTest.keyClicks(row.comment_edit, "why")
    _commit(tool)
    assert pane.dirty
    ai._IfritAIWidget__insert_line(ai.command_line_widget[0].get_command())       # the + of the first row
    _settle()
    assert ai.command_line_widget[3].comment_edit.text() == "why"
    _set_mode(ai, CODE_MODE)
    assert ai.code_widget.code_area_widget.toPlainText().count("why") == 1
    tool._save_file()
    assert _notes(dat)["comments"]["Enemy turn"][0]["command"] == 3


def test_variables_panel(dat):
    tool, pane, ai = _open(dat)
    _set_mode(ai, CODE_MODE)
    area = ai.code_widget.code_area_widget
    area.setPlainText("var(varA, 1);\nif(VARA, SELF, ==, 1)\n{\n    die();\n}\n" + area.toPlainText())
    ai.code_widget.compute_button.click()
    ai.notes_button.click()
    assert ai.notes_panel.isVisible()
    panel = ai.notes_panel
    _commit(tool)
    QTest.keyClicks(panel.name_edits["varA"], "Damage type")
    panel.name_edits["varA"].editingFinished.emit()
    _commit(tool)
    assert panel.name_edits["varA"].text() == "Damage_type"
    assert area.toPlainText().startswith("var(varA_Damage_type, 1);\nif(VARA_DAMAGE_TYPE, SELF")
    assert "varA_Damage_type" in ai.command_line_widget[0].widget_text.text()
    tool.undo()
    _settle()
    assert panel.name_edits["varA"].text() == ""
    assert area.toPlainText().startswith("var(varA, 1);")
    tool.redo()
    _settle()
    # Code being typed is not lost when a variable is named
    area.setPlainText(area.toPlainText() + "// typing")
    QTest.keyClicks(panel.name_edits["varB"], "Other")
    assert area.toPlainText().endswith("// typing")
    QTest.keyClicks(panel.name_edits["BattleVar96"], "Shared")
    tool._save_file()
    assert _notes(dat)["variables"]["BattleVar96"] == "Shared"
    assert _notes(dat)["variables"]["varA"] == "Damage_type"


def test_browsing_the_variables_does_not_modify(dat):
    _, pane, ai = _open(dat)
    ai.notes_button.click()
    ai.notes_button.click()
    _settle()
    assert not pane.dirty


def test_lost_comments(dat):
    _, pane, ai = _open(dat)
    notes = ai.ifrit_manager.enemy.ai_notes
    notes.lost = [{"section": "Death", "code": "die()", "text": "one"}, {"section": "Death", "code": "die()", "text": "two"}]
    ai.notes_panel.refresh()
    assert ai.notes_panel.lost_button.text() == "Lost comments (2)"
    dialog = LostCommentsDialog(notes, ai.notes_panel)
    dialog.list_widget.setCurrentRow(0)
    dialog.copy_selected()
    assert QApplication.clipboard().text() == "// one"
    dialog.delete_selected()
    assert [lost["text"] for lost in notes.lost] == ["two"] and pane.dirty
