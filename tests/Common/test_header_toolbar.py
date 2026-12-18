"""The shared header: file-management buttons under the selector, a collapsible opened-files
panel (no pop-up), and Import/Save that follow the active tool and Zone's active tab."""
import os
import pathlib
import sys

import pytest
from PyQt6.QtWidgets import QApplication

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture(scope="module")
def main_window(qapp):
    # Building the whole app is heavy (loads every tool), so build it once for the module.
    from ff8ultimateeditorwidget import FF8UltimateEditorWidget
    return FF8UltimateEditorWidget("Resources", "FF8GameData")


def test_left_column_stacks_selector_buttons_and_opened_files(main_window):
    col = main_window._program_option_layout
    # selector row, file-buttons row, opened-files panel, then a trailing stretch that keeps them
    # packed at the top (so the collapsed/expanded panel doesn't leave gaps between the rows).
    assert col.count() == 4
    assert col.itemAt(3).spacerItem() is not None
    btn_row = col.itemAt(1).layout()
    names = [type(btn_row.itemAt(i).widget()).__name__
             for i in range(btn_row.count()) if btn_row.itemAt(i).widget()]
    # Import/Save toolbar and the .fs extract button share the file-management row
    assert "FileToolbarWidget" in names and "FsExtractWidget" in names
    assert type(col.itemAt(2).widget()).__name__ == "OpenedFilesPanel"


def test_opened_files_panel_is_collapsible_and_live(main_window):
    panel = main_window._opened_files_panel
    # isHidden() reflects the collapse toggle regardless of whether the window is shown.
    assert panel.file_list.isHidden() is True            # collapsed by default
    before = len(main_window.file_registry.paths)
    # A name no tool binds to, so nothing tries to load it; the panel still lists it.
    main_window.file_registry.open_file("zzdummy.bin", "some/dir/zzdummy.bin")
    assert f"Opened files ({before + 1})" in panel.header_button.text()  # live count
    panel.header_button.setChecked(True)                 # expand to see them
    assert panel.file_list.isHidden() is False and panel.file_list.count() == before + 1


def test_opened_files_panel_list_fits_its_content(qapp):
    """Expanded, the list grows to show EVERY row at once - no height cap and no scrollbar - so a
    couple of files stay small but many files all remain visible (full view)."""
    from PyQt6.QtCore import Qt
    from Common.fileregistry import FileRegistry
    from Common.openedfilespanel import OpenedFilesPanel
    registry = FileRegistry()
    panel = OpenedFilesPanel(registry)
    panel.header_button.setChecked(True)  # expand
    assert panel.file_list.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff

    registry.open_file("kernel.bin", "some/kernel.bin")
    registry.open_file("mngrp.bin", "some/mngrp.bin")
    row = panel.file_list.sizeHintForRow(0)
    two_rows = panel.file_list.height()
    assert two_rows >= 2 * row                            # both rows fit, no scroll

    for i in range(30):
        registry.open_file(f"f{i:02d}.bin", f"some/dir/f{i:02d}.bin")
    many = panel.file_list.height()
    assert many > two_rows                                # grew - no cap
    assert many >= panel.file_list.count() * row         # every row is shown at once


def test_complementary_button_present_but_disabled_without_companions(main_window):
    tb = main_window._file_toolbar
    main_window.tool_stack.setCurrentWidget(main_window._piet_widget)
    assert tb.import_button.isEnabled()
    assert tb.import_complementary_button.isEnabled() is False  # Piet has no companions


def test_import_and_save_follow_zones_active_tab(main_window):
    tb = main_window._file_toolbar
    zone = main_window._zone_widget
    main_window.tool_stack.setCurrentWidget(zone)

    zone.tabs.setCurrentIndex(0)  # mmag.bin
    assert [b.file_name for b in tb._main_bindings()] == ["mmag.bin"]
    assert sorted(b.file_name for b in tb._complementary_bindings()) == [
        "FF8 exe", "icon.sp1", "kernel.bin", "mitem.bin", "mngrp.bin", "mwepon.bin", "sysfnt.TEX", "sysfnt.tdw"]
    assert tb.import_button.isEnabled() and tb.import_complementary_button.isEnabled()

    zone.tabs.setCurrentIndex(1)  # mmag2.bin -> toolbar follows via file_bindings_changed
    assert [b.file_name for b in tb._main_bindings()] == ["mmag2.bin"]
    assert sorted(b.file_name for b in tb._complementary_bindings()) == [
        "mngrp.bin", "sysfnt.TEX", "sysfnt.tdw"]


def test_ifrit_open_save_are_on_the_shared_toolbar(main_window):
    """Ifrit has no per-file FileBinding (a battle model's .dat name varies and several load at
    once), so - like Alexander - it drives the shared header through the open_files()/save_folder()
    hooks: Import is enabled via open_files, Save via can_save_folder once a changed file loads."""
    ifrit = main_window._ifrit_widget
    # Ifrit dropped its own open/save/reload buttons for the shared toolbar.
    assert not hasattr(ifrit, "_open_btn") and not hasattr(ifrit, "_save_btn")
    tb = main_window._file_toolbar
    main_window.tool_stack.setCurrentWidget(ifrit)
    tb._on_tool_changed()
    # No main binding - Import runs through the open_files() hook, Save through save_folder(). Its
    # bindings are complementary: kernel.bin names the spells/items/enemy attacks, scene.out
    # gives the linked monster parts drawn in the 3D view (Seifer's Gunblade...) and the battle
    # previews' encounters, audio.fmt plays the Sequence tab's sounds, mngrp.bin its battle texts,
    # and the exe / an FFNx .animset file give the anim set tab its animation sets.
    from Ifrit.IfritAnimSet.ifritanimsetwidget import ANIM_SET_FILE_NAME, EXE_FILE_NAME
    assert tb._main_bindings() == []
    assert [b.file_name for b in tb._complementary_bindings()] == ["kernel.bin", "scene.out", "audio.fmt",
                                                                    "mngrp.bin", EXE_FILE_NAME,
                                                                    ANIM_SET_FILE_NAME]
    assert callable(getattr(ifrit, "open_files", None)) and callable(getattr(ifrit, "save_folder", None))
    assert tb.import_button.isEnabled()          # enabled via open_files(), no bindings needed
    assert tb.save_button.isEnabled() is False   # nothing changed/loaded yet (can_save_folder False)


