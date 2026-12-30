"""Tests for the SolomonRing kernel.bin editor (data-driven field editing).

These use the extracted kernel.bin at ``extracted_files/main/kernel.bin`` (present
locally, gitignored for copyright) and are skipped automatically when it is missing
(e.g. in CI) via the ff8data marker (see conftest.py).
"""
import json
import pathlib

import pytest
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication, QGroupBox, QMessageBox, QPushButton

from FF8GameData.gamedata import GameData, SectionType
from FF8GameData.kernel.kernelmanager import KernelManager
from SolomonRing.duel_buttons_panel import DuelButtonsPanel
from SolomonRing.kernelentry import KernelEntry
from SolomonRing.kernellookups import LookupRegistry
from SolomonRing.kernelsectiontab import KernelSectionTab
from SolomonRing.solomonringwidget import SolomonRingWidget
from SolomonRing.attack_behaviour import describe_attack_behaviour

PROJECT_ROOT = pathlib.Path(__file__).parent.parent
KERNEL = PROJECT_ROOT / "extracted_files" / "main" / "kernel.bin"
GAME_DATA_FOLDER = str(PROJECT_ROOT / "FF8GameData")


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(autouse=True)
def _close_solomonring_windows():
    """Each test builds a whole SolomonRing window and drops it. Deleted only by the suite's
    collector (sip.delete, any order), its tree kept C++-held references to its Python half, so
    every window stayed alive: each new one was slower to build (2 s, then a minute after a
    dozen) and the worker finally crashed in test_add_entry_button_actually_adds. Qt's own
    deferred deletion takes the tree down in order and frees it all."""
    yield
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, SolomonRingWidget):
            widget.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    QApplication.processEvents()


@pytest.fixture(scope="module")
def game_data():
    gd = GameData(GAME_DATA_FOLDER)
    gd.load_all()
    return gd


