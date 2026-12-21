"""Gunblade: when Squall's R1 gives a critical hit, for his Attack (and Cronos's 2x Cut) and every
Renzokuken, seen and moved per hit. Named after Squall's weapon.

Everything comes from the game's own data (FF8GameData/dat/gunbladetrigger.py says how the game times a
window): the Renzokuken versions from their battle anim sets (the FF8 exe, or FFNx effect_NNN.animset
files, as Ifrit's "Exe - Limit anim." tab reads them), the Attack from Squall's weapon files (d0w000-006,
sequence 13; 2x Cut: Cronos's sequence 31). Squall's body (d0c000.dat) and a weapon file give the 3D
view. Each window moves by whole frames (the AB list of the action is rewritten: the animations that play
do not change), each hit's damage frame is the byte that times its number, which by default follows the
window (shown a little after it closes, as vanilla does).

Edits stay in memory until Save: a set goes back into its .animset file (a set read from the exe: into
the exe when it still fits its block, else as a new .animset), a weapon file is written back."""
import copy
import os
from functools import partial

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
                             QLabel, QMessageBox, QPushButton, QSpinBox, QSplitter, QStackedWidget,
                             QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from Common.filebinding import FileBinding
from Common.fileregistry import FileRegistry
from FF8GameData.dat import exeanimset
from FF8GameData.dat.gunbladetrigger import (ATTACK_SEQUENCE_ID, DOUBLE_CUT_SEQUENCE_ID, RENZOKUKEN_VERSIONS,
                                             GunbladeError, GunbladeTiming, blade_directions, ms, swing_clocks,
                                             units_per_frame, UNITS_PER_FRAME, CRITICAL_UNITS,
                                             replace_dat_sequences)
from FF8GameData.dat.sequencebake import sequence_dict_from_section
from Gunblade.gunbladetimeline import GunbladeTimelineWidget, TriggerBarWidget
from Ifrit.IfritAnimSet.ifritanimsetwidget import AnimSetSource, SOURCE_FILE, SOURCE_EXE, ANIM_SET_FILE_NAME

BODY_FILE = "d0c000.dat"
WEAPON_NAMES = ("Revolver", "Shear Trigger", "Cutting Trigger", "Flame Saber", "Twin Lance", "Punishment",
                "Lion Heart")
WEAPON_FILES = tuple(f"d0w{index:03d}.dat" for index in range(len(WEAPON_NAMES)))
ATTACK, DOUBLE_CUT = "attack", "double_cut"
REAL30_SIZE_RATIO = 1.3      # a set this much bigger than the vanilla one was converted to 30 fps

COLUMNS = ("Hit", "Animation", "Window closes\n(anim frame)", "R1 critical\n(ms after anim start)",
           "Damage\nbyte", "Follow", "Damage shows\n(ms after close)", "Swing\n(ms after anim start)",
           "Cut\n(ms after anim start)")
COL_HIT, COL_ANIM, COL_CLOSE, COL_CRITICAL, COL_DAMAGE, COL_FOLLOW, COL_SHOWS, COL_SWING, COL_CUT = range(len(COLUMNS))


class _Version:
    """One entry of the version list: a Renzokuken set (effect id) or a weapon-file sequence."""

    def __init__(self, key, label, effect_id=None, seq_id=None):
        self.key = key
        self.label = label
        self.effect_id = effect_id
        self.seq_id = seq_id

    @property
    def is_set(self):
        return self.effect_id is not None


VERSIONS = ([_Version(ATTACK, "Attack (weapon files, sequence 13)", seq_id=ATTACK_SEQUENCE_ID),
             _Version(DOUBLE_CUT, "2x Cut (Cronos, weapon files, sequence 31)", seq_id=DOUBLE_CUT_SEQUENCE_ID)]
            + [_Version(effect_id, f"{label} (effect {effect_id})", effect_id=effect_id)
               for effect_id, label in RENZOKUKEN_VERSIONS])