def test_reload_re_reads_only_the_active_tools_files(main_window):
    """Reload is scoped to the tool you are looking at: it re-reads that tool's own bindings and
    leaves a file another tool has open untouched, so reloading here can never discard edits
    there. (It used to act on the whole registry - this test pinned that older contract.)"""
    from PyQt6.QtWidgets import QWidget
    from Common.filebinding import FileBinding
    tb = main_window._file_toolbar
    # The Reload button sits right after Save.
    widgets = [tb.layout().itemAt(i).widget() for i in range(tb.layout().count())]
    assert widgets.index(tb.reload_button) == widgets.index(tb.save_button) + 1

    # Throwaway bindings on names no real tool uses, so no real loader runs on a fake path, and
    # a stand-in tool that declares one of them as its own. Both are kept in locals so they are
    # not garbage-collected mid-test, which would drop their signals.
    mine, theirs = [], []
    my_binding = FileBinding("zzreload.bin", main_window.file_registry, load_callback=mine.append)
    their_binding = FileBinding("zzother.bin", main_window.file_registry, load_callback=theirs.append)
    assert (my_binding.file_name, their_binding.file_name) == ("zzreload.bin", "zzother.bin")
    active_tool = QWidget()
    active_tool.file_bindings = lambda: [my_binding]

    stack = main_window.tool_stack
    previous = stack.currentWidget()
    stack.addWidget(active_tool)
    try:
        stack.setCurrentWidget(active_tool)
        tb._on_tool_changed()
        assert not tb.reload_button.isEnabled()   # this tool has nothing open yet
        tb.reload_button.click()
        assert mine == []

        main_window.file_registry.open_file("zzreload.bin", "some/dir/zzreload.bin")
        main_window.file_registry.open_file("zzother.bin", "some/dir/zzother.bin")
        assert mine == ["some/dir/zzreload.bin"] and theirs == ["some/dir/zzother.bin"]
        mine.clear()
        theirs.clear()

        assert tb.reload_button.isEnabled()       # this tool has a file open now
        tb.reload_button.click()
        assert mine == ["some/dir/zzreload.bin"]  # ours is re-read from disk
        assert theirs == []                       # the other tool's file is left alone
    finally:
        stack.setCurrentWidget(previous)
        stack.removeWidget(active_tool)
        tb._on_tool_changed()


def test_header_has_no_open_folder_button(main_window):
    """A folder is opened from a tool's own Import line (CCGroup, Seed), never by a global scan."""
    tb = main_window._file_toolbar
    assert not hasattr(tb, "open_folder_button") and not hasattr(tb, "_open_folder")
    assert not hasattr(main_window.file_registry, "accepted_file_names")


def _import_entry(entries, start):
    return next(callback for label, callback in entries if label.startswith(start))


@pytest.mark.ff8data("extracted_files")
def test_ccgroup_imports_its_field_folders_from_either_tab(main_window, monkeypatch):
    """CCGroup's Import offers the exe, a card values .hext AND the field folder you edit from either tab
    (picking one opens its tab); Import complementary offers the vanilla reference."""
    from PyQt6.QtWidgets import QFileDialog, QMessageBox
    tb = main_window._file_toolbar
    cc = main_window._ccgroup_widget
    npc = cc.npc_card_game_widget
    main_window.tool_stack.setCurrentWidget(cc)
    cc.tab_widget.setCurrentIndex(0)  # Card values tab: the field folder is offered all the same
    tb._on_tool_changed()
    labels = [label for label, _callback in tb._import_entries()]
    assert [label.split(" (")[0] for label in labels] == ["FF8 exe", "Card values .hext", npc.EDITED_TITLE]
    assert tb.import_complementary_button.isEnabled()

    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, title, text, *a: warnings.append(text))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: "extracted_files/field")
    _import_entry(tb._import_entries(), npc.EDITED_TITLE)()
    assert cc.tab_widget.currentWidget() is npc
    assert npc.working_folder.endswith("field") and npc.manager.nb_players() > 0
    assert main_window.file_registry.get_path(cc.NPC_REGISTRY_NAME) == npc.working_folder

    # The same folder as the vanilla reference: refused, with a popup saying why
    cc.complementary_entries()[0][1]()
    assert npc.reference_folder == "" and "already open as the folder you edit" in warnings[-1]

    # A folder inside the field folder: refused before anything is read, naming the right one
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: "extracted_files/field/mapdata/bg")
    cc.open_reference_folder()
    assert "Pick the field folder" in warnings[-1] and npc.reference_folder == ""
    npc.close_folder()
    assert main_window.file_registry.get_path(cc.NPC_REGISTRY_NAME) == ""


@pytest.mark.ff8data("extracted_files")
def test_shared_save_drives_the_npc_multi_file_save(main_window, monkeypatch):
    """The NPC tab has no per-file binding; the shared Save button saves its many .jsm files
    through save_folder(), and enables once a folder is loaded (can_save_folder)."""
    from PyQt6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)  # no modal dialog
    tb = main_window._file_toolbar
    cc = main_window._ccgroup_widget
    npc = cc.npc_card_game_widget
    main_window.tool_stack.setCurrentWidget(cc)
    cc.tab_widget.setCurrentIndex(1)
    tb._on_tool_changed()
    assert not hasattr(npc, "_NpcCardGameWidget__save_button")  # moved to the shared toolbar

    cc.load_working_folder("extracted_files/field")
    tb._refresh()
    assert cc.can_save_folder() and tb.save_button.isEnabled()  # players loaded -> Save enabled

    from CCGroup.jsmcardgame import SaveReport
    saved = []
    monkeypatch.setattr(npc.manager, "save_all_report", lambda: (saved.append(1), SaveReport())[1])
    tb._save()                                   # shared Save -> NPC save_folder -> save_all_report
    assert saved == [1]


@pytest.mark.ff8data("extracted_files/FF8_EN.exe")
def test_cid_drives_two_inputs_and_shares_the_exe(main_window, monkeypatch):
    """Cid's FF8 exe + wmset both run from the shared toolbar (two main bindings); Save is its
    multi-file save; and the exe key is shared with CCGroup, so opening it feeds both tools."""
    from PyQt6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: None)
    tb = main_window._file_toolbar
    cid = main_window._cid_widget
    cc = main_window._ccgroup_widget
    # The module-scoped window is shared and tests run in any order across workers: an earlier
    # one (Ctrl+S) may have left the exe open. Start from nothing opened for Cid.
    main_window.file_registry.close_file("FF8 exe")
    main_window.file_registry.close_file("wmsetxx.obj")
    main_window.tool_stack.setCurrentWidget(cid)
    tb._on_tool_changed()
    assert [b.file_name for b in tb._main_bindings()] == ["FF8 exe", "wmsetxx.obj"]
    assert not hasattr(cid, "_exe_button") and not hasattr(cid, "_save_button")
    assert tb.save_button.isEnabled() is False   # nothing loaded yet

    # Opening the exe feeds Cid (draw table) AND CCGroup (card values) via the shared "FF8 exe" key.
    main_window.file_registry.open_file("FF8 exe", "extracted_files/FF8_EN.exe")
    assert cid.exe_loaded
    assert cc.file_loaded.endswith("FF8_EN.exe")
    assert tb.save_button.isEnabled()            # can_save_folder is now true

    saved = []
    monkeypatch.setattr(cid, "_save", lambda: saved.append(1))
    tb._save()                                   # shared Save -> Cid save_folder -> _save
    assert saved == [1]