def _snapshot(game_data, path):
    km = KernelManager(game_data)
    km.load_file(str(path))
    data = {s.id: bytes(s.get_data_hex()) for s in km.section_list if s and s.type == SectionType.DATA}
    text = {s.id: [t.get_str() for t in s.get_text_list()]
            for s in km.section_list if s and s.type == SectionType.FF8_TEXT}
    return data, text


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_roundtrip_no_edit_is_lossless(game_data, tmp_path):
    """Load and re-save unchanged: every data section and every string is preserved."""
    km = KernelManager(game_data)
    km.load_file(str(KERNEL))
    out = tmp_path / "rt.bin"
    km.save_file(str(out))

    d0, t0 = _snapshot(game_data, KERNEL)
    d1, t1 = _snapshot(game_data, out)
    assert d0 == d1, "data sections changed on a no-edit round-trip"
    assert t0 == t1, "text strings changed on a no-edit round-trip"


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_all_section_tabs_roundtrip(qapp, game_data, tmp_path):
    """Building every tab and touching every field of every entry must not corrupt the file."""
    registry = LookupRegistry(game_data, GAME_DATA_FOLDER)
    cfgs = json.load(open(pathlib.Path(GAME_DATA_FOLDER) / "Resources" / "json" / "kernel_section_fields.json",
                          encoding="utf-8"))
    kd = json.load(open(pathlib.Path(GAME_DATA_FOLDER) / "Resources" / "json" / "kernel_bin_data.json",
                        encoding="utf-8"))
    text_link = {s["id"]: s["section_id_text_linked"] for s in kd["sections"] if s["type"] == "data"}

    km = KernelManager(game_data)
    km.load_file(str(KERNEL))
    by_id = {s.id: s for s in km.section_list if s}

    for sid_s, cfg in cfgs.items():
        sid = int(sid_s)
        text_id = text_link.get(sid, 0)
        tab = KernelSectionTab(game_data, registry, cfg)
        tab.load_section(by_id[sid], by_id.get(text_id) if text_id else None)
        for row in range(tab.list_widget.count()):
            tab.list_widget.setCurrentRow(row)
        tab.commit()

    out = tmp_path / "all.bin"
    km.save_file(str(out))
    d0, t0 = _snapshot(game_data, KERNEL)
    d1, t1 = _snapshot(game_data, out)
    assert d0 == d1
    assert t0 == t1


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_edit_persists(qapp, tmp_path):
    """A numeric field edit and a name edit survive save + reload."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())

    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    magic_tab = widget._section_tabs[2]
    magic_tab.list_widget.setCurrentRow(1)  # Fire
    magic_tab._field_widgets["spell_power"][2].setValue(99)
    magic_tab._text_widgets[0].setText("Fireball")
    widget._save_kernel()

    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    magic_tab2 = reloaded._section_tabs[2]
    magic_tab2.list_widget.setCurrentRow(1)
    assert magic_tab2._field_widgets["spell_power"][2].value() == 99
    assert magic_tab2._entries[1].get_text(0) == "Fireball"


@pytest.mark.parametrize("attack_type, category, protect, shell", [
    (1, 1, "halves damage", "no effect"),        # No Mercy / most Shot
    (36, 1, "halves damage", "no effect"),       # Armor Shot
    (9, 3, "halves damage", "no effect"),        # Renzokuken finisher
    (7, 0, "halves damage", "no effect"),        # Meteor Strike
    (2, 1, "no effect", "halves damage"),        # Ice Strike
    (2, 0, "no effect", "no effect"),           # Beam Cannon
    (2, 3, "no effect", "no effect"),           # Blue Magic
    (8, 1, "no effect", "halves damage"),        # Percentage magic
    (20, 1, "no effect", "halves damage"),       # Percentage GF
    (3, 3, "no effect", "halves healing"),       # Category cannot bypass Cure's Shell check
    (21, 0, "no effect", "halves healing"),      # Percentage curative magic
    (27, 1, "no effect", "no effect"),          # Fixed damage bypasses both
])
def test_attack_behaviour_protection_rules(attack_type, category, protect, shell):
    result = describe_attack_behaviour(attack_type, category)
    assert (result.protect, result.shell) == (protect, shell)


def test_attack_behaviour_special_effects():
    assert "doubles healing" in describe_attack_behaviour(4, 2).med_data
    assert describe_attack_behaviour(4, 3).med_data == "no effect"
    # Revival's Med Data check is based on the item command, not category 2.
    assert describe_attack_behaviour(5, 3).med_data == describe_attack_behaviour(5, 2).med_data
    assert "Zombie" in describe_attack_behaviour(5, 1).shell
    assert describe_attack_behaviour(14, 1).shell == "depends on summoned action"
    assert describe_attack_behaviour(255, 1).shell == "unknown"


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_attack_behaviour_panel_updates_and_saves_independent_values(qapp, tmp_path):
    """Live combinations, navigation, bulk edits and raw values retain masked-byte writes."""
    from Common.dirtytracking import install_dirty_tracking

    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    state = install_dirty_tracking(widget)
    state.clear()
    tab = widget._section_tabs[19]
    panel = tab._attack_behaviour_panel
    assert panel is not None
    assert panel.calculation is tab._field_widgets["attack_type"][2]
    assert panel.category is tab._field_widgets["attack_flags_type"][2]
    assert widget._section_tabs[5]._attack_behaviour_panel is None  # no stored category

    def select(name):
        index = next(i for i, entry in enumerate(tab._entries) if entry.get_text(0) == name)
        tab.list_widget.setCurrentRow(tab._visible_indices.index(index))
        return index

    no_mercy = select("No Mercy")
    assert panel.protection.text() == "Protect: halves damage · Shell: no effect"
    assert panel.enemy_ai.text() == "Magical (1)"
    select("Ice Strike")
    assert panel.protection.text() == "Protect: no effect · Shell: halves damage"
    assert not state.dirty

    panel.category.setCurrentIndex(panel.category.findData(3))
    panel.category.activated.emit(panel.category.currentIndex())
    assert state.dirty
    assert panel.protection.text() == "Protect: no effect · Shell: no effect"
    assert panel.enemy_ai.text() == "Special (3)"
    select("No Mercy")
    before = bytes(tab._entries[no_mercy]._payload)
    flags_before = tab._entries[no_mercy].get("attack_flags")
    panel.calculation.setCurrentIndex(panel.calculation.findData(2))
    panel.category.setCurrentIndex(panel.category.findData(0))
    assert panel.protection.text() == "Protect: no effect · Shell: no effect"
    assert panel.statuses.text() == "Cleared before resolution"
    tab.commit()
    expected = bytearray(before)
    for name, value in (("attack_type", 2), ("attack_flags_type", 0)):
        field = tab._field_widgets[name][1]
        offset = field["offset"] - tab._entries[no_mercy]._payload_start
        mask = field.get("mask", 0xFF)
        expected[offset] = (expected[offset] & ~mask) | value
    assert bytes(tab._entries[no_mercy]._payload) == bytes(expected)
    assert tab._entries[no_mercy].get("attack_flags") == flags_before

    # Bulk/group paste blocks editor signals while loading: the readout still refreshes.
    tab.apply_group_values({"attack_flags_type": 1}, [no_mercy])
    assert panel.protection.text() == "Protect: no effect · Shell: halves damage"
    widget._save_kernel()
    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    saved = reloaded._section_tabs[19]._entries[no_mercy]
    assert (saved.get("attack_type"), saved.get("attack_flags_type"), saved.get("attack_flags")) == (
        2, 1, flags_before)

    # Unknown mod values stay editable and do not receive an invented protection rule.
    tab.apply_group_values({"attack_type": 255}, [no_mercy])
    assert panel.calculation.currentData() == 255
    assert panel.protection.text() == "Protect: unknown · Shell: unknown"
    tab.commit()
    assert tab._entries[no_mercy].get("attack_type") == 255


def _duel_button_word(kernel_path, move_id, slot=0):
    """The raw u16 of one Duel sequence slot, straight out of the file."""
    kd = json.load(open(pathlib.Path(GAME_DATA_FOLDER) / "Resources" / "json" / "kernel_bin_data.json",
                        encoding="utf-8"))
    sec = next(s for s in kd["sections"] if s["id"] == 23)
    data = pathlib.Path(kernel_path).read_bytes()
    base = int.from_bytes(data[int(sec["section_offset"], 16):][:4], "little")
    off = base + sec["sub_section_size"] * move_id + 16 + 2 * slot
    return int.from_bytes(data[off:off + 2], "little")


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_the_duel_finisher_flag_is_its_own_checkbox(qapp, tmp_path):
    """Bit 0x100 of Duel sequence button 1 is the "this move ends the Duel" flag, not part of
    the button: the engine masks the button with 0xF0FF everywhere (BattleMenu_ZellDuel_Update
    @0x4AF840, BuildZellDuelMenu @0x4B0280) and reads 0x100 off button 1 alone to decide
    whether the move closes the Duel window. Both must be editable, and neither may disturb
    the other - before this was split, Different Beat's 0x0110 showed as a raw number."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    different_beat, punch_rush = 8, 0
    assert _duel_button_word(work, different_beat) == 0x0110
    assert _duel_button_word(work, punch_rush) == 0x0020

    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    duel = widget._section_tabs[23]

    # Different Beat reads as the button it really is, plus a ticked finisher box.
    duel.list_widget.setCurrentRow(different_beat)
    button = duel._field_widgets["button_1"][2].first
    kind, _, finisher = duel._field_widgets["duel_is_finisher"]
    # A single bit renders as a plain labelled checkbox - not a flags group box.
    assert kind == "bool"
    assert button.currentData() == 0x0010
    assert "raw" not in button.currentText().lower()
    assert finisher.isChecked()

    # Untick it here, and tick it on a move that is not a finisher.
    finisher.setChecked(False)
    duel.list_widget.setCurrentRow(punch_rush)          # commits Different Beat
    assert duel._field_widgets["button_1"][2].first.currentData() == 0x0020
    assert not duel._field_widgets["duel_is_finisher"][2].isChecked()
    duel._field_widgets["duel_is_finisher"][2].setChecked(True)
    widget._save_kernel()

    # The flag moved; neither button did.
    assert _duel_button_word(work, different_beat) == 0x0010
    assert _duel_button_word(work, punch_rush) == 0x0120

    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    duel2 = reloaded._section_tabs[23]
    duel2.list_widget.setCurrentRow(punch_rush)
    assert duel2._field_widgets["button_1"][2].first.currentData() == 0x0020
    assert duel2._field_widgets["duel_is_finisher"][2].isChecked()
    duel2.list_widget.setCurrentRow(different_beat)
    assert duel2._field_widgets["button_1"][2].first.currentData() == 0x0010
    assert not duel2._field_widgets["duel_is_finisher"][2].isChecked()


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_browsing_entries_does_not_mark_the_file_dirty(qapp, tmp_path):
    """Clicking through the entry list is navigation, not editing: the window title must not
    gain its unsaved-changes "*". DirtyState uses user-only signals where Qt has one, but a
    QSpinBox's valueChanged fires on setValue too, so repopulating the form for the newly
    selected entry used to look exactly like the user typing in every numeric field."""
    from Common.dirtytracking import install_dirty_tracking

    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    state = install_dirty_tracking(widget)
    state.clear()

    # Battle items is where this was reported, but it is not special - walk every tab.
    for section_id, tab in widget._section_tabs.items():
        for row in range(min(tab.list_widget.count(), 8)):
            tab.list_widget.setCurrentRow(row)
        assert not state.dirty, f"selecting an entry in section {section_id} marked the file dirty"

    # The tracking itself is still live: an actual field change does mark.
    items = widget._section_tabs[8]
    items.list_widget.setCurrentRow(1)
    kind, _field, spin = items._field_widgets["attack_power"]
    assert kind == "int"
    spin.setValue(spin.value() + 1)
    assert state.dirty


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_add_entry_button_actually_adds(qapp, tmp_path):
    """Clicking the Magic tab's "+ Add entry" button must add an entry, not merely calling
    _add_growable_entry directly. QPushButton.clicked emits a checked bool and the callback
    took the section id as a plain positional parameter, so Qt passed False into it: the
    handler looked for a section whose id was False, found none, and returned silently - the
    button did nothing at all, with no error. Crossing id 64 must also insert the 32 GF
    placeholder rows, so the new entry lands on 96, the first id FFNx treats as extended
    magic (ids 64-95 stay reserved for the GFs)."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    magic = widget._section_tabs[2]
    button = next(b for b in magic.findChildren(QPushButton) if "Add entry" in b.text())
    section = next(s for s in widget.kernel_manager.section_list if s and s.id == 2)

    assert len(section.get_subsection_list()) == 57
    button.click()
    assert len(section.get_subsection_list()) == 58, "the + Add entry button did nothing"
    assert magic._visible_indices[-1] == 57

    # Fill 58..63, then one more click crosses into the GF-reserved block.
    while len(section.get_subsection_list()) < 64:
        button.click()
    button.click()
    assert len(section.get_subsection_list()) == 97  # 64 + 32 placeholders + 1 real entry
    assert magic._visible_indices[-1] == 96


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_remove_entry_button_only_touches_added_entries(qapp, tmp_path):
    """"- Remove entry" deletes the selected entry together with its name and description,
    but only for entries a mod added on top: ids 0-56 are the spells the unmodded engine
    indexes by id, so the button is greyed while one of those is selected. Removing the last
    entry left above the GF-reserved block also drops the 32 placeholder rows, so the file
    never keeps a tail of entries that exist only to pad the GF id range."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    magic = widget._section_tabs[2]
    section = next(s for s in widget.kernel_manager.section_list if s and s.id == 2)
    texts = section.section_text_linked
    add = next(b for b in magic.findChildren(QPushButton) if "Add entry" in b.text())
    remove = next(b for b in magic.findChildren(QPushButton) if "Remove entry" in b.text())

    def select(entry_id):
        magic.list_widget.setCurrentRow(magic._visible_indices.index(entry_id))

    # Vanilla entries are not removable, wherever in the list they sit.
    for vanilla_id in (0, 30, 56):
        select(vanilla_id)
        assert not remove.isEnabled(), f"id {vanilla_id} is vanilla and must not be removable"

    # An added one is, and it takes its two strings with it.
    add.click()
    select(57)
    assert remove.isEnabled()
    entries_before, texts_before = len(section.get_subsection_list()), len(texts.get_text_list())
    remove.click()
    assert len(section.get_subsection_list()) == entries_before - 1
    assert len(texts.get_text_list()) == texts_before - len(magic.text_labels)
    select(56)
    assert not remove.isEnabled()

    # Removing the only entry above the reserved block takes the placeholders as well.
    while len(section.get_subsection_list()) < 64:
        add.click()
    add.click()
    assert len(section.get_subsection_list()) == 97
    select(96)
    remove.click()
    assert len(section.get_subsection_list()) == 64
    assert magic._visible_indices[-1] == 63


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_added_entry_survives_save_and_reload(qapp, tmp_path):
    """A spell added past the GF block keeps its id and its name across save + reload, which
    is what a modded kernel.bin has to do for FFNx's extended magic to resolve id 96."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    magic = widget._section_tabs[2]
    section = next(s for s in widget.kernel_manager.section_list if s and s.id == 2)
    add = next(b for b in magic.findChildren(QPushButton) if "Add entry" in b.text())

    while len(section.get_subsection_list()) < 64:
        add.click()
    add.click()                                   # crosses into id 96
    magic.list_widget.setCurrentRow(len(magic._visible_indices) - 1)
    magic._text_widgets[0].setText("Testaga")
    widget._save_kernel()

    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    tab = reloaded._section_tabs[2]
    assert tab._visible_indices[-1] == 96
    assert tab._entries[96].get_text(0) == "Testaga"


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_remove_refuses_to_shift_the_reserved_gf_block(qapp, tmp_path):
    """Deleting an entry shifts every later one down one id, so an entry below the
    GF-reserved block may not go while the block exists: the 32 placeholders would slide
    from 64-95 onto 63-94 - the engine still reads 64-79 as GFs, so a placeholder would
    become a real id and a real spell above them would land inside the hidden block. It
    used to be allowed, and the placeholder cleanup then fired on the entry count alone
    and deleted the 32 rows plus the spell above them."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    magic = widget._section_tabs[2]
    section = next(s for s in widget.kernel_manager.section_list if s and s.id == 2)
    texts = section.section_text_linked
    add = next(b for b in magic.findChildren(QPushButton) if "Add entry" in b.text())
    remove = next(b for b in magic.findChildren(QPushButton) if "Remove entry" in b.text())

    def select(entry_id):
        magic.list_widget.setCurrentRow(magic._visible_indices.index(entry_id))

    # Fill 57..63, then cross the block so there is a real entry at 96.
    while len(section.get_subsection_list()) < 64:
        add.click()
    add.click()
    assert len(section.get_subsection_list()) == 97
    select(57)
    magic._text_widgets[0].setText("Keepme")
    select(96)                                   # commits the name above
    assert texts.get_text_list()[57 * len(magic.text_labels)].get_str() == "Keepme"

    # While the block is there, only the entry above it may go.
    for below in (57, 60, 63):
        select(below)
        assert not remove.isEnabled(), f"id {below} would shift the reserved block"
    select(96)
    assert remove.isEnabled()

    remove.click()
    # The placeholders went with it, and nothing below was touched.
    assert len(section.get_subsection_list()) == 64
    assert magic._visible_indices[-1] == 63
    assert texts.get_text_list()[57 * len(magic.text_labels)].get_str() == "Keepme"

    # With no block left, the entries below become removable again.
    select(57)
    assert remove.isEnabled()
    remove.click()
    assert len(section.get_subsection_list()) == 63


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_a_field_group_copies_between_entries(qapp, tmp_path, monkeypatch):
    """Copy / Paste / Apply to... move a whole field group (Magic's junction stats) between
    entries: pasting onto one entry, "Apply to..." onto several ticked in a list. Other groups
    and read-only fields are untouched, the edit is flagged unsaved, and it saves."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QDialog, QMessageBox
    from Common.dirtytracking import DirtyState
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.dirty_state = DirtyState(widget)
    widget.load_file(str(work))
    tab = widget._section_tabs[2]
    group = "Junction (stats)"
    fields = [f for f in tab.fields if f.get("group") == group]
    names = tab._group_field_names(fields)
    assert "j_str" in names and "j_status_defend" in names and "compat_ifrit" not in names

    tab.list_widget.setCurrentRow(1)                          # Fire
    tab._field_widgets["j_str"][2].setValue(77)               # an unsaved form edit is copied too
    tab.copy_group(group, fields)
    assert tab._group_paste_buttons[group].isEnabled()
    fire = {name: tab._entries[1].get(name) for name in names}
    assert fire["j_str"] == 77

    tab.list_widget.setCurrentRow(2)                          # Blizzard
    blizzard_power = tab._entries[2].get("spell_power")
    blizzard_compat = tab._entries[2].get("compat_shiva")
    tab.paste_group(group)
    assert {name: tab._entries[2].get(name) for name in names} == fire
    assert tab._field_widgets["j_str"][2].value() == 77       # the form shows it at once
    assert tab._entries[2].get("spell_power") == blizzard_power
    assert tab._entries[2].get("compat_shiva") == blizzard_compat
    assert widget.dirty_state.dirty

    # "Apply to...": tick Thunder (4) and Water (7) in the list, apply.
    def fake_exec(dialog):
        entry_list = dialog.findChild(type(tab.list_widget))
        for row in range(entry_list.count()):
            if entry_list.item(row).data(Qt.ItemDataRole.UserRole) in (4, 7):
                entry_list.item(row).setCheckState(Qt.CheckState.Checked)
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(QDialog, "exec", fake_exec)
    tab._apply_group_dialog(group, fields)
    for index in (4, 7):
        assert {name: tab._entries[index].get(name) for name in names} == fire
    assert tab._entries[3].get("j_str") != 77                 # not ticked: untouched

    widget._save_kernel()
    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    for index in (2, 4, 7):
        assert {name: reloaded._section_tabs[2]._entries[index].get(name) for name in names} == fire


def test_single_entry_sections_have_no_copy_bar(qapp):
    """A section with a single entry (Misc, Duel Params, Slot Array) has nowhere to copy a
    group to, so its groups get no Copy / Paste / Apply to... bar at all - not even greyed out
    before a kernel.bin is opened. Magic keeps one per group."""
    from PyQt6.QtWidgets import QToolButton
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    for section_id in (24, 27, 30):
        tab = widget._section_tabs[section_id]
        captions = {button.text() for button in tab.findChildren(QToolButton)}
        assert not captions & {"Copy", "Paste", "Apply to…"}, f"section {section_id}"
    assert widget._section_tabs[2]._group_paste_buttons


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_the_seconds_hint_follows_the_loaded_value(qapp):
    """The "≈ N s" hint under a timer shows the value of the opened file, not the 0 the
    spinbox held before loading (loading fills the spinboxes with their signals blocked)."""
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(KERNEL))
    from PyQt6.QtWidgets import QLabel
    _kind, field, spin = widget._section_tabs[30]._field_widgets["timer_sleep"]
    assert spin.value() > 0
    hints = [label.text() for label in spin.parentWidget().findChildren(QLabel)
             if label.text().startswith("≈")]
    assert hints == [f"≈ {spin.value() * field['seconds_factor']:.1f}s"]


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_duel_and_shot_timer_bytes_and_seconds(qapp, game_data, tmp_path):
    """Duration/sequence pairs decode correctly, show seconds and save to distinct bytes."""
    from PyQt6.QtWidgets import QLabel

    cfg_path = pathlib.Path(GAME_DATA_FOLDER) / "Resources" / "json" / "kernel_section_fields.json"
    with cfg_path.open(encoding="utf-8") as cfg_file:
        cfg = json.load(cfg_file)["30"]
    km = KernelManager(game_data)
    km.load_file(str(KERNEL))
    section = next(s for s in km.section_list if s and s.id == 30)
    tab = KernelSectionTab(game_data, LookupRegistry(game_data, GAME_DATA_FOLDER), cfg)
    tab.load_section(section, None)
    entry = tab._entries[0]
    # Known engine layout, independent of whether the local kernel has been modded.
    entry._payload[48:60] = bytes([70, 0, 100, 0, 140, 1, 180, 1, 60, 90, 150, 200])
    tab._load_entry(0)
    original = bytes(entry._payload)
    expected = bytearray(original)
    data_before, text_before = _snapshot(game_data, KERNEL)

    def hint(spin):
        return [label.text() for label in spin.parentWidget().findChildren(QLabel)
                if label.text().startswith("≈")]

    for cl in range(1, 5):
        duel_offset = 48 + 2 * (cl - 1)
        _kind, sequence_field, sequence_spin = tab._field_widgets[f"duel_start_seq_cl{cl}"]
        assert sequence_field["offset"] == duel_offset + 1
        assert sequence_spin.value() == original[duel_offset + 1]
        assert "seconds_factor" not in sequence_field

        for name, offset in ((f"duel_timer_cl{cl}", duel_offset),
                             (f"shot_timer_cl{cl}", 56 + cl - 1)):
            _kind, field, spin = tab._field_widgets[name]
            raw = original[offset]
            assert field["offset"] == offset
            assert spin.value() == raw
            assert hint(spin) == [f"≈ {raw / 15:.1f}s"]
            spin.setValue(raw + 15)
            assert hint(spin) == [f"≈ {raw / 15 + 1:.1f}s"]
            expected[offset] = raw + 15

    tab._field_widgets["duel_start_seq_cl3"][2].setValue(2)
    expected[53] = 2
    tab.commit()
    assert bytes(entry._payload) == bytes(expected)

    # Loading values with signals blocked must refresh the seconds hint too.
    tab.apply_group_values({"shot_timer_cl1": 105}, [0])
    expected[56] = 105
    assert hint(tab._field_widgets["shot_timer_cl1"][2]) == ["≈ 7.0s"]
    tab.commit()
    out = tmp_path / "limit_timers.bin"
    km.save_file(str(out))
    data_after, text_after = _snapshot(game_data, out)
    assert data_after[30] == bytes(expected)
    assert {sid: data for sid, data in data_after.items() if sid != 30} == {
        sid: data for sid, data in data_before.items() if sid != 30}
    assert text_after == text_before



def test_the_last_section_tab_is_remembered(qapp, tmp_path):
    """Re-opening SolomonRing lands on the section tab used last (kept in the app settings).
    A temporary ini file stands in for the app's QSettings - never the real registry."""
    from PyQt6.QtCore import QSettings
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    first = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER,
                              settings=settings)
    assert first.tabs.currentIndex() == 0
    first.tabs.setCurrentIndex(5)
    second = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER,
                               settings=settings)
    assert second.tabs.currentIndex() == 5
    # Used alone (no settings), nothing is remembered.
    alone = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    assert alone.tabs.currentIndex() == 0


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_a_name_typed_before_add_entry_is_kept(qapp, tmp_path):
    """Rename a spell, then "+ Add entry" straight away: the rename must reach the file. The
    add rebuilds the tab's entries from the data, and the typed name used to be dropped."""
