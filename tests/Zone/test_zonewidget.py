"""Tests for the Zone widget's live page preview.

Editing any form value must redraw the preview on its own (no button), and a
burst of changes must coalesce into a single render rather than one per step.

Needs the real art/text out of mngrp.bin, so everything here is ff8data.
"""
import pathlib
import sys

import pytest
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
MENU_DIR = PROJECT_ROOT / "extracted_files" / "menu"

pytestmark = pytest.mark.ff8data("extracted_files/menu/mmag.bin",
                                 "extracted_files/menu/mngrp.bin",
                                 "extracted_files/menu/mngrphd.bin",
                                 "extracted_files/menu/mwepon.bin",
                                 "extracted_files/menu/mitem.bin",
                                 "extracted_files/menu/icon.sp1",
                                 "extracted_files/menu/icon.TEX",
                                 "extracted_files/main/kernel.bin",
                                 "extracted_files/menu/sysfnt.TEX",
                                 "extracted_files/menu/sysfnt.tdw")

# Comfortably longer than the widget's 40 ms debounce.
DEBOUNCE_WAIT = 150

COMPLEMENTARY_NAMES = ("mngrp.bin", "kernel.bin", "mwepon.bin", "icon.sp1", "mitem.bin",
                       "sysfnt.TEX", "sysfnt.tdw", "FF8 exe")


@pytest.fixture(scope="module")
def qapp():
    # ZoneWidget builds real Qt widgets, so a QApplication must exist.
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture
def widget(qapp):
    """A ZoneWidget with every file loaded, showing entry 0.

    Loaded through the same per-file apply callbacks the shared toolbar's bindings dispatch to.
    Function-scoped: the tests edit the loaded entries in place.
    """
    from Zone.zonewidget import ZoneWidget
    zone = ZoneWidget()
    zone._load_mmag(str(MENU_DIR / "mmag.bin"))
    zone._apply_mngrp(str(MENU_DIR / "mngrp.bin"))
    zone._apply_kernel(str(PROJECT_ROOT / "extracted_files" / "main" / "kernel.bin"))
    zone._apply_mwepon(str(MENU_DIR / "mwepon.bin"))
    zone._apply_icons(str(MENU_DIR / "icon.sp1"))
    zone._apply_mitem(str(MENU_DIR / "mitem.bin"))
    zone.font_source._load_tex(str(MENU_DIR / "sysfnt.TEX"))
    zone.font_source._load_tdw(str(MENU_DIR / "sysfnt.tdw"))
    zone._refresh_preview()
    return zone


def _snapshot(widget):
    return widget.preview_label.pixmap().toImage().copy()


def _count_renders(widget, calls):
    real = widget.renderer.render

    def counting(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)

    widget.renderer.render = counting
    return real


def test_editing_a_value_redraws_the_preview(widget):
    before = _snapshot(widget)
    widget.pic_tint_r.setValue(255)
    QTest.qWait(DEBOUNCE_WAIT)
    assert _snapshot(widget) != before
    # The edit also reached the entry, so a save would keep it
    assert widget.manager.entries[0].picture_tint_r == 255


def test_overlay_spin_boxes_are_wired_too(widget):
    before = _snapshot(widget)
    widget.text_overlay_spins[0][1].setValue(90)  # move the title's Y
    QTest.qWait(DEBOUNCE_WAIT)
    assert _snapshot(widget) != before


def test_combo_boxes_and_check_boxes_are_wired_too(widget):
    before = _snapshot(widget)
    widget.footer_flag.setChecked(not widget.footer_flag.isChecked())
    QTest.qWait(DEBOUNCE_WAIT)
    assert _snapshot(widget) != before
    assert widget.manager.entries[0].footer_flag == 0


def test_a_burst_of_changes_coalesces_into_one_render(widget):
    calls = []
    _count_renders(widget, calls)
    for value in range(60, 120):
        widget.pic_tint_g.setValue(value)
    QTest.qWait(DEBOUNCE_WAIT)
    assert len(calls) == 1, f"the debounce should coalesce the burst, got {len(calls)} renders"
    # The last value of the burst is the one on screen
    assert widget.manager.entries[0].picture_tint_g == 119