class GunbladeWidget(QWidget):
    data_changed = pyqtSignal()

    def __init__(self, icon_path="Resources", game_data_folder="FF8GameData", file_registry=None):
        QWidget.__init__(self)
        if file_registry is None:
            file_registry = FileRegistry()
        self.file_registry = file_registry
        self.setWindowTitle("Gunblade")
        self.setWindowIcon(QIcon(os.path.join(icon_path, 'hobbitdur.ico')))
        self._game_data_folder = game_data_folder
        self._game_data = None
        self._vm = None

        self.source = AnimSetSource(file_registry)
        self.source.changed.connect(self._refresh_versions)
        self.body_binding = FileBinding(BODY_FILE, file_registry, load_callback=self._on_body_opened,
                                        read_only=True, complementary=True, file_filter="d0c00*.dat")
        self.body_binding.file_closed.connect(lambda _path: self._on_body_closed())
        self.weapon_bindings = []
        for index, name in enumerate(WEAPON_FILES):
            binding = FileBinding(name, file_registry, load_callback=partial(self._on_weapon_opened, index),
                                  save_callback=partial(self._save_weapon, index))
            binding.file_closed.connect(partial(self._on_weapon_closed, index))
            self.weapon_bindings.append(binding)
        self._body = None             # IfritManager of d0c000
        self._weapons = {}            # weapon index -> IfritManager
        self._weapon_modified = set()
        self._weapon_changes = {}     # weapon index -> {sequence id: bytes} not saved yet
        self._version = None
        self.timing = None
        self._follow = {}             # (version key, hit index) -> damage follows the window
        self._views = {}              # 'set' / 'dat' -> (Ifrit3DWidget, holder or None)
        self._cursor = 0
        self._playing = QTimer(self)
        self._playing.timeout.connect(self._play_step)

        # ---- top row
        self.version_selector = QComboBox()
        self.version_selector.setToolTip("Squall's Attack (weapon files) or a Renzokuken (its battle anim set: open the\n"
                                         "FF8 exe or an effect_NNN.animset with Import complementary).")
        self.version_selector.currentIndexChanged.connect(self._on_version_selected)
        self.weapon_selector = QComboBox()
        self.weapon_selector.setToolTip("The gunblade shown in 3D, and the weapon file the Attack is edited in.")
        self.weapon_selector.currentIndexChanged.connect(self._on_weapon_selected)
        self.all_weapons_check = QCheckBox("Edit every opened weapon")
        self.all_weapons_check.setChecked(True)
        self.all_weapons_check.setToolTip("Attack / 2x Cut: change the same sequence in every opened weapon file whose\n"
                                          "sequence is the same as the shown one (vanilla: all of Squall's gunblades).")
        self.real30_check = QCheckBox("30 fps animations")
        self.real30_check.setToolTip("The animations were converted to 30 fps (FFNx True30FPS): FF8Battle30 counts\n"
                                     "half their frames for the windows. Guessed from the files; change it if wrong.")
        self.real30_check.toggled.connect(lambda _checked: self._load_version(keep_cursor=True))
        top = QHBoxLayout()
        top.addWidget(QLabel("Version:"))
        top.addWidget(self.version_selector, 2)
        top.addWidget(QLabel("Gunblade:"))
        top.addWidget(self.weapon_selector, 1)
        top.addWidget(self.all_weapons_check)
        top.addWidget(self.real30_check)

        self.source_label = QLabel()
        self.source_label.setWordWrap(True)
        self.source_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        # ---- 3D view (built on first use) and the hit table
        self.view_stack = QStackedWidget()
        self.view_placeholder = QLabel("Open Squall's body (d0c000.dat) and a gunblade (d0w000-006.dat)\n"
                                       "to see the hits in 3D.")
        self.view_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view_stack.addWidget(self.view_placeholder)
        self.play_button = QPushButton("Play")
        self.play_button.setToolTip("Play the action from the trigger on (the cursor of the timeline)")
        self.play_button.clicked.connect(self._toggle_play)
        self.frame_label = QLabel()
        self.trigger_bar = TriggerBarWidget()
        view_side = QWidget()
        view_layout = QVBoxLayout(view_side)
        view_layout.setContentsMargins(0, 0, 0, 0)
        view_layout.addWidget(self.view_stack, 1)
        play_row = QHBoxLayout()
        play_row.addWidget(self.play_button)
        play_row.addWidget(self.frame_label, 1)
        view_layout.addLayout(play_row)
        view_layout.addWidget(self.trigger_bar)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._on_table_selection)
        self.earlier_button = QPushButton("◀ 1 frame")
        self.earlier_button.setToolTip("Move the selected hit's R1 window one frame earlier (the others stay)")
        self.earlier_button.clicked.connect(lambda: self._move_selected(-UNITS_PER_FRAME))
        self.later_button = QPushButton("1 frame ▶")
        self.later_button.setToolTip("Move the selected hit's R1 window one frame later (the others stay)")
        self.later_button.clicked.connect(lambda: self._move_selected(UNITS_PER_FRAME))
        self.timing_anim_button = QPushButton("Add a timing animation")
        self.timing_anim_button.setToolTip("Add a 1-frame animation to the set (never played): with it any window\n"
                                           "position can be counted. Needed when the set's animations cannot add\n"
                                           "up to the frames a window position asks for.")
        self.timing_anim_button.clicked.connect(lambda: self.add_timing_animation())
        self.revert_button = QPushButton("Revert")
        self.revert_button.setToolTip("Forget this version's unsaved edits (read it again from its file)")
        self.revert_button.clicked.connect(self._revert)
        edit_row = QHBoxLayout()
        edit_row.addWidget(self.earlier_button)
        edit_row.addWidget(self.later_button)
        edit_row.addStretch(1)
        edit_row.addWidget(self.timing_anim_button)
        edit_row.addWidget(self.revert_button)
        self.note_label = QLabel()
        self.note_label.setWordWrap(True)
        table_side = QWidget()
        table_layout = QVBoxLayout(table_side)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.addWidget(self.table, 1)
        table_layout.addLayout(edit_row)
        table_layout.addWidget(self.note_label)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(view_side)
        splitter.addWidget(table_side)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)

        self.timeline = GunbladeTimelineWidget()
        self.timeline.cursor_changed.connect(self._on_cursor_changed)
        self.timeline.hit_selected.connect(self._select_row)
        self.timeline.window_moved.connect(self._move_window)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.source_label)
        layout.addWidget(splitter, 1)
        layout.addWidget(self.timeline)

        self._refresh_versions()
        self.source.load_opened_files()
        self.body_binding.load_opened_file()
        for binding in self.weapon_bindings:
            binding.load_opened_file()

    # ------------------------------------------------------------------ files
    def file_bindings(self):
        return list(self.weapon_bindings) + self.source.bindings() + [self.body_binding]

    @property
    def game_data(self):
        if self._game_data is None:
            from FF8GameData.gamedata import GameData
            self._game_data = GameData(self._game_data_folder)
            self._game_data.load_all()
        return self._game_data

    @property
    def vm(self):
        if self._vm is None:
            from FF8GameData.dat.sequencevm import entity_sequence_vm
            self._vm = entity_sequence_vm(self.game_data)
        return self._vm

    def _manager(self, path):
        from Ifrit.ifritmanager import IfritManager
        manager = IfritManager(game_data=self.game_data)
        manager.init_from_file(path)
        return manager

    def _on_body_opened(self, path):
        try:
            self._body = self._manager(path)
        except Exception as error:   # noqa: BLE001 - a broken file must not break the tool
            self._body = None
            QMessageBox.warning(self, "Gunblade", f"{os.path.basename(path)} could not be read:\n{error}")
        self._drop_views()
        self._load_version(keep_cursor=True)

    def _on_body_closed(self):
        self._body = None
        self._drop_views()
        self._load_version(keep_cursor=True)

    def _on_weapon_opened(self, index, path):
        try:
            self._weapons[index] = self._manager(path)
        except Exception as error:   # noqa: BLE001
            self._weapons.pop(index, None)
            QMessageBox.warning(self, "Gunblade", f"{os.path.basename(path)} could not be read:\n{error}")
        self._weapon_modified.discard(index)
        self._weapon_changes.pop(index, None)
        self._drop_views()            # the 3D views hold the weapons they were built with
        self._refresh_weapons(select=index)
        self._refresh_versions()

    def _on_weapon_closed(self, index, _path):
        self._weapons.pop(index, None)
        self._weapon_modified.discard(index)
        self._weapon_changes.pop(index, None)
        self._drop_views()
        self._refresh_weapons()
        self._refresh_versions()

    def _save_weapon(self, index):
        manager = self._weapons.get(index)
        path = self.weapon_bindings[index].current_path
        if manager is None or not path:
            return
        changes = self._weapon_changes.get(index, {})
        if changes:
            with open(path, "rb") as file:
                data = file.read()
            # only the sequences change: the rest of the file stays byte for byte
            data = replace_dat_sequences(data, changes)
            with open(path, "wb") as file:
                file.write(data)
        self._weapon_changes.pop(index, None)
        self._weapon_modified.discard(index)
        self._refresh_versions_labels()

    def has_unsaved_changes(self) -> bool:
        return bool(self._weapon_modified) or any(self.source.is_modified(info)
                                                  for info in self.source.modified_infos())

    def save_files(self):
        """The toolbar's Save: every edited weapon file and anim set."""
        for index in sorted(self._weapon_modified):
            if self.weapon_bindings[index].current_path:
                self._save_weapon(index)
        for info in self.source.modified_infos():
            if not self._save_set(info):
                return False
        self._refresh_versions_labels()
        self._describe()
        return True

    def _save_set(self, info) -> bool:
        title = "Gunblade - save"
        entry = self.source.entry(info)
        try:
            data = self.set_bytes(info)
        except exeanimset.AnimSetError as error:
            QMessageBox.warning(self, title, f"{info.label} not saved:\n{error}")
            return False
        if entry.kind == SOURCE_EXE:
            offset = self.source.exe_offset(info)
            if offset is not None and len(data) <= info.size:
                with open(entry.path, "rb") as file:
                    exe = bytearray(file.read())
                try:
                    exeanimset.patch_exe(exe, info, data, offset)
                except exeanimset.AnimSetError:
                    exe = None
                if exe is not None and QMessageBox.question(
                        self, title, f"Write {info.label} ({len(data)} of {info.size} bytes) back into "
                        f"{entry.path}?") == QMessageBox.StandardButton.Yes:
                    with open(entry.path, "wb") as file:
                        file.write(exe)
                    self._saved_set(info, SOURCE_EXE, entry.path, data)
                    return True
            folder = self.source.folder() or self.file_registry.last_folder(ANIM_SET_FILE_NAME) or ""
            path, _filter = QFileDialog.getSaveFileName(
                self, f"Save {info.label} as (FFNx reads {info.file_name} in the game folder's "
                f"{exeanimset.FFNX_FOLDER}/)", os.path.join(folder or os.getcwd(), info.file_name),
                "FFNx anim set (*.animset)")
            if not path:
                return False
        else:
            path = entry.path
        with open(path, "wb") as file:
            file.write(data)
        self.file_registry.remember_folder(ANIM_SET_FILE_NAME, os.path.dirname(path))
        self._saved_set(info, SOURCE_FILE, path, data)
        return True

    def _saved_set(self, info, kind, path, data):
        self.source.saved(info, kind, path)
        entry = self.source.entry(info)
        if entry is not None:   # what was written, not Ifrit's re-encoding of it
            entry.document.original = exeanimset.AnimSet.parse(data, info)

    def set_bytes(self, info) -> bytes:
        """The .animset bytes of an edited set: its animations as they were read (byte for byte), the timing
        animations added here after them, its sequences with the edited ones replaced where they are stored.
        (Ifrit's own save encodes every animation again.)"""
        from FF8GameData.dat.gunbladetrigger import replace_sequences_in_section
        document = self.source.entry(info).document
        original = document.original

        def pool(raw, section):
            if raw is None or section is None:
                return raw
            animation_list = exeanimset.split_animation_section(raw)
            added = section.animations[len(animation_list):]
            if not added:
                return raw
            return exeanimset.join_animation_section(animation_list + [bytes(animation.to_binary())
                                                                       for animation in added])

        stored = {index + 1: data for index, data in enumerate(original.sequence_list())}
        changes = {item['id']: bytes(item['data']) for item in document.seq_animation_data['seq_animation_data']
                   if bytes(item['data']).rstrip(b"\0") != stored.get(item['id'], b"").rstrip(b"\0")}
        sequences = replace_sequences_in_section(original.sequences, changes) if changes else original.sequences
        anim_set = exeanimset.AnimSet(pool(original.body, document.body), sequences,
                                      pool(original.weapon, document.weapon), info)
        return anim_set.to_bytes()   # validated

    # ------------------------------------------------------------------ lists
    def _available_versions(self) -> list:
        result = []
        weapon = self._current_weapon()
        for version in VERSIONS:
            if version.is_set:
                if self.source.has_data():
                    result.append(version)
            elif weapon is not None:
                sequences = sequence_dict_from_section(weapon.enemy.seq_animation_data)
                if version.seq_id in sequences and b"\xab" in sequences[version.seq_id]:
                    result.append(version)
        return result

    def _version_label(self, version) -> str:
        star = ""
        if version.is_set:
            info = exeanimset.anim_set_info(version.effect_id)
            star = " *" if info is not None and self.source.is_modified(info) else ""
        elif self._weapon_modified:
            star = " *"
        return version.label + star

    def _refresh_versions(self):
        current = self._version
        versions = self._available_versions()
        self.version_selector.blockSignals(True)
        self.version_selector.clear()
        for version in versions:
            self.version_selector.addItem(self._version_label(version), version.key)
        keys = [version.key for version in versions]
        row = keys.index(current.key) if current is not None and current.key in keys else (0 if versions else -1)
        self.version_selector.setCurrentIndex(row)
        self.version_selector.blockSignals(False)
        self._on_version_selected()

    def _refresh_versions_labels(self):
        for row in range(self.version_selector.count()):
            key = self.version_selector.itemData(row)
            version = next(version for version in VERSIONS if version.key == key)
            self.version_selector.setItemText(row, self._version_label(version))

    def _refresh_weapons(self, select=None):
        current = self._current_weapon_index() if select is None else select
        self.weapon_selector.blockSignals(True)
        self.weapon_selector.clear()
        for index in sorted(self._weapons):
            self.weapon_selector.addItem(f"{WEAPON_NAMES[index]} ({WEAPON_FILES[index]})", index)
        indexes = sorted(self._weapons)
        if indexes:
            self.weapon_selector.setCurrentIndex(indexes.index(current) if current in indexes else 0)
        self.weapon_selector.blockSignals(False)

    def _current_weapon_index(self):
        data = self.weapon_selector.currentData()
        return data if data in self._weapons else None

    def _current_weapon(self):
        index = self._current_weapon_index()
        return self._weapons.get(index) if index is not None else None

    def _on_weapon_selected(self, _row=None):
        self._drop_views()
        if self._version is not None and not self._version.is_set:
            self._refresh_versions()
        else:
            self._load_version(keep_cursor=True)

    def _on_version_selected(self, _row=None):
        key = self.version_selector.currentData()
        self._version = next((version for version in VERSIONS if version.key == key), None)
        self._guess_real30()
        self._load_version()

    # ------------------------------------------------------------------ the version shown
    def _set_entry(self):
        """(AnimSetInfo, OpenAnimSet or None, problem) of the shown Renzokuken."""
        info = exeanimset.anim_set_info(self._version.effect_id)
        if info is None:
            return None, None, "unknown set"
        entry, problem = self.source.open_set(info)
        return info, entry, problem

    def _guess_real30(self):
        guess = False
        if self._version is not None and self._version.is_set:
            info, entry, _problem = self._set_entry()
            if entry is not None:
                try:
                    size = len(self.source.current_set(info).to_bytes())
                except exeanimset.AnimSetError:
                    size = 0
                guess = size > REAL30_SIZE_RATIO * info.size
        elif self._current_weapon() is not None:
            from FF8GameData.dat.dat30 import looks_already_converted
            try:
                guess = looks_already_converted(self._current_weapon().enemy)
            except Exception:   # noqa: BLE001 - a guess only
                guess = False
        self.real30_check.blockSignals(True)
        self.real30_check.setChecked(guess)
        self.real30_check.blockSignals(False)

    def _frame_counts_and_sequences(self):
        """(frame counts, {seq id: bytes}, seq id, related seq ids, problem) of the shown version."""
        version = self._version
        if version.is_set:
            info, entry, problem = self._set_entry()
            if entry is None:
                return None, None, 0, (), problem or "the set cannot be read"
            document = entry.document
            counts = [len(animation.frames) for animation in document.body.animations]
            sequences = {item['id']: bytes(item['data']) for item in document.seq_animation_data['seq_animation_data']}
            return counts, sequences, 1, tuple(seq_id for seq_id in sequences if seq_id != 1), problem
        weapon = self._current_weapon()
        if weapon is None:
            return None, None, 0, (), "open one of Squall's weapon files (d0w000-006.dat)"
        # the game counts the frames of the body's animations (the weapon's are the same, in lockstep)
        source = self._body.enemy if self._body is not None else weapon.enemy
        counts = [len(animation.frames) for animation in source.animation_data.animations]
        sequences = sequence_dict_from_section(weapon.enemy.seq_animation_data)
        return counts, sequences, version.seq_id, (), ""

    def _load_version(self, keep_cursor=False):
        self._stop_play()
        self.timing = None
        problem = ""
        if self._version is not None:
            counts, sequences, seq_id, related, problem = self._frame_counts_and_sequences()
            if counts is not None:
                try:
                    self.timing = GunbladeTiming(self.vm, sequences, counts, seq_id, real30=self.real30_check.isChecked(),
                                                 effect_id=self._version.effect_id, related_seq_ids=related)
                except Exception as error:   # noqa: BLE001 - shown, not raised
                    self.timing, problem = None, f"cannot be read: {error}"
        if not keep_cursor:
            self._cursor = 0
        self._show_timing(problem)
        self._update_view()

    def _show_timing(self, problem=""):
        timing = self.timing
        swings = self._swings() if timing is not None else []
        self._swing_list = swings
        self.timeline.set_timing(timing, swings)
        self.timeline.set_cursor(self._cursor)
        self.table.blockSignals(True)
        selected = self.timeline.selected
        self.table.setRowCount(0)
        if timing is not None:
            self.table.setRowCount(len(timing.hits))
            for row, hit in enumerate(timing.hits):
                self._fill_row(row, hit, swings[row] if row < len(swings) else None)
            if timing.hits:
                self.table.selectRow(min(selected, len(timing.hits) - 1))
        self.table.blockSignals(False)
        notes = [note for note in (problem, timing.problem if timing else "") if note]
        if timing is not None and self._version is not None and not self._version.is_set:
            notes.append("The Attack's run to the target lasts as long as the distance needs: the timeline shows "
                         "the preview's assumed distance.")
        self.note_label.setText("\n".join(notes))
        self._describe()
        self._update_buttons()

    def _fill_row(self, row, hit, swing):
        timing = self.timing
        unit = units_per_frame(timing.real30)

        def relative(clock):
            return hit.offset_from_anim(clock)

        def item(text, tooltip=""):
            cell = QTableWidgetItem(text)
            cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if tooltip:
                cell.setToolTip(tooltip)
            return cell

        self.table.setItem(row, COL_HIT, item(str(hit.index + 1)))
        anim = "?" if hit.anim_id is None else f"{hit.anim_id} ({hit.anim_frames} frames)"
        self.table.setItem(row, COL_ANIM, item(anim, "The animation playing when the hit's damage shows"))
        close = QSpinBox()
        close.setRange(-60, 250)
        close.setSingleStep(UNITS_PER_FRAME // unit)
        close.setKeyboardTracking(False)
        offset = relative(hit.close)
        close.setValue(offset // unit if offset is not None else 0)
        close.setEnabled(offset is not None)
        close.setToolTip("The frame of the hit's animation the window closes on (the hit is applied then); R1 is\n"
                         f"critical for the {CRITICAL_UNITS} units ({ms(CRITICAL_UNITS):.0f} ms) before. Vanilla: 2 "
                         f"(15 fps frames). It moves by whole game frames ({UNITS_PER_FRAME // unit} here).")
        close.valueChanged.connect(partial(self._on_close_spin, hit.index))
        self.table.setCellWidget(row, COL_CLOSE, close)
        critical = relative(hit.critical_from), relative(hit.close)
        self.table.setItem(row, COL_CRITICAL, item("?" if critical[0] is None else
                                                   f"{ms(critical[0]):.0f} to {ms(critical[1]):.0f}",
                                                   f"Window {ms(hit.open):.0f}-{ms(hit.close):.0f} ms after the trigger"))
        site = hit.damage_sites[0] if hit.damage_sites else None
        if site is not None:
            damage = QSpinBox()
            damage.setRange(1, 127)
            damage.setKeyboardTracking(False)
            damage.setValue(site.value)
            what = ("C1 nn before B7: the number shows on the animation's frame nn - 1" if site.kind == 'frame'
                    else "B9 nn: the number shows nn frames after the wait starts")
            damage.setToolTip(f"{what} ({len(hit.damage_sites)} sequence(s))")
            damage.valueChanged.connect(partial(self._on_damage_spin, hit.index))
            self.table.setCellWidget(row, COL_DAMAGE, damage)
            follow = QCheckBox()
            follow.setChecked(self._follow.get((self._version.key, hit.index), True))
            follow.setToolTip("The damage byte follows the window: the number shows a little after it closes")
            follow.toggled.connect(partial(self._on_follow_toggled, hit.index))
            holder = QWidget()
            holder_layout = QHBoxLayout(holder)
            holder_layout.setContentsMargins(0, 0, 0, 0)
            holder_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            holder_layout.addWidget(follow)
            self.table.setCellWidget(row, COL_FOLLOW, holder)
        else:
            self.table.setItem(row, COL_DAMAGE, item("-", "Not timed by a byte this tool knows"))
            self.table.setItem(row, COL_FOLLOW, item(""))
        if hit.apply is not None:
            after = hit.apply - hit.close
            cell = item(f"{ms(after):+.0f}", "Before the window closes, the number shown is 0 or the previous hit's"
                        if after < 0 else "")
            if after < 0:
                cell.setForeground(Qt.GlobalColor.red)
            self.table.setItem(row, COL_SHOWS, cell)
        else:
            self.table.setItem(row, COL_SHOWS, item("?"))
        if swing is not None and hit.anim_start is not None:
            self.table.setItem(row, COL_SWING, item(f"{ms(relative(swing[0])):.0f} to {ms(relative(swing[1])):.0f}",
                                                    "The gunblade turning fast (40 % of its peak or more)"))
        else:
            self.table.setItem(row, COL_SWING, item("-", "Open a gunblade file to see the swing"))
        cut = hit.cut
        if cut is not None and hit.anim_start is not None:
            self.table.setItem(row, COL_CUT, item(f"{ms(relative(cut[0])):.0f} to {ms(relative(cut[1])):.0f}",
                                                  "The cut the effect draws (HitLeadTicks), lit about 133 ms"))
        else:
            self.table.setItem(row, COL_CUT, item("-"))

    def _swings(self) -> list:
        """The gunblade's swing into each hit, from the weapon animations as they play."""
        weapon = self._current_weapon()
        if weapon is None:
            return []
        bones = weapon.enemy.bone_data.bones
        if self._version.is_set:
            _info, entry, _problem = self._set_entry()
            section = entry.document.weapon if entry is not None else None
        else:
            section = weapon.enemy.animation_data
        if section is None or not section.animations:
            return []
        cache = {}

        def direction_of(anim_id, frame):
            if section is None or not 0 <= anim_id < len(section.animations):
                return None
            if anim_id not in cache:
                try:
                    cache[anim_id] = blade_directions(section.animations[anim_id].frames, bones)
                except Exception:   # noqa: BLE001 - another skeleton: no swing
                    cache[anim_id] = []
            directions = cache[anim_id]
            return directions[frame] if 0 <= frame < len(directions) else None

        try:
            return swing_clocks(self.timing, direction_of)
        except Exception:   # noqa: BLE001
            return []

    def _describe(self):
        version = self._version
        if version is None:
            self.source_label.setText("Open Squall's weapon files (d0w000-006.dat) for his Attack, and the FF8 exe or "
                                      "FFNx effect_NNN.animset files (Import complementary) for the Renzokuken.")
            return
        if version.is_set:
            info, entry, problem = self._set_entry()
            where = "" if entry is None else (f"{entry.kind}: {entry.path}" + (" (edited, not saved)" if entry.modified else ""))
            self.source_label.setText(f"{info.label if info else version.label} - {where or problem}")
        else:
            index = self._current_weapon_index()
            path = self.weapon_bindings[index].current_path if index is not None else ""
            edited = " (edited, not saved)" if self._weapon_modified else ""
            self.source_label.setText(f"{version.label} - {path}{edited}")

    def _update_buttons(self):
        has = self.timing is not None and bool(self.timing.hits)
        self.earlier_button.setEnabled(has)
        self.later_button.setEnabled(has)
        self.timing_anim_button.setVisible(self._version is not None and self._version.is_set)
        self.revert_button.setEnabled(self._is_version_modified())

    def _is_version_modified(self) -> bool:
        if self._version is None:
            return False
        if self._version.is_set:
            info = exeanimset.anim_set_info(self._version.effect_id)
            return info is not None and self.source.is_modified(info)
        return bool(self._weapon_modified)

    # ------------------------------------------------------------------ edits
    def _selected_hit(self) -> int:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        return rows[0].row() if rows else self.timeline.selected

    def _on_table_selection(self):
        index = self._selected_hit()
        self.timeline.set_selected(index)

    def _select_row(self, index):
        self.table.selectRow(index)

    def _on_close_spin(self, index, value):
        hit = self.timing.hits[index]
        unit = units_per_frame(self.timing.real30)
        wanted = hit.anim_start + value * unit
        self._move_window(index, wanted - hit.close)

    def _move_selected(self, units):
        if self.timing is not None and self.timing.hits:
            self._move_window(self._selected_hit(), units)

    def move_window(self, index, units) -> bool:
        """Move hit `index`'s window by `units` (rounded to whole frames). False when refused (said)."""
        return self._move_window(index, units)

    def _move_window(self, index, units) -> bool:
        if self.timing is None or not 0 <= index < len(self.timing.hits):
            return False
        units = int(round(units / UNITS_PER_FRAME)) * UNITS_PER_FRAME
        if not units:
            self._show_timing()
            return False
        try:
            self.timing.move_window(index, units)
        except GunbladeError as error:
            if self._version.is_set and "timing animation" in str(error) and QMessageBox.question(
                    self, "Gunblade", f"{error}.\n\nAdd a 1-frame timing animation to the set (never played) "
                    "and move the window?") == QMessageBox.StandardButton.Yes and self.add_timing_animation(quiet=True):
                return self._move_window(index, units)
            QMessageBox.warning(self, "Gunblade", f"Hit {index + 1}'s window cannot move there:\n{error}")
            self._show_timing()
            return False
        for other in range(len(self.timing.hits)):
            if self._follow.get((self._version.key, other), True):
                self.timing.follow_damage(other)
        self._commit()
        return True

    def _on_damage_spin(self, index, value):
        if self.timing is None:
            return
        try:
            self.timing.set_damage_value(index, value)
        except GunbladeError as error:
            QMessageBox.warning(self, "Gunblade", str(error))
            self._show_timing()
            return
        self._follow[(self._version.key, index)] = False
        self._commit()

    def _on_follow_toggled(self, index, checked):
        self._follow[(self._version.key, index)] = checked
        if checked and self.timing is not None and self.timing.follow_damage(index):
            self._commit()

    def set_damage(self, index, value):
        self._on_damage_spin(index, value)

    def _commit(self):
        """Put the timing's sequences (and frame counts) back into the version's file, marked edited."""
        timing = self.timing
        if self._version.is_set:
            info, entry, _problem = self._set_entry()
            for item in entry.document.seq_animation_data['seq_animation_data']:
                if item['id'] in timing.sequence_by_id:
                    item['data'] = bytearray(timing.sequence_by_id[item['id']])
            self.source.mark_modified(info)
        else:
            weapon_index = self._current_weapon_index()
            seq_id = self._version.seq_id
            weapon = self._weapons[weapon_index]
            old = sequence_dict_from_section(weapon.enemy.seq_animation_data).get(seq_id)
            new = bytes(timing.sequence_by_id[seq_id])
            targets = [weapon_index]
            if self.all_weapons_check.isChecked():
                for other, manager in self._weapons.items():
                    if other != weapon_index and sequence_dict_from_section(
                            manager.enemy.seq_animation_data).get(seq_id) == old:
                        targets.append(other)
            for target in targets:
                for item in self._weapons[target].enemy.seq_animation_data['seq_animation_data']:
                    if item['id'] == seq_id:
                        item['data'] = bytearray(new)
                self._weapon_changes.setdefault(target, {})[seq_id] = new
                self._weapon_modified.add(target)
        self._refresh_versions_labels()
        self._show_timing()
        self.data_changed.emit()

    def add_timing_animation(self, quiet=False) -> bool:
        """Add a 1-frame animation to the shown set's body (and weapon) animations: never played, it only
        lets the trigger lists count any number of frames."""
        if self._version is None or not self._version.is_set:
            return False
        info, entry, problem = self._set_entry()
        if entry is None:
            return False
        document = entry.document
        if document.foreign_body_animations:
            QMessageBox.warning(self, "Gunblade", "This set keeps animations of another skeleton after the body "
                                "ones: an animation cannot be added")
            return False
        if self.timing is not None and any(len(animation.frames) == 1 for animation in document.body.animations):
            if not quiet:
                QMessageBox.information(self, "Gunblade", "The set already has a 1-frame animation.")
            return False
        for pool in (document.body, document.weapon):
            if pool is None or not pool.animations:
                continue
            animation = copy.deepcopy(pool.animations[0])
            animation.frames = animation.frames[:1]
            animation.original_tail = b""
            if hasattr(animation, '_recompute_frame_storage_types'):
                animation._recompute_frame_storage_types()
            pool.animations.append(animation)
            pool.nb_animations = len(pool.animations)
        self.source.mark_modified(info)
        self._load_version(keep_cursor=True)
        self._refresh_versions_labels()
        return True

    def _revert(self):
        if self._version is None:
            return
        if self._version.is_set:
            info = exeanimset.anim_set_info(self._version.effect_id)
            entry = self.source.entry(info)
            if entry is not None:
                self.source._open.pop(info, None)   # read again on use
                self.source.documents_changed.emit()
        else:
            for index in list(self._weapon_modified):
                path = self.weapon_bindings[index].current_path
                if path:
                    self._on_weapon_opened(index, path)
            return
        self._load_version(keep_cursor=True)
        self._refresh_versions_labels()

    # ------------------------------------------------------------------ 3D view and playback
    def _drop_views(self):
        for view, _holder in self._views.values():
            self.view_stack.removeWidget(view)
            view.deleteLater()
        self._views = {}

    def _view_for_version(self):
        """(Ifrit3DWidget, holder) showing the version's animations on Squall, built on first use."""
        if self._body is None or self._version is None:
            return None, None
        kind = 'set' if self._version.is_set else 'dat'
        if kind in self._views:
            return self._views[kind]
        from Ifrit.Ifrit3D.ifrit3dwidget import Ifrit3DWidget
        holder = None
        weapon = self._current_weapon()
        if kind == 'set':
            from Ifrit.IfritAnimSet.animsetview import AnimSetHolder, AnimSetManagerView
            holder = AnimSetHolder()
            manager = AnimSetManagerView(self._body, holder, 'body')
            options = [("Gunblade", AnimSetManagerView(weapon, holder, 'weapon'))] if weapon is not None else []
        else:
            manager = self._body
            options = [("Gunblade", weapon)] if weapon is not None else []
        try:
            view = Ifrit3DWidget(manager, show_controls=False)
        except Exception:   # noqa: BLE001 - no GL here (tests): no 3D view
            return None, None
        view._gunblade_options = options
        self.view_stack.addWidget(view)
        self._views[kind] = (view, holder)
        return view, holder

    def _update_view(self):
        view, holder = self._view_for_version()
        if view is None:
            self.view_stack.setCurrentWidget(self.view_placeholder)
            self._show_cursor()
            return
        if holder is not None:
            _info, entry, _problem = self._set_entry()
            document = entry.document if entry is not None else None
            if document is not None:
                document.bind_skeleton('body', self._body.enemy.bone_data)
                weapon = self._current_weapon()
                if weapon is not None and document.weapon is not None:
                    document.bind_skeleton('weapon', weapon.enemy.bone_data)
            holder.document = document
        view.load_file()
        view.set_weapon_options(view._gunblade_options, 0)
        self.view_stack.setCurrentWidget(view)
        self._current_view_anim = None
        self._show_cursor()

    def _frame_at(self, clock):
        timing = self.timing
        if timing is None or timing.bake is None or not timing.bake.frame_list:
            return None
        index = timing.frame_of_clock(clock)
        frames = timing.bake.frame_list
        return frames[max(0, min(index, len(frames) - 1))]

    def _on_cursor_changed(self, clock):
        self._cursor = clock
        self._show_cursor()

    def _show_cursor(self):
        timing = self.timing
        frame = self._frame_at(self._cursor)
        self.trigger_bar.set_state(timing if (self._version is not None and self._version.is_set) else None, self._cursor)
        self.trigger_bar.setVisible(self._version is not None and self._version.is_set)
        if frame is None:
            self.frame_label.setText("")
            return
        anim = "-" if frame.anim_id is None else f"animation {frame.anim_id}, frame {frame.anim_frame}"
        self.frame_label.setText(f"{ms(self._cursor):.0f} ms after the trigger - {anim}")
        view = self.view_stack.currentWidget()
        if view is self.view_placeholder or frame.anim_id is None:
            return
        try:
            if getattr(self, '_current_view_anim', None) != frame.anim_id:
                view.set_animation(frame.anim_id)
                self._current_view_anim = frame.anim_id
            view.set_frame(min(frame.anim_frame or 0, max(view.get_max_frames() - 1, 0)))
        except Exception:   # noqa: BLE001 - an animation the model cannot show
            pass

    def _toggle_play(self):
        if self._playing.isActive():
            self._stop_play()
            return
        if self.timing is None:
            return
        fps = 30 if self.timing.real30 else 15
        self._playing.start(1000 // fps)
        self.play_button.setText("Pause")

    def _stop_play(self):
        self._playing.stop()
        self.play_button.setText("Play")

    def _play_step(self):
        if self.timing is None:
            self._stop_play()
            return
        unit = units_per_frame(self.timing.real30)
        end = self.timeline._span[1]
        self._cursor = self._cursor + unit if self._cursor + unit <= end else 0
        self.timeline.set_cursor(self._cursor)
        self._show_cursor()
