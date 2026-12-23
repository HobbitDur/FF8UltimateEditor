"""Gunblade: when Squall's R1 gives a critical hit, for his Attack and every Renzokuken, seen and moved
per hit, on vanilla data. Named after Squall's weapon.

Everything comes from the game's own data (FF8GameData/dat/gunbladetrigger.py says how the game times a
window): the Renzokuken versions from their battle anim sets (the FF8 exe, or FFNx effect_NNN.animset
files, as Ifrit's "Exe - Limit anim." tab reads them), the Attack from Squall's weapon files (d0w000-006,
sequence 13, opened together by one Import entry). Squall's body (d0c000.dat) and a weapon file give the 3D
view. Each window moves by whole frames (the AB list of the action is rewritten: the animations that play
do not change), each hit's damage frame is the byte that times its number, which by default follows the
window (shown a little after it closes, as vanilla does).

The battle: Play runs the action at the game's speed and R1 (the R key or the R1 button) is read
the way the game reads it (FF8GameData/dat/gunbladesim.py): each hit is critical, too early or
normal, the Renzokuken trigger bar is drawn over the 3D view as the game draws it (with icon.sp1's
sprites when opened), and in a scene.out encounter (Import complementary: scene.out and the
monsters' c0mNNN.dat) Squall runs to his target, which shows its reaction, the damage numbers and
the cut (Gunblade/gunbladebattle.py).

Edits stay in memory until Save: a set goes to an .animset file (its own, or a new one for a set read
from the exe: the exe is never written), each edited weapon file is written back."""
import copy
import math
import os
from contextlib import contextmanager
from functools import partial

import numpy as np

from PyQt6.QtCore import QElapsedTimer, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon, QKeySequence, QPixmap, QShortcut, QImage
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
                             QLabel, QMenu, QMessageBox, QPushButton, QSizePolicy, QSpinBox, QSplitter, QStackedWidget,
                             QStyledItemDelegate,
                             QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from Common.filebinding import FileBinding
from Common.fileregistry import FileRegistry
from Common.viewswitch import ViewSwitch
from FF8GameData.dat import exeanimset
from FF8GameData.dat.gunbladetrigger import (ATTACK_SEQUENCE_ID, RENZOKUKEN_VERSIONS,
                                             GunbladeError, GunbladeTiming, blade_directions, ms, swing_clocks,
                                             units_per_frame, UNITS_PER_FRAME, CRITICAL_UNITS,
                                             replace_dat_sequences)
from FF8GameData.dat.sequencebake import sequence_dict_from_section
from Gunblade.gunbladebattle import GunbladeBattle, compose_overlay, facing_yaw, frame_offset, white_image
from Gunblade.gunbladebar import ICON_SP1
from Gunblade.gunbladesound import SoundBank, SoundCue, effect_sound_id, sequence_cues
from Common.gamerender import (SHARED_TEXTURES, TICK_OF_FIRST_FRAME, TICK_OF_SEQUENCE_ALONE, GameRender,
                               effect_texture_name, staged_model)
from Gunblade.gunbladefiles import find_game_files
from Gunblade.gunbladetimeline import HINT, GunbladeTimelineWidget, frames_text
from Ifrit.IfritAnimSet.ifritanimsetwidget import AnimSetSource, SOURCE_FILE, SOURCE_EXE, ANIM_SET_FILE_NAME

BODY_FILE = "d0c000.dat"
WEAPON_NAMES = ("Revolver", "Shear Trigger", "Cutting Trigger", "Flame Saber", "Twin Lance", "Punishment",
                "Lion Heart")
WEAPON_FILES = tuple(f"d0w{index:03d}.dat" for index in range(len(WEAPON_NAMES)))
ATTACK = "attack"
WEAPONS_IMPORT_LABEL = "Squall's gunblades (d0w000-d0w006.dat)"
REAL30_SIZE_RATIO = 1.3      # a set this much bigger than the vanilla one was converted to 30 fps
SCENE_FILE = "scene.out"
AUDIO_FILE = "audio.fmt"
MAGIC_FOLDER_KEY = "gunblade/magic"
MONSTER_FOLDER_KEY = "gunblade/monsters"
GAME_FOLDER_KEY = "gunblade/game"
GAME_CLOCK_HZ = 60           # the trigger clock: one unit per 60 Hz update
R1_KEY = "R"
OUTCOME_TEXT = {"critical": "Critical", "early": "Too early", "none": "No press"}

# (header, tooltip): the times are the timeline's, in ms from the trigger
COLUMNS = (("Hit", "The hit, in the order they land"),
           ("R1 critical", "When a press of R1 is a critical hit, on the timeline"),
           ("Moved", "How far its window is from where the file has it, in frames (67 ms each)"),
           ("Swing", "When the gunblade swings into the hit: it does not move with the window"),
           ("Cut", "The cut a Renzokuken's effect draws: it moves with the window"),
           ("Damage", "When the damage number shows"),
           ("Byte", "The byte of the file that times the damage number"),
           ("Follow", "The damage follows the window: its number always shows just after the window closes"),
           ("Your R1", "What your R1 did on this hit, with the sample damage"))
(COL_HIT, COL_CRITICAL, COL_MOVED, COL_SWING, COL_CUT, COL_SHOWS, COL_DAMAGE, COL_FOLLOW,
 COL_R1) = range(len(COLUMNS))
CAMERA_ANGLES = (10., 125.)  # the 3D view's tilt and turn at first: from the side, the swing and the enemy both seen
VIEW_MIN_WIDTH = 520         # the 3D view beside the table
VIEW_ANGLE = 45.             # FF8OpenWidget's perspective, top to bottom
MODEL_HEIGHT = 1700          # Squall's height, battle units
SPEEDS = (("Full speed", 100), ("Half speed", 50), ("Quarter speed", 25))
UNDO_DEPTH = 200
EXE_NAMES = tuple(f"ff8_{language}.exe" for language in ("en", "fr", "gr", "it", "sp", "jp"))
MESSAGE_STYLE = {"info": "", "warning": "color:#C0392B;"}


class RoomyDelegate(QStyledItemDelegate):
    """Cells a little wider than their text: the selected row's marks do not cover it."""

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setWidth(size.width() + 14)
        return size


class MovedSpin(QSpinBox):
    """A window's move in frames from the file's place: "+2", "0", "-1"."""

    def textFromValue(self, value):
        return f"{value:+d}" if value else "0"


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