def test_compress_buttons_show_only_for_text_tools(main_window):
    tb = main_window._file_toolbar
    sr = main_window._solomonring_widget
    assert not hasattr(sr, "reload_button")           # its own reload button is gone
    main_window.tool_stack.setCurrentWidget(sr)
    tb._on_tool_changed()
    # visibleTo(parent) reflects the show/hide state even though the window isn't shown
    assert tb.compress_button.isVisibleTo(tb) and tb.uncompress_button.isVisibleTo(tb)

    main_window.tool_stack.setCurrentWidget(main_window._siren_widget)
    tb._on_tool_changed()
    assert not tb.compress_button.isVisibleTo(tb)      # Siren has no compressible text
    assert not tb.uncompress_button.isVisibleTo(tb)


@pytest.mark.ff8data("extracted_files/menu/icon.sp1")
def test_minimog_main_and_complementary_bindings_share_with_zone(main_window):
    """icon.sp1 (edited in Minimog, read-only companion in Zone) and icon.TEX (Minimog's own
    preview companion) both run from the shared toolbar; opening icon.sp1 also auto-loads a
    icon.TEX beside it and is picked up read-only by Zone."""
    tb = main_window._file_toolbar
    mm = main_window._minimog_widget
    main_window.tool_stack.setCurrentWidget(mm)
    tb._on_tool_changed()
    assert [b.file_name for b in tb._main_bindings()] == ["icon.sp1"]
    assert [b.file_name for b in tb._complementary_bindings()] == ["icon.TEX"]
    assert not hasattr(mm, "file_bar") and not hasattr(mm, "tex_button")

    main_window.file_registry.open_file("icon.sp1", "extracted_files/menu/icon.sp1")
    assert mm.editor_container.isEnabled()
    assert mm.tex_file is not None                 # icon.TEX auto-loaded from the same folder
    assert tb.save_button.isEnabled()

    zone = main_window._zone_widget.mmag_widget
    assert zone.companion_bindings["icon.sp1"].is_loaded  # Zone picked up the shared icon.sp1


@pytest.mark.ff8data("extracted_files")
def test_seed_drives_two_view_inputs_and_a_main_chr_folder(main_window, monkeypatch):
    """Seed has two main bindings (chara.one, edited/saved; a standalone .mch, view-only) and a
    third Import line - a whole field folder (every chara.one, and model\\main_chr), checked
    before use, the same as CCGroup's NPC tab."""
    from PyQt6.QtWidgets import QFileDialog, QMessageBox
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, title, text, *a: warnings.append(text))
    tb = main_window._file_toolbar
    seed = main_window._seed_widget
    main_window.tool_stack.setCurrentWidget(seed)
    tb._on_tool_changed()
    assert [b.file_name for b in tb._main_bindings()] == \
        ["chara.one", "field character model (.mch)"]
    assert not hasattr(seed, "open_one_btn") and not hasattr(seed, "save_one_btn")
    assert not hasattr(seed, "file_label")             # the "No file loaded" label is gone

    # "Save is off until something is loaded" is a statement about a fresh tool, so say so
    # explicitly instead of inheriting whatever ran before: main_window is module-scoped and
    # shared, another test in this module opens chara.one on the same registry, and pytest.ini
    # runs with -n auto --dist worksteal, which fixes no order between them.
    for binding in tb._main_bindings():
        binding.forget_loaded_file()
    tb._on_tool_changed()
    assert tb.save_button.isEnabled() is False

    # Avoid the real GL viewer path (Ifrit3DWidget.load_file only needs a live 3D backend); only
    # the binding + model-list wiring is under test here. Guarded: another test sharing this
    # module-scoped main_window may have disconnected it already.
    try:
        seed.model_list.currentRowChanged.disconnect(seed._on_model_selected)
    except TypeError:
        pass
    main_window.file_registry.open_file(
        "chara.one", "extracted_files/field/mapdata/bc/bccent12/chara.one")
    assert seed.model_list.count() > 0
    assert seed.seed_manager.main_chr_folder is not None   # auto-detected from the chara.one path
    assert tb.save_button.isEnabled()

    # Import > Field folder: a folder inside the field folder is refused with a popup...
    labels = [label for label, _callback in tb._import_entries()]
    assert labels[:2] == ["chara.one", "field character model (.mch)"] and labels[2].startswith("Field folder")
    seed.seed_manager.main_chr_folder = None
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: "extracted_files/field/model")
    seed.open_field_folder()
    assert "No 'mapdata' folder" in warnings[-1] and seed.seed_manager.main_chr_folder is None
    # ...the field folder itself lists every field and sets its model\main_chr.
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: "extracted_files/field")
    seed.open_field_folder()
    assert seed.field_list.count() > 800
    assert os.path.abspath(str(seed.seed_manager.main_chr_folder)) == \
        os.path.abspath("extracted_files/field/model/main_chr")

    # Save writes straight back to the loaded chara.one path (no Save-As dialog).
    saved = []
    monkeypatch.setattr(seed.seed_manager, "save_chara_one", lambda dest: saved.append(dest) or [])
    monkeypatch.setattr(seed.seed_manager, "modified_entry_names", lambda: ["dummy"])
    tb._save()
    assert saved == [seed.seed_manager.chara_one_path]


def test_compress_buttons_route_to_the_active_tool(main_window, monkeypatch):
    tb = main_window._file_toolbar
    sr = main_window._solomonring_widget
    main_window.tool_stack.setCurrentWidget(sr)
    tb._on_tool_changed()
    calls = []
    monkeypatch.setattr(sr, "compress_text", lambda: calls.append("c"))
    monkeypatch.setattr(sr, "uncompress_text", lambda: calls.append("u"))
    tb._compress()
    tb._uncompress()
    assert calls == ["c", "u"]