def test_switching_entry_renders_once_not_once_per_field(widget):
    calls = []
    _count_renders(widget, calls)
    widget.entry_list.setCurrentRow(33)
    QTest.qWait(DEBOUNCE_WAIT)
    assert len(calls) == 1, f"repopulating the form must not redraw per field, got {len(calls)}"


def test_preview_is_inert_until_mngrp_is_loaded(qapp, tmp_path):
    """Without mngrp.bin there is no art to draw, so editing must not blow up.

    mmag.bin is copied to a folder with no mngrp.bin beside it, so the auto-load
    finds nothing and the renderer stays absent."""
    import shutil
    from Zone.zonewidget import ZoneWidget
    lone_mmag = tmp_path / "mmag.bin"
    shutil.copy(MENU_DIR / "mmag.bin", lone_mmag)
    zone = ZoneWidget()
    zone._load_mmag(str(lone_mmag))
    assert zone.renderer is None
    zone.pic_tint_r.setValue(200)
    QTest.qWait(DEBOUNCE_WAIT)
    assert zone.preview_label.pixmap() is None or zone.preview_label.pixmap().isNull()


def test_the_bindings_split_the_edited_file_from_the_rest(qapp):
    """The main binding is mmag.bin (writable); everything else is a companion, read-only but for
    mngrp.bin, whose book text and pictures Zone edits too (a complementary file it saves)."""
    from Zone.zonewidget import ZoneWidget, MAIN_FILE, COMPLEMENTARY_FILES
    zone = ZoneWidget()
    assert MAIN_FILE == "mmag.bin"
    assert zone.mmag_binding.file_name == "mmag.bin" and not zone.mmag_binding.read_only
    assert set(zone.companion_bindings) == set(COMPLEMENTARY_NAMES) == set(COMPLEMENTARY_FILES)
    mngrp = zone.companion_bindings["mngrp.bin"]
    assert mngrp.complementary and not mngrp.read_only
    assert all(binding.read_only for name, binding in zone.companion_bindings.items() if name != "mngrp.bin")
    bindings = zone.file_bindings()  # main first, then the companions
    assert bindings[0] is zone.mmag_binding
    assert {b.file_name for b in bindings if b.read_only or b.complementary} == set(COMPLEMENTARY_NAMES)


def test_complementary_files_load_through_their_bindings(qapp, tmp_path):
    """Each companion is published through its own read-only binding, in any order."""
    import shutil
    from Zone.zonewidget import ZoneWidget
    lone_mmag = tmp_path / "mmag.bin"
    shutil.copy(MENU_DIR / "mmag.bin", lone_mmag)  # no companions beside it: load them by hand
    zone = ZoneWidget()
    zone._load_mmag(str(lone_mmag))

    # Deliberately not the declared order: mngrp.bin, which builds the renderer, in the middle.
    paths = {"mitem.bin": str(MENU_DIR / "mitem.bin"), "icon.sp1": str(MENU_DIR / "icon.sp1"),
             "mngrp.bin": str(MENU_DIR / "mngrp.bin"), "mwepon.bin": str(MENU_DIR / "mwepon.bin"),
             "kernel.bin": str(PROJECT_ROOT / "extracted_files" / "main" / "kernel.bin")}
    for name, path in paths.items():
        zone.companion_bindings[name].open_path(path)

    assert zone.manager.mngrp_loaded and zone.manager.kernel_loaded
    assert zone.manager.mwepon_loaded and zone.manager.icons_loaded and zone.manager.mitem_loaded
    assert zone.renderer is not None
    QTest.qWait(DEBOUNCE_WAIT)
    assert zone.preview_label.pixmap() is not None