VERSIONS = ([_Version(ATTACK, "Attack", seq_id=ATTACK_SEQUENCE_ID)]
            + [_Version(effect_id, label, effect_id=effect_id)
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
        self.source.changed.connect(self._on_source_changed)
        self.body_binding = FileBinding(BODY_FILE, file_registry, load_callback=self._on_body_opened,
                                        read_only=True, complementary=True, file_filter="d0c00*.dat")
        self.body_binding.file_closed.connect(lambda _path: self._on_body_closed())
        self.weapon_bindings = []
        for index, name in enumerate(WEAPON_FILES):
            binding = FileBinding(name, file_registry, load_callback=partial(self._on_weapon_opened, index),
                                  save_callback=partial(self._save_weapon, index))
            binding.file_closed.connect(partial(self._on_weapon_closed, index))
            self.weapon_bindings.append(binding)
        self.scene_binding = FileBinding(SCENE_FILE, file_registry, read_only=True, complementary=True)
        self.icon_binding = FileBinding(ICON_SP1, file_registry, load_callback=self._on_icons_opened,
                                        read_only=True, complementary=True, file_filter="icon.sp1")
        self.icon_binding.file_closed.connect(lambda _path: self._on_icons_opened(""))
        self.audio_binding = FileBinding(AUDIO_FILE, file_registry, load_callback=self._on_audio_opened,
                                         read_only=True, complementary=True, file_filter="audio.fmt")
        self.audio_binding.file_closed.connect(lambda _path: self._on_audio_opened(""))
        self.sounds = SoundBank()
        self.textures_binding = FileBinding(SHARED_TEXTURES, file_registry, read_only=True, complementary=True,
                                            load_callback=lambda _path: self._request_game_render(),
                                            file_filter="a8def.tim")
        self.game = GameRender(self)
        self.game.changed.connect(self._on_game_render_changed)
        self._game_timer = QTimer(self)
        self._game_timer.setSingleShot(True)
        self._game_timer.setInterval(250)
        self._game_timer.timeout.connect(self._record_game_render)
        self._sound_cues = []         # SoundCue of the shown action
        self._monster_paths = []      # the encounter's monsters (c0mNNN.dat) the user opened
        self.battle = GunbladeBattle(self)
        self.battle.changed.connect(self._on_results_changed)
        self._body = None             # IfritManager of d0c000
        self._weapons = {}            # weapon index -> IfritManager
        self._weapon_modified = set()
        self._weapon_changes = {}     # weapon index -> {sequence id: bytes} not saved yet
        self._version = None
        self.timing = None
        self._follow = {}             # (version key, hit index) -> damage follows the window
        self._file_damage = {}        # (version key, hit index) -> its damage byte as read from the file
        self._saved = {}              # version key -> its state (_capture_state) in its file
        self._added_animations = {}   # version key -> timing animations added to its set here
        self._undo_list, self._redo_list = [], []     # (version key, state before, state after)
        self._speed = 100             # Play's speed, %
        self._table_stretch = None    # the last column's own width (_fit_table)
        self._views = {}              # 'set' / 'dat' -> (Ifrit3DWidget, holder or None)
        self._cursor = 0
        self._playing = QTimer(self)
        self._playing.setTimerType(Qt.TimerType.PreciseTimer)
        self._playing.timeout.connect(self._play_step)
        self._play_clock = QElapsedTimer()
        self._play_from = 0
        self._context_key = None      # the encounter placement the timing was baked for
        self._counting_again = False
        self._batch = 0               # files being opened together: shown once, at the end (_together)
        self._batch_waits = False

        # ---- top row
        self.version_selector = QComboBox()
        self.version_selector.setToolTip("Squall's Attack, or one of his Renzokuken: the number of hits is drawn by the\n"
                                         "game, some bosses have their own.")
        self.version_selector.currentIndexChanged.connect(self._on_version_selected)
        self.weapon_selector = QComboBox()
        self.weapon_selector.setToolTip("The gunblade in Squall's hand.")
        self.weapon_selector.currentIndexChanged.connect(self._on_weapon_selected)
        self.all_weapons_check = QCheckBox("Change every gunblade")
        self.all_weapons_check.setChecked(True)
        self.all_weapons_check.setToolTip("Attack: change the same sequence in every opened weapon file whose\n"
                                          "sequence is the same as the shown one (vanilla: all of Squall's gunblades).")
        self.real30_check = QCheckBox("30 fps animations")
        self.real30_check.setToolTip("The animations were converted to 30 fps (FFNx True30FPS): FF8Battle30 counts\n"
                                     "half their frames for the windows. Guessed from the files; change it if wrong.")
        self.real30_check.toggled.connect(lambda _checked: self._load_version(keep_cursor=True))
        top = QHBoxLayout()
        top.addWidget(QLabel("Action:"))
        top.addWidget(self.version_selector, 2)
        top.addWidget(QLabel("Gunblade:"))
        top.addWidget(self.weapon_selector, 1)
        top.addWidget(self.all_weapons_check)
        top.addWidget(self.real30_check)
        self.files_button = QPushButton("Files")
        self.files_button.setToolTip("Which game files are opened, what each one shows, and where to open them")
        self.files_button.clicked.connect(self._show_files_menu)
        top.addWidget(self.files_button)

        self.source_label = QLabel()
        self.source_label.setWordWrap(True)
        self.source_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        # ---- 3D view (built on first use) and the hit table
        self.view_stack = QStackedWidget()
        self.view_placeholder = QWidget()
        self.welcome_label = QLabel()
        self.welcome_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.welcome_label.setWordWrap(True)
        self.find_button = QPushButton("Choose the folder of the game files...")
        self.find_button.setToolTip("The folder the game's files were extracted to: everything Gunblade uses is found in it\n"
                                    "and opened (the exe, Squall, his gunblades, the monsters, the sounds...).")
        self.find_button.clicked.connect(self.open_game_folder)
        self.again_button = QPushButton()        # the folder of last time, in one click
        self.again_button.clicked.connect(lambda: self.open_game_folder(self.file_registry.last_folder(GAME_FOLDER_KEY)))
        placeholder_layout = QVBoxLayout(self.view_placeholder)
        placeholder_layout.addStretch(1)
        placeholder_layout.addWidget(self.welcome_label)
        placeholder_layout.addWidget(self.again_button, 0, Qt.AlignmentFlag.AlignHCenter)
        placeholder_layout.addWidget(self.find_button, 0, Qt.AlignmentFlag.AlignHCenter)
        placeholder_layout.addStretch(1)
        self.view_stack.addWidget(self.view_placeholder)
        self.game_label = QLabel()
        self.game_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.game_label.setMinimumSize(320, 224)
        self.game_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)   # not its picture's size
        self.game_label.setStyleSheet("background:#111;")
        self.view_stack.addWidget(self.game_label)
        self.play_button = QPushButton("Play")
        self.play_button.setToolTip("Play the action from the cursor, Space too (from the start: the R1 presses are\n"
                                    "cleared). Press R1 (the R key, or the R1 button) as in the game.")
        self.speed_combo = QComboBox()
        for label, speed in SPEEDS:
            self.speed_combo.addItem(label, speed)
        self.speed_combo.setToolTip("Slower, to see where the swing and the window meet (the sounds play at full speed only)")
        self.speed_combo.currentIndexChanged.connect(self._on_speed_changed)
        self.play_button.clicked.connect(self._toggle_play)
        self.r1_button = QPushButton(f"R1  ({R1_KEY} key)")
        self.r1_button.setToolTip(f"Press R1 now (key {R1_KEY}): read as the game reads it. The first press while a hit\n"
                                  "waits decides it: in the window's last 200 ms a critical, before that too early.")
        self.r1_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.r1_button.pressed.connect(self.press_r1)
        self.clear_r1_button = QPushButton("Clear")
        self.clear_r1_button.setToolTip("Forget the R1 presses")
        self.clear_r1_button.clicked.connect(self.battle.clear_presses)
        self.damage_spin = QSpinBox()
        self.damage_spin.setRange(1, 9999)
        self.damage_spin.setValue(self.battle.base_damage)
        self.damage_spin.setPrefix("Damage ")
        self.damage_spin.setToolTip("A sample damage for a normal hit (not the formula: no stats). A critical one does\n"
                                    "1.5 times it: the game's factor is CRIT_DAMAGE / 20 + 2, 2 normal, 3 critical.")
        self.damage_spin.valueChanged.connect(self._on_damage_sample)
        self.dies_check = QCheckBox("Last hit kills")
        self.dies_check.setToolTip("Renzokuken: the target shows a reaction (its sequence 4) only on the last hit,\n"
                                   "and only when that hit kills it; the other hits show none.")
        self.dies_check.toggled.connect(self._on_dies_toggled)
        self.hud_check = QCheckBox("R1 window")
        self.hud_check.setChecked(True)
        self.hud_check.setToolTip("Show over the 3D view the R1 window of the hit R1 is for: the view is framed while\n"
                                  "it is open (bright green in its critical part), and top left the hit, its state and\n"
                                  "a bar (the window, its critical part, your press, the cursor). The tool's, not the\n"
                                  "game's: the game shows nothing for the Attack.")
        self.hud_check.toggled.connect(lambda _checked: self._show_cursor())
        self.follow_check = QCheckBox("Follow camera")
        self.follow_check.setChecked(True)
        self.follow_check.setToolTip("3D view: Squall and the enemy stay in the middle. Drag to turn, the wheel zooms.")
        self.follow_check.toggled.connect(lambda _checked: self._show_cursor())
        self.sound_check = QCheckBox("Sound")
        self.sound_check.setToolTip("Play the action's sounds with Play: the sequence's sound commands and a\n"
                                    "Renzokuken's effect sound (one sample holding every slash, started with the\n"
                                    "action). Import complementary audio.fmt (audio.dat beside it).")
        self.sound_check.setEnabled(False)
        self.view_switch = ViewSwitch("3D", "Game")
        self.view_switch.setToolTip("What the view shows; a click changes it.\n"
                                   "3D: the models, seen from anywhere (drag to turn); the encounter is picked there.\n"
                                   "Game: the action as the game draws it: Fujin's effect recorder runs the game's own code on the\n"
                                   "opened exe, with the shown set or weapon file (unsaved edits too), the gunblade and\n"
                                   "the encounter. A Renzokuken: its effect (the trail, the slashes, the flashes, its camera;\n"
                                   "needs its texture - Import complementary: Effect textures, the magic folder). The Attack:\n"
                                   "its sequence alone (the run, the swing, the hit spark). a8def.tim for the shared effect\n"
                                   "textures. Recorded again after each edit.")
        self.view_switch.toggled.connect(self._on_game_toggled)
        self.r1_shortcut = QShortcut(QKeySequence(R1_KEY), self)
        self.r1_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.r1_shortcut.setAutoRepeat(False)      # held down: one press, as a pad button
        self.r1_shortcut.activated.connect(self.press_r1)
        self.frame_label = QLabel()
        self.bar_label = QLabel()      # the bar when there is no 3D view to draw it over
        self.bar_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        view_side = QWidget()
        view_layout = QVBoxLayout(view_side)
        view_layout.setContentsMargins(0, 0, 0, 0)
        view_layout.addWidget(self.view_switch, 0, Qt.AlignmentFlag.AlignHCenter)
        view_layout.addWidget(self.view_stack, 1)
        play_row = QHBoxLayout()
        play_row.addWidget(self.play_button)
        play_row.addWidget(self.speed_combo)
        play_row.addWidget(self.r1_button)
        play_row.addWidget(self.clear_r1_button)
        play_row.addStretch(1)
        play_row.addWidget(self.follow_check)
        play_row.addWidget(self.hud_check)
        play_row.addWidget(self.sound_check)
        view_layout.addLayout(play_row)
        view_layout.addWidget(self.frame_label)
        view_layout.addWidget(self.bar_label)

        self.table = QTableWidget(0, len(COLUMNS))
        for column, (name, tooltip) in enumerate(COLUMNS):
            header = QTableWidgetItem(name)
            header.setToolTip(tooltip)
            self.table.setHorizontalHeaderItem(column, header)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setItemDelegate(RoomyDelegate(self.table))
        self.table.itemSelectionChanged.connect(self._on_table_selection)
        self.table.cellClicked.connect(self._on_hit_clicked)
        self.align_button = QPushButton("Align to swing")
        self.align_button.setToolTip("Move the selected hit's window onto the gunblade's swing: R1 gets critical one frame\n"
                                     "before the blade stops")
        self.align_button.clicked.connect(lambda: self.align_to_swing([self._selected_hit()]))
        self.align_all_button = QPushButton("Align every hit")
        self.align_all_button.setToolTip("The same for every hit of this action")
        self.align_all_button.clicked.connect(lambda: self.align_to_swing())
        self.undo_button = QPushButton("Undo")
        self.undo_button.setToolTip("Undo the last change (Ctrl+Z)")
        self.undo_button.clicked.connect(self.undo)
        self.redo_button = QPushButton("Redo")
        self.redo_button.setToolTip("Do it again (Ctrl+Y)")
        self.redo_button.clicked.connect(self.redo)
        self.revert_button = QPushButton("Back to file")
        self.revert_button.setToolTip("Put this action back as its file has it (Undo brings your changes back)")
        self.revert_button.clicked.connect(self._revert)
        edit_row = QHBoxLayout()
        edit_row.addWidget(self.align_button)
        edit_row.addWidget(self.align_all_button)
        edit_row.addStretch(1)
        edit_row.addWidget(self.undo_button)
        edit_row.addWidget(self.redo_button)
        edit_row.addWidget(self.revert_button)
        self.message_label = QLabel()          # what the last edit did, or why it could not
        self.message_label.setWordWrap(True)
        self.note_label = QLabel()             # what to know about the shown action
        self.note_label.setWordWrap(True)
        self.battle_stack = QStackedWidget()   # each 3D view's encounter panel
        self.battle_stack.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        sample_row = QHBoxLayout()
        sample_row.setContentsMargins(22, 0, 0, 0)
        sample_row.addWidget(self.damage_spin)
        sample_row.addWidget(self.dies_check)
        sample_row.addStretch(1)
        self.sample_box = QWidget()
        self.sample_box.setLayout(sample_row)
        table_side = QWidget()
        table_layout = QVBoxLayout(table_side)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.addWidget(self.table)
        table_layout.addLayout(edit_row)
        table_layout.addWidget(self.message_label)
        table_layout.addWidget(self.note_label)
        table_layout.addWidget(self.battle_stack)
        table_layout.addWidget(self.sample_box)
        table_layout.addStretch(1)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(view_side)
        splitter.addWidget(table_side)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setChildrenCollapsible(False)
        self.splitter, self._splitter_moved = splitter, False
        splitter.splitterMoved.connect(lambda _position, _index: setattr(self, '_splitter_moved', True))

        self.timeline = GunbladeTimelineWidget()
        self.timeline.cursor_changed.connect(self._on_cursor_changed)
        self.timeline.hit_selected.connect(self._select_row)
        self.timeline.window_moved.connect(self._move_window)
        self.timeline.align_requested.connect(lambda index: self.align_to_swing([index]))
        self.timeline.put_back_requested.connect(self.put_back)
        self.timeline.play_requested.connect(self._toggle_play)
        self.timeline.limits = self._limits
        self.hint_label = QLabel(HINT)
        self.hint_label.setStyleSheet("color:gray;")
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        for wide in (self.hint_label, self.frame_label):     # cut rather than keep the window wide
            wide.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        for combo in (self.version_selector, self.weapon_selector):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(16)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.source_label)
        layout.addWidget(splitter, 1)
        layout.addWidget(self.timeline)
        layout.addWidget(self.hint_label)

        self._show_battle_panel(None)
        self._refresh_versions()
        with self._together():
            self.source.load_opened_files()
            self.icon_binding.load_opened_file()
            self.audio_binding.load_opened_file()
            self.body_binding.load_opened_file()
            for binding in self.weapon_bindings:
                binding.load_opened_file()

    # ------------------------------------------------------------------ files
    def file_bindings(self):
        return (list(self.weapon_bindings) + self.source.bindings()
                + [self.body_binding, self.scene_binding, self.icon_binding, self.audio_binding, self.textures_binding])

    def complementary_entries(self):
        """Import complementary's lines: the files only read (the exe or anim sets, Squall's body, the
        encounter's scene.out and monsters, the bar's icon.sp1)."""
        entries = [(binding.file_name, (lambda b=binding: b.open_remembered(self)))
                   for binding in self.source.bindings() + [self.body_binding, self.scene_binding, self.icon_binding,
                                                            self.audio_binding, self.textures_binding]]
        entries.insert(0, ("Everything found in a folder...", self.open_game_folder))
        entries.append(("Effect textures (the magic folder)", self.open_magic_folder))
        entries.append(("Encounter monsters (c0mNNN.dat)", self.open_monsters))
        return entries

    # -- every file, in one place
    def _file_lines(self):
        """[(what it is, what it is for, opened?, opener)] of every file the tool uses."""
        weapons = sum(1 for binding in self.weapon_bindings if binding.current_path)
        folder = self.file_registry.last_folder(MAGIC_FOLDER_KEY)
        return [
            ("FF8 exe, or .animset files", "the Renzokuken", self.source.has_data(),
             lambda: self.source.exe_binding.open_remembered(self)),
            (f"Squall's gunblades, d0w000 to d0w006 ({weapons} of {len(WEAPON_FILES)})", "the Attack, and the swings",
             weapons > 0, self.open_weapons),
            ("Squall, d0c000.dat", "the 3D view", bool(self.body_binding.current_path),
             lambda: self.body_binding.open_remembered(self)),
            ("scene.out", "the encounters", bool(self.scene_binding.current_path),
             lambda: self.scene_binding.open_remembered(self)),
            (f"Monsters, c0mNNN.dat ({len(self._monster_paths)})", "the enemies", bool(self._monster_paths),
             self.open_monsters),
            ("icon.sp1", "the trigger bar's own sprites", bool(self.icon_binding.current_path),
             lambda: self.icon_binding.open_remembered(self)),
            ("audio.fmt", "the sounds", bool(self.audio_binding.current_path),
             lambda: self.audio_binding.open_remembered(self)),
            ("The magic folder", "the Game view of a Renzokuken", bool(folder and os.path.isdir(folder)),
             self.open_magic_folder),
            ("a8def.tim", "the Game view's shared effects", bool(self.textures_binding.current_path),
             lambda: self.textures_binding.open_remembered(self)),
        ]

    def _update_files(self):
        """The Files button's count, and what the empty view says."""
        lines = self._file_lines()
        opened = sum(1 for _name, _use, ready, _open in lines if ready)
        self.files_button.setText(f"Files: {opened} of {len(lines)}")
        again = self.file_registry.last_folder(GAME_FOLDER_KEY)
        self.again_button.setVisible(bool(again) and os.path.isdir(again))
        self.again_button.setText(f"Open {again} again")
        if not opened:
            self.welcome_label.setText("Gunblade shows when R1 gives Squall a critical hit, and lets you move it.\n\n"
                                       "Start with the folder your game files were extracted to: what it uses is found in it.\n")
        elif not self.body_binding.current_path or not self._weapons:
            missing = [name for name, _use, ready, _open in lines[1:3] if not ready]
            self.welcome_label.setText("To see the hits in 3D, still needed:\n" + "\n".join(missing) + "\n")
        else:
            self.welcome_label.setText("The 3D view cannot be shown here.")

    def _show_files_menu(self):
        menu = QMenu(self)
        menu.addAction("Find them all in a folder...").triggered.connect(lambda: self.open_game_folder())
        menu.addSeparator()
        for name, use, ready, opener in self._file_lines():
            action = menu.addAction(f"{name}  \u2013  {use}")
            action.setCheckable(True)
            action.setChecked(ready)
            action.triggered.connect(lambda _checked=False, one=opener: (one(), self._update_files()))
        menu.exec(self.files_button.mapToGlobal(self.files_button.rect().bottomLeft()))

    def open_game_folder(self, folder=None):
        """Open every file the tool uses found under a folder (asked when not given). Weapon files with unsaved
        changes stay as they are."""
        if not folder:
            folder = QFileDialog.getExistingDirectory(self, "The folder of the extracted game files",
                                                      self.file_registry.last_folder(GAME_FOLDER_KEY) or os.getcwd())
        if not folder:
            return
        single = [self.body_binding, self.scene_binding, self.icon_binding, self.audio_binding, self.textures_binding]
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            found, monsters, magic = find_game_files(folder, [binding.file_name for binding in single]
                                                     + list(WEAPON_FILES) + list(EXE_NAMES))
            exe = next((found[name] for name in EXE_NAMES if name in found), None)
            if not found and not monsters:
                self._say(f"None of the files Gunblade uses are in {folder}.", "warning")
                return
            self.file_registry.remember_folder(GAME_FOLDER_KEY, folder)
            if magic:
                self.file_registry.remember_folder(MAGIC_FOLDER_KEY, magic)
            if monsters:
                self.set_monster_paths(monsters)
            with self._together(), self.file_registry.batch():
                for binding in single:
                    if binding.file_name.lower() in found:
                        binding.open_path(found[binding.file_name.lower()])
                if exe:
                    self.source.exe_binding.open_path(exe)
                for index, name in enumerate(WEAPON_FILES):
                    if name in found and index not in self._weapon_modified:
                        self.weapon_bindings[index].open_path(found[name])
        finally:
            QApplication.restoreOverrideCursor()
        self._update_files()
        missing = [name for name, _use, ready, _open in self._file_lines() if not ready]
        self._say("Every file was found." if not missing else "Opened what was found. Not found: "
                  + "; ".join(missing) + ".", "info" if not missing else "warning")

    def _say(self, text, kind="info"):
        """What the last action did, or why it could not (under the table: no box to close)."""
        self.message_label.setText(text)
        self.message_label.setVisible(bool(text))
        self.message_label.setStyleSheet(MESSAGE_STYLE[kind])

    def open_monsters(self):
        start = self.file_registry.last_folder(MONSTER_FOLDER_KEY) or os.path.dirname(self.body_binding.current_path)
        paths = QFileDialog.getOpenFileNames(self, "Open the encounter's monsters (c0mNNN.dat)",
                                             start or os.getcwd(), "Monsters (c0m*.dat)")[0]
        if paths:
            self.file_registry.remember_folder(MONSTER_FOLDER_KEY, os.path.dirname(paths[0]))
            self.set_monster_paths(self._monster_paths + [path for path in paths if path not in self._monster_paths])

    def set_monster_paths(self, paths):
        """The monsters the encounter stands (the others are posts)."""
        self._monster_paths = list(paths)
        for view, _holder in self._views.values():
            if view.battle_view is not None:
                view.battle_view.set_model_paths(self._battle_model_paths)
                self._pick_first_encounter(view)
        self._update_files()
        self._show_cursor()

    def _battle_model_paths(self):
        return [path for path in [self.body_binding.current_path] + self._monster_paths if path]

    def open_magic_folder(self):
        """The folder holding the effects' files (magic/): the game render reads the effect's texture there."""
        folder = QFileDialog.getExistingDirectory(self, "The magic folder (the effects' files)",
                                                  self.file_registry.last_folder(MAGIC_FOLDER_KEY) or os.getcwd())
        if folder:
            self.file_registry.remember_folder(MAGIC_FOLDER_KEY, folder)
            self._request_game_render()

    # ------------------------------------------------------------------ the game render
    def _on_game_toggled(self, checked):
        if checked:
            self._request_game_render()
        self._update_view()

    def _request_game_render(self):
        if self.view_switch.isChecked():
            self._game_timer.start()

    def _game_spec(self):
        """(the recording's spec, problem) of the shown version (GameRender.request)."""
        version = self._version
        if version is None:
            return None, "No action shown."
        exe = self.source.exe_path()
        if not exe:
            return None, "The game render runs the game's code: open the FF8 exe (Import complementary)."
        body = self.body_binding.current_path
        index = self._current_weapon_index()
        weapon = self.weapon_bindings[index].current_path if index is not None else ""
        if not body:
            return None, "Open Squall's body (d0c000.dat) for the game render."
        name = (effect_texture_name(exe, version.effect_id, getattr(self.game_data, "resource_folder_json", ""))
                 if version.is_set else None)
        folder = self.file_registry.last_folder(MAGIC_FOLDER_KEY)
        effect_files = {}
        if name:
            path = os.path.join(folder, name) if folder else ""
            if not path or not os.path.isfile(path):
                return None, (f"The effect's texture {name} is needed: Import complementary > Effect textures "
                              f"(the magic folder holding it).")
            effect_files[name] = path
        info = exeanimset.anim_set_info(version.effect_id) if version.is_set else None
        anim_set = None
        if info is not None and self.source.entry(info) is not None:
            try:
                anim_set = (info.en_address, self.set_bytes(info))
            except exeanimset.AnimSetError:
                anim_set = None
        slots, positions, yaws = {0: (body, weapon)}, {0: (0., 0., 1800.)}, {0: 0.}
        target_slot = 3
        target = self._target()
        setup = self._battle_setup()
        if target is not None and setup is not None and setup.context is not None:
            positions[0] = tuple(target[0])
            yaws[0] = facing_yaw(*target[:2])
            paths = {os.path.basename(path).lower(): path for path in self._monster_paths}
            for slot, actor in setup.context.slots.items():
                if slot < 3:
                    continue
                manager = next((manager for manager, one in setup._scene_mesh_actors if one is actor), None)
                name_of = getattr(getattr(manager, "enemy", None), "origin_file_name", "") if manager else ""
                path = paths.get(os.path.basename(str(name_of)).lower()) if name_of else None
                if path:
                    slots[slot] = (path, None)
                positions[slot] = tuple(actor.position)
                yaws[slot] = math.pi
                if actor is setup.context.target or actor is setup.context.caster and actor is not setup._main:
                    target_slot = slot
        spec = dict(effect_id=version.effect_id or 0, exe=exe, effect_files=effect_files,
                    shared_textures=self.textures_binding.current_path or None, slots=slots, positions=positions,
                    yaws=yaws, caster=0, target=target_slot, anim_set=anim_set)
        if not version.is_set:
            # the Attack is no effect: its sequence alone, from the weapon file as edited (unsaved too)
            weapon_manager = self._current_weapon()
            if weapon and weapon_manager is not None:
                staged = staged_model(weapon, sequence_dict_from_section(weapon_manager.enemy.seq_animation_data))
                slots[0] = (body, staged)
            frames = len(self.timing.bake.frame_list) if self.timing is not None and self.timing.bake else 60
            spec.update(cast_sequence=version.seq_id, seq_only=True, ticks=frames + TICK_OF_SEQUENCE_ALONE)
        return spec, ""

    def _record_game_render(self):
        spec, problem = self._game_spec()
        if spec is None:
            self.game.status = problem
            self._on_game_render_changed()
            return
        self.game.request(spec)

    def _on_game_render_changed(self):
        self._show_cursor()

    def _show_game_frame(self, clock):
        """The recorded tick at `clock` with the tool's overlay (the bar, the R1 window, the presses)."""
        timing = self.timing
        image = None
        if timing is not None and self.game.recording is not None:
            offset = TICK_OF_FIRST_FRAME if self._version is not None and self._version.is_set else TICK_OF_SEQUENCE_ALONE
            image = self.game.frame(timing.frame_of_clock(clock) + offset)
        size = self.game_label.size()
        width, height = max(64, size.width()), max(64, size.height())
        canvas = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(Qt.GlobalColor.black)
        from PyQt6.QtGui import QPainter
        from PyQt6.QtCore import QRectF
        from Gunblade.gunbladebattle import screen_rect
        painter = QPainter(canvas)
        screen = screen_rect(width, height)
        if image is not None:
            # the game's window is 320 x 224 of the 320 x 240 screen: its top part
            painter.drawImage(QRectF(screen.left(), screen.top(), screen.width(), screen.height() * 224 / 240), image)
        else:
            painter.setPen(Qt.GlobalColor.white)
            painter.drawText(QRectF(screen), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                             self.game.status or "Game render: waiting for a recording")
        window = self.battle.window_at(clock) if self.hud_check.isChecked() else None
        overlay = compose_overlay(width, height, self.battle.bar_image(clock), self.battle.numbers_at(clock), None,
                                  None, window, self.battle.press_feedback(clock), f"R1 = {R1_KEY} key")
        painter.drawImage(0, 0, overlay)
        flash = white_image(width, height, self.battle.white_flash_at(clock))
        if flash is not None:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
            painter.drawImage(0, 0, flash)
        painter.end()
        self.game_label.setPixmap(QPixmap.fromImage(canvas))

    def _on_audio_opened(self, path):
        self.sounds.julia = None
        if path:
            try:
                self.sounds.load(path)
            except Exception as error:   # noqa: BLE001 - no sound then
                QMessageBox.warning(self, "Gunblade", f"{os.path.basename(path)}: {error}")
        self.sound_check.setEnabled(self.sounds.loaded)
        self.sound_check.setChecked(self.sounds.loaded)
        self._refresh_sounds()

    def _refresh_sounds(self):
        """The action's sounds: its sequence's sound commands and a Renzokuken's effect sound."""
        cues = []
        timing = self.timing
        if timing is not None and self._version is not None:
            from FF8GameData.dat.sequencesound import SequenceSoundResolver
            try:
                cues = sequence_cues(timing, SequenceSoundResolver(self.game_data, "d0w000.dat"))
            except Exception:   # noqa: BLE001 - no sound table: no sequence sounds
                cues = []
            if self._version.is_set:
                folder = getattr(self.game_data, "resource_folder_json", None)
                archive_id = effect_sound_id(self._version.effect_id, self.source.exe_path(), folder)
                if archive_id is not None and timing.bake is not None and timing.bake.frame_list:
                    # the effect's controller plays it on the tick it starts the sequence
                    cues.append(SoundCue(timing.clock_of_frame(0), archive_id, f"effect {self._version.effect_id}"))
        self._sound_cues = sorted(cues, key=lambda cue: cue.clock)
        shown = []
        if self.sounds.loaded:
            for cue in self._sound_cues:
                shown.append((cue.clock, self.sounds.envelope(cue.archive_id), f"{cue.archive_id}"))
        else:
            shown = [(cue.clock, [], f"{cue.archive_id}") for cue in self._sound_cues]
        self.timeline.set_sounds(shown)

    def _play_sounds(self, before, now, starting=False):
        """Start the cues reached between `before` (excluded) and `now`; on starting, the ones already
        playing at `now` too, part way through."""
        if not (self.sound_check.isChecked() and self.sounds.loaded) or self._speed != 100:
            return
        for cue in self._sound_cues:
            if before < cue.clock <= now:
                self.sounds.play(cue.archive_id, now - cue.clock)
            elif starting and cue.clock <= before and now - cue.clock < self.sounds.duration_units(cue.archive_id):
                self.sounds.play(cue.archive_id, now - cue.clock)

    def _on_icons_opened(self, path):
        self.battle.sprites = None
        if path:
            try:
                from Gunblade.gunbladebar import BarSprites
                self.battle.sprites = BarSprites(path)
            except Exception as error:   # noqa: BLE001 - plain shapes then
                QMessageBox.warning(self, "Gunblade", f"{os.path.basename(path)}: {error}\nThe bar is drawn plain.")
        self._show_cursor()

    def import_entries(self):
        """Import's lines: one for Squall's seven weapon files, opened together (not one line each)."""
        return [(WEAPONS_IMPORT_LABEL, self.open_weapons)]

    def open_weapons(self):
        """Pick Squall's weapon files: every d0w000-d0w006.dat of the picked file's folder is opened."""
        start = next((self.file_registry.last_folder(name) for name in WEAPON_FILES
                      if self.file_registry.last_folder(name)), "")
        paths = QFileDialog.getOpenFileNames(
            self, "Open Squall's gunblades (pick one: all of d0w000-d0w006.dat in its folder are opened)",
            start or os.getcwd(), f"Squall's weapon files ({' '.join(WEAPON_FILES)})")[0]
        if paths:
            self.open_weapon_paths(paths)

    def open_weapon_paths(self, paths) -> int:
        """Open the weapon files picked, and the others of the same folder: returns how many were opened."""
        found = {}
        for path in paths:
            folder = os.path.dirname(path)
            for index, name in enumerate(WEAPON_FILES):
                candidate = os.path.join(folder, name)
                if index not in found and os.path.isfile(candidate):
                    found[index] = candidate
            name = os.path.basename(path).lower()
            if name in WEAPON_FILES:
                found[WEAPON_FILES.index(name)] = path   # a file picked by hand wins over its folder's
        with self._together(), self.file_registry.batch():
            for index, path in sorted(found.items()):
                self.weapon_bindings[index].open_path(path)
                self.file_registry.remember_folder(WEAPON_FILES[index], os.path.dirname(path))
        return len(found)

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

    @contextmanager
    def _together(self):
        """Several files opened: the action and the 3D view are made once, when the last one is in."""
        self._batch += 1
        try:
            yield
        finally:
            self._batch -= 1
            if not self._batch and self._batch_waits:
                self._batch_waits = False
                self._drop_views()
                self._refresh_weapons()
                self._refresh_versions()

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

    def _read_weapon(self, index, path):
        """(Re)read weapon file `index`: its unsaved edits are gone."""
        try:
            self._weapons[index] = self._manager(path)
        except Exception as error:   # noqa: BLE001
            self._weapons.pop(index, None)
            QMessageBox.warning(self, "Gunblade", f"{os.path.basename(path)} could not be read:\n{error}")
        self._weapon_modified.discard(index)
        self._weapon_changes.pop(index, None)
        others = self._saved.get(ATTACK)
        self._forget_history(ATTACK)
        if others is not None and self._weapon_modified and index in self._weapons:
            # the other files' unsaved changes stay compared with what their files have
            others["sequences"][index] = {seq_id: bytes(data) for seq_id, data in sequence_dict_from_section(
                self._weapons[index].enemy.seq_animation_data).items() if seq_id == ATTACK_SEQUENCE_ID}
            self._saved[ATTACK] = others

    def _on_weapon_opened(self, index, path):
        self._read_weapon(index, path)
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
            if ATTACK in self._saved:
                self._saved[ATTACK]["sequences"][index] = dict(changes)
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
        self._show_timing()
        self._say("Saved.")
        return True

    def _save_set(self, info) -> bool:
        title = "Gunblade - save"
        entry = self.source.entry(info)
        try:
            data = self.set_bytes(info)
        except exeanimset.AnimSetError as error:
            QMessageBox.warning(self, title, f"{info.label} not saved:\n{error}")
            return False
        if entry.kind == SOURCE_EXE:   # the exe is only read: an edited set becomes an .animset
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
        version = next((version for version in VERSIONS if version.effect_id == info.effect_id), None)
        if version is not None:
            self._saved[version.key] = self._capture_state(version)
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

    def _on_source_changed(self):
        """The exe or a set folder opened or closed: the unedited sets are read again."""
        for version in VERSIONS:
            if version.is_set and not self.source.is_modified(exeanimset.anim_set_info(version.effect_id)):
                self._forget_history(version.key)
        self._refresh_versions()

    def _refresh_versions(self):
        if self._batch:
            self._batch_waits = True
            return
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
        if self._batch:
            self._batch_waits = True
            return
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
        self.battle.presses = []          # another action: its own R1 presses
        self._say("")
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
        if self._batch:
            self._batch_waits = True
            return
        self._stop_play()
        self.timing = None
        problem = ""
        if self._version is not None:
            counts, sequences, seq_id, related, problem = self._frame_counts_and_sequences()
            if counts is not None:
                try:
                    context, self._context_key = self._battle_context()
                    self.timing = GunbladeTiming(self.vm, sequences, counts, seq_id, real30=self.real30_check.isChecked(),
                                                 effect_id=self._version.effect_id, related_seq_ids=related,
                                                 context=context)
                except Exception as error:   # noqa: BLE001 - shown, not raised
                    self.timing, problem = None, f"cannot be read: {error}"
            if not self._is_version_modified():
                self._saved[self._version.key] = self._capture_state()
        if not keep_cursor:
            self._cursor = 0
        self.battle.set_timing(self.timing, self._version is not None and self._version.is_set)
        self._remember_file_damage()
        self._refresh_sounds()
        self._show_timing(problem)
        self._update_view()
        self._request_game_render()

    def _remember_file_damage(self):
        """The damage bytes as the file has them, the first time this version is read (unsaved edits aside):
        Follow brings an Attack's pause (B9) back to them when a window moves back."""
        if self.timing is None or self._version is None or self._is_version_modified():
            return
        for hit in self.timing.hits:
            if hit.damage_sites:
                self._file_damage[(self._version.key, hit.index)] = hit.damage_sites[0].value

    # ------------------------------------------------------------------ the encounter
    def _battle_setup(self):
        """The shown version's 3D view's BattlePreviewSetup (also behind the game render), built (its actors
        placed), or None."""
        kind = 'set' if self._version is not None and self._version.is_set else 'dat'
        view = self._views.get(kind, (None, None))[0]
        battle_view = getattr(view, 'battle_view', None)
        if battle_view is None:
            return None
        if battle_view._dirty:
            view.refresh_placement()   # builds the scene
        return battle_view.setup if not battle_view._dirty else None

    def _target(self):
        """(Squall's slot, the target's position, the target's manager or None), battle units, or None."""
        setup = self._battle_setup()
        if setup is None or setup.context is None:
            return None
        target = setup.context.target if setup.context.caster is setup._main else setup.context.caster
        if target is setup._main:
            return None
        manager = next((manager for manager, actor in setup._scene_mesh_actors if actor is target), None)
        return np.asarray(setup.main_position, float), np.asarray(target.position, float), manager

    def _place_battle_panel(self, battle_view):
        """The view's encounter panel under the table, for the 3D and the Game view, with what matters here:
        the encounter, its monsters and which one Squall attacks (the party is Squall)."""
        self.battle_stack.addWidget(battle_view)      # takes it out of the 3D view
        setup = battle_view.setup
        setup.group.set_title("Battle")
        rows = setup.encounters.layout()
        for row, combo in enumerate((setup.encounters.encounter, setup.encounters.enemy_slot)):
            combo.setMinimumWidth(200)             # an encounter's long name takes the room there is, no more
            combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            rows.itemAt(row).layout().setStretchFactor(combo, 100)
        setup.cast.set_party_visible(False)
        setup.encounters.monster_slot_only = False    # the enemy he attacks can be picked
        battle_view.view_angles = CAMERA_ANGLES
        battle_view.reframe_needed = True             # it was first framed before it had them
        battle_view.changed.connect(lambda: self._trim_battle_panel(setup))
        self._trim_battle_panel(setup)

    @staticmethod
    def _trim_battle_panel(setup):
        picker = setup.encounters
        shown = picker.selected is not None
        picker.slot_label.setText("Squall attacks:")
        picker.slot_label.setVisible(shown and picker.enemy_slot.count() > 1)
        picker.enemy_slot.setVisible(shown and picker.enemy_slot.count() > 1)
        picker.status.setVisible(not shown)
        for index in range(setup._position_row.count()):
            widget = setup._position_row.itemAt(index).widget()
            if widget is not None:
                widget.setVisible(not shown)

    def _follow_camera(self, view, target):
        """Keep Squall and the enemy he attacks in the middle and as large as they fit, from the run to the last
        hit. The mouse still turns, moves and zooms the view: a zoom stays, relative to this one."""
        gl, battle_view = view.gl_widget, view.battle_view
        if target is None or battle_view is None or battle_view._dirty or not self.follow_check.isChecked():
            view._gunblade_zoom = None
            return
        from FF8GameData.dat.sequencebake import model_radius
        setup, unit = battle_view.setup, battle_view.setup.unit
        origin, enemy, manager = target
        squall = origin + np.asarray(battle_view.main_offset, float)
        height = max(MODEL_HEIGHT, 1.1 * model_radius(manager.enemy)) if manager is not None else MODEL_HEIGHT
        apart = float(np.hypot(*(enemy - squall)[[0, 2]]))
        middle = (squall + enemy) / 2
        distance = max(height * 1.9, apart * .8 + MODEL_HEIGHT * 1.4)
        up = height / 2
        if self._version is not None and self._version.is_set:      # above the Renzokuken's bar
            distance *= 1.2
            up -= distance * .11
        gl.set_reference_position(*setup.to_viewer((middle[0], -up, middle[2])))
        zoom = unit * distance
        previous = getattr(view, '_gunblade_zoom', None)
        gl.zoom = zoom if previous is None else gl.zoom * zoom / previous     # what the wheel did is kept
        view._gunblade_zoom = zoom

    def _show_battle_panel(self, battle_view):
        self.battle_stack.setVisible(battle_view is not None)
        self.sample_box.setVisible(battle_view is not None)
        if battle_view is not None:
            self.battle_stack.setCurrentWidget(battle_view)

    def _pick_first_encounter(self, view):
        """An encounter to start with, so that there is an enemy to hit: the first with one monster whose file is
        opened (else the first whose monsters all are). Nothing when one is picked, or no monster is opened."""
        picker = view.battle_view.setup.encounters
        opened = {int(os.path.basename(path)[3:6]) for path in self._monster_paths
                  if os.path.basename(path)[3:6].isdigit()}
        if picker.selected is not None or not opened:
            return
        best = None
        for row in range(picker.encounter.count()):
            encounter = picker.encounter.itemData(row)
            if encounter is None:
                continue
            present = [slot.com_file_id for slot in encounter.monster_slots() if slot.present]
            if present and set(present) <= opened:
                if len(present) == 1:
                    best = row
                    break
                best = row if best is None else best
        if best is not None:
            picker.encounter.setCurrentIndex(best)

    def _share_encounter(self):
        """The Renzokuken and Attack views stand in the same encounter, against the same target."""
        if getattr(self, '_sharing', False):
            return
        current = self.view_stack.currentWidget()
        source = getattr(current, 'battle_view', None)
        if source is None:
            return
        picker = source.setup.encounters
        self._encounter_choice = (picker.encounter.currentIndex(), picker.enemy_slot.currentIndex())
        for view, _holder in self._views.values():
            if view is not current:
                self._apply_encounter_choice(view)

    def _apply_encounter_choice(self, view):
        choice = getattr(self, '_encounter_choice', None)
        if choice is None or view.battle_view is None:
            return
        self._sharing = True
        try:
            picker = view.battle_view.setup.encounters
            if picker.encounter.count() > choice[0] >= 0:
                picker.encounter.setCurrentIndex(choice[0])
            if picker.enemy_slot.count() > choice[1] >= 0:
                picker.enemy_slot.setCurrentIndex(choice[1])
        finally:
            self._sharing = False

    def _battle_context(self):
        """(BattleContext, key) for the bake: the target's real distance and place, or (None, None)."""
        target = self._target()
        if target is None:
            return None, None
        from FF8GameData.dat.sequencebake import BattleContext, model_radius
        origin, position, manager = target
        dx, dz = int(round(position[0] - origin[0])), int(round(position[2] - origin[2]))
        radii = (model_radius(self._body.enemy) if self._body is not None else 0,
                 model_radius(manager.enemy) if manager is not None else 0)
        key = (dx, dz) + radii
        return BattleContext(target_distance=int(round(math.hypot(dx, dz))), target_position=(dx, 0, dz),
                             own_radius=radii[0], target_radius=radii[1]), key

    def _on_battle_setup_changed(self):
        """Another encounter, target or party slot: the action is baked again for that distance (and the
        other version's view gets the same encounter and target)."""
        self._share_encounter()
        _context, key = self._battle_context()
        if key != self._context_key and self._version is not None:
            self._load_version(keep_cursor=True)
        else:
            self._request_game_render()
            self._show_cursor()

    def _show_timing(self, problem=""):
        timing = self.timing
        swings = self._swings() if timing is not None else []
        self._swing_list = swings
        key = self._version.key if self._version is not None else None
        same = key is not None and key == getattr(self, '_span_key', None)
        self.timeline.set_timing(timing, swings, keep_span=same)
        self._span_key = key
        self.timeline.set_cursor(self._cursor)
        self._originals = self._original_closes()
        self.timeline.set_originals(self._originals)
        hits = timing.hits if timing is not None else []
        selected = min(self.timeline.selected, max(len(hits) - 1, 0))
        self.table.blockSignals(True)
        if not same or self.table.rowCount() != len(hits):
            self.table.setRowCount(0)              # an edit keeps the rows: the box being typed in stays
            self.table.setRowCount(len(hits))
        for row, hit in enumerate(hits):
            self._fill_row(row, hit, swings[row] if row < len(swings) else None)
        if hits:
            self.table.selectRow(selected)
        self.table.blockSignals(False)
        self.table.resizeRowsToContents()
        height = self.table.horizontalHeader().sizeHint().height() + 2 * self.table.frameWidth() + 2
        height += sum(self.table.rowHeight(row) for row in range(len(hits)))
        if self.table.horizontalScrollBar().maximum() > 0:
            height += self.table.horizontalScrollBar().sizeHint().height()
        self._table_stretch = None
        self._fit_table()
        self.table.setMaximumHeight(max(height, 60))
        self.table.setMinimumHeight(min(height, 330))
        notes = self._notes(problem)
        self.note_label.setText("\n".join(notes))
        self.note_label.setVisible(bool(notes))
        self._describe()
        self._update_buttons()

    def _fit_table(self):
        """Give the table the width of its columns, the view keeping VIEW_MIN_WIDTH (until the user moves the bar)."""
        total = sum(self.splitter.sizes())
        if self._splitter_moved or not total or not self.table.rowCount():
            return
        wanted = self.table.horizontalHeader().length() + 2 * self.table.frameWidth() + 2
        if self._table_stretch is None:         # the last column takes what is left: its own width, not that
            self._table_stretch = self.table.sizeHintForColumn(COL_R1) + 26
        wanted += self._table_stretch - self.table.columnWidth(COL_R1)
        right = max(self.table.parentWidget().minimumSizeHint().width(), min(wanted, total - VIEW_MIN_WIDTH))
        self.splitter.setSizes([total - right, right])

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_table()

    def _notes(self, problem="") -> list:
        """What to know about the shown action: a file problem, windows that hide each other, damage shown early."""
        timing = self.timing
        notes = [note for note in (problem, timing.problem if timing is not None else "") if note]
        if timing is None:
            return notes
        for hit in timing.hits:
            left = timing.critical_units_left(hit.index)
            if left < CRITICAL_UNITS:
                notes.append(f"Hit {hit.index + 1}: only {ms(left):.0f} ms to get a critical instead of {ms(CRITICAL_UNITS):.0f}, "
                             f"R1 is still for hit {hit.index} until its window closes.")
            if hit.apply is not None and hit.apply < hit.close:
                notes.append(f"Hit {hit.index + 1}: its damage shows before its window closes, so before R1 is decided.")
        if self._version is not None and not self._version.is_set and self._context_key is None:
            notes.append("Squall runs for as long as the distance needs: this is an assumed distance, pick an "
                         "encounter for a real one.")
        return notes

    def _original_closes(self):
        """The windows' closes as the file has them (None: not known)."""
        saved = self._saved.get(self._version.key) if self._version is not None else None
        if self.timing is None or saved is None:
            return None
        sequences = saved["sequences"]
        if not self._version.is_set:
            sequences = sequences.get(self._current_weapon_index())
        return self.timing.closes_of(sequences) if sequences else None

    def _limits(self, index):
        """(earliest, latest) clocks window `index` can close at."""
        return self.timing.close_limits(index, self._follow.get((self._version.key, index), True))

    def _cell(self, row, column, text, tooltip="", colour=None):
        cell = QTableWidgetItem(text)
        cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if tooltip:
            cell.setToolTip(tooltip)
        if colour is not None:
            cell.setForeground(colour)
        self.table.setItem(row, column, cell)

    def _row_spin(self, row, column, kind, changed):
        """The spin box of a cell, made once: an edit only changes its value (its signals off meanwhile)."""
        spin = self.table.cellWidget(row, column)
        if spin is None:
            spin = kind()
            spin.setKeyboardTracking(False)
            spin.valueChanged.connect(partial(changed, row))
            self.table.setCellWidget(row, column, spin)
        spin.blockSignals(True)
        return spin

    def _fill_row(self, row, hit, swing):
        timing, unit = self.timing, units_per_frame(self.timing.real30)

        def span(start, end):
            return f"{ms(start):.0f} \u2013 {ms(end):.0f} ms"

        self._cell(row, COL_HIT, str(hit.index + 1),
                   f"Animation {hit.anim_id} ({hit.anim_frames} frames), from {ms(hit.anim_start):.0f} ms"
                   if hit.anim_start is not None else "Its animation is not known")
        start, left = timing.critical_start(hit.index), timing.critical_units_left(hit.index)
        frame = f"\nIt closes on frame {(hit.close - hit.anim_start) // unit} of its animation" if hit.anim_start is not None else ""
        self._cell(row, COL_CRITICAL, span(start, hit.close) if left else "never",
                   f"Window {ms(hit.open):.0f}-{ms(hit.close):.0f} ms, critical in its last {ms(CRITICAL_UNITS):.0f} ms{frame}"
                   + ("" if left >= CRITICAL_UNITS else f"\nOnly {ms(left):.0f} ms: until {ms(start):.0f} ms R1 is for the hit before"),
                   None if left >= CRITICAL_UNITS else Qt.GlobalColor.red)
        # the window's place: frames from the file's
        originals = self._originals
        original = originals[row] if originals is not None and row < len(originals) else hit.close
        moved = self._row_spin(row, COL_MOVED, MovedSpin, self._on_moved_spin)
        low, high = self._limits(row)
        moved.setRange((low - original) // UNITS_PER_FRAME, (high - original) // UNITS_PER_FRAME)
        moved.setValue((hit.close - original) // UNITS_PER_FRAME)
        moved.setToolTip("Frames from the file's place (0). Or drag the window on the timeline.")
        moved.blockSignals(False)
        if swing is not None:
            self._cell(row, COL_SWING, span(*swing), "The gunblade turning fast (40 % of its peak or more)")
        else:
            self._cell(row, COL_SWING, "\u2013", "The gunblade hardly turns before this hit"
                       if self._current_weapon() is not None else "Open a gunblade file to see the swing")
        if hit.cut is not None:
            self._cell(row, COL_CUT, span(*hit.cut), "The cut the effect draws: it moves with the window")
        else:
            self._cell(row, COL_CUT, "\u2013", "No cut timed with this window")
        late = hit.apply is not None and hit.apply < hit.close
        self._cell(row, COL_SHOWS, "?" if hit.apply is None else f"{ms(hit.apply):.0f} ms",
                   "" if hit.apply is None else "Before the window closes, the number shown is 0 or the previous hit's" if late
                   else f"{ms(hit.apply - hit.close):.0f} ms after the window closes", Qt.GlobalColor.red if late else None)
        site = hit.damage_sites[0] if hit.damage_sites else None
        if site is not None:
            damage = self._row_spin(row, COL_DAMAGE, QSpinBox, self._on_damage_spin)
            damage.setRange(1, timing.last_damage_value(hit.index))
            damage.setValue(site.value)
            what = ("C1 nn before B7: the number shows on the animation's frame nn - 1, so nn is at most its "
                    "number of frames" if site.kind == 'frame' else "B9 nn: the number shows nn frames after the wait starts")
            damage.setToolTip(f"{what} ({len(hit.damage_sites)} sequence(s))")
            damage.blockSignals(False)
            holder = self.table.cellWidget(row, COL_FOLLOW)
            if holder is None:
                holder, follow = QWidget(), QCheckBox()
                follow.toggled.connect(partial(self._on_follow_toggled, hit.index))
                follow.setToolTip("The damage follows the window: its number shows a little after it closes")
                holder_layout = QHBoxLayout(holder)
                holder_layout.setContentsMargins(0, 0, 0, 0)
                holder_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
                holder_layout.addWidget(follow)
                self.table.setCellWidget(row, COL_FOLLOW, holder)
            follow = holder.findChild(QCheckBox)
            follow.blockSignals(True)
            follow.setChecked(self._follow.get((self._version.key, hit.index), True))
            follow.blockSignals(False)
        else:
            self._cell(row, COL_DAMAGE, "\u2013", "Not timed by a byte this tool knows")
            self._cell(row, COL_FOLLOW, "")
        self._fill_r1_cell(row, hit)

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
        """Where the shown action comes from, and where Save puts it."""
        version = self._version
        self._update_files()
        if version is None:
            self.source_label.setText("")
            self.source_label.setToolTip("")
            return
        edited = "Changed, not saved.  " if self._is_version_modified() else ""
        if version.is_set:
            info, entry, problem = self._set_entry()
            if entry is None:
                self.source_label.setText(problem)
                return
            name = os.path.basename(entry.path)
            self.source_label.setText(f"{edited}From {name}" + (
                f", which is never changed: Save makes {info.file_name} for FFNx."
                if entry.kind == SOURCE_EXE else ": Save writes it back."))
            self.source_label.setToolTip(entry.path)
        else:
            index = self._current_weapon_index()
            path = self.weapon_bindings[index].current_path if index is not None else ""
            count = len(self._weapon_modified)
            self.source_label.setText(f"{edited}From {os.path.basename(path)}" + (
                f": Save writes {count} gunblade file{'s' if count > 1 else ''}." if count else ": Save writes it back."))
            self.source_label.setToolTip(path)

    def _update_buttons(self):
        hits = self.timing.hits if self.timing is not None else []
        is_set = self._version is not None and self._version.is_set
        self.all_weapons_check.setVisible(not is_set and len(self._weapons) > 1)
        self.revert_button.setEnabled(self._is_version_modified())
        self.undo_button.setEnabled(bool(self._undo_list))
        self.redo_button.setEnabled(bool(self._redo_list))
        self.align_button.setEnabled(any(swing is not None for swing in getattr(self, '_swing_list', [])))
        self.align_all_button.setVisible(len(hits) > 1)
        self.align_all_button.setEnabled(self.align_button.isEnabled())
        for widget in (self.play_button, self.r1_button, self.clear_r1_button, self.speed_combo):
            widget.setEnabled(self.timing is not None)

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

    def _on_hit_clicked(self, row, _column):
        """A click on a hit's row shows that hit: the cursor goes where its R1 gets critical."""
        if self.timing is not None and row < len(self.timing.hits) and not self._playing.isActive():
            self.timeline.move_cursor_to(self.timing.hits[row].critical_from)

    def _on_moved_spin(self, index, value):
        originals = self._originals
        original = originals[index] if originals is not None else self.timing.hits[index].close
        self._move_window(index, original + value * UNITS_PER_FRAME - self.timing.hits[index].close)

    def move_window(self, index, units) -> bool:
        """Move hit `index`'s window by `units` (whole frames), as far as it can go. False when it did not move."""
        return self._move_window(index, units)

    def _move_window(self, index, units) -> bool:
        if self.timing is None or not 0 <= index < len(self.timing.hits):
            return False
        close = self.timing.hits[index].close
        units = int(round(units / UNITS_PER_FRAME)) * UNITS_PER_FRAME
        low, high = self._limits(index)
        wanted = max(low, min(high, close + units))
        stopped = self._why_stopped(index, units > 0) if wanted != close + units else ""
        if wanted == close:
            self._show_timing()
            self._say(stopped, "warning")
            return False
        closes = [hit.close for hit in self.timing.hits]
        closes[index] = wanted
        if not self._apply_closes(closes):
            return False
        original = self._originals[index] if self._originals else close
        place = "back at the file's place" if wanted == original else f"{frames_text(wanted - original)} from the file's place"
        self._say(f"Hit {index + 1}: {place}.{' ' + stopped if stopped else ''}", "warning" if stopped else "info")
        return True

    def _why_stopped(self, index, later) -> str:
        """Why window `index` goes no later (or no earlier)."""
        timing, hit = self.timing, self.timing.hits[index]
        if not later:
            return (f"Hit {index + 1} cannot go earlier: " + (f"hit {index}'s window closes just before." if index
                                                              else "the game opens no window sooner."))
        latest = timing.latest_following_close(index)
        if self._follow.get((self._version.key, index), True) and latest is not None and self._limits(index)[1] >= (
                latest // UNITS_PER_FRAME * UNITS_PER_FRAME):
            return (f"Hit {index + 1} cannot go later: its damage could not show after it, animation {hit.anim_id} ends. "
                    "Untick Follow to move the window alone.")
        return f"Hit {index + 1} cannot go later: " + (f"hit {index + 2}'s window closes just after."
                                                       if index + 1 < len(timing.hits) else "the game cannot count further.")

    def align_to_swing(self, indexes=None) -> bool:
        """Put the windows of hits `indexes` (None: all) on the gunblade's swing."""
        if self.timing is None:
            return False
        closes = self.timing.aligned_closes(self._swing_list, indexes,
                                            lambda index: self._follow.get((self._version.key, index), True))
        before = [hit.close for hit in self.timing.hits]
        chosen = range(len(before)) if indexes is None else indexes
        without = [index + 1 for index in chosen if index >= len(self._swing_list) or self._swing_list[index] is None]
        note = f" No swing found for hit {', '.join(map(str, without))}: left as it is." if without else ""
        if closes == before:
            self._say(("Already on the swing." if len(without) < len(chosen) else "") + note)
            return False
        if not self._apply_closes(closes):
            return False
        moved = [f"hit {index + 1} {(new - old) // UNITS_PER_FRAME:+d}" for index, (new, old) in enumerate(zip(closes, before)) if new != old]
        self._say(f"Aligned to the swing, in frames: {', '.join(moved)}.{note}")
        return True

    def put_back(self, index) -> bool:
        """Hit `index`'s window where the file has it."""
        if self.timing is None or not self._originals:
            return False
        return self._move_window(index, self._originals[index] - self.timing.hits[index].close)

    def _apply_closes(self, closes) -> bool:
        """Close the windows at `closes`, the damages following; a set gets a timing animation when its own cannot
        count these places. False (said) when refused: nothing changed."""
        before = self._capture_state()
        saved = self._saved.get(self._version.key)
        if saved is not None and closes == self._originals and not before["follow"]:
            # every window back in its place: the file's own bytes, no timing animation left behind
            self._remember(before, dict(saved, follow=frozenset()))
            self._apply_state(self._undo_list[-1][2])
            return True
        added = False
        try:
            try:
                self.timing.set_window_closes(closes)
            except GunbladeError as error:
                if "timing animation" not in str(error) or not self._add_timing_animation():
                    raise
                added = True
                self.timing.frame_count_list.append(1)
                self.timing.set_window_closes(closes)
        except GunbladeError as error:
            if added:
                self._drop_timing_animations(1)
                self.timing.frame_count_list.pop()
            self._show_timing()
            self._say(f"The window cannot go there: {error}", "warning")
            return False
        for index in range(len(self.timing.hits)):
            if self._follow.get((self._version.key, index), True):
                self.timing.follow_damage(index, self._file_damage.get((self._version.key, index)))
        self._commit(before)
        if added:
            self._update_view()                 # the 3D view reads the set's animations again
        return True

    def _on_damage_spin(self, index, value):
        if self.timing is None:
            return
        before = self._capture_state()
        try:
            self.timing.set_damage_value(index, value)
        except GunbladeError as error:
            self._show_timing()
            self._say(str(error), "warning")
            return
        self._follow[(self._version.key, index)] = False
        self._commit(before)
        self._say(f"Hit {index + 1}: its damage no longer follows the window (tick Follow to link them again).")

    def _on_follow_toggled(self, index, checked):
        before = self._capture_state()
        self._follow[(self._version.key, index)] = checked
        if checked and self.timing is not None:
            self.timing.follow_damage(index)
        self._commit(before)

    def set_damage(self, index, value):
        self._on_damage_spin(index, value)

    # -- the state of an action: what undo, Back to file and "changed, not saved" compare
    def _capture_state(self, version=None):
        """An action's data (None: the shown one's): {'sequences', 'added' (timing animations), 'follow' (the
        unticked hits)}."""
        version = self._version if version is None else version
        unticked = frozenset(hit for (key, hit), ticked in self._follow.items() if key == version.key and not ticked)
        if version.is_set:
            entry = self.source.open_set(exeanimset.anim_set_info(version.effect_id))[0]
            if entry is None:
                return None
            sequences = {item['id']: bytes(item['data'])
                         for item in entry.document.seq_animation_data['seq_animation_data']}
        else:
            sequences = {index: {seq_id: bytes(data) for seq_id, data in sequence_dict_from_section(
                manager.enemy.seq_animation_data).items() if seq_id == version.seq_id}
                for index, manager in self._weapons.items()}
        return {"sequences": sequences, "added": self._added_animations.get(version.key, 0), "follow": unticked}

    def _apply_state(self, state):
        """Put a state of the shown action back (undo, redo, Back to file)."""
        version, added = self._version, self._added_animations.get(self._version.key, 0)
        for key in [key for key in self._follow if key[0] == version.key]:
            del self._follow[key]
        self._follow.update({(version.key, hit): False for hit in state["follow"]})
        if version.is_set:
            _info, entry, _problem = self._set_entry()
            for item in entry.document.seq_animation_data['seq_animation_data']:
                item['data'] = bytearray(state["sequences"][item['id']])
            if added > state["added"]:
                self._drop_timing_animations(added - state["added"])
            for _ in range(state["added"] - added):
                self._add_timing_animation()
        else:
            for index, sequences in state["sequences"].items():
                if index in self._weapons:
                    for item in self._weapons[index].enemy.seq_animation_data['seq_animation_data']:
                        if item['id'] in sequences:
                            item['data'] = bytearray(sequences[item['id']])
        self._mark_modified()
        self._load_version(keep_cursor=True)
        self._refresh_versions_labels()
        self._request_game_render()
        self.data_changed.emit()

    def _mark_modified(self):
        """Whether the shown action differs from its file (undone back to it, it does not)."""
        version, state, saved = self._version, self._capture_state(), self._saved.get(self._version.key)
        if version.is_set:
            info, entry, _problem = self._set_entry()
            if saved is None or (state["sequences"], state["added"]) != (saved["sequences"], saved["added"]):
                self.source.mark_modified(info)
            elif entry.modified:
                entry.modified = False
                self.source.documents_changed.emit()
            return
        for index, sequences in state["sequences"].items():
            if saved is not None and saved["sequences"].get(index) == sequences:
                self._weapon_modified.discard(index)
                self._weapon_changes.pop(index, None)
            else:
                self._weapon_modified.add(index)
                self._weapon_changes[index] = dict(sequences)

    def _commit(self, before):
        """Put the timing's sequences back into the version's file and keep the change to undo."""
        timing = self.timing
        if self._version.is_set:
            _info, entry, _problem = self._set_entry()
            for item in entry.document.seq_animation_data['seq_animation_data']:
                if item['id'] in timing.sequence_by_id:
                    item['data'] = bytearray(timing.sequence_by_id[item['id']])
        else:
            weapon_index = self._current_weapon_index()
            seq_id = self._version.seq_id
            old = before["sequences"][weapon_index][seq_id]
            new = bytes(timing.sequence_by_id[seq_id])
            for index, manager in self._weapons.items():
                if index != weapon_index and not (self.all_weapons_check.isChecked()
                                                  and before["sequences"][index].get(seq_id) == old):
                    continue
                for item in manager.enemy.seq_animation_data['seq_animation_data']:
                    if item['id'] == seq_id:
                        item['data'] = bytearray(new)
        self._mark_modified()
        after = self._capture_state()
        if after != before:
            self._remember(before, after)
        self.battle.set_timing(timing, self._version.is_set)
        self._refresh_sounds()
        self._refresh_versions_labels()
        self._show_timing()
        self._show_cursor()
        self._request_game_render()
        self.data_changed.emit()

    def _remember(self, before, after):
        """Keep a change of the shown action to undo."""
        self._undo_list.append((self._version.key, before, after))
        del self._undo_list[:-UNDO_DEPTH]
        self._redo_list.clear()

    def undo(self):
        """Ctrl+Z (the main window sends it to the tool shown) and the Undo button."""
        return self._step(self._undo_list, self._redo_list, 1, "Undone")

    def redo(self):
        return self._step(self._redo_list, self._undo_list, 2, "Done again")

    def _step(self, source, other, state, word):
        if not source:
            return False
        step = source.pop()
        other.append(step)
        if self._version is None or self._version.key != step[0]:
            self.version_selector.setCurrentIndex(self.version_selector.findData(step[0]))
        self._apply_state(step[state])
        self._say(f"{word} ({self._version.label}).")
        return True

    def _forget_history(self, key):
        """The files of an action changed under the tool: its earlier states no longer apply."""
        self._saved.pop(key, None)
        self._added_animations.pop(key, None)
        for steps in (self._undo_list, self._redo_list):
            steps[:] = [step for step in steps if step[0] != key]

    def _add_timing_animation(self) -> bool:
        """Add a 1-frame animation to the shown set's body (and weapon) animations: never played, it only lets the
        trigger lists count any number of frames. False when the set cannot take one."""
        if self._version is None or not self._version.is_set:
            return False
        _info, entry, _problem = self._set_entry()
        if entry is None or entry.document.foreign_body_animations:
            return False       # animations of another skeleton after the body ones: none can be added
        document = entry.document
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
        key = self._version.key
        self._added_animations[key] = self._added_animations.get(key, 0) + 1
        return True

    def _drop_timing_animations(self, count):
        """Take the last `count` timing animations added here off the shown set."""
        _info, entry, _problem = self._set_entry()
        for pool in (entry.document.body, entry.document.weapon):
            if pool is not None and len(pool.animations) > count:
                del pool.animations[-count:]
                pool.nb_animations = len(pool.animations)
        self._added_animations[self._version.key] -= count

    def _revert(self):
        """The shown action as its file has it; undoable."""
        saved = self._saved.get(self._version.key) if self._version is not None else None
        before = self._capture_state() if saved is not None else None
        if before is None:
            return
        after = dict(saved, follow=frozenset())
        self._remember(before, after)
        self._apply_state(after)
        self._say("Back as the file has it (Undo brings your changes back).")

    # ------------------------------------------------------------------ 3D view and playback
    def _drop_views(self):
        if self._batch:
            self._batch_waits = True
            return
        for view, _holder in self._views.values():
            if view.battle_view is not None:       # its encounter panel sits under the table
                self.battle_stack.removeWidget(view.battle_view)
                view.battle_view.deleteLater()
            self.view_stack.removeWidget(view)
            view.deleteLater()
        self._views = {}
        self._show_battle_panel(None)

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
        view._gunblade_battle_shown = False
        view.set_battle_model_paths(self._battle_model_paths)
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
        gl, loaded = view.gl_widget, getattr(view, '_gunblade_loaded', False)
        camera = (gl.rot_x, gl.rot_y, gl.zoom, gl.pan_x, gl.pan_y) if loaded and gl is not None else None
        view.load_file(keep_view=loaded)
        view._gunblade_loaded = True
        view.set_weapon_options(view._gunblade_options, 0)      # it puts the camera back in front of the model
        if camera is not None:
            gl.rot_x, gl.rot_y, gl.zoom, gl.pan_x, gl.pan_y = camera
        self.view_stack.setCurrentWidget(view)
        if not view._gunblade_battle_shown:
            # the encounter (scene.out) Squall fights in, under the 3D view: built once the model is loaded
            view._gunblade_battle_shown = True
            view.show_battle_view(self.file_registry)
            if view.battle_view is not None:
                self._place_battle_panel(view.battle_view)
                self._apply_encounter_choice(view)      # the encounter the other version's view stands in
                view.battle_view.changed.connect(self._on_battle_setup_changed)
                self._pick_first_encounter(view)
        self._show_battle_panel(view.battle_view)
        if self._battle_context()[1] != self._context_key and not self._counting_again:
            self._counting_again = True        # the view's encounter was not there when the action was counted
            try:
                self._load_version(keep_cursor=True)
            finally:
                self._counting_again = False
            return
        self._current_view_anim = None
        if self.view_switch.isChecked() and self._version is not None:
            self.view_stack.setCurrentWidget(self.game_label)   # the encounter is still picked in the 3D view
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
        clock = self._cursor
        frame = self._frame_at(clock)
        self.timeline.set_presses([(press, self._press_outcome(press)) for press in self.battle.presses])
        anim = "" if frame is None or frame.anim_id is None else f" - animation {frame.anim_id}, frame {frame.anim_frame}"
        self.frame_label.setText("" if timing is None else f"{ms(clock):.0f} ms after the trigger{anim}")
        view = self.view_stack.currentWidget()
        if view is self.game_label:
            self._show_bar_label(None)
            self._show_game_frame(clock)
            if self.game.status:
                self.frame_label.setText(self.frame_label.text() + "  -  " + self.game.status)
            return
        has_view = view is not self.view_placeholder and getattr(view, 'gl_widget', None) is not None
        self._show_bar_label(None if has_view else self.battle.bar_image(clock))
        if not has_view:
            return
        target = self._target()
        battle_view = view.battle_view
        if battle_view is not None:
            yaw = facing_yaw(*target[:2]) if target is not None else None
            battle_view.main_yaw = yaw
            battle_view.main_offset = frame_offset(frame, yaw or 0.) if frame is not None else (0., 0., 0.)
            battle_view.scene_tick = frame.index if frame is not None else 0
            target_manager = target[2] if target is not None else None
            battle_view.setup.pose_override = (
                lambda manager: self.battle.reaction_pose(manager, clock) if manager is target_manager else None)
        try:
            if frame is not None and frame.anim_id is not None:
                if getattr(self, '_current_view_anim', None) != frame.anim_id:
                    view.set_animation(frame.anim_id)
                    self._current_view_anim = frame.anim_id
                view.set_frame(min(frame.anim_frame or 0, max(view.get_max_frames() - 1, 0)))
            view.refresh_placement()
        except Exception:   # noqa: BLE001 - an animation the model cannot show
            pass
        self._follow_camera(view, target)
        self._draw_overlay(view, clock, target)

    def _target_anchor(self, view, target):
        """View pixels (x, y from the top) of a point a little above the target, or None."""
        if target is None or view.battle_view is None:
            return None
        gl = view.gl_widget
        setup = view.battle_view.setup
        point = np.asarray(target[1], float) + np.array((0., -1200., 0.))   # engine Y points down
        # through the camera as it is now (FF8OpenWidget.paintGL's orbit): the last frame drawn may have another
        x, y, z = np.asarray(setup.to_viewer(point), float) - np.asarray(gl.reference_position, float)
        turn, tilt = math.radians(gl.rot_y), math.radians(gl.rot_x)
        x, z = math.cos(turn) * x + math.sin(turn) * z, -math.sin(turn) * x + math.cos(turn) * z
        y, z = math.cos(tilt) * y - math.sin(tilt) * z, math.sin(tilt) * y + math.cos(tilt) * z
        x, y, depth = x + gl.pan_x, y + gl.pan_y, gl.zoom - z
        if depth <= 0:
            return None
        scale = gl.height() / 2 / (depth * math.tan(math.radians(VIEW_ANGLE / 2)))
        return gl.width() / 2 + x * scale, gl.height() / 2 - y * scale

    def _draw_overlay(self, view, clock, target):
        gl = view.gl_widget
        width, height = gl.width(), gl.height()
        window = self.battle.window_at(clock) if self.hud_check.isChecked() else None
        gl.overlay_image = compose_overlay(width, height, self.battle.bar_image(clock), self.battle.numbers_at(clock),
                                           self._target_anchor(view, target), self.battle.cut_at(clock), window,
                                           self.battle.press_feedback(clock), f"R1 = {R1_KEY} key",
                                           self.battle.hit_effect_at(clock))
        gl.overlay_add_image = white_image(width, height, self.battle.white_flash_at(clock))
        gl.update()

    def _show_bar_label(self, bar):
        """The bar under the Play row when there is no 3D view to draw it over."""
        self.bar_label.setVisible(bar is not None)
        if bar is None:
            return
        crop = bar.crop((0, 165, 320, 216))
        data = crop.tobytes("raw", "RGBA")
        image = QImage(data, crop.width, crop.height, QImage.Format.Format_RGBA8888).copy()
        self.bar_label.setPixmap(QPixmap.fromImage(image).scaled(crop.width * 2, crop.height * 2))

    # ------------------------------------------------------------------ R1 and the play
    def press_r1(self):
        """R1, now: at the playing clock (or the cursor when paused)."""
        if self.timing is None:
            return
        clock = self._play_cursor() if self._playing.isActive() else self._cursor
        self.battle.press(clock)

    def _press_outcome(self, clock):
        for result in self.battle.simulation.results:
            if result.press == clock:
                return result.outcome
        return "none"

    def _on_results_changed(self):
        timing = self.timing
        if timing is not None and self.table.rowCount() == len(timing.hits):
            for row, hit in enumerate(timing.hits):
                self._fill_r1_cell(row, hit)
        self._show_cursor()

    def _fill_r1_cell(self, row, hit):
        result = self.battle.result(hit.index)
        outcome = result.outcome if result is not None else "none"
        cell = QTableWidgetItem(f"{OUTCOME_TEXT[outcome]}: {self.battle.damage(hit.index)}")
        cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        if result is not None and result.press is not None:
            cell.setToolTip(f"R1 at {ms(result.press):.0f} ms (window {ms(hit.open):.0f}-{ms(hit.close):.0f} ms, "
                            f"critical from {ms(hit.critical_from):.0f} ms): damage factor {result.damage_factor}")
        if outcome == "critical":
            cell.setForeground(Qt.GlobalColor.darkGreen)
        elif outcome == "early":
            cell.setForeground(Qt.GlobalColor.red)
        self.table.setItem(row, COL_R1, cell)

    def _on_damage_sample(self, value):
        self.battle.base_damage = value
        self.battle.update_results()

    def _on_dies_toggled(self, checked):
        self.battle.target_dies = checked
        self.battle.update_results()

    def _play_cursor(self):
        return self._play_from + self._play_clock.elapsed() * GAME_CLOCK_HZ * self._speed // 100000

    def _on_speed_changed(self, _row=None):
        if self._playing.isActive():           # go on from here, at the new speed
            self._play_from = self._play_cursor()
            self._play_clock.start()
        self._speed = self.speed_combo.currentData()
        if self._speed != 100:
            self.sounds.stop()

    def _toggle_play(self):
        if self._playing.isActive():
            self._stop_play()
            return
        if self.timing is None:
            return
        start, end = self.timeline._span
        if self._cursor >= end - 1:
            self._cursor = start
        if self._cursor <= max(0, start):
            self.battle.clear_presses()        # a new try from the start
        self._play_from = self._cursor
        self._play_clock.start()
        self._play_sounds(self._cursor - 1, self._cursor, starting=True)
        self._playing.start(1000 // GAME_CLOCK_HZ)
        self.play_button.setText("Pause")
        self.timeline.setFocus()               # the R key reaches the shortcut, Space pauses

    def _stop_play(self):
        self._playing.stop()
        self.sounds.stop()
        self.play_button.setText("Play")

    def _play_step(self):
        if self.timing is None:
            self._stop_play()
            return
        end = self.timeline._span[1]
        clock = self._play_cursor()
        if clock >= end:
            clock = end
            self._stop_play()
        if clock != self._cursor:
            self._play_sounds(self._cursor, clock)
            self._cursor = clock
            self.timeline.set_cursor(clock)
            self._show_cursor()