@pytest.mark.ff8data("extracted_files/battle/a0stg000.x")
def test_alexander_open_files_hook_and_auto_save_enable(main_window, monkeypatch):
    """Alexander has no main FileBinding (a0stgXXX.x has no fixed name, and several are opened
    into a list at once), only scene.out read-only for its Camera preview: Import calls its
    open_files() hook, and Save enables itself via file_bindings_changed once a stage is loaded,
    without the user touching the header again."""
    from PyQt6.QtWidgets import QFileDialog, QMessageBox
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    tb = main_window._file_toolbar
    alexander = main_window._alexander_widget
    main_window.tool_stack.setCurrentWidget(alexander)
    tb._on_tool_changed()

    assert tb._main_bindings() == [] and tb._complementary_bindings() == [alexander.sceneout_binding]
    assert any("scene.out" in label for label, _callback in alexander.complementary_entries())
    assert tb.import_button.isEnabled() is True     # enabled via open_files(), no bindings needed
    assert not hasattr(alexander, "open_x_btn") and not hasattr(alexander, "save_btn")
    assert tb.save_button.isEnabled() is False       # nothing loaded yet

    # Ifrit3DWidget.load_file() (real GL viewer) hangs headless, same as Seed's - stub it out so
    # only the open_files()/manager/save_folder() logic under test actually runs.
    monkeypatch.setattr(alexander.viewer_3d, "load_file", lambda: None)
    monkeypatch.setattr(alexander, "_frame_stage", lambda: None)

    stage_path = str(PROJECT_ROOT / "extracted_files" / "battle" / "a0stg000.x")
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a, **k: ([stage_path], ""))
    tb.import_button.click()  # -> Alexander.open_files()
    assert alexander.stage_list.count() == 1
    assert alexander.manager.can_save is True
    assert tb.save_button.isEnabled() is True        # auto-enabled via file_bindings_changed
    assert alexander.manager.current_stage_path == stage_path

    # Save writes straight back to the loaded stage's own path - no Save-As dialog - since it
    # is now known (current_stage_path), matching every other converted tool's direct-write Save.
    saved = []
    dialog_called = []
    monkeypatch.setattr(alexander.manager, "save", lambda path: saved.append(path) or "ok")
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *a, **k: (dialog_called.append(1), ("", ""))[1])
    tb.save_button.click()  # -> Alexander.save_folder()
    assert saved == [stage_path]
    assert dialog_called == [], "a known stage path must not prompt a Save-As dialog"


@pytest.mark.ff8data("extracted_files/battle/a0stg000.x")
def test_alexander_save_falls_back_to_a_dialog_without_a_known_stage_path(main_window, monkeypatch):
    """The one case Save can't write back directly: no stage was loaded this session with a known
    path (e.g. only a .glb was imported), so there is no "corresponding .x file" to write to."""
    from PyQt6.QtWidgets import QFileDialog, QMessageBox
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    alexander = main_window._alexander_widget

    # Load a real stage (can_save is a read-only property, so this is how it becomes True)...
    stage_path = str(PROJECT_ROOT / "extracted_files" / "battle" / "a0stg000.x")
    alexander.manager.load_stage_file(stage_path)
    assert alexander.manager.can_save is True
    # ...then simulate the post-.glb-import state: the known path is gone, the template stays.
    alexander.manager.current_stage_path = None

    saved = []
    dialog_called = []
    monkeypatch.setattr(alexander.manager, "save", lambda path: saved.append(path) or "ok")

    def fake_dialog(*_a, **_k):
        dialog_called.append(1)
        return ("picked.x", "")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", fake_dialog)

    alexander.save_folder()
    assert dialog_called == [1]
    assert saved == ["picked.x"]


@pytest.mark.ff8data("extracted_files")
def test_hook_based_tools_register_a_summary_entry_in_opened_files(main_window, monkeypatch):
    """Alexander/Seed/CCGroup's NPC tab load files through a hook (open_files, a field folder), not
    a FileBinding, so nothing put them in the registry before - they were invisible in the Opened
    files panel. Each now registers one summary entry (not one per file - could be dozens)."""
    from PyQt6.QtWidgets import QFileDialog, QMessageBox
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: None)
    tb = main_window._file_toolbar
    registry = main_window.file_registry

    # Alexander: several stages at once -> one entry, listing names only when there are few.
    alexander = main_window._alexander_widget
    main_window.tool_stack.setCurrentWidget(alexander)
    tb._on_tool_changed()
    monkeypatch.setattr(alexander.viewer_3d, "load_file", lambda: None)
    monkeypatch.setattr(alexander, "_frame_stage", lambda: None)
    stage_paths = [str(PROJECT_ROOT / "extracted_files" / "battle" / f"a0stg{i:03d}.x")
                  for i in range(8)]
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a, **k: (stage_paths, ""))
    tb.import_button.click()
    assert registry.paths["Alexander battle stage(s)"].startswith("8 stages in")  # collapsed
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a, **k: (stage_paths[:2], ""))
    tb.import_button.click()
    assert registry.paths["Alexander battle stage(s)"] == "2 stages: a0stg000.x, a0stg001.x"

    # Seed: the main_chr folder appears even via auto-detection (the common path), not only when
    # a whole field folder is opened.
    seed = main_window._seed_widget
    main_window.tool_stack.setCurrentWidget(seed)
    tb._on_tool_changed()
    try:  # avoid the GL viewer hang; an earlier test in this module may have disconnected it already
        seed.model_list.currentRowChanged.disconnect(seed._on_model_selected)
    except TypeError:
        pass
    registry.open_file("chara.one", str(PROJECT_ROOT / "extracted_files" / "field" / "mapdata" /
                                        "bc" / "bccent12" / "chara.one"))
    assert "main_chr" in registry.paths["Seed main_chr folder"]

    # CCGroup NPC tab: ~880 .jsm scripts -> one entry, the field folder itself.
    cc = main_window._ccgroup_widget
    main_window.tool_stack.setCurrentWidget(cc)
    tb._on_tool_changed()
    field = str(PROJECT_ROOT / "extracted_files" / "field")
    cc.load_working_folder(field)
    assert registry.paths[cc.NPC_REGISTRY_NAME] == field

    # The panel itself reflects every one of these summary entries.
    panel = main_window._opened_files_panel
    panel._refresh()
    for key in ("Alexander battle stage(s)", "Seed main_chr folder", cc.NPC_REGISTRY_NAME):
        assert any(key in panel.file_list.item(i).text() for i in range(panel.file_list.count()))