def test_the_load_order_of_complementary_files_does_not_matter(qapp, tmp_path):
    """Each file only fills in its own part of the manager, which the renderer reads as it
    draws, so no ordering matters."""
    import shutil
    from Zone.zonewidget import ZoneWidget
    kernel = str(PROJECT_ROOT / "extracted_files" / "main" / "kernel.bin")
    path_for = {"mngrp.bin": str(MENU_DIR / "mngrp.bin"), "kernel.bin": kernel,
                "mwepon.bin": str(MENU_DIR / "mwepon.bin"), "icon.sp1": str(MENU_DIR / "icon.sp1"),
                "mitem.bin": str(MENU_DIR / "mitem.bin")}
    orders = [
        ["mngrp.bin", "kernel.bin", "mwepon.bin", "icon.sp1", "mitem.bin"],
        # mngrp.bin dead last, everything else loaded before the renderer exists
        ["mitem.bin", "icon.sp1", "mwepon.bin", "kernel.bin", "mngrp.bin"],
    ]
    renders = []
    for order in orders:
        lone_mmag = tmp_path / f"mmag_{'_'.join(order)[:8]}.bin"
        shutil.copy(MENU_DIR / "mmag.bin", lone_mmag)
        zone = ZoneWidget()
        zone._load_mmag(str(lone_mmag))
        for name in order:
            zone.companion_bindings[name].open_path(path_for[name])
        zone.entry_list.setCurrentRow(28)  # Combat King: uses kernel + icons
        QTest.qWait(DEBOUNCE_WAIT)
        renders.append(zone.preview_label.pixmap().toImage())
    assert renders[0] == renders[1]


def test_complementary_files_can_be_added_over_several_trips(qapp, tmp_path):
    import shutil
    from Zone.zonewidget import ZoneWidget
    lone_mmag = tmp_path / "mmag.bin"
    shutil.copy(MENU_DIR / "mmag.bin", lone_mmag)  # nothing beside it auto-loads
    zone = ZoneWidget()
    zone._load_mmag(str(lone_mmag))
    assert not zone.manager.mngrp_loaded and not zone.manager.kernel_loaded

    zone.companion_bindings["mngrp.bin"].open_path(str(MENU_DIR / "mngrp.bin"))
    assert zone.manager.mngrp_loaded and not zone.manager.kernel_loaded

    # Coming back later must add to what is there, not replace it
    zone.companion_bindings["kernel.bin"].open_path(
        str(PROJECT_ROOT / "extracted_files" / "main" / "kernel.bin"))
    assert zone.manager.mngrp_loaded and zone.manager.kernel_loaded


def test_the_file_name_label_is_gone(widget):
    assert not hasattr(widget, "file_label")


def test_the_user_picks_the_duel_button_glyph(widget):
    """The engine resolves these through the key config, so the choice is offered."""
    from Zone.zonerender import BUTTON_STYLE_BOXES, BUTTON_STYLE_ICONS
    assert [widget.button_icon_combo.itemData(i) for i in range(widget.button_icon_combo.count())] \
        == [BUTTON_STYLE_ICONS, BUTTON_STYLE_BOXES]
    assert widget.renderer.button_icon_style == BUTTON_STYLE_ICONS

    widget.entry_list.setCurrentRow(32)  # Combat King 005, a 5-button combo
    QTest.qWait(DEBOUNCE_WAIT)
    with_icons = _snapshot(widget)

    widget.button_icon_combo.setCurrentIndex(1)  # -> boxes
    QTest.qWait(DEBOUNCE_WAIT)
    assert widget.renderer.button_icon_style == BUTTON_STYLE_BOXES
    assert _snapshot(widget) != with_icons


def test_hovering_the_glyph_choice_explains_it_is_a_game_setup(widget):
    tooltip = widget.button_icon_combo.toolTip()
    assert "key config" in tooltip
    assert "icon.sp1" in tooltip


def _private_settings(zone, tmp_path):
    """The Cronos box saves its state: keep the tests' clicks out of the user's own settings."""
    from PyQt6.QtCore import QSettings
    zone.settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    return zone


def test_paper_tile_bytes_are_greyed_until_unlocked(qapp):
    """E1/E2 only work at their retail value so far: shown greyed, editable once unlocked."""
    from Zone.zonewidget import ZoneWidget
    zone = ZoneWidget()
    zone.editor_container.setEnabled(True)  # as once an mmag.bin is open
    assert not zone.unlock_check.isChecked()
    assert zone.unlock_check.text() == "Unlock fields unused by the vanilla game"  # as in SolomonRing
    assert not zone.paper_a.isEnabled() and not zone.paper_b.isEnabled()
    assert zone.text_file.isEnabled() and zone.window_x.isEnabled()
    zone.unlock_check.setChecked(True)
    assert zone.paper_a.isEnabled() and zone.paper_b.isEnabled()


