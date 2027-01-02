"""Card values tab with the Cronos options and a Cronos cards.csv (MoreCards.dll's new cards): the new cards in
their levels, in the game's order; edits, a new card, a move and Remove written back by Save; the NPC tab's
levels following the table (level 8, its cards in the deck preview)."""
import os
import pathlib
import sys

import pytest
from PyQt6.QtCore import QSettings
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
EXE = PROJECT_ROOT / "extracted_files" / "FF8_EN.exe"

pytestmark = pytest.mark.ff8data("extracted_files/FF8_EN.exe")

CSV = ("# header\n"
       "110 ; 76 ; 8 ; 3 ; 7 ; 6 ; thunder ; 84 ; normal ; monster ; 28 ; GIM52A\n"
       "111 ; 110 ; 5 ; 7 ; 6 ; 6 ; none ; 84 ; normal ; monster ; 64 ; Garden Faculty\n"
       "112 ; 111 ; 6 ; 5 ; 8 ; 5 ; none ; 85 ; rare ; ; 48 ; Esthar Soldier\n")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture
def settings(tmp_path):
    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def cards_csv(tmp_path):
    path = tmp_path / "cronos" / "cards.csv"
    path.parent.mkdir()
    path.write_text(CSV, encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def vanilla_after():
    yield
    from CCGroup import cardlocation
    cardlocation.set_cronos(None, False)  # module state: leave it vanilla for the other tests


def make_widget(settings, cards_csv):
    from CCGroup.ccgroup import CCGroupWidget
    from Common.fileregistry import FileRegistry
    registry = FileRegistry()
    registry.cronos_mode.set_enabled(True)
    widget = CCGroupWidget(settings=settings, file_registry=registry)
    widget.load_file(str(EXE))
    widget.load_card_table(str(cards_csv))
    return widget



def level_ids(widget, level_index):
    return [card_widget.card.get_id() for card_widget in widget._CCGroupWidget__level_cards(level_index)]


def test_new_cards_shown_in_their_level(qapp, settings, cards_csv):
    widget = make_widget(settings, cards_csv)
    assert level_ids(widget, 6)[-1] == 76
    assert level_ids(widget, 7)[:4] == [110, 111, 112, 77]
    assert len(widget.level_sections) >= 11
    assert widget.level_title(7).startswith("Level 8: GIM52A")
    assert widget.add_card_button.isEnabled()
    widget.deleteLater()


def test_without_cronos_options_vanilla_order(qapp, settings, cards_csv):
    widget = make_widget(settings, cards_csv)
    widget.cronos_mode.set_enabled(False)
    assert level_ids(widget, 7) == list(range(77, 88))
    assert not widget.npc_card_game_widget.cronos_mode.enabled and widget.add_card_button.isHidden()
    widget.cronos_mode.set_enabled(True)
    assert level_ids(widget, 7)[0] == 110
    widget.deleteLater()


def test_edits_saved_to_cards_csv(qapp, settings, cards_csv):
    from CCGroup import cronoscards
    widget = make_widget(settings, cards_csv)
    gim = widget._CCGroupWidget__new_widgets[110]
    gim.side_widgets["top"].setValue(10)
    gim.rarity_widget.setCurrentIndex(1)
    gim.category_widget.setCurrentIndex(3)  # GF
    assert widget.card_table_edited
    widget.card_table.move(112, 43)  # Esthar Soldier to level 5
    widget._CCGroupWidget__placement_changed()
    assert level_ids(widget, 4)[0] == 112 and level_ids(widget, 7)[:2] == [76, 110]
    widget._CCGroupWidget__new_widgets[111].table.remove_new_card(111)
    widget._CCGroupWidget__placement_changed()
    assert 111 not in widget._CCGroupWidget__new_widgets
    widget.save_files()  # no vanilla card changed: cards.csv only, no .hext dialog
    assert not widget.card_table_edited
    saved = cronoscards.CardTable.read(str(cards_csv))
    assert not saved.errors
    assert saved.new_card(110).top == 10 and saved.new_card(110).rarity == "rare"
    assert saved.category_of(110) == "gf" and saved.new_card(111) is None
    assert saved.order == widget.card_table.order
    assert saved.to_text().startswith("# header\n")
    widget.deleteLater()


def test_npc_tab_levels_follow_the_table(qapp, settings, cards_csv):
    from CCGroup import cardlocation
    widget = make_widget(settings, cards_csv)
    assert cardlocation.nb_levels() == 8
    assert cardlocation.level_cards(7)[:3] == [110, 111, 112]
    assert 110 in cardlocation.normal_card_pool(0x80) and 112 not in cardlocation.normal_card_pool(0x80)
    names = widget.npc_card_game_widget.card_images.names
    assert names[110] == "GIM52A"
    assert widget.npc_card_game_widget.card_images.pixmap(111, 32).width() == 32
    widget.cronos_mode.set_enabled(False)
    assert cardlocation.nb_levels() == 7 and cardlocation.level_cards(7) == list(range(77, 88))
    widget.deleteLater()


TODAY = ("# header\n"
         "55 ; 54 ; ; ; ; ; ; ; ; boss ; 143 ; Fujin\n"
         "110 ; 76 ; 5-8 ; 5-8 ; 5-8 ; 7 ; none ; 87 ; normal ; monster ; 76 ; Dummy\n"
         "111 ; 110 ; 7 ; 3 ; A ; 4 ; none ; 78 ; rare ; boss ; 47 ; U.F.O. ; ; ; ; ; 144:water, 145:earth\n")


@pytest.fixture
def today_widget(qapp, settings, cards_csv, monkeypatch):
    from PIL import Image
    from CCGroup import cronoscards
    pictures = {number: Image.new("RGBA", (64, 64), (number, 0, 0, 255)) for number in (143, 144, 145)}
    monkeypatch.setattr(cronoscards, "own_pictures", lambda path: pictures)
    cards_csv.write_text(TODAY, encoding="utf-8")
    widget = make_widget(settings, cards_csv)
    yield widget
    widget.deleteLater()


def test_a_drawn_side_is_shown_and_edited(today_widget, cards_csv):
    dummy = today_widget._CCGroupWidget__new_widgets[110]
    top, right = dummy.side_widgets["top"], dummy.side_widgets["right"]
    assert top.text() == "5-8" and right.text() == "7" and not today_widget.card_table_edited
    assert dummy.face_value("top") == "?" and dummy.face_value("right") == "7"
    assert dummy.total_label.text() == "Total 22-31" and dummy.total() == 26.5
    for box, text in ((top, "3-a"), (right, "2-4"), (dummy.side_widgets["down"], "9")):
        box.lineEdit().setText(text)
        box.interpretText()
    card = dummy.new_card
    assert (card.top, card.top_most, card.right, card.right_most, card.down, card.down_most) == (3, 10, 2, 4, 9, 0)
    right.stepUp(), right.stepUp()  # up to its highest: a fixed side
    assert right.text() == "4" and card.right_most == 0
    today_widget.save_files()
    assert "110 ; 76 ; 3-A ; 9 ; 5-8 ; 4 ;" in cards_csv.read_text(encoding="utf-8")


def test_only_the_highest_value_of_a_side_changed(today_widget):
    dummy = today_widget._CCGroupWidget__new_widgets[110]
    box = dummy.side_widgets["top"]
    box.lineEdit().setText("5-9")
    box.interpretText()
    assert dummy.new_card.top == 5 and dummy.new_card.top_most == 9 and box.text() == "5-9"
    assert today_widget.card_table_edited


def test_other_pictures_shown_and_edited(today_widget):
    from CCGroup.newcardwidget import NewCardDialog
    ufo = today_widget._CCGroupWidget__new_widgets[111]
    assert not ufo.others_label.isHidden()
    assert today_widget._CCGroupWidget__new_widgets[110].others_label.isHidden()
    names = today_widget.npc_card_game_widget.card_images.names
    dialog = NewCardDialog(ufo.new_card, today_widget.card_table, names)
    assert dialog.pictures_edit.text() == "144:water, 145:earth"
    dialog.pictures_edit.setText("145:holy")
    dialog.apply()
    assert ufo.new_card.pictures == [(145, "holy")]


def test_a_renamed_vanilla_card(today_widget):
    fujin = next(widget for widget in today_widget.card_widgets() if widget.card.get_id() == 55)
    images = today_widget.npc_card_game_widget.card_images
    assert fujin.card.get_name() == "Fujin" and images.names[55] == "Fujin"
    assert fujin.card.get_image().toImage().pixelColor(5, 5).red() == 143
    assert images.image(55).getpixel((5, 5))[0] == 143
    today_widget.cronos_mode.set_enabled(False)
    assert fujin.card.get_name() != "Fujin" and images.names[55] != "Fujin"


def test_the_enhanced_pictures_reach_the_new_cards(today_widget, monkeypatch):
    from PIL import Image
    from PyQt6.QtWidgets import QComboBox
    from CCGroup import cronoscards
    monkeypatch.setattr(cronoscards, "hd_picture",
                        lambda path, number: Image.new("RGBA", (256, 256), (0, number, 0, 255)) if number == 143 else None)
    design = next(box for box in today_widget.findChildren(QComboBox)
                  if box.findText("Vanilla card enhanced (Cronos Team)") == 1)
    assert design.count() == 2
    fujin = next(widget for widget in today_widget.card_widgets() if widget.card.get_id() == 55)
    design.setCurrentIndex(1)
    assert fujin.card.get_image().toImage().pixelColor(5, 5).green() == 143 and fujin.card.get_name() == "Fujin"
    design.setCurrentIndex(0)
    assert fujin.card.get_image().toImage().pixelColor(5, 5).red() == 143


def test_s_is_typed_shown_and_saved(today_widget, cards_csv):
    card = today_widget._CCGroupWidget__new_widgets[110]
    top = card.side_widgets["top"]
    top.lineEdit().setText("s")
    top.interpretText()
    assert top.value() == 11 and top.text() == "S" and card.face_value("top") == "S"
    today_widget.save_files()
    assert "110 ; 76 ; S ;" in cards_csv.read_text(encoding="utf-8")


def test_s_on_an_original_card_is_a_value_like_the_others(today_widget, cards_csv, tmp_path, monkeypatch):
    geezard = today_widget.card_widgets()[0]
    box = geezard.side_widgets["top"]
    box.lineEdit().setText("S")
    box.interpretText()
    assert geezard.card.top_value == 11 and box.text() == "S" and geezard.face_value("top") == 11
    assert today_widget.has_unsaved_edits() and not today_widget.card_table_edited  # the .hext, not cards.csv
    hext = tmp_path / "cards.hext"
    dialog = today_widget._CCGroupWidget__save_dialog
    monkeypatch.setattr(dialog, "getSaveFileName", lambda **_kwargs: (str(hext), ""))
    today_widget.save_files()
    lines = [line for line in hext.read_text().splitlines() if " = " in line]
    assert lines[0].split(" = ")[1].startswith("0B ") and lines[110].split(" = ")[1].startswith("0B ")  # menu, match
    box.setValue(1)
    assert today_widget.hext_card_values(hext.read_text(), "EN")[0][0] == 11
    today_widget.cronos_mode.set_enabled(False)
    assert box.validate("S", 1)[0].name == "Invalid"  # without Cronos the game has no S


def test_a_level_fits_a_1080p_window(today_widget):
    """Fit to window: the 11 cards of every level, new ones included, with no sideways scrolling; the slider stops it."""
    font_file = "C:/Windows/Fonts/segoeui.ttf"  # the players' font: the tests' own one is far wider
    if not os.path.exists(font_file):
        pytest.skip("needs Windows' font")
    QFontDatabase.addApplicationFont(font_file)
    previous = QApplication.font()
    QApplication.setFont(QFont("Segoe UI", 9))
    try:
        check_the_fit(today_widget)
    finally:
        QApplication.setFont(previous)


def check_the_fit(widget):
    widget.tab_widget.setCurrentIndex(0)
    widget.fit_check.setChecked(True)
    for section in widget.level_sections:
        section.set_expanded(True)
    slider, bar = widget._CCGroupWidget__size_slider_widget, widget.scroll_area.horizontalScrollBar()
    sizes = {}
    for width in (1880, 2500):
        widget.resize(width, 900)
        widget.show()
        for _ in range(30):
            QTest.qWait(100)
            if slider.value() != sizes.get(1880, 128) and bar.maximum() == 0:
                break
        sizes[width] = slider.value()
        assert bar.maximum() == 0
    assert 90 <= sizes[1880] < sizes[2500]
    slider.triggerAction(slider.SliderAction.SliderPageStepSub)
    assert not widget.fit_check.isChecked()


def test_the_cards_are_aligned(today_widget):
    """New cards and original ones: the same width, and their pictures at the same height."""
    section = today_widget.level_sections[7]
    section.set_expanded(True)
    today_widget.resize(2600, 1000)
    today_widget.show()
    row = today_widget._CCGroupWidget__level_cards(7)
    assert {widget.card.get_id() for widget in row} >= {110, 111, 77}


    def places():  # of the card in the row, and of its picture's two boxes in the card
        return {(widget.width(), widget.y(), widget.side_widgets["top"].y(), widget.side_widgets["down"].y())
                for widget in row}
    for _ in range(30):  # the level grows to its tallest card first
        if len(places()) == 1:
            break
        QTest.qWait(100)
    assert len(places()) == 1


def test_right_click_moves_a_card(today_widget, cards_csv):
    """Move to > a level > after which card: an original card like a new one, undone, and saved in cards.csv only."""
    widget = today_widget
    table, before = widget.card_table, list(widget.card_table.order)
    card_id = before[40]
    levels = [action.menu() for action in widget.card_menu(card_id).actions()[0].menu().actions()]
    assert len(levels) == len(widget.level_sections) and "(now here)" in levels[3].title()
    actions = [action for action in levels[4].actions() if action.isEnabled() and not action.isSeparator()]
    assert len(actions) == 11 and actions[0].text() == "First of the level"
    names = {shown.card.get_id(): shown.card.get_name() for shown in widget._CCGroupWidget__shown}
    assert levels[4].actions()[0].text() == f"Also changes level: {names[before[44]]} 5 → 4"
    actions[3].trigger()
    assert table.order[47] == card_id and table.order[46] == before[47] and table.level_of(before[44]) == 4
    assert actions[3].text() == f"After {names[before[47]]}"
    assert [shown.card.get_id() for shown in widget._CCGroupWidget__shown] == table.order and widget.card_table_edited
    assert widget.can_undo_move() and not widget.has_unsaved_edits()
    widget.undo_move()
    assert table.order == before and not widget.can_undo_move()
    widget.set_card_order(table.order[1:2] + table.order[:1] + table.order[2:])
    widget.tab_widget.setCurrentIndex(0)
    widget.save_files()
    from CCGroup.cronoscards import CardTable
    assert CardTable.read(str(cards_csv)).order == [before[1], before[0]] + before[2:]
    widget.cronos_mode.set_enabled(False)
    assert widget.card_menu(0) is None


def test_a_drawn_side_on_an_original_card_goes_to_the_hext(today_widget, tmp_path, monkeypatch):
    """5-9 and ? on Geezard: one byte each in the .hext, read back the same; 5-8 has no middle value and is refused."""
    from PyQt6.QtWidgets import QFileDialog, QMessageBox
    widget = today_widget
    widget.tab_widget.setCurrentIndex(0)
    card = widget.card_widgets()[0]

    def type_in(side, text):
        box = card.side_widgets[side]
        box.lineEdit().setText(text)
        box.interpretText()
    type_in("top", "5-9")
    type_in("left", "?")
    type_in("down", "5-8")
    assert (card.card.top_value, card.card.left_value, card.card.down_value) == (0x27, 0xFF, 1)
    assert card.side_widgets["down"].text() == "1" and card.side_widgets["top"].text() == "5-9"
    assert card.face_value("top") == card.face_value("left") == "?" and card.total_label.text() == "Total 11-25 (11)"
    out = tmp_path / "cards.hext"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *args, **kwargs: (str(out), "")))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *args, **kwargs: None))
    widget.save_files()
    assert sum(" = 27 01 FF 04 00" in line for line in out.read_text().splitlines()) == 2
    card.set_values(1, 1, 5, 4, 0, 21)
    assert widget.import_hext(str(out)) == 1 and (card.card.top_value, card.card.left_value) == (0x27, 0xFF)