@pytest.mark.ff8data("extracted_files/menu/face.sp2")
def test_joker_sp2_open_and_direct_save(main_window, tmp_path):
    """Joker edits whichever .sp2 is picked (face.sp2 or cardanm.sp2, no fixed FF8 name) - a
    single-select wildcard binding, same shape as Ifrit's *.dat. Save writes straight back to the
    loaded path, no dialog, matching every other converted tool."""
    import shutil
    tb = main_window._file_toolbar
    joker = main_window._joker_widget
    main_window.tool_stack.setCurrentWidget(joker)
    tb._on_tool_changed()

    assert not hasattr(joker, "load_button") and not hasattr(joker, "save_button")
    assert [b.file_name for b in tb._main_bindings()] == ["sprite sheet (.sp2)"]
    assert tb.import_button.isEnabled() is True
    assert tb.save_button.isEnabled() is False   # nothing loaded yet

    # Work on a copy: Save writes straight back to the loaded path, so the real fixture in
    # extracted_files must never be the one actually opened here.
    face_source = PROJECT_ROOT / "extracted_files" / "menu" / "face.sp2"
    face_copy = str(shutil.copy(face_source, tmp_path / "face.sp2"))
    main_window.file_registry.open_file("sprite sheet (.sp2)", face_copy)
    assert joker.manager.file_path == face_copy
    assert joker.manager.sp2 is not None
    assert tb.save_button.isEnabled() is True

    original_bytes = face_source.read_bytes()
    tb.save_button.click()  # writes straight back to face_copy, no Save-As dialog
    assert open(face_copy, "rb").read() == original_bytes  # unedited -> byte-exact rewrite

    # A second real .sp2 shares the same generic binding key.
    cardanm_copy = str(shutil.copy(
        PROJECT_ROOT / "extracted_files" / "menu" / "cardanm.sp2", tmp_path / "cardanm.sp2"))
    main_window.file_registry.open_file("sprite sheet (.sp2)", cardanm_copy)
    assert joker.manager.file_path == cardanm_copy


@pytest.mark.ff8data("extracted_files/Sound/audio.fmt", "extracted_files/Sound/audio.dat")
def test_julia_audio_fmt_open_and_direct_save(main_window, monkeypatch, tmp_path):
    """Julia exposes audio.fmt and audio.dat as the main pair on both tabs.
    Save on Audio archive writes straight back to the loaded paths (JuliaManager.save
    always fully rebuilds/repacks, so it is never byte-identical even unedited - verified instead
    by reloading and checking the sound count round-trips)."""
    import shutil
    from PyQt6.QtWidgets import QMessageBox
    tb = main_window._file_toolbar
    julia = main_window._julia_widget
    main_window.tool_stack.setCurrentWidget(julia)
    tb._on_tool_changed()

    assert not hasattr(julia, "load_button") and not hasattr(julia, "save_button")
    assert [b.file_name for b in tb._main_bindings()] == ["audio.fmt", "audio.dat"]
    assert [b.file_name for b in tb._complementary_bindings()] == ["battle_actor_sounds.bin"]
    assert tb.import_button.isEnabled() is True
    assert tb.save_button.isEnabled() is False   # nothing loaded yet

    # Work on copies: Save writes straight back to the loaded path.
    fmt_copy = shutil.copy(PROJECT_ROOT / "extracted_files" / "Sound" / "audio.fmt", tmp_path)
    shutil.copy(PROJECT_ROOT / "extracted_files" / "Sound" / "audio.dat", tmp_path)
    main_window.file_registry.open_file("audio.fmt", fmt_copy)
    assert julia.manager.fmt_path == fmt_copy
    nb_sounds = len(julia.manager.sounds)
    assert nb_sounds > 0
    assert tb.save_button.isEnabled() is True

    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)
    tb.save_button.click()  # writes straight to fmt_copy/audio.dat, no Save-As dialog
    assert julia.manager.fmt_path == fmt_copy   # unchanged - no dialog took over

    from Julia.juliamanager import JuliaManager
    reloaded = JuliaManager(julia.game_data)
    reloaded.load(fmt_copy)
    assert len(reloaded.sounds) == nb_sounds


@pytest.mark.ff8data("extracted_files/main/kernel.bin", "extracted_files/main/namedic.bin", "extracted_files/battle/c0m000.dat")
def test_shumitranslator_opens_a_tab_per_file(main_window, monkeypatch, tmp_path):
    """ShumiTranslator's fixed-name kinds (kernel.bin, namedic.bin, mngrp.bin, areames.dc1, pet_exp.msg, mwepon.msg/.bin,
    FF8 exe, remaster .dat, field.fs, world.fs) plus the c0mxx.dat multi-select are *independent*
    Import-menu entries - not one combined "N files loaded" line like Alexander. Each opened file
    gets its own closable tab (a ShumiFilePane with its own manager); Save/CSV/compress act on the
    active tab. kernel.bin shares its registry key with SolomonRing (opening it feeds both)."""
    import shutil
    from PyQt6.QtWidgets import QFileDialog, QMessageBox
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: None)  # save_folder's success pop-up
    tb = main_window._file_toolbar
    shumi = main_window._shumi_translator_widget
    main_window.tool_stack.setCurrentWidget(shumi)
    tb._on_tool_changed()

    # The module-scoped app is shared: an earlier test (Cid) opens the "FF8 exe" key, which this
    # tool also binds to, so a tab may already be open and that binding reads as loaded. Return the
    # tool to a pristine state: close its tabs and clear the bindings' loaded marks.
    while shumi.tab_widget.count():
        shumi.tab_widget.tabCloseRequested.emit(0)
    for binding in shumi._bindings:
        binding._loaded_path = ""
    tb._refresh()

    # Its own open/save widgets are gone; the header drives everything.
    assert not hasattr(shumi, "file_dialog_button") and not hasattr(shumi, "save_button")
    # One Import entry per file kind, plus the c0mxx.dat multi-select; the font is complementary.
    assert [label for label, _ in tb._import_entries()] == [
        "kernel.bin", "namedic.bin", "mngrp.bin", "areames.dc1", "pet_exp.msg", "mwepon.msg", "mwepon.bin", "FF8 exe",
        "remaster card names (.dat)", "field.fs", "world.fs", "c0mxx.dat (battle text)"]
    assert [binding.file_name for binding in tb._complementary_bindings()] == [
        "font (.tdw)", "font texture, low res (menu/sysfnt.TEX)",
        "font textures, high res (menu/hires/sysfld00.TEX...)"]
    assert tb.import_button.isEnabled() and tb.save_button.isEnabled() is False  # no tab yet

    # Open kernel.bin (on a copy - Save writes straight back) -> its own tab, compress shown.
    kernel_copy = str(shutil.copy(PROJECT_ROOT / "extracted_files" / "main" / "kernel.bin", tmp_path))
    main_window.file_registry.open_file("kernel.bin", kernel_copy)
    assert shumi.tab_widget.count() == 1
    pane = shumi.tab_widget.widget(0)
    assert pane.file_type.name == "KERNEL" and pane.file_loaded == kernel_copy
    assert shumi.tab_widget.tabText(0) == "kernel.bin"
    assert tb.save_button.isEnabled()                     # a tab is open -> can_save_folder
    assert not shumi.compress_button.isHidden()           # kernel supports compress
    assert main_window._solomonring_widget.kernel_binding.current_path == kernel_copy  # shared key

    # Open namedic.bin -> a SECOND tab; the kernel tab stays open and independent.
    namedic_copy = str(shutil.copy(PROJECT_ROOT / "extracted_files" / "main" / "namedic.bin", tmp_path))
    main_window.file_registry.open_file("namedic.bin", namedic_copy)
    assert shumi.tab_widget.count() == 2
    assert shumi.tab_widget.currentWidget().file_type.name == "NAMEDIC"
    assert shumi.tab_widget.widget(0).file_type.name == "KERNEL"   # kernel tab untouched
    assert shumi.compress_button.isHidden()               # namedic has no compressible text
    shumi.tab_widget.setCurrentIndex(0)                   # back to kernel
    assert not shumi.compress_button.isHidden()           # per-tab toolbar follows the active kind

    # c0mxx.dat multi-select -> one tab + ONE summary registry entry (not one per file).
    c0m_paths = [str(PROJECT_ROOT / "extracted_files" / "battle" / f"c0m{i:03d}.dat") for i in range(3)]
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a, **k: (c0m_paths, ""))
    shumi.open_files()
    assert shumi.tab_widget.count() == 3
    dat_pane = shumi.tab_widget.currentWidget()
    assert dat_pane.file_type.name == "DAT" and dat_pane.file_loaded == c0m_paths
    assert "3 c0mxx.dat" in shumi.tab_widget.tabText(2)
    assert "ShumiTranslator battle text (c0mxx.dat)" in main_window.file_registry.paths
    # kernel/namedic keep their OWN registry entries - the kinds are independent, not collapsed.
    assert "kernel.bin" in main_window.file_registry.paths
    assert "namedic.bin" in main_window.file_registry.paths

    # Re-opening the same kernel path focuses the existing tab, never a duplicate.
    shumi.kernel_binding._loaded_path = ""
    main_window.file_registry.paths.pop("kernel.bin")
    main_window.file_registry.open_file("kernel.bin", kernel_copy)
    assert shumi.tab_widget.count() == 3

    # Save acts on the active tab - the kernel one writes straight back to its own path.
    # KernelManager fully repacks on save (never byte-identical, like Julia's audio.fmt), so verify
    # functionally: reloading the written file yields the same number of text sections.
    from FF8GameData.kernel.kernelmanager import KernelManager
    kernel_pane = shumi.tab_widget.widget(0)
    nb_sections = len(kernel_pane.manager.section_list)
    shumi.tab_widget.setCurrentWidget(kernel_pane)
    tb.save_button.click()                                # writes straight back to kernel_copy
    reloaded = KernelManager(game_data=shumi.game_data)
    reloaded.load_file(kernel_copy)
    assert len(reloaded.section_list) == nb_sections     # round-trips

    # Closing a tab drops just that one.
    shumi.tab_widget.tabCloseRequested.emit(2)
    assert shumi.tab_widget.count() == 2