def _ability_refs(widget):
    """Every ability id currently stored in a GF's learn list."""
    return [entry.get(name) for entry, name in widget._ability_reference_entries()]


def _add_button(tab):
    return next(b for b in tab.findChildren(QPushButton) if "Add entry" in b.text())


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_adding_an_ability_renumbers_the_gf_learn_lists(qapp, tmp_path):
    """Sections 12-18 are one id space, so an entry added to the stat-percentage section
    takes the id right after the selected one and pushes everything behind it up - the rest
    of that group, then character, party, GF and menu abilities. Every GF learn slot naming
    one of those has to follow, or a GF would start teaching whatever slid into the id it
    stored."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    tab = widget._section_tabs[2]
    tab.list_widget.setCurrentRow(1)
    tab._text_widgets[0].setText("Blaze")
    widget._add_growable_entry(2)
    new_index = tab.current_entry_index()
    tab._text_widgets[0].setText("Megaflare")
    widget._save_kernel()

    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    entries = reloaded._section_tabs[2]._entries
    assert entries[1].get_text(0) == "Blaze"
    assert entries[new_index].get_text(0) == "Megaflare"

    assert widget._ability_total() == 116
    assert widget._ability_first_id(14) == 39
    stat = widget._section_tabs[14]
    stat.list_widget.setCurrentRow(stat._visible_indices.index(0))   # insert after id 39
    before = _ability_refs(widget)
    new_id = 39 + 1
    assert any(ref >= new_id for ref in before), "nothing above the insert point to renumber"

    _add_button(stat).click()

    assert widget._ability_total() == 117
    assert widget._ability_first_id(15) == 59, "character abilities did not shift"
    assert widget._ability_first_id(18) == 93
    for old, new in zip(before, _ability_refs(widget)):
        assert new == (old + 1 if old >= new_id else old)
    assert stat.list_widget.currentRow() == stat._visible_indices.index(1), \
        "the new entry should be the selected one"


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_ability_pool_stops_at_the_savemap_limit(qapp, tmp_path):
    """The seven sections share 255 ids - ability ids are bytes and 255 means none -
    so the counter counts down across all of them and Add greys out at zero,
    whichever tab the entries were added from."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    gf_add = _add_button(widget._section_tabs[17])
    menu_add = _add_button(widget._section_tabs[18])

    text, can_add = widget._ability_pool_status()
    assert "116 / 255" in text and "139 left" in text and can_add
    for section_id, current, maximum in ((16, 5, 126), (17, 9, 254)):
        text, can_add = widget._ability_pool_status(section_id)
        assert f"{current} entries - category maximum {maximum}" in text
        assert "Shared pool: 116 / 255" in text and "139 left" in text and can_add

    for _ in range(8):
        menu_add.click()
    for _ in range(131):
        gf_add.click()

    assert widget._ability_total() == 255
    text, can_add = widget._ability_pool_status()
    assert "0 left" in text and not can_add
    # Both tabs' buttons, not just the one last clicked, and the handler itself refuses.
    assert not gf_add.isEnabled() and not menu_add.isEnabled()
    widget._add_growable_entry(17)
    assert widget._ability_total() == 255


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_removing_an_ability_frees_the_budget_and_clears_its_slots(qapp, tmp_path, monkeypatch):
    """Removing an added ability gives its id back to the pool, renumbers what followed
    it, and sets any learn slot still teaching it to None rather than letting the slot
    point at whatever moves into that id."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    gf_tab = widget._section_tabs[17]
    gf_tab.list_widget.setCurrentRow(gf_tab._visible_indices.index(8))  # after the last one
    _add_button(gf_tab).click()

    new_id = widget._ability_first_id(17) + 9          # the entry just added
    assert widget._ability_total() == 117
    entry, field = next(iter(widget._ability_reference_entries()))
    entry.set(field, new_id)
    # Written behind the G-Forces tab's back: reload it so its open form shows the slot,
    # as it would after picking the ability there.
    gf_section = widget._section_by_id(3)
    widget._section_tabs[3].load_section(gf_section, gf_section.section_text_linked)
    assert widget._count_ability_references(new_id) == 1

    monkeypatch.setattr(QMessageBox, "question",
                        lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    gf_tab.list_widget.setCurrentRow(gf_tab._visible_indices.index(9))
    next(b for b in gf_tab.findChildren(QPushButton) if "Remove entry" in b.text()).click()

    assert widget._ability_total() == 116
    assert widget._ability_first_id(18) == 92, "menu abilities did not shift back"
    # Not a count of references to 92: that id now belongs to the first menu ability,
    # which GFs legitimately teach. What matters is the slot that named the entry.
    entry, field = next(iter(widget._ability_reference_entries()))
    assert entry.get(field) == 0, "the slot teaching the removed ability was not cleared"
    text, can_add = widget._ability_pool_status()
    assert "139 left" in text and can_add


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_menu_abilities_stop_at_their_own_cap(qapp, tmp_path):
    """The editor enforces what the loader enforces. A learned menu ability is one bit
    of a single dword, so that group tops out at 32 even while the shared budget still
    has room - and the cap belongs to that tab alone: the other six keep adding."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    menu_add = _add_button(widget._section_tabs[18])
    gf_add = _add_button(widget._section_tabs[17])

    for _ in range(8):
        menu_add.click()

    assert widget._ability_entry_count(18) == 32
    assert widget._ability_total() == 124, "the shared budget still has 4 ids left"
    text, can_add = widget._ability_pool_status(18)
    assert "menu 32 / 32" in text and not can_add
    assert not menu_add.isEnabled()
    assert gf_add.isEnabled(), "the menu cap must not freeze the other tabs"
    widget._add_growable_entry(18)
    assert widget._ability_entry_count(18) == 32, "the handler must refuse it too"


