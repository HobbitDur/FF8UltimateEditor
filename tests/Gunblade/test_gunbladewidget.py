"""The Gunblade tool on copies of the vanilla files: versions listed, a window moved and saved, read back."""
import pathlib
import shutil

import pytest
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from FF8GameData.dat import exeanimset
from FF8GameData.dat.gunbladetrigger import CRITICAL_UNITS, UNITS_PER_FRAME
from Gunblade.gunbladewidget import COL_CRITICAL, COL_MOVED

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


@pytest.fixture(scope="module")
def game_data():
    """Read once: the tool only reads it."""
    from FF8GameData.gamedata import GameData
    data = GameData(str(ROOT / "FF8GameData"))
    data.load_all()
    return data


@pytest.fixture
def widget(tmp_path, answers, game_data):
    from Common.fileregistry import FileRegistry
    from Gunblade.gunbladewidget import GunbladeWidget
    QApplication.instance() or QApplication([])
    for name in ("d0c000.dat", "d0w000.dat", "d0w001.dat"):
        shutil.copy(BATTLE / name, tmp_path / name)
    tool = GunbladeWidget(game_data_folder=str(ROOT / "FF8GameData"), file_registry=FileRegistry())
    tool._game_data = game_data
    tool.source.exe_binding.open_path(str(EXE))
    tool.body_binding.open_path(str(tmp_path / "d0c000.dat"))
    assert tool.open_weapon_paths([str(tmp_path / "d0w000.dat")]) == 2   # its folder's other weapon too
    yield tool
    tool.deleteLater()


def select(tool, key):
    keys = [tool.version_selector.itemData(row) for row in range(tool.version_selector.count())]
    tool.version_selector.setCurrentIndex(keys.index(key))


def test_versions_and_hits_are_listed(widget):
    keys = [widget.version_selector.itemData(row) for row in range(widget.version_selector.count())]
    assert "attack" in keys and 160 in keys and 343 in keys
    select(widget, 333)
    assert widget.table.rowCount() == 8
    moved = widget.table.cellWidget(0, COL_MOVED)
    assert (moved.value(), moved.text()) == (0, "0")      # where the file has it
    assert "closes on frame 2 of its animation" in widget.table.item(0, COL_CRITICAL).toolTip()


def test_one_import_line_opens_every_weapon(widget, tmp_path):
    entries = widget.import_entries()
    assert [label for label, _open in entries] == ["Squall's gunblades (d0w000-d0w006.dat)"]
    assert [binding.current_path for binding in widget.weapon_bindings[:2]] == [
        str(tmp_path / "d0w000.dat"), str(tmp_path / "d0w001.dat")]
    assert not widget.weapon_bindings[2].current_path    # not in the folder: not opened


def test_renzokuken_window_saved_as_animset(widget, tmp_path, monkeypatch, answers):
    exe_before = EXE.read_bytes()
    select(widget, 160)
    assert widget.move_window(0, UNITS_PER_FRAME)         # needs a timing animation: added without asking
    assert not answers
    assert widget.has_unsaved_changes()
    target = tmp_path / "effect_160.animset"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *args, **kwargs: (str(target), "")))
    assert widget.save_files() is not False
    assert not widget.has_unsaved_changes()
    assert EXE.read_bytes() == exe_before                 # the exe is never written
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


def test_r1_presses_fill_the_result_column(widget):
    from Gunblade.gunbladewidget import COL_R1
    select(widget, 160)
    hits = widget.timing.hits
    widget._cursor = hits[0].close - 5          # paused: R1 reads the cursor
    widget.press_r1()
    widget._cursor = hits[1].open + 3           # too early for hit 2
    widget.press_r1()
    assert widget.table.item(0, COL_R1).text() == "Critical: 1500"
    assert widget.table.item(1, COL_R1).text() == "Too early: 1000"
    assert widget.table.item(2, COL_R1).text() == "No press: 1000"
    assert [outcome for _clock, outcome in widget.timeline.presses] == ["critical", "early"]
    widget.battle.clear_presses()
    assert widget.table.item(0, COL_R1).text() == "No press: 1000"


def test_complementary_lines_offer_the_encounter_files(widget):
    labels = [label for label, _open in widget.complementary_entries()]
    assert {"scene.out", "icon.sp1", "Encounter monsters (c0mNNN.dat)", "d0c000.dat"} <= set(labels)


def test_sound_cues_of_the_attack_and_the_renzokuken(widget):
    from Gunblade.gunbladesound import SoundCue
    select(widget, "attack")
    assert [(cue.clock, cue.archive_id) for cue in widget._sound_cues] == [(88, 4), (100, 158)]
    select(widget, 160)
    assert [(cue.clock, cue.archive_id) for cue in widget._sound_cues] == [(4, 989)]   # starts with the action
    assert isinstance(widget._sound_cues[0], SoundCue)