def test_a_click_on_a_card_shows_its_next_picture(today_widget):
    """The U.F.O.: its own picture, the others one after the other with their element, then its own again."""
    from PyQt6.QtCore import Qt
    ufo = today_widget._CCGroupWidget__new_widgets[111]
    label, shown = ufo.picture_label, []

    def look():
        image = ufo.face.toImage()
        return image.pixelColor(image.width() // 2, image.height() - 4).red(), image.copy(image.width() * 3 // 4, 0, 30, 30)
    own = look()
    for _ in range(3):
        QTest.mouseClick(label, Qt.MouseButton.LeftButton)
        shown.append(look())
    assert [red for red, _element in shown] == [144, 145, own[0]]  # the fixture's pictures: red = their number
    assert shown[0][1] != shown[1][1] and shown[2] == own  # water, earth, then none
    assert "Click" in label.toolTip() and not today_widget.card_table_edited
    ufo._CardWidget__others.itemAt(2).widget().clicked.emit()  # a click on a small one
    assert look() == shown[1]
    dummy = today_widget._CCGroupWidget__new_widgets[110]
    before = dummy.face.toImage()
    QTest.mouseClick(dummy.picture_label, Qt.MouseButton.LeftButton)
    assert dummy.face.toImage() == before and "Click" not in dummy.picture_label.toolTip()


def test_nothing_of_cronos_without_its_box(today_widget):
    """The box unticked: no new card, button, menu, text or value of Cronos. An S already on a card stays, no other can be typed."""
    from PyQt6.QtWidgets import QAbstractButton, QComboBox, QLabel, QWidget
    from PyQt6.QtGui import QValidator
    widget = today_widget
    widget.tab_widget.setCurrentIndex(0)
    first, second = widget.card_widgets()[:2]
    first.side_widgets["top"].setValue(11)
    widget.cronos_mode.set_enabled(False)
    widget.show()
    for page in (0, 1):
        widget.tab_widget.setCurrentIndex(page)
        QTest.qWait(50)
        for child in widget.findChildren(QWidget):
            if child.isVisible():
                text = child.text() if isinstance(child, (QLabel, QAbstractButton)) else ""
                for said in (text, child.toolTip()):
                    assert "Cronos" not in said and "cards.csv" not in said and "S = " not in said, said
    assert len(widget._CCGroupWidget__shown) == 110 and widget.card_menu(66) is None
    assert not any("Cronos" in name for name, _action in widget.complementary_entries())
    box = first.side_widgets["top"]
    assert box.text() == "S" and box.validate("S", 1)[0] == QValidator.State.Acceptable
    for box, refused in ((first.side_widgets["top"], "5-9"), (second.side_widgets["top"], "S"), (second.side_widgets["top"], "?")):
        assert box.validate(refused, len(refused))[0] == QValidator.State.Invalid
    second.side_widgets["top"].setValue(10)
    second.side_widgets["top"].stepUp()
    assert second.side_widgets["top"].value() == 10


def test_an_original_card_shows_its_other_pictures(qapp, settings, cards_csv, monkeypatch):
    """The Propagator: a picture per colour, on a card of the game."""
    from PIL import Image
    from CCGroup import cronoscards
    pictures = {number: Image.new("RGBA", (64, 64), (number, 0, 0, 255)) for number in (148, 149, 150)}
    monkeypatch.setattr(cronoscards, "own_pictures", lambda path: pictures)
    cards_csv.write_text("# header\n66 ; 61 ; ; ; ; ; ; ; ; ; 148 ; ; ; ; ; ; 149, 150   # Propagator\n", encoding="utf-8")
    widget = make_widget(settings, cards_csv)
    cards = {card.card.get_id(): card for card in widget.card_widgets()}
    others = cards[66]._CardWidget__others
    tips = [others.itemAt(index).widget().toolTip() for index in range(others.count()) if others.itemAt(index).widget()]
    assert tips == ["Picture 149", "Picture 150"] and not cards[66].others_label.isHidden()
    assert cards[66].card.get_name() == "Propagator" and cards[66].card.own_picture is pictures[148]
    assert cards[67].others_label.isHidden()
    widget.cronos_mode.set_enabled(False)
    assert cards[66].others_label.isHidden() and cards[66].card.own_picture is None
    widget.deleteLater()
