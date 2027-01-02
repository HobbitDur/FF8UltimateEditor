"""Card values tab, Import .hext: a .hext written by Save (or by hand, like Cronos's) is read back
into the cards, on top of the opened exe."""
import pathlib
import sys

import pytest
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication, QComboBox, QFileDialog, QMessageBox

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
EXE = PROJECT_ROOT / "extracted_files" / "FF8_EN.exe"
CRONOS_HEXT = (PROJECT_ROOT.parent / "Cronos" / "release" / "CronosFiles" / "CronosRework" / "CardRework" / "CardValues"
               / "hext" / "ff8" / "en_nv" / "monster_card_injection_en.hext")

pytestmark = pytest.mark.ff8data("extracted_files/FF8_EN.exe")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def messages(monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "information", lambda _parent, _title, text, *a, **k: shown.append(text))
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, text, *a, **k: shown.append(text))
    return shown


def make_widget(settings, load=True):
    from CCGroup.ccgroup import CCGroupWidget
    from Common.fileregistry import FileRegistry
    widget = CCGroupWidget(settings=settings, file_registry=FileRegistry())
    if load:
        widget.load_file(str(EXE))
    return widget


def values(card_widget):
    card = card_widget.card
    return (card.top_value, card.down_value, card.left_value, card.right_value, card.get_type_int(), card.power_value)


def save_hext(widget, path, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    widget.exe_binding.save()


def test_saved_hext_imports_back(qapp, settings, messages, monkeypatch, tmp_path):
    edited = make_widget(settings)
    geezard, ifrit = edited.card_widgets()[0], edited.card_widgets()[84]
    geezard.set_values(7, 2, 10, 3, 128, 50)
    ifrit.set_values(1, 1, 1, 1, 1, 1)
    hext = tmp_path / "cards.hext"
    save_hext(edited, hext, monkeypatch)
    expected = [values(card_widget) for card_widget in edited.card_widgets()]
    edited.deleteLater()

    widget = make_widget(settings)
    assert not widget.has_unsaved_edits()
    assert widget.import_hext(str(hext)) == 2
    assert [values(card_widget) for card_widget in widget.card_widgets()] == expected
    assert widget.has_unsaved_edits()  # Save writes them again
    assert widget.card_widgets()[0].side_widgets["left"].text() == "A"
    assert messages[-1].startswith("110 card(s) read from cards.hext: 2 changed, 108 already the same.")
    assert "Level 1" in widget.level_title(0)
    widget.deleteLater()


def test_cards_the_hext_does_not_set_keep_their_value(qapp, settings, messages, tmp_path):
    widget = make_widget(settings)
    before = [values(card_widget) for card_widget in widget.card_widgets()]
    hext = tmp_path / "one.hext"
    # The third card (Fastitocalon-F) in the mini-game table only, and Geezard with a side above A.
    offsets = widget.game_data.exe_data_json["card_data_offset"]
    hext.write_text("600000:1000\n+400000\n{:X} = 09 09 09 09 40 10 00 00\n"
                    "{:X} = 0B 01 01 01 00 01 00 00\n".format(
        offsets["eng_game_data"] + 2 * 8, offsets["eng_menu"]), encoding="utf-8")
    assert widget.import_hext(str(hext)) == 1
    after = [values(card_widget) for card_widget in widget.card_widgets()]
    assert after[2] == (9, 9, 9, 9, 0x40, 0x10)
    assert after[:2] == before[:2] and after[3:] == before[3:]  # Geezard refused: 0B is above A
    assert "108 card(s) it doesn't set keep their value" in messages[-1]
    assert "Geezard (0)" in messages[-1]
    widget.deleteLater()


def test_hext_of_another_language_says_which(qapp, settings, messages, monkeypatch, tmp_path):
    widget = make_widget(settings)
    hext = tmp_path / "en.hext"
    save_hext(widget, hext, monkeypatch)
    language = next(cb for cb in widget.findChildren(QComboBox) if cb.findText("fr") >= 0)
    language.setCurrentText("fr")
    assert widget.import_hext(str(hext)) == 0
    assert "written for the en exe, not the fr one: pick en" in messages[-1]
    assert not widget.has_unsaved_edits()
    widget.deleteLater()


def test_import_needs_the_exe(qapp, settings, messages):
    widget = make_widget(settings, load=False)
    assert not widget.import_hext_button.isEnabled()
    assert widget.import_hext("unused.hext") == 0
    assert "Open the FF8 exe first" in messages[-1]
    widget.load_file(str(EXE))
    assert widget.import_hext_button.isEnabled()
    widget.deleteLater()


@pytest.mark.skipif(not CRONOS_HEXT.exists(), reason="Cronos's card .hext is not here")
def test_cronos_card_hext_loads(qapp, settings, messages):
    widget = make_widget(settings)
    widget.import_hext(str(CRONOS_HEXT))
    assert messages[-1].startswith("110 card(s) read")
    assert widget.has_unsaved_edits()
    widget.deleteLater()


def test_save_opens_where_the_last_hext_was(qapp, settings, messages, monkeypatch, tmp_path):
    """Save starts in the folder of the last .hext saved or imported, under the last name given, after a restart too."""
    from CCGroup.ccgroup import CCGroupWidget
    from Common.fileregistry import FileRegistry
    asked, answer = [], [""]

    def dialog(*_args, directory="", **_kwargs):
        asked.append(pathlib.Path(directory))
        return str(answer[0]), ""
    monkeypatch.setattr(QFileDialog, "getSaveFileName", dialog)

    def start():
        widget = CCGroupWidget(settings=settings, file_registry=FileRegistry(settings))
        widget.load_file(str(EXE))
        return widget
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir(), second.mkdir()
    widget = start()
    widget.exe_binding.save()  # cancelled: nothing to remember
    answer[0] = first / "mine.hext"
    widget.exe_binding.save()
    answer[0] = ""
    widget.exe_binding.save()
    assert asked[0].name == asked[1].name == "monster_card_injection_en.hext" and asked[2] == first / "mine.hext"
    widget = start()
    widget.exe_binding.save()
    assert asked[3] == first / "mine.hext"
    (second / "other.hext").write_bytes((first / "mine.hext").read_bytes())
    widget.import_hext(str(second / "other.hext"))
    widget.exe_binding.save()
    assert asked[4] == second / "mine.hext"
    (second / "other.hext").unlink()
    second.rmdir()
    widget.exe_binding.save()
    assert asked[5].parent == pathlib.Path.cwd()  # the folder is gone