def test_hit_effects_start_at_the_cuts_and_the_attack_s_b4(widget):
    select(widget, 160)
    assert widget.battle.hit_effects == [(hit.cut[0], hit.index) for hit in widget.timing.hits]
    select(widget, "attack")
    hit = widget.timing.hits[0]
    assert widget.battle.hit_effects == [(hit.apply, 0)]        # B4 0C runs on the frame of the damage
    assert widget.battle.hit_effect_at(hit.apply + 4) == [(4, 0)]


def test_a_window_moved_keeps_the_attack_s_length(widget):
    select(widget, "attack")
    frames = len(widget.timing.bake.frame_list)
    span = widget.timeline._span
    assert widget.move_window(0, 4)                               # vanilla has a frame to spare
    assert len(widget.timing.bake.frame_list) == frames and widget.timeline._span == span
    assert widget.move_window(0, 4)                               # now the pause must grow
    assert len(widget.timing.bake.frame_list) == frames + 1
    assert widget.move_window(0, -8)                              # back: the file's pause again
    assert len(widget.timing.bake.frame_list) == frames
    assert widget.timing.hits[0].damage_sites[0].value == 5


def test_swings_lead_into_their_hit_and_ignore_edits(widget):
    """The end of a hit's animation is the swing into the NEXT hit: no swing starts after its window closes
    (but 340 and 341's 7th, whose window closes before their animation)."""
    for key in [widget.version_selector.itemData(row) for row in range(widget.version_selector.count())]:
        select(widget, key)
        swings = widget._swings()
        assert any(swings), key
        for hit, swing in zip(widget.timing.hits, swings):
            if swing is not None and (key, hit.index) not in ((340, 6), (341, 6)):
                assert swing[0] <= hit.close, (key, hit.index)
    select(widget, 160)
    before = widget._swings()
    assert widget.move_window(0, 2 * UNITS_PER_FRAME)
    assert widget._swings() == before


def test_window_stops_where_its_damage_cannot_follow(widget, answers):
    select(widget, 160)
    kept = [(hit.anim_id, hit.apply) for hit in widget.timing.hits[1:]]
    assert widget.move_window(0, 4 * UNITS_PER_FRAME)
    hit = widget.timing.hits[0]
    assert (hit.anim_id, hit.damage_sites[0].value) == (3, 8) and hit.apply > hit.close
    close = hit.close
    assert not widget.move_window(0, UNITS_PER_FRAME)           # animation 3 ends: refused, nothing changed
    assert "Untick Follow" in widget.message_label.text() and widget.timing.hits[0].close == close
    assert not answers                                          # said under the table, no box to close
    assert [(hit.anim_id, hit.apply) for hit in widget.timing.hits[1:]] == kept
    widget._on_follow_toggled(0, False)
    assert widget.move_window(0, UNITS_PER_FRAME)               # the window alone
    assert widget.timing.hits[0].damage_sites[0].value == 8


def test_revert_keeps_the_gunblade_and_ticks_follow_again(widget, tmp_path):
    select(widget, "attack")
    widget.weapon_selector.setCurrentIndex(0)
    before = widget.timing.hits[0].close, widget.timing.hits[0].damage_sites[0].value
    widget.set_damage(0, before[1] + 1)
    assert widget.move_window(0, UNITS_PER_FRAME) and widget._weapon_modified == {0, 1}
    widget._cursor = 20
    widget._revert()
    assert widget._current_weapon_index() == 0 and widget._cursor == 20
    assert not widget.has_unsaved_changes() and not widget._follow
    assert (widget.timing.hits[0].close, widget.timing.hits[0].damage_sites[0].value) == before


def places(widget):
    return [hit.close for hit in widget.timing.hits], [
        [site.value for site in hit.damage_sites] for hit in widget.timing.hits]


def test_undo_goes_back_step_by_step_to_the_file(widget):
    """Across two actions: each step comes back, the action it was made in is shown, and nothing is left to save."""
    select(widget, 160)
    file_160 = places(widget)
    assert widget.move_window(0, 2 * UNITS_PER_FRAME)
    one = places(widget)
    widget.set_damage(1, 7)
    two = places(widget)
    select(widget, "attack")
    attack = places(widget)
    assert widget.move_window(0, UNITS_PER_FRAME) and widget.has_unsaved_changes()
    assert widget.undo() and places(widget) == attack and not widget._weapon_modified
    assert widget.undo() and widget._version.key == 160 and places(widget) == one
    assert widget.undo() and places(widget) == file_160
    assert not widget.has_unsaved_changes() and not widget.undo_button.isEnabled()
    assert not widget.undo()
    assert widget.redo() and widget.redo() and places(widget) == two and widget._follow == {(160, 1): False}
    assert widget.move_window(2, UNITS_PER_FRAME) and not widget.redo_button.isEnabled()   # a new change: no redo


