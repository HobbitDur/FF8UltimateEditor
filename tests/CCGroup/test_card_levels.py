"""Card values tab: one foldable row per card level (10 levels of 11 cards, as in the game's Cards
menu), folded state remembered, Expand all / Collapse all, the name filter, values that differ from
vanilla in blue, card totals and the level summaries, A for 10, and the header fixes (mod label,
language, cancelled save)."""
import pathlib
import sys

import pytest
from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import QApplication, QComboBox, QFileDialog, QLabel, QPushButton

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
EXE = PROJECT_ROOT / "extracted_files" / "FF8_EN.exe"

pytestmark = pytest.mark.ff8data("extracted_files/FF8_EN.exe")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


def make_widget(settings):
    from CCGroup.ccgroup import CCGroupWidget
    from Common.fileregistry import FileRegistry
    widget = CCGroupWidget(settings=settings, file_registry=FileRegistry())
    widget.load_file(str(EXE))
    return widget


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


def button(widget, text):
    return next(b for b in widget.findChildren(QPushButton) if b.text() == text)


def cards_of(section):
    from CCGroup.cardwidget import CardWidget
    return section.findChildren(CardWidget)


def test_one_row_of_eleven_cards_per_level(qapp, settings):
    widget = make_widget(settings)
    assert len(widget.level_sections) == 10
    for level_index, section in enumerate(widget.level_sections):
        ids = sorted(card_widget.card.get_id() for card_widget in cards_of(section))
        assert ids == list(range(level_index * 11, level_index * 11 + 11))
    first = widget.level_sections[0]
    assert first._toggle.text() == "Level 1: Geezard … Cockatrice   ·   total 10–13, avg 11.0"
    assert "Funguar: total" in first._toggle.toolTip()
    assert widget.level_title(9) == "Level 10: Ward … Squall   ·   total 26–29, avg 27.6"
    assert not widget.empty_hint.isVisibleTo(widget)
    widget.deleteLater()


def test_collapse_all_then_reopen_one_level_is_remembered(qapp, settings):
    widget = make_widget(settings)
    button(widget, "Collapse all").click()
    assert not any(section.is_expanded() for section in widget.level_sections)
    widget.level_sections[4]._toggle.click()  # unfold level 5 only
    widget.deleteLater()

    reopened = make_widget(settings)
    assert [section.is_expanded() for section in reopened.level_sections] == [i == 4 for i in range(10)]
    button(reopened, "Expand all").click()
    assert all(section.is_expanded() for section in reopened.level_sections)
    reopened.deleteLater()


def test_element_box_shows_the_cards_own_element(qapp, settings):
    widget = make_widget(settings)
    element_names = {el["id"]: el["name"] for el in widget.game_data.card_data_json["card_type"]}
    elemental = [cw for section in widget.level_sections for cw in cards_of(section) if cw.card.get_type_int() != 0]
    assert elemental  # vanilla has elemental cards (Fastitocalon-F is Earth, ...)
    for card_widget in elemental:
        combo = card_widget.findChild(QComboBox)
        assert combo.currentText() == element_names[card_widget.card.get_type_int()]
    widget.deleteLater()


def card_named(widget, name):
    return next(cw for cw in widget.card_widgets() if cw.card.get_name() == name)


def test_vanilla_exe_has_nothing_marked_changed(qapp, settings):
    widget = make_widget(settings)
    assert not any(cw.is_changed() for cw in widget.card_widgets())
    assert not widget.has_unsaved_edits()
    assert all("changed" not in widget.level_title(i) for i in range(10))
    widget.deleteLater()