def _remove_button(tab):
    return tab._remove_btn


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_original_abilities_can_be_removed_and_their_ids_reused(qapp, tmp_path, monkeypatch):
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    for sid in widget._ability_section_ids():
        tab = widget._section_tabs[sid]
        count = len(tab._entries)
        tab.list_widget.setCurrentRow(count - 1)
        assert tab.can_remove(count - 1)
        assert _remove_button(tab).isEnabled()
        _remove_button(tab).click()
        assert widget._ability_entry_count(sid) == count - 1
        assert widget._ability_total() == 115
        _add_button(tab).click()
        assert widget._ability_entry_count(sid) == count
    assert widget._ability_total() == 116
    assert not widget._section_tabs[12].can_remove(0)
    assert widget._ability_category_max(12) == 127
    assert widget._ability_category_max(16) == 126
    assert widget._ability_category_max(17) == 254
    assert widget._ability_category_max(18) == 32


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_the_pool_counter_reflects_the_loaded_file(qapp, tmp_path):
    """The tabs are built before a kernel.bin is open, when every section is empty. The
    counter has to be refreshed once one is loaded, or it sits at the widget's starting
    state and claims all 255 ids are free on a vanilla file."""
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)

    text, can_add = widget._ability_pool_status(17)
    assert text == "" and not can_add, "nothing to say before a file is open"

    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget.load_file(str(work))

    for section_id in widget._ability_section_ids():
        label = widget._section_tabs[section_id]._pool_label
        assert "116 / 255" in label.text() and "139 left" in label.text(), \
            f"section {section_id} still shows {label.text()!r}"


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_a_renamed_ability_reaches_the_gf_learn_slot_pickers(qapp, tmp_path):
    """A GF learns a new ability by taking one of its 21 slots, chosen on the G-Forces tab.
    That picker lists what the loaded file holds, so an ability added and named on another
    tab has to show up there under its real name - which means its form has to be written
    back when the tab is left, not only when its row changes."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))

    gf = widget._section_tabs[17]
    gf.list_widget.setCurrentRow(gf._visible_indices.index(8))   # after the last GF ability
    _add_button(gf).click()
    new_id = widget._ability_first_id(17) + 9                    # 83 + 9 = 92
    gf._text_widgets[0].setText("SumMag+50%")

    # Leaving the tab commits the form; the G-Forces pickers read the names again.
    widget.tabs.setCurrentIndex(widget._tab_index_by_section[3])

    entries = {e["value"]: e["name"] for e in widget.registry.resolve("junctionable_ability")["entries"]}
    assert entries[new_id] == "SumMag+50%"

    # And it can actually be put in a learn slot: slot 20 of Quezacotl, replacing "GF".
    gforces = widget._section_tabs[3]
    gforces.list_widget.setCurrentRow(0)
    kind, _field, combo = gforces._field_widgets["ability21"]
    assert kind == "enum"
    combo.setCurrentIndex(combo.findData(new_id))
    assert combo.currentData() == new_id
    assert combo.currentText() == "SumMag+50%"



@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_gf_learn_slots_edit_as_choices(qapp, tmp_path):
    """A GF learn slot's two unlock bytes are picked as "At GF level" / "After ability" and
    "Hidden once learned", read back from the file as the same choices, flagged when the
    ability can never be learned, and drawn as a learn tree."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    gforces = widget._section_tabs[3]
    gforces.list_widget.setCurrentRow(0)                       # Quezacotl
    panel = gforces._learn_panel
    unlock = [gforces._field_widgets[f"ability{i}_level_or_prereq"][2] for i in range(1, 22)]
    hidden = [gforces._field_widgets[f"ability{i}_alt_prereq"][2] for i in range(1, 22)]

    # SumMag+20% (slot 2) waits for SumMag+10% (Ability 1): raw 101.
    assert unlock[1].kind() == "after" and unlock[1].after.currentData() == 0
    assert unlock[1].after.currentText() == "Ability 1 - SumMag+10%"
    assert unlock[0].kind() == "level" and unlock[0].level.value() == 1
    assert not hidden[0].isEnabled() and hidden[1].isEnabled(), "Hidden only applies after an ability"
    assert not any(w.isVisibleTo(panel) for w in panel._warnings)
    top = panel.tree.topLevelItem(0)
    assert top.text(0) == "1. SumMag+10%" and top.child(0).text(0) == "2. SumMag+20%"

    # Slot 4 (GFHP+10%) from level 20; slot 5 hidden once Ability 3 is learned.
    unlock[3].level.setValue(20)
    hidden[4].setCurrentIndex(hidden[4].findData(2))
    # Slot 1 after Ability 2 closes a loop: slots 1-3 can never be learned.
    unlock[0].mode.setCurrentIndex(unlock[0].mode.findData("after"))
    unlock[0].after.setCurrentIndex(1)
    panel.refresh()
    assert [panel._warnings[i].isVisibleTo(panel) for i in range(4)] == [True, True, True, False]
    assert "loop" in panel._warnings[0].toolTip()
    never = panel.tree.topLevelItem(panel.tree.topLevelItemCount() - 1)
    assert never.text(0) == "Never learnable" and never.childCount() == 3
    assert unlock[0].mode.itemText(0) == "At GF level"
    unlock[0].mode.setCurrentIndex(unlock[0].mode.findData("never"))
    assert unlock[0].never.text() == "", "0xFF needs no explanation"
    unlock[0].mode.setCurrentIndex(unlock[0].mode.findData("level"))
    widget._save_kernel()

    entry = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    entry.load_file(str(work))
    saved = entry._section_entries(3)[0]
    assert saved.get("ability1_level_or_prereq") == 1
    assert saved.get("ability2_level_or_prereq") == 101
    assert saved.get("ability4_level_or_prereq") == 20
    assert saved.get("ability5_alt_prereq") == 2
    assert saved.get("ability6_alt_prereq") == 0xFF


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_gf_summon_status_accuracy_sits_with_the_summon_status(qapp, tmp_path):
    """The summon's status accuracy lives in the first learn slot's spare byte, but it is
    shown with Status 1/2, and saving without an edit keeps every GF byte."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    gforces = widget._section_tabs[3]
    gforces.list_widget.setCurrentRow(3)                       # Siren: Silence
    field = next(f for f in gforces.fields if f["name"] == "ability1_unlocker")
    assert (field["group"], field["subgroup"], field["label"]) == ("General", "Summon status", "Status accuracy")
    spin = gforces._field_widgets["ability1_unlocker"][2]
    assert spin.value() == 254 and spin.isEnabled()
    titles, parent = [], spin.parentWidget()
    while parent is not None:
        titles.append(parent.title() if isinstance(parent, QGroupBox) else None)
        parent = parent.parentWidget()
    assert "Summon status" in titles
    assert gforces._field_widgets["ability2_unlocker"][1]["subgroup"] == "Unused slot bytes"

    def gf_values(tool):
        return [[entry.get(f["name"]) for f in gforces.fields] for entry in tool._section_entries(3)]

    before = gf_values(widget)
    gforces.list_widget.setCurrentRow(0)                       # writes Siren's form back
    widget._save_kernel()
    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    assert gf_values(reloaded) == before


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_added_battle_command_is_ready_for_ffnx(qapp, tmp_path, monkeypatch):
    """Battle commands and command ability data grow for FFNx's AddMoreCommand. A new
    command starts as a copy of Mad Rush's settings - a data entry, flags, targeting
    and "behaves like" Mad Rush - so the loader accepts it as is; pointing it at a new
    data entry and saving keeps both sections grown."""
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: pytest.fail(args[2]))
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))

    _add_button(widget._section_tabs[11]).click()
    commands = widget._section_tabs[1]
    _add_button(commands).click()
    assert commands.current_entry_index() == 39, "the new command should be the selected one"
    behaves_like = commands._field_widgets["behaves_like"][2]
    unused = commands._field_widgets["unused_0x07"][2]
    assert behaves_like.isVisibleTo(commands._form_host), "an added command must offer an execution type"
    assert unused.isHidden(), "on an added command byte 7 is Behaves like, not padding"
    commands._text_widgets[0].setText("Test Rush")
    commands.list_widget.setCurrentRow(0)             # writes the form back
    assert not behaves_like.isVisibleTo(commands._form_host), "a vanilla command has padding instead of an execution type"
    assert not unused.isHidden() and not unused.isEnabled(), \
        "on a vanilla command byte 7 is shown as unused, greyed until unlocked"
    entries = widget._section_entries(1)
    assert entries[39].get("ability_data_id") == entries[24].get("ability_data_id")
    assert entries[39].get("target_info") == entries[24].get("target_info")
    assert entries[39].get("behaves_like") == 0x18
    entries[39].set("ability_data_id", 12)
    assert widget.command_problems() == []
    widget._save_kernel()

    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    assert reloaded._ability_entry_count(1) == 40 and reloaded._ability_entry_count(11) == 13
    entry = reloaded._section_tabs[1]._entries[39]
    assert entry.get_text(0) == "Test Rush" and entry.get("ability_data_id") == 12
    assert "40 / 176" in reloaded._entry_budget_status(1)[0]


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_removing_an_added_command_or_its_data_clears_links(qapp, tmp_path, monkeypatch):
    """Deleting an added command or effect data clears references to that entry."""
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    _add_button(widget._section_tabs[11]).click()
    _add_button(widget._section_tabs[1]).click()
    widget._section_tabs[1].list_widget.setCurrentRow(0)
    widget._section_entries(1)[39].set("ability_data_id", 12)
    widget._section_entries(13)[7].set("battle_command_index", 39)

    data_tab = widget._section_tabs[11]
    data_tab.list_widget.setCurrentRow(12)
    _remove_button(data_tab).click()
    assert widget._section_entries(1)[39].get("ability_data_id") == 0xFF
    assert any("no command ability data" in p for p in widget.command_problems())

    commands = widget._section_tabs[1]
    commands.list_widget.setCurrentRow(39)
    _remove_button(commands).click()
    assert widget._ability_entry_count(1) == 39
    assert widget._section_entries(13)[7].get("battle_command_index") == 0
    assert widget.command_problems() == []


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_the_selected_gf_is_renumbered_too(qapp, tmp_path):
    """The G-Forces tab keeps its selected GF (Quezacotl, row 0, by default) in an open
    form that is written back on save. An ability added elsewhere renumbers every learn
    list in the data - the open form must follow, or the save restores that GF's old
    ids and it alone teaches the wrong abilities."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    widget._section_tabs[3].list_widget.setCurrentRow(0)
    before = [widget._section_entries(3)[0].get(f"ability{i}") for i in range(1, 22)]
    junction = widget._section_tabs[12]
    junction.list_widget.setCurrentRow(19)           # the new junction ability takes id 20
    _add_button(junction).click()
    widget._save_kernel()

    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    after = [reloaded._section_entries(3)[0].get(f"ability{i}") for i in range(1, 22)]
    assert after == [v + 1 if v >= 20 else v for v in before]


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_the_battle_setup_feeds_a_spell_formula(qapp, tmp_path):
    """Pick Squall (with a MAG bonus) and a monster opened in Ifrit in a spell's f(x) popup: the
    caster MAG and target SPR come from them, greyed out, and the result follows."""
    from SolomonRing import battle_setup, formula_specs
    from SolomonRing.formula_popup import FormulaPopup
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    widget.set_monster_provider(lambda: [{"name": "Test monster", "curves": {
        s: [2, 3, 10, 5] for s in ("hp", "str", "vit", "mag", "spr", "spd", "eva")}}])
    magic = widget._section_tabs[2]
    magic.list_widget.setCurrentRow(1)                     # Fire
    field = next(f for f in magic.fields if f.get("formula") == "magic_damage")
    popup = FormulaPopup(widget, magic)
    try:
        popup.show_for(field)
        assert not popup._setup_group.isHidden()
        popup._char_combo.setCurrentIndex(1)               # Squall
        popup._char_level.setValue(30)
        popup._bonus_spins["mag"].setValue(40)
        popup._monster_combo.setCurrentIndex(1)
        popup._monster_level.setValue(25)

        squall = battle_setup.SETUP.character_stats()
        assert squall["name"] == "Squall" and squall["mag"] >= 40
        mag_spin = popup._param_spins["caster_mag"]
        assert mag_spin.value() == squall["mag"] and not mag_spin.isEnabled()
        assert popup._param_spins["target_spr"].value() == battle_setup.monster_stat("spr", [2, 3, 10, 5], 25)
        expected = formula_specs.compute("magic_damage", popup._current_value(), popup._current_entry())
        assert popup._result.text() == expected["result"]
    finally:
        popup.close()
        battle_setup.SETUP.character = battle_setup.SETUP.monster = None


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_blue_magic_popup_has_the_battle_setup_and_the_cronos_formula(qapp, tmp_path):
    """A Blue Magic row's f(x) shows the battle setup (Quistis's stats) and follows the editor's Cronos box: without
    it the popup could only show vanilla's formula, 894 instead of Cronos's ~504 for a player's Aqua Breath."""
    from SolomonRing import formula_specs
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    params = widget._section_tabs[21]
    params.list_widget.setCurrentRow(5 * 4 + 2)            # Aqua Breath, crisis level 3
    field = next(f for f in params.fields if f.get("formula") == "blue_magic_power")
    params._open_formula_popup(field)                      # its f(x) button
    popup = params._formula_popup
    try:
        assert not popup._setup_group.isHidden()
        widget.file_registry.cronos_mode.set_enabled(True)
        out = formula_specs.compute("blue_magic_power", popup._current_value(), popup._current_entry())
        assert "(2×MAG)" in out["symbolic"] and "285" in out["symbolic"]
        assert popup._result.text() == out["result"]
    finally:
        popup.close()
        widget.file_registry.cronos_mode.set_enabled(False)


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_new_treatment_command_round_trip(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: pytest.fail(args[2]))
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))

    data = widget._section_tabs[11]
    data.list_widget.setCurrentRow(2)  # Treatment's effect data
    _add_button(data).click()
    subsections = widget._section_by_id(11).get_subsection_list()
    payload = lambda index: bytes(subsections[index].get_data_list()[-1].get_data_hex())
    assert payload(12) == payload(2)
    assert data._entry_label(12, data._entries[12]) == "12: Command Ability Data"

    commands = widget._section_tabs[1]
    commands.list_widget.setCurrentRow(25)  # Treatment
    _add_button(commands).click()
    assert commands._entries[39].get_text(0) == "Battle Commands 39"
    assert commands._entries[39].get("behaves_like") == 25
    assert commands._entries[39].get("target_info") == commands._entries[25].get("target_info")
    commands._text_widgets[0].setText("Cleanse")
    combo = commands._field_widgets["ability_data_id"][2]
    combo.setCurrentIndex(combo.findData(12))
    commands.commit()

    abilities = widget._section_tabs[13]
    abilities.list_widget.setCurrentRow(18)
    _add_button(abilities).click()
    abilities._text_widgets[0].setText("Cleanse")
    combo = abilities._field_widgets["battle_command_index"][2]
    combo.setCurrentIndex(combo.findData(39))
    abilities.commit()
    widget._section_entries(13)[19].set("ap", 100)
    abilities.load_section(widget._section_by_id(13), widget._section_by_id(13).section_text_linked)
    widget.tabs.setCurrentIndex(widget._tab_index_by_section[3])
    gforces = widget._section_tabs[3]
    gforces.list_widget.setCurrentRow(0)
    combo = gforces._field_widgets["ability21"][2]
    combo.setCurrentIndex(combo.findData(39))
    assert "Cleanse" in combo.currentText()
    assert widget.command_problems() == []
    widget._save_kernel()

    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    subsections = reloaded._section_by_id(11).get_subsection_list()
    assert payload(12) == payload(2)
    assert reloaded._section_entries(1)[39].get("ability_data_id") == 12
    assert reloaded._section_entries(1)[39].get("behaves_like") == 25
    assert reloaded._section_entries(13)[19].get("battle_command_index") == 39
    assert reloaded._section_entries(13)[19].get("ap") == 100
    assert reloaded._section_entries(3)[0].get("ability21") == 39


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_nomsg_display_uses_section_without_changing_game_text(qapp, tmp_path):
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    commands = widget._section_tabs[1]
    commands._text_widgets[0].setText("#nomsg")
    commands.commit()
    entry = commands._entries[0]
    assert commands._entry_label(0, entry) == "0: Battle Commands"
    assert widget._battle_command_names()[0] == "Battle Commands 0"
    assert entry.get_text(0) == "#nomsg"


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_removing_original_commands_and_data_preserves_engine_ids(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    commands = widget._section_tabs[1]
    recover = commands._entries[26].get_text(0)
    assert widget._section_entries(13)[8].get("battle_command_index") == 25
    commands.list_widget.setCurrentRow(commands._visible_indices.index(25))
    assert _remove_button(commands).isEnabled()
    _remove_button(commands).click()
    assert 25 in commands._visible_indices
    assert commands.entry_disabled(25)
    assert not commands._form_host.isEnabled()
    assert _remove_button(commands).text() == "Reactivate command"
    assert widget._ability_entry_count(1) == 39
    assert commands._entries[26].get_text(0) == recover
    assert widget._section_entries(13)[8].get("battle_command_index") == 25
    assert 25 not in {e["value"] for e in widget.registry.resolve("battle_command")["entries"]}
    assert "1 disabled" in widget._entry_budget_status(1)[0]
    assert not commands.can_remove(0)

    data = widget._section_tabs[11]
    data.list_widget.setCurrentRow(data._visible_indices.index(2))
    _remove_button(data).click()
    assert 2 not in data._visible_indices
    assert widget._ability_entry_count(11) == 12
    assert commands._entries[25].get("ability_data_id") == 0xFF
    assert 2 not in {e["value"] for e in widget.registry.resolve("command_ability_ref")["entries"]}
    assert widget.command_problems() == []
    widget._save_kernel()

    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    assert 25 in reloaded._section_tabs[1]._visible_indices
    assert reloaded._section_tabs[1].entry_disabled(25)
    assert 2 not in reloaded._section_tabs[11]._visible_indices
    assert reloaded._section_tabs[1]._entries[26].get_text(0) == recover
    assert reloaded._section_entries(13)[8].get("battle_command_index") == 25


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_original_command_reactivates_and_added_commands_can_be_deleted(qapp, tmp_path, monkeypatch):
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    commands = widget._section_tabs[1]
    _add_button(commands).click()
    commands._text_widgets[0].setText("Treatment2")
    _add_button(commands).click()
    commands.list_widget.setCurrentRow(commands._visible_indices.index(25))
    widget._section_entries(13)[7].set("battle_command_index", 39)
    widget._section_entries(13)[9].set("battle_command_index", 40)
    ref_section = widget._section_by_id(13)
    widget._section_tabs[13].load_section(ref_section, ref_section.section_text_linked)
    before = bytes(commands._entries[25]._payload)
    following = bytes(commands._entries[40]._payload)
    assert _remove_button(commands).text() == "Disable command"
    _remove_button(commands).click()
    assert commands.current_entry_index() == 25
    assert commands.entry_disabled(25)
    assert "(disabled)" in commands.list_widget.currentItem().text()
    assert not commands._text_widgets[0].isEnabled()
    widget.unlock_check.setChecked(True)
    assert not commands._field_widgets["ability_data_id"][2].isEnabled()
    assert commands.apply_group_values({"ability_data_id": 0}, [25]) == 0
    commands._text_widgets[0].setText("must not be saved")
    commands.commit()
    assert commands._entries[25].get_text(0) == "Treatment"
    widget._save_kernel()

    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    commands = reloaded._section_tabs[1]
    commands.list_widget.setCurrentRow(commands._visible_indices.index(25))
    assert commands.entry_disabled(25) and not commands._form_host.isEnabled()
    assert _remove_button(commands).text() == "Reactivate command"
    _remove_button(commands).click()
    assert not commands.entry_disabled(25) and commands._form_host.isEnabled()
    assert _remove_button(commands).text() == "Disable command"
    assert bytes(commands._entries[25]._payload) == before
    assert bytes(commands._entries[40]._payload) == following
    assert reloaded._ability_entry_count(1) == 41
    assert reloaded._section_entries(13)[8].get("battle_command_index") == 25
    assert 25 in {e["value"] for e in reloaded.registry.resolve("battle_command")["entries"]}
    assert not commands._field_widgets["unused_0x07"][2].isEnabled()

    original_rows = [bytes(e._payload) for e in commands._entries[:39]]
    commands.list_widget.setCurrentRow(commands._visible_indices.index(39))
    assert _remove_button(commands).text() == "Delete command"
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    _remove_button(commands).click()
    assert reloaded._ability_entry_count(1) == 40
    assert [bytes(e._payload) for e in commands._entries[:39]] == original_rows
    assert bytes(commands._entries[39]._payload) == following
    assert reloaded._section_entries(13)[7].get("battle_command_index") == 0
    assert reloaded._section_entries(13)[9].get("battle_command_index") == 39
    reloaded._save_kernel()


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_empty_command_ability_section_can_be_saved_and_grown_again(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    abilities = widget._section_tabs[13]
    for _ in range(19):
        abilities.list_widget.setCurrentRow(abilities.list_widget.count() - 1)
        _remove_button(abilities).click()
    assert widget._ability_entry_count(13) == 0
    assert widget._ability_total() == 97
    widget._save_kernel()
    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    assert reloaded._ability_entry_count(13) == 0
    abilities = reloaded._section_tabs[13]
    _add_button(abilities).click()
    assert reloaded._ability_entry_count(13) == 1
    assert abilities._entries[0].get_text(0) == "Command Abilities 20"
    reloaded._save_kernel()


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
@pytest.mark.parametrize("section_id, expected_max", [(12, 127), (16, 126)])
def test_empty_gf_group_keeps_its_start_representable(qapp, tmp_path, section_id, expected_max):
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    for sid in widget._ability_section_ids():
        section = widget._section_by_id(sid)
        keep = 1 if sid == 12 else 0
        while len(section.get_subsection_list()) > keep:
            section.remove_subsection(len(section.get_subsection_list()) - 1)
    target = widget._section_by_id(section_id)
    while widget._ability_total() < 127:
        target.append_blank_subsection()
    assert widget._ability_entry_count(section_id) == expected_max
    assert widget._ability_category_max(section_id) == expected_max
    assert widget._ability_first_id(17) == 127
    assert not widget._ability_pool_status(12)[1]
    assert not widget._ability_pool_status(16)[1]
    assert widget._ability_pool_status(17)[1]
    assert widget._ability_pool_status(18)[1]


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_gf_abilities_can_use_ids_past_127(qapp, tmp_path):
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    for sid in widget._ability_section_ids():
        section = widget._section_by_id(sid)
        keep = 1 if sid == 12 else 0
        while len(section.get_subsection_list()) > keep:
            section.remove_subsection(len(section.get_subsection_list()) - 1)
    gf = widget._section_by_id(17)
    while widget._ability_total() < 255:
        gf.append_blank_subsection()
    assert widget._ability_entry_count(17) == widget._ability_category_max(17) == 254
    assert widget._ability_first_id(18) == 255
    assert not widget._ability_pool_status(17)[1], "the 255-id pool is full"
    assert not widget._ability_pool_status(18)[1]


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_new_command_data_can_be_found_selected_and_saved(qapp, tmp_path, monkeypatch):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: pytest.fail(args[2]))
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    data = widget._section_tabs[11]
    data.list_widget.setCurrentRow(data._visible_indices.index(2))
    _add_button(data).click()

    commands = widget._section_tabs[1]
    commands.list_widget.setCurrentRow(commands._visible_indices.index(24))
    _add_button(commands).click()
    commands._text_widgets[0].setText("Stone")
    combo = commands._field_widgets["ability_data_id"][2]
    index = combo.findData(12)
    assert index >= 0
    assert combo.itemText(index) == "12: Command Ability Data (unused)"
    assert combo.isEnabled()
    # Use the same key navigation as the real picker: None is last, new row12 before it.
    QTest.keyClick(combo, Qt.Key.Key_End)
    QTest.keyClick(combo, Qt.Key.Key_Up)
    assert combo.currentData() == 12
    widget.tabs.setCurrentIndex(widget._tab_index_by_section[11])
    assert widget._section_entries(1)[39].get("ability_data_id") == 12
    assert widget._section_entries(1)[24].get("ability_data_id") == 3
    widget._save_kernel()

    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    commands = reloaded._section_tabs[1]
    commands.list_widget.setCurrentRow(commands._visible_indices.index(39))
    combo = commands._field_widgets["ability_data_id"][2]
    assert combo.currentData() == 12
    assert combo.currentText() == "12: Stone"
    assert reloaded._section_entries(1)[24].get("ability_data_id") == 3


def _battle_command_bytes(kernel_path, command):
    data = pathlib.Path(kernel_path).read_bytes()
    section_offset = int.from_bytes(data[4:8], "little")   # section 1 (battle commands) is the first
    entry = section_offset + 8 * command
    return data[entry + 5], data[entry + 6]                 # menu byte, target byte


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_skip_target_selection_sits_with_instant(qapp, tmp_path):
    """Battle command target bit 0x80 is only read on the Instant (menu bit 0x20) path
    (BattleMenu_ExecuteSelectedCommand), so it is its own checkbox next to Instant, greyed while
    Instant is off, and Target info no longer shows it. Item has the bit (dormant), Stock uses it."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    item, stock = 4, 10
    assert _battle_command_bytes(work, item) == (0x82, 0xD4)
    assert _battle_command_bytes(work, stock) == (0xA0, 0xD4)

    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    commands = widget._section_tabs[1]
    assert 0x80 not in [mask for mask, _cb in commands._field_widgets["target_info"][2]]
    instant = dict(commands._field_widgets["menu_bits"][2])[0x20]
    kind, _field, skip = commands._field_widgets["skip_target_selection"]
    submenu = commands._field_widgets["menu_submenu"][2]
    assert kind == "bool"

    commands.list_widget.setCurrentRow(item)
    assert not instant.isChecked() and skip.isChecked()
    assert not skip.isEnabled() and submenu.isEnabled()
    commands.list_widget.setCurrentRow(stock)
    assert instant.isChecked() and skip.isChecked()
    assert skip.isEnabled() and not submenu.isEnabled()

    # Item made Instant, without auto-pick: only bits 0x20 (menu) and 0x80 (target) change.
    commands.list_widget.setCurrentRow(item)
    instant.setChecked(True)
    assert skip.isEnabled() and not submenu.isEnabled()
    skip.setChecked(False)
    commands.list_widget.setCurrentRow(stock)            # commits Item
    widget._save_kernel()
    assert _battle_command_bytes(work, item) == (0xA2, 0x54)
    assert _battle_command_bytes(work, stock) == (0xA0, 0xD4)


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
@pytest.mark.parametrize("action", ["compress_text", "uncompress_text"])
def test_compress_keeps_a_name_typed_before_it(qapp, tmp_path, action):
    """Rename the "Empty" command ability (W-Item) and its description, then Compress/Uncompress
    straight away: both rebuild the forms from the data, and the typed texts used to come back as
    "Empty" until a save had written the form back."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    tab = widget._section_tabs[13]
    tab.list_widget.setCurrentRow(4)
    assert tab._text_widgets[0].text() == "Empty"
    tab._text_widgets[0].setText("W-Item")
    tab._text_widgets[1].setText("Use two items")
    getattr(widget, action)()
    tab = widget._section_tabs[13]
    tab.list_widget.setCurrentRow(4)
    assert tab._text_widgets[0].text() == "W-Item"
    assert tab._text_widgets[1].text().replace("{", "").replace("}", "") == "Use two items"  # compressed: Us{e }tw{o }items


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_battle_message_texts_stay_uncompressed(qapp, tmp_path):
    """Menu_DrawTextPrims draws a compressed pair byte as a raw glyph (pairs 0xF2+ crash the game at
    0x49DEFB as a battle fades out to its results): the sections marked "text_compressible": false
    (misc battle texts, Devour messages, Angelo descriptions) are left alone by Compress, and a
    save uncompresses them in a file compressed before that."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    marked = sorted(int(k) for k, cfg in widget._section_configs.items()
                    if cfg.get("text_compressible") is False)
    assert marked == [25, 29, 31]

    def texts(tool, data_id):
        by_id = {s.id: s for s in tool.kernel_manager.section_list if s is not None}
        return [t.get_str() for t in by_id[tool._text_link[data_id]].get_text_list()]

    vanilla = {data_id: texts(widget, data_id) for data_id in (25, 29, 31)}
    widget.uncompress_text()
    assert not any("{" in t for t in texts(widget, 1))
    widget.compress_text()
    for data_id in (25, 29, 31):
        assert texts(widget, data_id) == vanilla[data_id], f"section {data_id} was compressed"
    assert any("{" in t for t in texts(widget, 1)), "the other sections still compress"

    # A kernel.bin compressed by an older SolomonRing: saving gives the battle texts back plain.
    by_id = {s.id: s for s in widget.kernel_manager.section_list if s is not None}
    for text in by_id[widget._text_link[31]].get_text_list():
        text.compress_str(3)
    assert any("{" in t for t in texts(widget, 31))
    widget._save_kernel()
    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    assert texts(reloaded, 31) == vanilla[31]


def test_the_effect_list_names_the_free_slots_and_cronos_effects(game_data):
    """An animation (effect) list holds the game's effects, then the effect table's free slots up to 400 - where a mod's
    new effects go - named "Free slot N"; with the Cronos box, Cronos's own effects by name (attack_animation_cronos.json)."""
    registry = LookupRegistry(game_data, GAME_DATA_FOLDER)
    names = {e["value"]: e["name"] for e in registry.resolve("attack_animation")["entries"]}
    assert set(range(346, 401)) <= set(names) and names[360] == "Free slot 360" and names[224] == "Free slot 224"
    assert names[1] == "Cure" and max(names) == 400
    registry.set_cronos_effects(True)
    cronos = {e["value"]: e["name"] for e in registry.resolve("attack_animation")["entries"]}
    assert cronos[360] == "Smoke Grenade (Cronos)" and cronos[349] == "Bio (Cronos)" and cronos[1] == "Cure"
    assert cronos[352] == "Free slot 352"     # (no Cronos effect there)
    registry.set_cronos_effects(False)
    assert {e["value"]: e["name"] for e in registry.resolve("attack_animation")["entries"]} == names


def test_the_cronos_box_names_cronos_attack_type_30(game_data):
    """Attack type 30 (0x1E: no case in the game's dispatcher) is Cronos's MissingHpPower magic attack while the
    Cronos box is ticked; the other types keep their names."""
    registry = LookupRegistry(game_data, GAME_DATA_FOLDER)
    names = {e["value"]: e["name"] for e in registry.resolve("attack_type")["entries"]}
    assert names[30] == names[31] == "No handler (does nothing)"
    registry.set_cronos_effects(True)
    cronos = {e["value"]: e["name"] for e in registry.resolve("attack_type")["entries"]}
    assert cronos[30] == "Magic Attack, power + missing HP bonus (Cronos)"
    assert {k: v for k, v in cronos.items() if k not in (30, 37, 38)} == {k: v for k, v in names.items() if k != 30}
    registry.set_cronos_effects(False)
    assert {e["value"]: e["name"] for e in registry.resolve("attack_type")["entries"]} == names
    assert describe_attack_behaviour(30, 1).headline == "No damage routine"
    cronos_magic = describe_attack_behaviour(30, 1, cronos=True)
    assert cronos_magic.headline.startswith("Magic damage (MAG / SPR), power + up to 18")
    assert (cronos_magic.protect, cronos_magic.shell) == ("no effect", "halves damage")


def test_the_cronos_box_adds_cronos_attack_type_37(game_data):
    """Attack type 37 (past the game's last one, 36) is Cronos's AttackTypes.dll Physical Item: in the attack type
    list only while the Cronos box is ticked, after the game's types, described as physical (Protect halves)."""
    registry = LookupRegistry(game_data, GAME_DATA_FOLDER)
    vanilla = [(e["value"], e["name"]) for e in registry.resolve("attack_type")["entries"]]
    assert 37 not in dict(vanilla) and max(dict(vanilla)) == 36
    registry.set_cronos_effects(True)
    cronos = [(e["value"], e["name"]) for e in registry.resolve("attack_type")["entries"]]
    assert cronos[-2:] == [(37, "Physical Item (Cronos)"), (38, "% Max HP Damage (Cronos)")]
    assert [value for value, _ in cronos] == [value for value, _ in vanilla] + [37, 38]
    registry.set_cronos_effects(False)
    assert [(e["value"], e["name"]) for e in registry.resolve("attack_type")["entries"]] == vanilla
    assert describe_attack_behaviour(37, 2).headline == "Unknown damage / effect routine"
    physical_item = describe_attack_behaviour(37, 2, cronos=True)
    assert physical_item.headline.startswith("Physical Item damage (Cronos")
    assert (physical_item.protect, physical_item.shell) == ("halves damage", "no effect")
    # 38, % Max HP Damage: Diablos's protections (type 20) - Shell halves it only in the magical category
    assert describe_attack_behaviour(38, 1).headline == "Unknown damage / effect routine"
    for category in (0, 1, 2):
        percent, diablos = (describe_attack_behaviour(t, category, cronos=True) for t in (38, 20))
        assert percent.headline.startswith("% max HP damage (Cronos")
        assert (percent.protect, percent.shell) == (diablos.protect, diablos.shell)


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_the_cronos_box_renames_attack_type_30_in_the_panel(qapp, tmp_path):
    """Ticking the Cronos box renames type 30 in a spell's attack type list, keeps the value shown, updates the
    attack behaviour panel and the formula previews; unticking puts vanilla back."""
    from SolomonRing import formula_specs
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    widget.file_registry.cronos_mode.set_enabled(False)
    tab = widget._section_tabs[2]
    panel = tab._attack_behaviour_panel
    combo = panel.calculation
    combo.setCurrentIndex(combo.findData(30))
    assert panel.headline.text() == "No damage routine"
    width = combo.maximumWidth()
    widget.file_registry.cronos_mode.set_enabled(True)
    assert combo.itemText(combo.findData(30)) == "Magic Attack, power + missing HP bonus (Cronos)"
    assert combo.currentData() == 30 and combo.maximumWidth() == width       # the panel's combo still stretches
    assert panel.headline.text().startswith("Magic damage (MAG / SPR), power + up to 18")
    assert formula_specs.CRONOS_ATTACK_TYPES
    widget.file_registry.cronos_mode.set_enabled(False)
    assert combo.itemText(combo.findData(30)) == "No handler (does nothing)" and panel.headline.text() == "No damage routine"
    assert not formula_specs.CRONOS_ATTACK_TYPES


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_the_cronos_box_renames_the_effect_lists(qapp, tmp_path):
    """Ticking SolomonRing's Cronos box renames the Cronos effects in every built effect list (a spell's animation
    here) and keeps the value shown; a tool opened with the box ticked names them at once."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    combo = widget._section_tabs[2]._field_widgets["magic_id"][2]
    shown = combo.currentData()
    assert combo.itemText(combo.findData(360)) == "Free slot 360"
    widget.file_registry.cronos_mode.set_enabled(True)
    assert combo.itemText(combo.findData(360)) == "Smoke Grenade (Cronos)" and combo.currentData() == shown
    again = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER,
                              file_registry=widget.file_registry)
    assert again.registry.cronos_effects


def _select_entry_named(tab, name):
    index = next(i for i, entry in enumerate(tab._entries) if entry.get_text(0).strip() == name)
    tab.list_widget.setCurrentRow(tab._visible_indices.index(index))
    return index


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
@pytest.mark.parametrize("section_id, field_name, entry_name, vanilla_label", [
    (2, "unknown_0x0f", "Life", "Unused (padding)"),
    (8, "padding_0x0c", "Phoenix Down", "Padding"),
])
def test_the_cronos_box_makes_the_padding_a_revive_percent(qapp, tmp_path, section_id, field_name, entry_name,
                                                           vanilla_label):
    """Cronos's RevivePercent.dll reads magic byte 0x0F and battle item byte 0x0C as the HP % a revive gives back.
    With the Cronos box, that padding is an editable "Revive HP %" field (0-100); without it, the greyed vanilla
    padding again. The value typed is saved in that byte."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    widget.file_registry.cronos_mode.set_enabled(False)
    tab = widget._section_tabs[section_id]
    index = _select_entry_named(tab, entry_name)
    spin = tab._field_widgets[field_name][2]
    label = next(lbl for field, lbl, _outer in tab._cronos_fields if field["name"] == field_name)
    assert label.text() == vanilla_label and not spin.isEnabled() and spin.maximum() == 255
    assert spin.value() == 0                                   # vanilla: 0 everywhere

    widget.file_registry.cronos_mode.set_enabled(True)
    assert label.text() == "Revive HP %" and spin.isEnabled() and not spin.isReadOnly()
    assert spin.maximum() == 100 and "range 0–100" in label.toolTip() and "RevivePercent" in label.toolTip()
    spin.setValue(35)
    widget._save_kernel()

    widget.file_registry.cronos_mode.set_enabled(False)                     # back to the vanilla look, value kept
    assert label.text() == vanilla_label and not spin.isEnabled() and spin.value() == 35
    widget.unlock_check.setChecked(True)                      # "Unlock" still opens it without Cronos
    assert spin.isEnabled()
    widget.unlock_check.setChecked(False)
    assert not spin.isEnabled()

    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    assert reloaded._section_tabs[section_id]._entries[index].get(field_name) == 35
    data, _ = _snapshot(reloaded.game_data, work)
    original, _ = _snapshot(reloaded.game_data, KERNEL)
    changed = [section for section in data if data[section] != original[section]]
    assert changed == [section_id]                            # nothing else moved


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_the_cronos_box_makes_the_padding_a_repeat_hit_loss(qapp, tmp_path):
    """Cronos's RepeatHitDamage.dll reads magic byte 0x3A as what a spell loses each time it hits the same target again.
    With the Cronos box it is an editable field (0-255); without it, the greyed vanilla padding. The value typed is saved
    in that byte, and only there: 0x3B, the other half of the padding, stays 0."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    widget.file_registry.cronos_mode.set_enabled(False)
    tab = widget._section_tabs[2]
    index = _select_entry_named(tab, "Fire")
    spin = tab._field_widgets["unknown_0x3a"][2]
    label = next(lbl for field, lbl, _outer in tab._cronos_fields if field["name"] == "unknown_0x3a")
    assert label.text() == "Unused (padding)" and not spin.isEnabled() and spin.value() == 0
    widget.file_registry.cronos_mode.set_enabled(True)
    assert label.text() == "Damage lost on repeat hits" and spin.isEnabled() and spin.maximum() == 255
    assert "RepeatHitDamage" in label.toolTip()
    spin.setValue(110)
    widget._save_kernel()

    saved = work.read_bytes()
    entry = int.from_bytes(saved[8:12], "little") + index * 60  # the header's 2nd section: the spells, 60 bytes each
    assert saved[entry + 0x3A] == 110 and saved[entry + 0x3B] == 0
    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    data, _ = _snapshot(reloaded.game_data, work)
    original, _ = _snapshot(reloaded.game_data, KERNEL)
    assert [section for section in data if data[section] != original[section]] == [2]     # nothing else moved


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_added_enemy_attack_copies_the_selected_one(qapp, tmp_path):
    """FFNx's AddMoreEnemyAttack reads enemy attacks past the original 384. "+ Add entry" on
    Enemy Attacks appends id 384 as a copy of the selected attack (its own name aside), keeps
    it across save + reload, and only the added attacks can be removed. Adding or removing one
    is an unsaved edit, so closing the tool asks to save it."""
    from Common.dirtytracking import DirtyState
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.dirty_state = DirtyState(widget)
    widget.load_file(str(work))
    assert not widget.dirty_state.dirty
    attacks = widget._section_tabs[4]
    section = next(s for s in widget.kernel_manager.section_list if s and s.id == 4)
    add = next(b for b in attacks.findChildren(QPushButton) if "Add entry" in b.text())
    remove = next(b for b in attacks.findChildren(QPushButton) if "Remove entry" in b.text())
    magma_breath = bytes(section.get_subsection_list()[120].get_data_list()[-1].get_data_hex())

    assert len(section.get_subsection_list()) == 384
    attacks.list_widget.setCurrentRow(attacks._visible_indices.index(120))
    assert not remove.isEnabled(), "an original enemy attack must not be removable"
    add.click()
    assert widget.dirty_state.dirty, "adding an enemy attack must count as an unsaved edit"
    assert len(section.get_subsection_list()) == 385
    assert bytes(section.get_subsection_list()[384].get_data_list()[-1].get_data_hex()) == magma_breath
    assert attacks._visible_indices[-1] == 384 and remove.isEnabled()

    attacks._text_widgets[0].setText("Silent Heal")
    widget._save_kernel()
    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    tab = reloaded._section_tabs[4]
    assert tab._visible_indices[-1] == 384
    assert tab._entries[384].get_text(0) == "Silent Heal"
    assert tab._entries[120].get_text(0) == "Magma Breath"

    reloaded.dirty_state = DirtyState(reloaded)
    reloaded.load_file(str(work))
    tab = reloaded._section_tabs[4]
    tab.list_widget.setCurrentRow(tab._visible_indices.index(384))
    next(b for b in tab.findChildren(QPushButton) if "Remove entry" in b.text()).click()
    assert len(tab._entries) == 384
    assert reloaded.dirty_state.dirty, "removing an enemy attack must count as an unsaved edit"



@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_enemy_attack_camera_splits_into_set_slot_and_bits(qapp, tmp_path):
    """The enemy attack Camera byte shows as Set (bits 4-6), Slot (bits 0-2), bit 0x08 and the
    force bit 0x80, 0xFF being 'no opening shot'. Every byte value survives load + store, and
    0x08 (the shot and camera variable 0 of a monster's Magic) is saved from Set 0 / Slot 0 /
    bit 0x08."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    attacks = widget._section_tabs[4]
    _kind, _field, box = attacks._field_widgets["camera_change"]
    row = attacks.list_widget.currentRow()
    entry = attacks._entries[attacks._visible_indices[row]]

    for value in range(256):
        entry.set("camera_change", value)
        attacks._load_entry(row)
        attacks._save_entry(row)
        assert entry.get("camera_change") == value

    entry.set("camera_change", 0xFF)
    attacks._load_entry(row)
    assert box._cam_var0.text() == "Camera var 0: -1 (no shot)"

    entry.set("camera_change", 0x9D)
    attacks._load_entry(row)
    assert (box._cam_set.value(), box._cam_slot.value()) == (1, 5)
    assert box._cam_bit3.isChecked() and box._cam_force.isChecked()
    # Read-only Camera var 0: the byte without bit 0x80 (0x1D = 29), always set when forced.
    assert box._cam_var0.text() == "Camera var 0: 29"

    box._cam_force.setChecked(False)
    box._cam_set.setValue(0)
    box._cam_slot.setValue(0)
    assert box._cam_var0.text() == "Camera var 0: 8 when the shot plays, -1 when it does not"
    attacks._save_entry(row)
    widget._save_kernel()

    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    tab = reloaded._section_tabs[4]
    assert tab._entries[tab._visible_indices[row]].get("camera_change") == 0x08


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_cronos_eva_halves_of_hp_c4(qapp, tmp_path):
    """Cronos box ticked: the character's HP c4 byte (never read by the game) is two 4-bit values, EvaFormula.dll's
    Eva base (low) and scaling (high), and HP c4 hides; unticked, HP c4 shows the whole byte. Edits survive
    the switch and a save."""
    work = tmp_path / "kernel.bin"
    work.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(work))
    tab = widget._section_tabs[7]
    tab.set_cronos(False)
    tab.list_widget.setCurrentRow(2)   # Irvine
    assert tab._shown_for("hp_4", 2) and not tab._shown_for("eva_base", 2)
    assert all(box.isHidden() for box in tab._cronos_only_boxes)

    tab.set_cronos(True)
    assert not tab._shown_for("hp_4", 2) and tab._shown_for("eva_base", 2) and tab._shown_for("eva_scaling", 2)
    assert not any(box.isHidden() for box in tab._cronos_only_boxes)
    base, scaling = tab._field_widgets["eva_base"][2], tab._field_widgets["eva_scaling"][2]
    assert (base.maximum(), scaling.maximum()) == (15, 15)
    base.setValue(5)
    scaling.setValue(3)
    tab.set_cronos(False)              # saved from the Cronos fields, then shown as the whole byte
    assert tab._field_widgets["hp_4"][2].value() == 0x35
    tab.set_cronos(True)
    assert (base.value(), scaling.value()) == (5, 3)
    scaling.setValue(15)
    widget._save_kernel()

    reloaded = SolomonRingWidget(icon_path="Resources", game_data_folder=GAME_DATA_FOLDER)
    reloaded.load_file(str(work))
    entry = reloaded._section_tabs[7]._entries[2]
    assert entry.get("hp_4") == 0xF5
    assert (entry.get("eva_base"), entry.get("eva_scaling")) == (5, 0xF0)   # KernelEntry: raw masked bits
    assert entry.get("hp_3") == widget._section_tabs[7]._entries[2].get("hp_3")


DUEL_SECTION = 23


def _duel_words(path, move):
    """The 5 button words of a Duel move, read straight from the file."""
    data = pathlib.Path(path).read_bytes()
    section = int.from_bytes(data[0x5C:0x60], "little")
    start = section + 32 * move + 16
    return [int.from_bytes(data[start + 2 * i:start + 2 * i + 2], "little") for i in range(5)]


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_duel_buttons_leave_no_hidden_bits(qapp, tmp_path):
    """The bits outside the button mask come from the old word: an empty slot (0xFFFF) given a button kept 0x0F00
    (0x800 = "two buttons", a stray double arrow in the status menu), and a button set to None became 0xF0FF, which
    is not an empty slot for the game (Cronos, 2026-12-17)."""
    kernel = tmp_path / "kernel.bin"
    kernel.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(kernel))
    tab = widget._section_tabs[DUEL_SECTION]

    def edit(move, **values):
        tab.list_widget.setCurrentRow(move)
        for name, value in values.items():
            kind, _, field_widget = tab._field_widgets[name]
            if kind == "bool":
                field_widget.setChecked(value)
            else:
                field_widget.first.setCurrentIndex(field_widget.first.findData(value))
        widget._save_kernel()
        return _duel_words(kernel, move)

    none = 0xF0FF   # "None (unused slot)" in the list
    assert edit(0, button_3=0x10) == [0x20, 0x40, 0x10, 0xFFFF, 0xFFFF]
    assert edit(0, button_2=none, button_3=none) == [0x20, 0xFFFF, 0xFFFF, 0xFFFF, 0xFFFF]
    # Button 1 shares its word with "Ends the Duel".
    assert edit(6) == [0x4100, 0x4000, 0x4000, 0x4000, 0x20]
    assert edit(6, button_1=0x1000)[0] == 0x1100
    assert edit(6, duel_is_finisher=False)[0] == 0x1000
    assert edit(6, duel_is_finisher=True)[0] == 0x1100
    assert edit(6, button_1=none)[0] == 0xFFFF


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_duel_double_button(qapp, tmp_path):
    """The "Double button" box opens a second column of buttons: two buttons pressed together are one input."""
    kernel = tmp_path / "kernel.bin"
    kernel.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(kernel))
    tab = widget._section_tabs[DUEL_SECTION]
    panel = tab.findChild(DuelButtonsPanel)
    first, second = panel.editors[0], panel.editors[1]
    l2, r2, l1, circle, down, left, none = 0x1, 0x2, 0x4, 0x20, 0x4000, 0x8000, 0xF0FF

    def pick(combo, button):
        combo.setCurrentIndex(combo.findData(button))

    def offered(editor):
        model = editor.second.model()
        return {editor.second.itemData(i) for i in range(model.rowCount()) if model.item(i).isEnabled()}

    tab.list_widget.setCurrentRow(0)                       # Punch Rush: Circle, Cross
    assert not panel.double.isChecked() and not any(e.second.isEnabled() for e in panel.editors)
    panel.double.click()
    # Only next to an input that exists.
    assert [e.second.isEnabled() for e in panel.editors] == [True, True, False, False, False]
    pick(first.second, l1)
    widget._save_kernel()
    assert _duel_words(kernel, 0) == [0x0824, 0x40, 0xFFFF, 0xFFFF, 0xFFFF]
    # The lists name the PlayStation button, with its icon.
    assert first.first.currentText() == 'Circle' and not first.first.itemIcon(first.first.currentIndex()).isNull()
    # The controller lights the buttons of the line under the mouse, or with the item browsed in an open list.
    from PyQt6.QtCore import QEvent
    from PyQt6.QtWidgets import QApplication
    assert panel.pad._lit == 0
    QApplication.sendEvent(first.second, QEvent(QEvent.Type.Enter))
    assert panel.pad._lit == circle | l1                        # both buttons of the line
    QApplication.sendEvent(first.second, QEvent(QEvent.Type.Leave))
    assert panel.pad._lit == 0
    second.first.showPopup()
    second.first.highlighted.emit(second.first.findData(down))
    assert panel.pad._lit == down
    second.first.hidePopup()                                  # closed, the mouse elsewhere: nothing lit
    assert panel.pad._lit == 0

    # Loading: the box follows the move shown, both columns hold the pair.
    tab.list_widget.setCurrentRow(1)
    assert not panel.double.isChecked()
    tab.list_widget.setCurrentRow(0)
    assert panel.double.isChecked()
    assert (first.first.currentData(), first.second.currentData()) == (l1, circle)
    assert second.second.currentData() == none

    # What a player cannot do is not offered, and goes when the first button changes to it.
    assert l1 not in offered(first)
    pick(first.first, down)
    assert down not in offered(first) and left in offered(first)  # two directions (a diagonal) are allowed
    pick(first.first, l2)
    assert r2 in offered(first) and down in offered(first)        # L2 + R2 is allowed
    pick(first.second, down)
    pick(first.first, left)
    assert first.second.currentData() == down                     # Left + Down stays
    pick(first.first, down)
    assert first.second.currentData() == none

    # Unticked: single buttons again, and the bit that says "two buttons" goes.
    pick(first.first, circle)
    pick(first.second, l1)
    panel.double.click()
    widget._save_kernel()
    assert _duel_words(kernel, 0)[0] == 0x20