def test_undo_takes_the_timing_animation_back(widget):
    select(widget, 160)
    _info, entry, _problem = widget._set_entry()
    count = len(entry.document.body.animations)
    assert widget.move_window(0, UNITS_PER_FRAME)
    assert len(entry.document.body.animations) == count + 1
    widget.undo()
    assert len(entry.document.body.animations) == count and not widget.has_unsaved_changes()
    widget.redo()
    assert len(entry.document.body.animations) == count + 1 and widget.has_unsaved_changes()


def test_back_to_file_can_be_undone(widget):
    select(widget, 160)
    before = places(widget)
    widget.move_window(0, 2 * UNITS_PER_FRAME)
    moved = places(widget)
    widget._revert()
    assert places(widget) == before and not widget.has_unsaved_changes()
    widget.undo()
    assert places(widget) == moved and widget.has_unsaved_changes()


def test_a_saved_set_is_the_new_file_state(widget, tmp_path, monkeypatch):
    select(widget, 160)
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *args, **kwargs: (str(tmp_path / "effect_160.animset"), "")))
    widget.move_window(0, 2 * UNITS_PER_FRAME)
    saved = places(widget)
    assert widget.save_files() and widget.table.cellWidget(0, COL_MOVED).value() == 0
    widget.move_window(1, UNITS_PER_FRAME)
    widget._revert()
    assert places(widget) == saved and not widget.has_unsaved_changes()
    widget.undo(), widget.undo()                                 # Back to file, then hit 2's move
    assert places(widget) == saved and not widget.has_unsaved_changes()
    widget.undo()                                                # before the save: differs from the file again
    assert widget.has_unsaved_changes()


def test_a_window_goes_as_far_as_it_can(widget):
    """Asked too far, it stops at the limit and the reason is said; every step of the box is one it can take."""
    select(widget, 160)
    low, high = widget._limits(1)
    assert widget.move_window(1, 40 * UNITS_PER_FRAME) and widget.timing.hits[1].close == high
    assert "cannot go later" in widget.message_label.text()
    assert widget.move_window(1, -40 * UNITS_PER_FRAME) and widget.timing.hits[1].close == low
    assert "hit 1's window closes just before" in widget.message_label.text()
    spin = widget.table.cellWidget(1, COL_MOVED)
    assert spin.value() == spin.minimum()
    spin.setValue(0)
    assert not widget.has_unsaved_changes() and widget.table.cellWidget(1, COL_MOVED) is spin    # the same box


def test_a_window_eaten_by_the_one_before_is_said(widget):
    select(widget, 160)
    widget._on_follow_toggled(0, False)
    assert not widget.note_label.text()
    assert widget.move_window(0, 7 * UNITS_PER_FRAME)            # hit 1 closes 4 units before hit 2
    assert widget.timing.critical_units_left(1) == UNITS_PER_FRAME
    assert "Hit 2: only 67 ms" in widget.note_label.text()
    hits = widget.timing.hits
    widget.battle.press(hits[0].close)                           # the game's rule says the same: still hit 1's
    assert widget.battle.result(1).press is None
    widget.battle.clear_presses()
    widget.battle.press(hits[1].critical_from + 1)
    assert widget.battle.result(1).outcome == "none" and widget.battle.result(0).press == hits[1].critical_from + 1


@pytest.mark.parametrize("key", ("attack", 160, 141, 333, 335, 340, 342))
def test_align_puts_the_critical_part_on_the_swing(widget, key):
    select(widget, key)
    swings, damages = widget._swings(), [hit.anim_id for hit in widget.timing.hits]
    left = [widget.timing.critical_units_left(hit.index) for hit in widget.timing.hits]
    widget.align_to_swing()
    timing = widget.timing
    assert [hit.anim_id for hit in timing.hits] == damages       # every hit keeps its animation and its damage
    for hit, swing, before in zip(timing.hits, swings, left):
        assert hit.apply > hit.close
        assert timing.critical_units_left(hit.index) >= min(before, CRITICAL_UNITS)
        if swing is not None and hit.damage_sites and hit.damage_sites[0].kind == "frame" and hit.index:
            low, high = widget._limits(hit.index)
            assert hit.critical_from <= swing[1] <= hit.close or hit.close in (low, high) \
                or hit.close - timing.hits[hit.index - 1].close <= CRITICAL_UNITS
    closes = [hit.close for hit in timing.hits]
    assert not widget.align_to_swing() and [hit.close for hit in widget.timing.hits] == closes   # already there