def test_an_edit_shows_in_blue_on_the_card_and_its_level(qapp, settings):
    widget = make_widget(settings)
    geezard = card_named(widget, "Geezard")  # vanilla 1 / 1 / 5 / 4, power 21
    assert geezard.total_label.text() == "Total 11"
    geezard.side_widgets["top"].setValue(3)
    geezard.power_widget.setValue(30)
    assert geezard.changed_fields() == ["top", "power"]
    assert geezard.side_widgets["top"].property("changed_from_vanilla")
    assert geezard.side_widgets["top"].font().bold()
    assert not geezard.side_widgets["left"].property("changed_from_vanilla")
    assert "Vanilla: 1" in geezard.side_widgets["top"].toolTip()
    assert geezard.total_label.text() == "Total 13 (vanilla 11)"
    assert widget.level_title(0).endswith("1 changed")
    assert "40, 110, 210" in widget.level_sections[0]._toggle.styleSheet()
    assert widget.has_unsaved_edits()

    geezard.side_widgets["top"].setValue(1)  # back to vanilla: blue only on the power
    assert geezard.changed_fields() == ["power"]
    assert not geezard.side_widgets["top"].property("changed_from_vanilla")
    assert not geezard.side_widgets["top"].font().bold()
    widget.deleteLater()


def test_element_change_is_kept_and_marked(qapp, settings):
    widget = make_widget(settings)
    geezard = card_named(widget, "Geezard")
    geezard.element_widget.setCurrentText("Holy")
    assert geezard.card.get_type_int() == 128
    assert geezard.changed_fields() == ["type"]
    assert "Vanilla: None" in geezard.element_widget.toolTip()
    widget.deleteLater()


def test_a_side_of_10_is_shown_as_A(qapp, settings):
    widget = make_widget(settings)
    squall = card_named(widget, "Squall")  # top A in vanilla
    top = squall.side_widgets["top"]
    assert top.value() == 10 and top.text() == "A"
    assert top.valueFromText("a") == 10
    assert top.validate("A", 1)[0].name == "Acceptable"
    assert top.validate("11", 2)[0].name == "Invalid"
    widget.deleteLater()


def test_filter_shows_only_matching_cards_and_their_levels(qapp, settings):
    widget = make_widget(settings)
    button(widget, "Collapse all").click()
    widget.filter_widget.setText("ifrit")
    visible = [i for i, section in enumerate(widget.level_sections) if section.isVisibleTo(widget)]
    assert visible == [7]  # Ifrit is card 84, level 8
    assert widget.level_sections[7].is_expanded()
    shown = [cw.card.get_name() for cw in widget.card_widgets() if cw.isVisibleTo(widget)]
    assert shown == ["Ifrit"]

    widget.filter_widget.setText("84")  # an id (no card name contains 84)
    assert [cw.card.get_name() for cw in widget.card_widgets() if cw.isVisibleTo(widget)] == ["Ifrit"]

    widget.filter_widget.clear()  # every card back, levels folded as the user left them
    assert all(section.isVisibleTo(widget) for section in widget.level_sections)
    assert not any(section.is_expanded() for section in widget.level_sections)
    assert not any(cw.isHidden() for cw in widget.card_widgets())  # the filter hides none (the folds do)
    widget.deleteLater()


def test_empty_tab_shows_how_to_start(qapp, settings):
    from CCGroup.ccgroup import CCGroupWidget
    from Common.fileregistry import FileRegistry
    widget = CCGroupWidget(settings=settings, file_registry=FileRegistry())
    assert widget.empty_hint.isVisibleTo(widget)
    assert "FF8 exe" in widget.empty_hint.text()
    widget.deleteLater()


def test_mod_combo_has_its_label(qapp, settings):
    widget = make_widget(settings)
    label = next(lb for lb in widget.findChildren(QLabel) if lb.text() == "Remaster cards")
    assert label.isVisibleTo(widget)
    widget.deleteLater()