@pytest.mark.ff8data("extracted_files/main/namedic.bin")
def test_shumitranslator_does_not_build_a_pane_for_a_background_open(main_window):
    """The freeze fix: a ShumiFilePane is heavy (mngrp.bin ~2600 text boxes). A file opened in
    ANOTHER tool (Shiva editing mngrp.bin, SolomonRing the kernel) shares its path through the
    registry but must NOT eagerly build that whole editor here in the background - that froze the
    app. A pane is built only when the file is opened while ShumiTranslator is the active tool."""
    shumi = main_window._shumi_translator_widget
    # Pristine tab set (an earlier test leaves tabs / loaded bindings on the shared window).
    main_window.tool_stack.setCurrentWidget(shumi)
    main_window._file_toolbar._on_tool_changed()
    while shumi.tab_widget.count():
        shumi.tab_widget.tabCloseRequested.emit(0)
    for binding in shumi._bindings:
        binding._loaded_path = ""

    namedic = str(PROJECT_ROOT / "extracted_files" / "main" / "namedic.bin")  # stands in for mngrp.bin

    # Another tool is the active one, and it opens namedic.bin.
    main_window.tool_stack.setCurrentWidget(main_window._siren_widget)
    assert shumi._is_active_tool() is False
    before = shumi.tab_widget.count()
    main_window.file_registry.open_file("namedic.bin", namedic)
    assert shumi.tab_widget.count() == before  # background open -> no pane built here

    # Now the user comes to ShumiTranslator and imports it -> the pane is built on demand.
    main_window.tool_stack.setCurrentWidget(shumi)
    assert shumi._is_active_tool() is True
    shumi.namedic_binding.open_path(namedic)  # what the header Import does
    assert shumi.tab_widget.count() == before + 1
    assert shumi.tab_widget.currentWidget().file_type.name == "NAMEDIC"


@pytest.mark.ff8data("extracted_files/main/kernel.bin", "extracted_files/main/namedic.bin", "extracted_files/battle/c0m000.dat")
def test_shumitranslator_multiselect_open_opens_a_tab_each(main_window, monkeypatch):
    """Import lists each kind (one entry each); the c0mxx.dat entry is a multi-select whose picks
    collapse into ONE battle-text tab. open_files with several names (a drop, the auto import) still
    opens a kernel tab, a namedic tab and that one battle-text tab, each kind detected from its name."""
    from PyQt6.QtWidgets import QFileDialog, QMessageBox
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    tb = main_window._file_toolbar
    shumi = main_window._shumi_translator_widget
    main_window.tool_stack.setCurrentWidget(shumi)
    tb._on_tool_changed()
    while shumi.tab_widget.count():
        shumi.tab_widget.tabCloseRequested.emit(0)
    for binding in shumi._bindings:
        binding._loaded_path = ""

    # The dialog's filter preselects every name this tool reads (so they show up ready to pick).
    picks = [str(PROJECT_ROOT / "extracted_files" / "main" / "kernel.bin"),
             str(PROJECT_ROOT / "extracted_files" / "main" / "namedic.bin"),
             str(PROJECT_ROOT / "extracted_files" / "battle" / "c0m000.dat"),
             str(PROJECT_ROOT / "extracted_files" / "battle" / "c0m001.dat")]
    captured = {}

    def fake_dialog(parent, caption, filter="", **kwargs):
        captured["filter"] = filter
        return (picks[2:], "")
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(fake_dialog))

    label, opener = tb._import_entries()[-1]
    assert label == "c0mxx.dat (battle text)"
    opener()  # the c0mxx.dat entry: one dialog, several files, one tab
    assert "c0m*.dat" in captured["filter"]
    assert [shumi.tab_widget.widget(i).file_type.name for i in range(shumi.tab_widget.count())] == ["DAT"]
    while shumi.tab_widget.count():
        shumi.tab_widget.tabCloseRequested.emit(0)

    shumi.open_files(picks)

    kinds = sorted(shumi.tab_widget.widget(i).file_type.name
                   for i in range(shumi.tab_widget.count()))
    assert kinds == ["DAT", "KERNEL", "NAMEDIC"]  # 3 tabs: the two c0m collapsed into one DAT
    # the fixed-name picks were published to the registry (shared with SolomonRing/Cid/...)
    assert main_window.file_registry.get_path("kernel.bin").endswith("kernel.bin")
    assert main_window.file_registry.get_path("namedic.bin").endswith("namedic.bin")
    assert "ShumiTranslator battle text (c0mxx.dat)" in main_window.file_registry.paths