def test_the_shown_enemy_sets_where_squall_stops(widget):
    """The run is the distance less both radii (fxrecorder, the game's own code: 2676 for Bite Bug from 3300)."""
    from FF8GameData.dat.sequencebake import BattleContext, model_radius
    from FF8GameData.dat.gunbladetrigger import GunbladeTiming
    if not (BATTLE / "c0m028.dat").exists():
        pytest.skip("c0m028.dat is missing")
    select(widget, 160)
    counts, sequences, seq_id, related, _problem = widget._frame_counts_and_sequences()
    for monster, stops in (("c0m028.dat", 2676), ("c0m000.dat", 2446), ("c0m084.dat", 378)):
        enemy = widget._manager(str(BATTLE / monster)).enemy
        context = BattleContext(target_distance=3300, own_radius=model_radius(widget._body.enemy),
                                target_radius=model_radius(enemy))
        timing = GunbladeTiming(widget.vm, sequences, counts, seq_id, effect_id=160, related_seq_ids=related, context=context)
        frame = timing.bake.frame_list[timing.frame_of_clock(timing.hits[0].anim_start)]
        assert abs(-frame.position[2] - stops) <= 1, monster


def test_open_folder_finds_every_file(tmp_path, answers, game_data):
    from Common.fileregistry import FileRegistry
    from Gunblade.gunbladewidget import GunbladeWidget
    QApplication.instance() or QApplication([])
    for folder, names in (("battle", ("d0c000.dat", "d0w000.dat", "d0w003.dat")), ("deep/er", ("d0w000.dat",))):
        (tmp_path / folder).mkdir(parents=True)
        for name in names:
            shutil.copy(BATTLE / name, tmp_path / folder / name)
    (tmp_path / "exe").mkdir()
    shutil.copy(EXE, tmp_path / "exe" / "FF8_EN.exe")
    (tmp_path / "battle" / "c0m028.dat").write_bytes(b"x")
    tool = GunbladeWidget(game_data_folder=str(ROOT / "FF8GameData"), file_registry=FileRegistry())
    tool._game_data = game_data
    loads = []
    tool.timeline.set_timing, real = (lambda *a, **k: (loads.append(a), real(*a, **k))), tool.timeline.set_timing
    tool.open_game_folder(str(tmp_path))
    assert tool.source.exe_path().endswith("FF8_EN.exe")
    assert [tool.weapon_bindings[index].current_path for index in (0, 3)] == [
        str(tmp_path / "battle" / "d0w000.dat"), str(tmp_path / "battle" / "d0w003.dat")]    # the nearest copy
    assert tool.body_binding.current_path and tool._monster_paths == [str(tmp_path / "battle" / "c0m028.dat")]
    assert tool.files_button.text() == "Files: 4 of 9" and "scene.out" in tool.message_label.text()
    assert len(loads) <= 2                                       # shown once for all of them, not per file
    assert tool.again_button.text() == f"Open {tmp_path} again"  # next time: one click
    tool.open_game_folder(str(tmp_path / "exe"))
    assert tool.weapon_bindings[0].current_path == str(tmp_path / "battle" / "d0w000.dat")     # not in it: kept
    tool.deleteLater()


def test_timeline_keys(widget):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    select(widget, 160)
    line = widget.timeline
    QTest.keyClick(line, Qt.Key.Key_Right)
    assert widget._cursor == UNITS_PER_FRAME
    QTest.keyClick(line, Qt.Key.Key_Down)
    assert line.selected == 1 and widget._cursor == widget.timing.hits[1].critical_from
    close = widget.timing.hits[1].close
    QTest.keyClick(line, Qt.Key.Key_Left, Qt.KeyboardModifier.ShiftModifier)
    assert widget.timing.hits[1].close == close - UNITS_PER_FRAME and line.selected == 1
    QTest.keyClick(line, Qt.Key.Key_Home)
    assert widget._cursor == 0
    QTest.keyClick(line, Qt.Key.Key_Space)
    assert widget._playing.isActive()
    QTest.keyClick(line, Qt.Key.Key_Space)
    assert not widget._playing.isActive()


def test_the_table_is_shown_whole_when_there_is_room(widget):
    widget.resize(2400, 850)                                     # the tests' font is twice the screen's
    widget.show()
    select(widget, 333)
    QApplication.processEvents()
    assert widget.table.horizontalScrollBar().maximum() == 0     # no column is cut
    widget.hide()


def test_slower_play_keeps_its_place(widget):
    select(widget, 160)
    widget.speed_combo.setCurrentIndex(1)
    assert widget._speed == 50
    widget._play_from = 10
    widget._play_clock.start()
    assert 10 <= widget._play_cursor() <= 12