def test_french_exe_is_read_at_the_french_place(qapp, settings, tmp_path):
    """FF8_FR.exe: the language follows the exe name, and loading no longer fails on the offset."""
    french = tmp_path / "FF8_FR.exe"
    data = bytearray(EXE.read_bytes())
    fr_table = 0x796508 + 0x180
    data[fr_table:fr_table + 110 * 8] = data[0x796508:0x796508 + 110 * 8]  # the cards, moved to the French place
    data[fr_table:fr_table + 6] = bytes([2, 3, 4, 5, 0, 99])  # Geezard, French
    french.write_bytes(bytes(data))
    from CCGroup.ccgroup import CCGroupWidget
    from Common.fileregistry import FileRegistry
    widget = CCGroupWidget(settings=settings, file_registry=FileRegistry())
    widget.load_file(str(french))
    language = next(cb for cb in widget.findChildren(QComboBox) if cb.findText("fr") >= 0)
    assert language.currentText() == "fr"
    geezard = widget.card_widgets()[0]
    assert (geezard.card.top_value, geezard.card.down_value, geezard.card.power_value) == (2, 3, 99)
    widget.deleteLater()


def test_cancelled_save_writes_nothing(qapp, settings, monkeypatch, tmp_path):
    widget = make_widget(settings)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: ("", ""))
    monkeypatch.chdir(tmp_path)
    widget.exe_binding.save()  # used to raise on open("")
    assert list(tmp_path.iterdir()) == []
    widget.deleteLater()


def test_card_json_type_int_matches_the_vanilla_exe(qapp, settings):
    """type_int was written in hex as decimal (Alexander 80 for Holy = 128): it now equals the exe's."""
    widget = make_widget(settings)
    for card_widget in widget.card_widgets():
        assert card_widget.card.card_info["type_int"] == card_widget.card.get_type_int()
    widget.deleteLater()


def test_the_card_face_shows_its_values(qapp, settings):
    """The card image is drawn with its element icon and four values, like in the game, and
    follows the edits. (Offscreen Qt has no fonts: there every digit is the same box, so the
    digits are only compared when fonts exist.)"""
    from PyQt6.QtGui import QFontDatabase
    widget = make_widget(settings)
    geezard = card_named(widget, "Geezard")
    plain = geezard.face.toImage()
    geezard.element_widget.setCurrentText("Holy")
    with_icon = geezard.face.toImage()
    assert with_icon != plain and with_icon.size() == plain.size()
    geezard.side_widgets["top"].setValue(10)
    assert geezard.side_widgets["top"].text() == "A"
    if QFontDatabase.families():
        assert geezard.face.toImage() != with_icon
    widget.deleteLater()


def test_a_line_separates_the_cards_of_a_level(qapp, settings):
    widget = make_widget(settings)
    from PyQt6.QtWidgets import QFrame
    lines = [f for f in widget.level_sections[0].findChildren(QFrame) if f.frameShape() == QFrame.Shape.VLine]
    assert len(lines) == 10  # between 11 cards
    widget.filter_widget.setText("Gayla")  # one card shown: no line beside it
    assert not any(line.isVisibleTo(widget) for line in lines)
    widget.filter_widget.clear()
    widget.load_file(str(EXE))  # reloading replaces the lines, it does not add more
    lines = [f for f in widget.level_sections[0].findChildren(QFrame)
             if f.frameShape() == QFrame.Shape.VLine and f.parent() is not None]
    assert len(lines) == 10
    widget.deleteLater()


def test_card_json_names_are_the_games(qapp):
    """card.json names = the exe's card name table (6 header entries, then cards 0-109): it used to
    misspell 10 of them (Fungar, Cactaur, Bahumut...)."""
    import json
    from FF8GameData.gamedata import GameData
    game_data = GameData(str(PROJECT_ROOT / "FF8GameData"))
    game_data.load_sysfnt_data()
    game_data.load_exe_data()
    start = game_data.exe_data_json["card_data_offset"]["eng_name_section_start"]
    entries = EXE.read_bytes()[start:start + 0x500].split(b"\x00")
    names = [game_data.translate_hex_to_str(entry) for entry in entries][6:6 + 110]
    assert names[0].endswith("eezard")  # Geezard's G is the last byte of the header
    with open(PROJECT_ROOT / "FF8GameData" / "Resources" / "json" / "card.json", encoding="utf8") as file:
        cards = json.load(file)["card_info"]
    expected = ["Geezard"] + names[1:]
    assert [card["name"] for card in cards if card["id"] < 110] == expected