def _page(widget, weapon, duel):
    """The first page with (or without) a weapon and a Duel move."""
    from FF8GameData.menu.magpage import UNUSED_ID
    for index, entry in enumerate(widget.manager.entries):
        if (entry.weapon_index != UNUSED_ID) == weapon and (entry.duel_move_id != UNUSED_ID) == duel:
            return index
    raise AssertionError("no such page")


def test_what_a_page_does_not_read_is_greyed_until_unlocked(widget, tmp_path):
    """No weapon: the remodel list's fields do nothing, no Duel move: the combo's position does nothing."""
    _private_settings(widget, tmp_path).cronos_check.setChecked(False)
    weapon_fields = (widget.weapon_list_x, widget.weapon_list_y, widget.weapon_qty_x, widget.weapon_spacing)
    duel_fields = (widget.duel_x, widget.duel_y)

    widget.entry_list.setCurrentRow(_page(widget, weapon=True, duel=False))
    assert all(field.isEnabled() for field in weapon_fields)
    assert not any(field.isEnabled() for field in duel_fields)

    widget.entry_list.setCurrentRow(_page(widget, weapon=False, duel=True))
    assert not any(field.isEnabled() for field in weapon_fields)
    assert all(field.isEnabled() for field in duel_fields)

    widget.duel_combo.setCurrentIndex(widget.duel_combo.findData(255))  # None picked: greyed at once
    assert not any(field.isEnabled() for field in duel_fields)
    widget.unlock_check.setChecked(True)
    assert all(field.isEnabled() for field in weapon_fields + duel_fields)
    widget.unlock_check.setChecked(False)
    assert not any(field.isEnabled() for field in weapon_fields + duel_fields)


def test_the_cronos_box_moves_the_line_spacing_to_the_text_overlays(widget, tmp_path):
    """Cronos's BookLineSpacing.dll spaces the text with byte 0x19: it is edited with the text overlays,
    and stays editable on a page with no weapon."""
    from PyQt6.QtCore import QSettings
    _private_settings(widget, tmp_path).cronos_check.setChecked(False)
    widget.entry_list.setCurrentRow(_page(widget, weapon=False, duel=False))
    assert widget.weapon_spacing_slot.indexOf(widget.spacing_box) >= 0
    assert not widget.weapon_spacing.isEnabled()

    widget.cronos_check.setChecked(True)
    assert widget.text_spacing_slot.indexOf(widget.spacing_box) >= 0
    assert widget.weapon_spacing_slot.indexOf(widget.spacing_box) < 0
    assert widget.weapon_spacing.isEnabled()
    assert widget.weapon_spacing.specialValueText() == "0 (= 16)"
    assert widget.renderer.line_spacing_from_page
    assert QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat).value(
        widget.CRONOS_KEY, type=bool)

    widget.cronos_check.setChecked(False)
    assert widget.weapon_spacing_slot.indexOf(widget.spacing_box) >= 0
    assert not widget.renderer.line_spacing_from_page


def test_with_cronos_the_preview_spaces_the_text_with_the_page_value(widget, tmp_path):
    _private_settings(widget, tmp_path).cronos_check.setChecked(True)
    index = _page(widget, weapon=False, duel=False)
    widget.entry_list.setCurrentRow(index)
    entry = widget.manager.entries[index]
    widget.weapon_spacing.setValue(0)
    widget._apply_form_to_entry()
    assert widget.renderer.text_line_height(entry) == 16  # 0 = the game's 16
    widget.weapon_spacing.setValue(11)
    widget._apply_form_to_entry()
    assert entry.weapon_line_spacing == 11
    assert widget.renderer.text_line_height(entry) == 11
    widget.cronos_check.setChecked(False)
    assert widget.renderer.text_line_height(entry) == 16  # the vanilla game: always 16