def test_registry_remembers_last_folder():
    """The registry stores, per tool, the folder its last Open used - in memory when created alone
    (empty settings), which is enough to verify the get/set contract."""
    from Common.fileregistry import FileRegistry
    reg = FileRegistry()  # no QSettings -> in-memory fallback
    assert reg.last_folder("ToolX") == ""            # nothing remembered yet
    reg.remember_folder("ToolX", os.path.join("C:", "some", "dir"))
    assert reg.last_folder("ToolX") == os.path.join("C:", "some", "dir")
    reg.remember_folder("ToolX", "")                 # empty is ignored, keeps the previous
    assert reg.last_folder("ToolX") == os.path.join("C:", "some", "dir")
    reg.remember_folder("ToolY", "elsewhere")        # kept per tool, independent
    assert reg.last_folder("ToolX") == os.path.join("C:", "some", "dir")


def test_import_dialog_starts_in_and_updates_the_remembered_folder(main_window, monkeypatch):
    """Import opens the dialog in the folder that FILE (by its FF8 name) was last opened from, and
    on a pick stores that file's folder - keyed per file type, so it's shared across tools and
    survives into the next session."""
    from PyQt6.QtWidgets import QFileDialog
    from Common.filebinding import FileBinding
    reg = main_window.file_registry
    tb = main_window._file_toolbar
    main_window.tool_stack.setCurrentWidget(main_window._siren_widget)
    tb._on_tool_changed()
    # A throwaway binding so opening it triggers no real file parse - we test the folder plumbing.
    # The memory key is the file's name, NOT the tool.
    probe = FileBinding("zzfolder.bin", reg, load_callback=lambda _p: None)
    key = probe.file_name

    seed = os.path.join("C:", "seed", "folder")
    reg.remember_folder(key, seed)
    seen = {}

    def fake_open(parent=None, caption="", filter="", directory=""):
        seen["directory"] = directory
        return (os.path.join("D:", "picked", "here", "zzfolder.bin"), "")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(fake_open))

    tb._open_binding(probe)
    assert seen["directory"] == seed                                   # started where we last were
    assert reg.last_folder(key) == os.path.join("D:", "picked", "here")  # updated to the pick's folder

    if reg.settings is not None:  # don't leave the test's key behind in real QSettings
        reg.settings.remove(f"last_folder/{key}")


@pytest.mark.ff8data("extracted_files/FF8_EN.exe")
def test_ctrl_s_saves_the_active_tool_globally(main_window, monkeypatch):
    """A single global Ctrl+S on the main window saves whichever tool is showing, by clicking the
    shared Save button - and no tool keeps its own Save shortcut (which would be ambiguous)."""
    from PyQt6.QtGui import QKeySequence
    from PyQt6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: None)

    assert not hasattr(main_window._ifrit_widget, "_save_shortcut")  # per-tool one removed
    assert main_window._save_shortcut.key() == QKeySequence(QKeySequence.StandardKey.Save)

    tb = main_window._file_toolbar
    cid = main_window._cid_widget
    main_window.tool_stack.setCurrentWidget(cid)
    tb._on_tool_changed()
    main_window.file_registry.open_file("FF8 exe", "extracted_files/FF8_EN.exe")  # Cid has data now
    assert tb.save_button.isEnabled()

    saved = []
    monkeypatch.setattr(cid, "save_folder", lambda: saved.append(1))
    main_window._save_shortcut.activated.emit()   # what pressing Ctrl+S does
    assert saved == [1]                           # the active tool (Cid) was saved

    # With nothing to save the shortcut is a no-op (the Save button is disabled): use a fresh light
    # tool that has no loaded file.
    saved.clear()
    siren = main_window._siren_widget
    main_window.tool_stack.setCurrentWidget(siren)
    tb._on_tool_changed()
    if not tb.save_button.isEnabled():            # Siren has nothing open in this run
        main_window._save_shortcut.activated.emit()
        assert saved == []                        # disabled Save -> Ctrl+S does nothing, no crash


@pytest.mark.ff8data("extracted_files/menu/price.bin")
def test_window_title_marks_unsaved(main_window, monkeypatch, tmp_path):
    """The title gets a leading '*' only on real unsaved EDITS (per-tool dirty_state), not merely
    when a file is loaded, and drops it on save. The signal itself drives the title."""
    import shutil
    from PyQt6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: None)
    base = main_window._base_title
    tb = main_window._file_toolbar

    tb.save_state_changed.emit(False)
    assert main_window.windowTitle() == base            # clean -> plain title
    tb.save_state_changed.emit(True)
    assert main_window.windowTitle() == f"*{base}"       # unsaved edits -> starred

    # End to end on a copy: loading is CLEAN, a real edit stars the title, saving clears it.
    siren = main_window._siren_widget
    main_window.tool_stack.setCurrentWidget(siren)
    tb._on_tool_changed()
    price = str(shutil.copy(PROJECT_ROOT / "extracted_files" / "menu" / "price.bin", tmp_path))
    main_window.file_registry.open_file("price.bin", price)
    assert siren.dirty_state.dirty is False
    assert main_window.windowTitle() == base            # loaded but unedited -> no *

    siren.buy_spinbox.setValue(siren.buy_spinbox.value() + 1)  # a real edit
    assert siren.dirty_state.dirty is True
    assert main_window.windowTitle() == f"*{base}"       # edited -> starred

    tb.save_button.click()                               # Save clears the dirty state
    assert siren.dirty_state.dirty is False
    assert main_window.windowTitle() == base


def _write_valid_ff8(path):
    """A CRC-correct .ff8 save (all-literal LZSS envelope), built with the manager's own helpers -
    no real save ships with the repo."""
    import struct
    from Hyne.hynemanager import (IMAGE_SIZE, CRC_OFFSET_1, CRC_OFFSET_2, CRC_SPAN_START,
                                  CRC_SPAN_LEN, crc16_ff8, lzss_compress_all_literal)
    image = bytearray((i * 167 + 41) & 0xFF for i in range(IMAGE_SIZE))
    crc = crc16_ff8(bytes(image[CRC_SPAN_START:CRC_SPAN_START + CRC_SPAN_LEN]))
    struct.pack_into("<H", image, CRC_OFFSET_1, crc)
    struct.pack_into("<H", image, CRC_OFFSET_2, crc)
    compressed = lzss_compress_all_literal(bytes(image))
    with open(path, "wb") as handle:
        handle.write(struct.pack("<I", len(compressed)))
        handle.write(compressed)