def test_duel_order_bit_read():
    entry = _duel_entry(0x0C90)
    assert entry.get("button_2") == 0x0490          # the order bit comes with the buttons


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_duel_pair_order_with_cronos(qapp, tmp_path):
    """With the Cronos box, a pair keeps the order picked (bit 0x400: the higher one first); without it, the
    pair shows in the game's order and the bit stays as it was."""
    kernel = tmp_path / "kernel.bin"
    kernel.write_bytes(KERNEL.read_bytes())
    widget = SolomonRingWidget(game_data_folder=GAME_DATA_FOLDER)
    widget.load_file(str(kernel))
    tab = widget._section_tabs[DUEL_SECTION]
    panel = tab.findChild(DuelButtonsPanel)
    editor = panel.editors[0]
    triangle, square = 0x10, 0x80
    tab.set_cronos(True)
    tab.list_widget.setCurrentRow(0)
    panel.double.click()
    editor.first.setCurrentIndex(editor.first.findData(square))
    editor.second.setCurrentIndex(editor.second.findData(triangle))
    widget._save_kernel()
    assert _duel_words(kernel, 0)[0] == 0x0C90                       # Square + Triangle: order bit
    tab.list_widget.setCurrentRow(1)
    tab.list_widget.setCurrentRow(0)
    assert (editor.first.currentData(), editor.second.currentData()) == (square, triangle)
    tab.set_cronos(False)                                             # the game's order, the same word
    assert (editor.first.currentData(), editor.second.currentData()) == (triangle, square)
    widget._save_kernel()
    assert _duel_words(kernel, 0)[0] == 0x0C90
    tab.set_cronos(True)
    assert (editor.first.currentData(), editor.second.currentData()) == (square, triangle)
    editor.first.setCurrentIndex(editor.first.findData(triangle))     # Triangle + Square: no bit
    editor.second.setCurrentIndex(editor.second.findData(square))
    widget._save_kernel()
    assert _duel_words(kernel, 0)[0] == 0x0890