def test_hyne_ff8_open_save_on_shared_toolbar(main_window, monkeypatch, tmp_path):
    """Hyne (.ff8 save editor) runs from the shared header toolbar: a single-select wildcard
    binding (a save has no fixed FF8 name), direct-write Save, and per-tool dirty tracking so the
    title * follows real edits."""
    from PyQt6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: None)
    tb = main_window._file_toolbar
    hyne = main_window._hyne_widget
    main_window.tool_stack.setCurrentWidget(hyne)
    tb._on_tool_changed()

    assert not hasattr(hyne, "load_button") and not hasattr(hyne, "save_button")  # own buttons gone
    assert [b.file_name for b in tb._main_bindings()] == ["save file (.ff8)"]
    assert tb.import_button.isEnabled() and tb.save_button.isEnabled() is False   # nothing loaded
    assert hasattr(hyne, "dirty_state")                                           # got dirty tracking
    assert hyne.tabs.isEnabled() is False

    save = str(tmp_path / "slot1_save01.ff8")
    _write_valid_ff8(save)
    main_window.file_registry.open_file("save file (.ff8)", save)
    assert hyne.manager.file_path == save
    assert hyne.tabs.isEnabled()                     # loaded -> the editor is usable
    assert tb.save_button.isEnabled()                # loaded -> Save enabled
    assert hyne.dirty_state.dirty is False           # just loaded -> clean, no title *

    hyne.gf_exp_spin.setValue(hyne.gf_exp_spin.value() + 100)  # a real edit
    assert hyne.dirty_state.dirty is True            # -> title *

    tb.save_button.click()                           # direct-write save (a .bak is made first)
    assert hyne.dirty_state.dirty is False           # saved -> clean again
    from Hyne.hynemanager import HyneManager
    reloaded = HyneManager(hyne.game_data)
    reloaded.load_file(save)                          # the written file re-loads cleanly
    assert reloaded.file_path == save


def test_dirty_state_marks_on_edit_and_clears():
    """DirtyState: clean at first, marks on an editable widget's edit signal, clears on demand,
    and emits changed(bool) only on a real flip."""
    from PyQt6.QtWidgets import QWidget, QVBoxLayout, QSpinBox
    from Common.dirtytracking import DirtyState
    root = QWidget()
    lay = QVBoxLayout(root)
    spin = QSpinBox()
    lay.addWidget(spin)

    state = DirtyState()
    flips = []
    state.changed.connect(flips.append)
    state.track(root)
    assert state.dirty is False

    spin.setValue(5)                 # fires valueChanged -> mark
    assert state.dirty is True and flips == [True]
    spin.setValue(7)                 # already dirty -> no extra flip
    assert flips == [True]
    state.clear()
    assert state.dirty is False and flips == [True, False]
    state.clear()                    # already clean -> no emit
    assert flips == [True, False]


@pytest.mark.ff8data("extracted_files/menu/price.bin")
def test_removing_a_fixed_file_clears_the_tool_and_disables_save(main_window, monkeypatch):
    """Every fixed-file tool (and Zone/Moomba/CCGroup's card tab) swaps to a "No file loaded"
    page once its file is removed from Opened files; Save then has nothing to write."""
    own_close = (main_window._shumi_translator_widget, main_window._ccgroup_widget,
                 main_window._zone_widget, main_window._ifrit_widget, main_window._fujin_widget)
    for index in range(main_window.tool_stack.count()):
        tool = main_window.tool_stack.widget(index)
        if callable(getattr(tool, "file_bindings", None)) and tool not in own_close:
            assert hasattr(tool, "closed_file_view"), type(tool).__name__
    for page in (main_window._zone_widget.mmag_widget, main_window._zone_widget.mmag2_widget,
                 main_window._ccgroup_widget.scroll_widget, main_window._fujin_widget.camera_editor):
        assert hasattr(page, "closed_file_view")

    siren = main_window._siren_widget
    main_window.tool_stack.setCurrentWidget(siren)
    tb = main_window._file_toolbar
    tb._on_tool_changed()
    registry = main_window.file_registry
    registry.open_file("price.bin", str(PROJECT_ROOT / "extracted_files" / "menu" / "price.bin"))
    assert tb.save_button.isEnabled() and not siren.closed_file_view.is_blank
    registry.close_file("price.bin")
    assert siren.closed_file_view.is_blank and not tb.save_button.isEnabled()


def test_progress_never_pops_back_up(qapp):
    """A bar closed before it reached its maximum (left at 0 / 1): Qt's show-after-delay timer used
    to pop it up, stuck, after the work had finished."""
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QProgressDialog, QWidget
    from Common.filetoolbarwidget import FileToolbarWidget
    parent = QWidget()
    progress = FileToolbarWidget.open_progress(parent, 0, "Opening files")
    FileToolbarWidget.close_progress(progress)
    QTest.qWait(800)   # past open_progress's 500 ms delay
    assert not [w for w in parent.findChildren(QProgressDialog) if w.isVisible()]


def test_run_with_progress_hands_a_reporter_and_closes_its_bar(qapp):
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QProgressDialog, QWidget
    from Common.filetoolbarwidget import FileToolbarWidget
    parent = QWidget()
    result = FileToolbarWidget.run_with_progress(parent, "Seed", "Looking...", lambda report: report("step", 1, 2))
    assert result is True   # what work returned: the reporter's "not canceled"
    QTest.qWait(800)
    assert not [w for w in parent.findChildren(QProgressDialog) if w.isVisible()]


def test_header_shrinks_back_when_the_opened_files_list_collapses(main_window, qapp):
    """Expanding the list grows the header strip; collapsing it must give that height back
    (it used to stay at the expanded height)."""
    def settle():
        for _ in range(6):
            qapp.processEvents()
    main_window.show()
    settle()
    panel = main_window._opened_files_panel
    panel.header_button.setChecked(False)
    settle()
    collapsed = main_window._header_scroll.height()
    for i in range(8):
        main_window.file_registry.open_file(f"zzshrink{i}.bin", f"some/dir/zzshrink{i}.bin")
    panel.header_button.setChecked(True)
    settle()
    assert main_window._header_scroll.height() > collapsed
    panel.header_button.setChecked(False)
    settle()
    assert main_window._header_scroll.height() == collapsed
    for i in range(8):
        main_window.file_registry.close_file(f"zzshrink{i}.bin")


def test_header_can_be_hidden_for_the_session_only(main_window, qapp):
    """Hidden for this session: the tool always starts with the toolbar shown (nothing remembered)."""
    main_window.show()
    main_window.set_header_hidden(True)
    assert main_window._header_scroll.isHidden()
    assert main_window.settings.value("ui/header_hidden") is None
    assert "Show" in main_window._header_toggle.text()
    main_window._header_toggle.click()
    assert not main_window._header_scroll.isHidden()