def _duel_entry(word):
    """A Duel move whose 5 button words all hold `word` (no kernel.bin needed)."""
    cfg_path = pathlib.Path(GAME_DATA_FOLDER) / "Resources" / "json" / "kernel_section_fields.json"
    fields = json.loads(cfg_path.read_text(encoding="utf-8"))[str(DUEL_SECTION)]["fields"]
    entry = object.__new__(KernelEntry)
    entry._fields = {f["name"]: f for f in fields}
    entry._payload, entry._payload_start = bytearray(word.to_bytes(2, "little") * 16), 0
    return entry


@pytest.mark.parametrize("word, name, value, expected", [
    (0x0F10, "button_3", 0x10, 0x0010),     # a word left by the old editor is cleaned by the next save
    (0xF0FF, "button_3", 0xF0FF, 0xFFFF),
    (0x0824, "button_3", 0x24, 0x0824),     # two buttons keep the bit that says so
    (0x0024, "button_3", 0x24, 0x0824),
    (0x0924, "button_1", 0x20, 0x0120),
    (0x0024, "button_3", 0x0424, 0x0C24),   # two buttons, the higher one first (Cronos): the order bit stays
    (0x0024, "button_3", 0x0420, 0x0020),   # ... and goes with one button
    (0x0C24, "button_3", 0x24, 0x0824),     # a pair given without it loses it
    (0x0D24, "button_1", 0x0424, 0x0D24),   # next to the finisher flag
    (0xFFFF, "duel_is_finisher", 0x100, 0xFFFF),
    (0xFFFF, "duel_is_finisher", 0, 0xFFFF),
])
def test_duel_button_word(word, name, value, expected):
    entry = _duel_entry(word)
    entry.set(name, value)
    offset = entry._fields[name]["offset"]
    assert int.from_bytes(entry._payload[offset:offset + 2], "little") == expected


def test_an_empty_duel_slot_has_no_flag():
    """Every bit is set in 0xFFFF, "Ends the Duel" included: the empty slot must not show it ticked."""
    entry = _duel_entry(0xFFFF)
    assert entry.get("button_1") == 0xF0FF
    assert entry.get("duel_is_finisher") == 0
