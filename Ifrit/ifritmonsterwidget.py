import os
import pathlib
from typing import NamedTuple
from struct import error as struct_error
from PyQt6 import sip
from PyQt6.QtCore import QSettings, Qt, pyqtSignal, QTimer, QEvent, QRect, QPointF
from PyQt6.QtGui import QPainter, QPen, QColor
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTabWidget, QMessageBox, QProgressDialog, QApplication,
    QListWidget, QSplitter, QFileDialog, QComboBox, QLineEdit, QSpinBox,
    QDoubleSpinBox, QAbstractButton, QPlainTextEdit, QTextEdit, QStackedWidget,
    QSizePolicy, QStyledItemDelegate, QStyle, QStyleOptionViewItem, QToolTip, QMenu
)
from Common.filebinding import FileBinding
from Common.autoimport import AutoImportSource
from Common.battlesidefiles import BattleSideFiles
from Common.fileregistry import FileRegistry
from Common.undo import UndoStack
from FF8GameData.dat import ainotes
from FF8GameData.dat.monsteranalyser import GarbageFileError, MonsterAnalyser
from FF8GameData.dat.animloopdetector import find_character_weapon_file_list
from FF8GameData.dat.linkedparts import (animation_map, c0m_number, link_targets, linked_part_setups,
                                         read_sequences)
from FF8GameData.dat.sectionfiles import (SECTION_FILES, SectionTools, SectionFileError,
                                          export_sections, apply_section_files, folder_name_for,
                                          section_file_for_path, layout_names)
from Ifrit.IfritAI.ifritaiwidget import IfritAIWidget
from Ifrit.IfritAI.commandwidget import CommandWidget
from Ifrit.ifritmanager import IfritManager
from Ifrit.fpsbatchdialog import (FpsBatchDialog, FpsBatchReportDialog,
                                  select_battle_model_file_list)
from Ifrit.sectionexportdialog import SectionExportDialog
from Ifrit.IfritDynamicTexture.ifritdynamictexturewidget import IfritDynamicTextureWidget
from Ifrit.IfritSeq.ifritseqwidget import IfritSeqWidget
from Ifrit.IfritAnimSet.ifritanimsetwidget import (AnimSetSource, IfritAnimSetWidget, NO_SOURCE_TOOLTIP,
                                                   TAB_LABEL as ANIM_SET_TAB_LABEL, model_set_infos)
from Ifrit.IfritCameraSeq.ifritcameraseqwidget import IfritCameraSeqWidget, _CAMERA_SECTION_BY_ENTITY
from Ifrit.IfritCameraSeq.camerapreview import CameraPreviewPanel
from Ifrit.IfritDynamicTexture.texturepreviewwidget import TexturePreviewWidget
from SmallWidget.listsearchbar import ListSearchBar
from FF8GameData.monsterdata import EntityType
from Ifrit.Ifrit3D.ifrit3dwidget import Ifrit3DWidget
from Ifrit.Ifrit3D.entrance3dwidget import Entrance3DWidget
from Ifrit.IfritTexture.ifrittexturewidget import IfritTextureWidget
from Ifrit.IfritTexture.editabletexturewidget import EditableTextureWidget
from Ifrit.IfritXlsx.ifritxlsxwidget import IfritXlsxWidget
from Ifrit.IfritStat.ifritstatwidget import IfritStatWidget
from Ifrit.IfritBattleText.ifritbattletextwidget import IfritBattleTextWidget
from Common.deferredcall import defer

# Which .dat section holds the animation sequence per entity type (character-with-weapon has
# none - its Sequence tab stays disabled). Camera's per-type section is _CAMERA_SECTION_BY_ENTITY.
# Matches MonsterAnalyser.analyse_loaded_data's per-type __analyze_sequence_animation() calls -
# keep in sync with that if a new entity type or section layout is added.
_SEQ_SECTION_BY_ENTITY = {
    EntityType.MONSTER: 5,
    EntityType.WEAPON: 4,
    EntityType.WEAPON_NO_ANIM: 2,       # reduced weapon (Zell/Kiros unarmed): 5 real sections
    EntityType.CHARACTER_NO_WEAPON: 6,  # Edea (d7c016): body carries the seq VM itself
}

# Which .dat section holds dynamic-texture data. Only wired up for monsters today - the wiki
# documents section 4 as a real (eyeblink) dynamic-texture section on character bodies too,
# but MonsterAnalyser doesn't parse it there yet, so the tab stays disabled for everything else
# rather than show an empty/non-functional editor.
_DYNAMIC_TEXTURE_SECTION_BY_ENTITY = {
    EntityType.MONSTER: 4,
    EntityType.CHARACTER: 4,            # the eye blink, same format
    EntityType.CHARACTER_NO_WEAPON: 4,  # Edea
}


def _section_of(entity_type, name):
    """The .dat section holding `name` ('texture', 'info_stat', 'battle_script'...) for this file
    type (MonsterAnalyser.SECTION_INDEX_BY_ENTITY), None when the type has none."""
    return MonsterAnalyser.SECTION_INDEX_BY_ENTITY.get(entity_type, {}).get(name)

# Which entity types carry real info_stat + AI/battle_script data (Stat/StatExcel/AI/Battle
# text tabs). MONSTER_NO_MODEL has both despite having no model at all - see
# EntityType.MONSTER_NO_MODEL. Static Texture stays MONSTER-only below: MONSTER_NO_MODEL has
# no texture section either.
_STAT_AI_CAPABLE_ENTITY_TYPES = {EntityType.MONSTER, EntityType.MONSTER_NO_MODEL}

# 3D always starts at section 1, but a reduced weapon (WEAPON_NO_ANIM) has no separate
# skeleton/animation sections - it's geometry-only (section 1), reusing the body's skeleton
# and animation pool. Every other type carries skeleton+geometry+animation as sections 1-3.
# MONSTER_NO_MODEL is deliberately absent - it has no model sections whatsoever, so the tab
# is hidden rather than shown empty.
_3D_SECTIONS_BY_ENTITY = {
    EntityType.MONSTER: "1/2/3",
    EntityType.WEAPON: "1/2/3",
    EntityType.CHARACTER: "1/2/3",
    EntityType.CHARACTER_NO_WEAPON: "1/2/3",
    EntityType.WEAPON_NO_ANIM: "1",
}

# Dynamic property on a control that only changes what is SHOWN (which AI section, the editing
# mode, hex display...), never the file: the edit scan skips it, so browsing a file does not mark
# it modified.
_VIEW_ONLY_PROPERTY = "ifritViewOnly"
# Set on a control once it is wired to edit detection. Kept on the widget itself rather than in a
# set of id()s: the AI tab rebuilds its command rows, and a new row reusing a deleted row's id()
# was taken as already wired, so its edits went unnoticed.
_DIRTY_WIRED_PROPERTY = "ifritDirtyWired"
# The file list Auto-upload reopens: the whole session, kept up to date as files come and go.
SESSION_SELECTION_KEY = "Ifrit battle models"
# The battle stages opened for the previews: one summary entry in the Opened files panel
STAGE_FILES_KEY = "Ifrit battle stage(s)"


class _StageFilesSink:
    """What BattleSideFiles tells its preview, for Ifrit: the stages opened or closed go to the
    battle previews of every file pane (on_changed). Ifrit stands no party from side files: its
    models are the session's own .dat files."""

    def __init__(self, on_changed):
        self._on_changed = on_changed

    def set_party_files(self, _paths):
        pass

    def files_changed(self, reload=False):
        self._on_changed()


class _FileSnapshot(NamedTuple):
    """One undo state of a file."""
    dat: bytes
    ai_notes: dict       # see ainotes.to_data


def _shrink_stack_to_current(stack, policy_cache):
    """Exclude every non-current page of `stack` (a QTabWidget or QStackedWidget) from its own
    minimumSizeHint. Both report the size of their LARGEST page as their own - even for a page
    that's hidden or has never been shown - so a single wide page permanently floors the whole
    widget's width. That floor then propagates out through whatever container holds it (here, the
    multi-file shell's QSplitter), pinning the file list to a sliver regardless of window size.
    Giving each non-current page an Ignored size policy excludes it from that computation; the
    real policy - captured once per widget in `policy_cache` - is restored when a page becomes
    current again. Used at three levels: a pane's own tabs, its nested Stat/AI sub-tabs, and the
    shell's stack of per-file panes (+ the "no file loaded" placeholder)."""
    current = stack.currentWidget()
    for i in range(stack.count()):
        w = stack.widget(i)
        if w is None:
            continue
        if id(w) not in policy_cache:
            policy_cache[id(w)] = w.sizePolicy()
        if w is current:
            w.setSizePolicy(policy_cache[id(w)])
        else:
            w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
    stack.updateGeometry()


class _ClosableItemDelegate(QStyledItemDelegate):
    """Draws a small cross at the right end of every row of a QListWidget; clicking it (or
    middle-clicking the row) calls on_close(row). The click is consumed, so closing a row does not
    select it first."""
    CROSS_BOX = 16      # clickable square, px
    MARGIN = 4

    def __init__(self, list_widget, on_close):
        super().__init__(list_widget)
        self._list = list_widget
        self._on_close = on_close
        self._hover_row = -1             # row under the mouse
        self._hover_cross = False        # ...and the mouse is on its cross
        self._pressed_row = -1           # row whose cross got the mouse press
        list_widget.setMouseTracking(True)
        list_widget.viewport().installEventFilter(self)

    def cross_rect(self, row_rect: QRect) -> QRect:
        s = self.CROSS_BOX
        return QRect(row_rect.right() - s - self.MARGIN, row_rect.center().y() - s // 2 + 1, s, s)

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setWidth(size.width() + self.CROSS_BOX + 2 * self.MARGIN)
        size.setHeight(max(size.height(), self.CROSS_BOX + 4))
        return size

    def paint(self, painter, option, index):
        # Row background (selection/hover) across the whole row, then the text kept clear of the
        # cross. The list reserves enough width for the complete, unshortened name.
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawPrimitive(QStyle.PrimitiveElement.PE_PanelItemViewItem, option, painter, option.widget)
        text_option = QStyleOptionViewItem(option)
        text_option.rect = option.rect.adjusted(0, 0, -(self.CROSS_BOX + 2 * self.MARGIN), 0)
        super().paint(painter, text_option, index)

        row = index.row()
        box = self.cross_rect(option.rect)
        on_cross = row == self._hover_row and self._hover_cross
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if on_cross:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(200, 60, 60))
            painter.drawRoundedRect(box, 3, 3)
            color = QColor(255, 255, 255)
        else:
            color = QColor(option.palette.color(option.palette.ColorRole.HighlightedText if selected
                                                else option.palette.ColorRole.Text))
            if row != self._hover_row and not selected:
                color.setAlpha(110)      # discreet until the row is hovered or selected
        painter.setPen(QPen(color, 1.6))
        r = box.adjusted(4, 4, -4, -4)
        painter.drawLine(QPointF(r.left(), r.top()), QPointF(r.right() + 1, r.bottom() + 1))
        painter.drawLine(QPointF(r.right() + 1, r.top()), QPointF(r.left(), r.bottom() + 1))
        painter.restore()

    def _hit(self, pos):
        """(row, on_cross) under a viewport position; row -1 when on no row."""
        index = self._list.indexAt(pos)
        if not index.isValid():
            return -1, False
        return index.row(), self.cross_rect(self._list.visualRect(index)).contains(pos)

    def eventFilter(self, obj, event):
        t = event.type()
        if t == QEvent.Type.MouseMove:
            row, on_cross = self._hit(event.position().toPoint())
            if (row, on_cross) != (self._hover_row, self._hover_cross):
                self._hover_row, self._hover_cross = row, on_cross
                self._list.viewport().update()
        elif t == QEvent.Type.Leave:
            self._hover_row, self._hover_cross = -1, False
            self._list.viewport().update()
        elif t == QEvent.Type.MouseButtonPress:
            row, on_cross = self._hit(event.position().toPoint())
            if event.button() == Qt.MouseButton.LeftButton and on_cross:
                self._pressed_row = row
                return True
            if event.button() == Qt.MouseButton.MiddleButton and row >= 0:
                return True
        elif t == QEvent.Type.MouseButtonDblClick:
            if self._hit(event.position().toPoint())[1]:
                return True              # a quick second click on the cross is not a row activation
        elif t == QEvent.Type.MouseButtonRelease:
            row, on_cross = self._hit(event.position().toPoint())
            if event.button() == Qt.MouseButton.LeftButton and self._pressed_row >= 0:
                pressed, self._pressed_row = self._pressed_row, -1
                if on_cross and row == pressed:
                    self._on_close(row)
                return True
            if event.button() == Qt.MouseButton.MiddleButton and row >= 0:
                self._on_close(row)
                return True
        elif t == QEvent.Type.ToolTip:
            if self._hit(event.pos())[1]:
                QToolTip.showText(event.globalPos(), "Close this file", self._list.viewport())
                return True
        return super().eventFilter(obj, event)


def _shown_tabs(manager):
    """Which tabs of a file's pane are shown, by the pane's widget attribute: only the sections
    its parsed entity type has (never a filename heuristic). Known before the pane is built, so
    the Opening dialog can count the tabs it will load."""
    et = manager.enemy.entity_type
    stat_ai = et in _STAT_AI_CAPABLE_ENTITY_TYPES
    return {
        '_3d_widget': et in _3D_SECTIONS_BY_ENTITY,
        '_dynamic_texture_widget': et in _DYNAMIC_TEXTURE_SECTION_BY_ENTITY,
        '_seq_widget': et in _SEQ_SECTION_BY_ENTITY,
        '_camera_widget': et in _CAMERA_SECTION_BY_ENTITY,
        '_entrance_widget': manager.entrance_section_index() is not None,
        '_stat_container': stat_ai,
        '_ai_container': stat_ai,
        '_texture_widget': _section_of(et, 'texture') is not None,
        # The exe's anim sets of a character body or weapon: shown when the file has sets, greyed
        # until the exe or an .animset file is open (IfritFilePane._apply_anim_set_tab), not
        # counted here.
        '_anim_set_widget': False,
    }


class _OpeningProgress:
    """The Opening dialog of a file, step by step: it names what is being loaded right now
    (textures, animations, the editor, then each tab) instead of an endless spinner. The number
    of steps is known before the first one, so the bar only moves forward: "Step 3/9"."""

    def __init__(self, parent, name):
        self.name = name
        self.done = 0
        self.dialog = QProgressDialog(f"Opening {name}...", None, 0, 0, parent)
        self.dialog.setWindowTitle("Opening")
        self.dialog.setWindowModality(Qt.WindowModality.WindowModal)
        self.dialog.setMinimumDuration(0)
        self.dialog.setMinimumWidth(380)
        self.dialog.setAutoReset(False)          # reaching the last step must not rewind the bar
        self.dialog.setAutoClose(False)
        self.dialog.show()
        QApplication.processEvents()

    def set_steps(self, count):
        """How many steps the whole opening takes, set once before the first step."""
        self.dialog.setMaximum(count)

    def step(self, text):
        self.done += 1
        self.dialog.setLabelText(f"Opening {self.name}\nStep {self.done}/{self.dialog.maximum()}: {text}...")
        self.dialog.setValue(self.done - 1)
        QApplication.processEvents()

    def close(self):
        self.dialog.setValue(self.dialog.maximum())
        self.dialog.close()


class IfritFilePane(QWidget):
    """The whole tab editor (3D / Dynamic Texture / Sequence / Camera / Stat / AI / Static
    Texture) for ONE loaded .dat file, backed by its own IfritManager.

    One of these exists per loaded file. Because each pane keeps its own widgets and its own
    manager (enemy + textures) alive, switching files in the shell is a pure show/hide - no tab
    is rebuilt and no data is reloaded once a pane exists. The tabs inside a pane are still built
    lazily the first time each is opened (so a pane the user only glances at doesn't pay for the
    3D GL build), and stay built afterwards."""

    dirty_changed = pyqtSignal()   # emitted when this file first becomes edited-but-unsaved
    edited = pyqtSignal()          # emitted on EVERY real edit (drives undo snapshots)
    full_view_toggled = pyqtSignal(bool)   # the 3D tab's "Full view" (the shell hides its side list)

    def __init__(self, ifrit_manager: IfritManager, path: str, settings: QSettings,
                 icon_path="Resources", weapon_provider=None, file_registry=None,
                 linked_parts_provider=None, progress=None, anim_set_source=None):
        """progress: the Opening dialog (_OpeningProgress), told about each tab loaded, or None.
        anim_set_source: the shell's AnimSetSource (the exe / .animset files of the anim set tab)."""
        super().__init__()
        self.ifrit_manager = ifrit_manager   # its enemy + textures are already set for `path`
        self.path = path
        self.settings = settings
        self.icon_path = icon_path
        # Callback(body_path) -> (options, default_index) or None, listing the weapon models loaded
        # in the session so a character body can show one in its hand (see set_weapon_options).
        self._weapon_provider = weapon_provider
        # Callback(monster_path) -> [(IfritManager, {anim: part anim})]: the monsters linked to
        # this one in its encounters (Seifer's Gunblade...), drawn with it like the game does.
        self._linked_parts_provider = linked_parts_provider
        self.dirty = False
        self._edited = set()              # commit-needing sections the user changed (seq/camera/...)
        self._last_edited_tab_index = None  # which tab the most recent edit happened on (undo focus)
        self._edited_sections = set()     # .dat section numbers touched since the last undo commit
        self._loading = False             # True while populating widgets: suppresses dirty flagging
        self._loaded_tabs = set()         # tabs already populated (built once, kept)
        self._ever_loaded_tabs = set()    # tabs loaded at least once: a later load is a RELOAD
                                          # (undo/redo), which must not reset what the user set up
                                          # in that tab - see _load_tab
        self._tab_size_policies = {}      # id(widget) -> its real QSizePolicy (see _shrink_tabs_to_current)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # ── Editor widgets (each bound to THIS pane's manager) ───────────
        self._ai_widget = IfritAIWidget(settings, ifrit_manager, icon_path=icon_path)
        self._seq_widget = IfritSeqWidget(ifrit_manager, icon_path=icon_path,
                                          file_registry=file_registry)
        # Seq writes straight to the in-memory monster on every edit and self-reports via data_edited
        # (so it is excluded from the generic widget scan in _connect_dirty_signals). The pane just
        # dirties + records an undo step; nothing is deferred to Save for it.
        self._seq_widget.data_edited.connect(self._on_edit)
        self._camera_widget = IfritCameraSeqWidget(ifrit_manager, icon_path=icon_path,
                                                  file_registry=file_registry)
        # Camera also writes the model live and self-reports (same as seq).
        self._camera_widget.data_edited.connect(self._on_edit)
        self._3d_widget = Ifrit3DWidget(ifrit_manager, show_controls=True)
        # Its "Battle view" toggle: the model in a scene.out encounter (monsters and character
        # bodies, the ones a battle places on a slot)
        if ifrit_manager.enemy.entity_type in (EntityType.MONSTER, EntityType.CHARACTER,
                                               EntityType.CHARACTER_NO_WEAPON):
            self._3d_widget.enable_battle_view(file_registry)
        # The battle-entrance block (character section 7, weapon 8, Edea 10): the same 3D editor
        # on the same file, through a manager view whose animation list is that block. Its 30 fps
        # conversion of the whole file is the 3D tab's (the file's sequences are section 3's).
        self._entrance_widget = Entrance3DWidget(ifrit_manager.entrance_view(), show_controls=True)
        self._entrance_widget.real30_handler = self._3d_widget._convert_loaded_file_to_real30
        self._3d_widget.share_view_toggles(self._entrance_widget)   # one Skeleton/Texture... switch
        self._texture_widget = IfritTextureWidget(ifrit_manager)
        self._xlsx_widget = IfritXlsxWidget(ifrit_manager)
        self._stat_widget = IfritStatWidget(ifrit_manager, icon_path=icon_path)
        self._battle_text_widget = IfritBattleTextWidget(ifrit_manager)
        self._dynamic_texture_widget = IfritDynamicTextureWidget(ifrit_manager)
        # The exe's battle anim sets (limit breaks, Blue Magic...) on this character's skeleton: the
        # body animations + sequences on a body file, the weapon animations on a weapon file (the same
        # set documents, held by the shared AnimSetSource). Its edits are the sets' (saved by its own
        # buttons), not the .dat's: only a skeleton edit made through its 3D view changes the file.
        self._anim_set_widget = IfritAnimSetWidget(
            ifrit_manager, anim_set_source if anim_set_source is not None else AnimSetSource(FileRegistry()),
            weapon_provider=weapon_provider, icon_path=icon_path, file_registry=file_registry)
        self._anim_set_widget.path = path
        self._anim_set_widget.body_edited.connect(self._on_edit)
        # Dyntex also mutates the model live and self-reports (same as seq/camera).
        self._dynamic_texture_widget.data_edited.connect(self._on_edit)
        # Changes no single control reports: AI lines added/removed, AI code compiled or imported,
        # an xlsx applied onto the file.
        self._ai_widget.ai_edited.connect(self._on_edit)
        self._xlsx_widget.data_edited.connect(self._on_edit)
        # Switching AI section (or inserting a line) rebuilds the command rows: wire the new ones.
        self._ai_widget.lines_rebuilt.connect(lambda: self._connect_dirty_signals(self._ai_container))
        # Controls that only change what is shown. The AI code text is rewritten on every section /
        # mode / hex switch and typing in it changes nothing until Compile (which reports ai_edited).
        for view_control in (self._ai_widget.script_section, self._ai_widget.expert_selector,
                             self._ai_widget.hex_selector, self._ai_widget.notes_button,
                             self._ai_widget.code_widget.code_area_widget,
                             self._xlsx_widget.process_selector, self._xlsx_widget.open_xlsx):
            view_control.setProperty(_VIEW_ONLY_PROPERTY, True)

        # Stat (which owns the Name sub-tab) and StatExcel both edit section 7 -> one "Stat"
        # tab. Battle text edits section 8 like AI -> lives under "AI".
        self._stat_container = QTabWidget()
        self._stat_container.addTab(self._stat_widget, "Editor")
        self._stat_container.addTab(self._xlsx_widget, "Excel (xlsx)")
        self._ai_container = QTabWidget()
        self._ai_container.addTab(self._ai_widget, "AI script")
        self._ai_container.addTab(self._battle_text_widget, "Battle text")

        self._tabs = QTabWidget()
        self._tabs.addTab(self._3d_widget, "1/2/3 - 3D")
        self._tabs.addTab(self._dynamic_texture_widget, "4 - Dynamic Texture")
        self._tabs.addTab(self._seq_widget, "5 - Sequence")
        self._tabs.addTab(self._camera_widget, "6 - Camera")
        self._tabs.addTab(self._entrance_widget, "7 - Entrance")
        self._tabs.addTab(self._stat_container, "7 - Stat")
        self._tabs.addTab(self._ai_container, "8 - AI")
        self._tabs.addTab(self._texture_widget, "11 - Static Texture")
        self._tabs.addTab(self._anim_set_widget, ANIM_SET_TAB_LABEL)
        self._order_tabs_by_section()
        self._tabs.setCurrentIndex(settings.value("ifrit/current_tab", defaultValue=0, type=int))
        self._tabs.currentChanged.connect(self._on_tab_changed)
        layout.addWidget(self._tabs)
        # The 3D tab's "Full view": no tab bar here, and the shell hides its file list and toolbar
        self._3d_widget.enable_full_view()
        self._3d_widget.full_view_toggled.connect(self._on_3d_full_view)

        # A QTabWidget (via its internal QStackedWidget) reports the size of its LARGEST page as
        # its own minimumSizeHint - even for tabs that are hidden or never shown. With every tab
        # eagerly built (see below) AND some tabs (Stat/AI) themselves nested QTabWidgets, that
        # floor stacks up to 1000+ px, which propagates out through the multi-file shell's
        # QSplitter and pins the file list to a sliver on anything narrower than that. Toggling
        # every non-current page to an Ignored size policy excludes it from that computation, so
        # only the tab actually on screen constrains width - applied to all three tab widgets,
        # re-run on every tab change, one level of nesting (Stat/AI's own sub-tabs) included.
        for tw in (self._tabs, self._stat_container, self._ai_container):
            tw.currentChanged.connect(lambda _idx=None, t=tw: self._shrink_tabs_to_current(t))
            self._shrink_tabs_to_current(tw)

        self._connect_3d_edit_signals()
        self._loading = True
        self._apply_visibility()
        # _apply_visibility can hide the tab that was "current" (e.g. the saved current-tab index
        # is a shared, cross-entity-type preference - it may point at Stat/AI for a file that has
        # neither). Hiding a tab does NOT fire currentChanged, so the initial shrink pass above
        # would leave that now-hidden tab un-ignored, permanently flooring this pane's width on
        # a tab the user can never even see. Re-run once more now that visibility is settled.
        self._shrink_tabs_to_current(self._tabs)
        # Load EVERY tab now, not just the visible one, so moving between this monster's tabs is
        # instant afterwards ("load when opening, clean while using"); the tab shown first is
        # loaded first. Hidden tabs (sections this entity type doesn't have) load nothing (gated
        # in _load_tab), and are not counted in the Opening dialog; neither is a greyed tab (the
        # anim set tab without its exe), which loads nothing either.
        saved = self.settings.value("ifrit/current_tab", defaultValue=0, type=int)
        order = sorted(range(self._tabs.count()), key=lambda index: index != saved)
        for index in order:
            if progress is not None and self._tab_usable(index):
                progress.step(f"Loading tab {self._tabs.tabText(index)}")
            self._ensure_tab_loaded(self._tabs.widget(index))
        # Tied to the pane: a pane closed before the tick arrives would otherwise run
        # _end_loading on deleted C++ objects, which aborts the process (see Common/deferredcall).
        defer(self, self._end_loading)

    def _end_loading(self):
        self._loading = False

    def _section_to_tab_map(self):
        """Map each editable .dat section number to the tab widget that shows it (entity-type
        aware), so an undo can invalidate only the tabs whose section actually changed. Sections
        with no editor tab (header, sounds) are simply absent."""
        et = self.ifrit_manager.enemy.entity_type
        m = {}
        if et in _3D_SECTIONS_BY_ENTITY:                       # skeleton/geometry/animation
            for s in ((1,) if et == EntityType.WEAPON_NO_ANIM else (1, 2, 3)):
                m[s] = self._3d_widget
        if et in _DYNAMIC_TEXTURE_SECTION_BY_ENTITY:
            m[_DYNAMIC_TEXTURE_SECTION_BY_ENTITY[et]] = self._dynamic_texture_widget
        if et in _SEQ_SECTION_BY_ENTITY:
            m[_SEQ_SECTION_BY_ENTITY[et]] = self._seq_widget
        if et in _CAMERA_SECTION_BY_ENTITY:
            m[_CAMERA_SECTION_BY_ENTITY[et]] = self._camera_widget
        if et in _STAT_AI_CAPABLE_ENTITY_TYPES:
            m[_section_of(et, 'info_stat')] = self._stat_container
            m[_section_of(et, 'battle_script')] = self._ai_container
        if _section_of(et, 'texture') is not None:
            m[_section_of(et, 'texture')] = self._texture_widget
        entrance = self.ifrit_manager.entrance_section_index()
        if entrance is not None:
            m[entrance] = self._entrance_widget
        return m

    def reload_from_model(self, changed_sections=None, focus_tab_index=None):
        """Refresh the pane from the manager's model after an undo/redo, REUSING every widget instead
        of tearing the pane down and rebuilding it (which reconstructs all the editors + the 3D GL
        view + decompiles the AI - ~2 s). Only the tabs whose section actually changed are marked
        stale (mapped via _section_to_tab_map); the rest keep their widgets untouched. focus_tab_index
        (the tab the undone edit happened on) is brought to the front and reloaded now; other changed
        tabs reload lazily the next time they are shown. changed_sections=None means "unknown" and
        invalidates everything (the safe fallback path). Entity type never changes across an undo, so
        tab visibility/labels stay valid and are left untouched."""
        self._loading = True   # suppress dirty flagging while the reload repopulates controls
        try:
            if changed_sections is None:
                self._loaded_tabs = set()          # unknown -> every tab reloads
            else:
                sec_map = self._section_to_tab_map()
                for s in changed_sections:
                    tab = sec_map.get(s)
                    if tab is not None:
                        self._loaded_tabs.discard(tab)   # only the changed tabs reload
            if (focus_tab_index is not None and 0 <= focus_tab_index < self._tabs.count()
                    and self._tab_usable(focus_tab_index)):
                self._tabs.setCurrentIndex(focus_tab_index)   # jump to the tab that changed
            current = self._tabs.currentWidget()
            if current is not None and current not in self._loaded_tabs:
                self._ensure_tab_loaded(current)   # reload the focused tab now (if it changed)
        finally:
            self._loading = False

    def monster_name(self) -> str:
        try:
            return self.ifrit_manager.enemy.info_stat_data['monster_name'].get_str().strip('\x00')
        except Exception:
            return ""

    def set_model_paths(self, paths):
        """The session's opened models (callable -> paths): the only ones the battle previews (Camera
        tab, Sequence tab, 3D battle view) stand in their party and encounters."""
        self._camera_widget.set_model_paths(paths)
        self._seq_widget.set_model_paths(paths)
        self._3d_widget.set_battle_model_paths(paths)

    def set_stage_source(self, source):
        """The battle stages opened in the session (callable: a0stgNNN.x -> path or None): drawn
        under the encounter by the previews that show the battle (Camera tab, 3D battle view)."""
        self._camera_widget.set_stage_source(source)
        self._3d_widget.set_battle_stage_source(source)

    def show_saved_tab(self):
        """Select the tab the user last had open (shared preference across panes)."""
        idx = self.settings.value("ifrit/current_tab", defaultValue=0, type=int)
        if 0 <= idx < self._tabs.count() and self._tab_usable(idx):
            self._tabs.setCurrentIndex(idx)

    def _tab_usable(self, index) -> bool:
        """Shown and not greyed: a tab the user can open, and that loads something."""
        return self._tabs.isTabVisible(index) and self._tabs.isTabEnabled(index)

    # ── Tab visibility / labels ───────────────────────────────────────

    def _apply_visibility(self):
        """Hide the tabs whose section this entity type does not have (gated on the parsed type,
        never a filename heuristic)."""
        for name, shown in _shown_tabs(self.ifrit_manager).items():
            self._tabs.setTabVisible(self._tabs.indexOf(getattr(self, name)), shown)
        self._apply_anim_set_tab()
        self._update_section_tab_labels()

    def _apply_anim_set_tab(self) -> bool:
        """The anim set tab: hidden on a file no set plays on (monsters, reduced weapons...), greyed
        with a tooltip while neither the exe nor an .animset file is open, usable otherwise. Returns
        whether it is usable."""
        index = self._tabs.indexOf(self._anim_set_widget)
        possible = self._anim_set_widget.can_have_sets()
        usable = possible and self._anim_set_widget.has_sets()
        self._tabs.setTabVisible(index, possible)
        self._tabs.setTabEnabled(index, usable)
        self._tabs.setTabToolTip(index, NO_SOURCE_TOOLTIP if possible and not usable else "")
        return usable

    def refresh_anim_sets(self):
        """The exe or the .animset files were opened or closed: enable or grey the anim set tab, and
        read its sets again when it is loaded (its unsaved set edits are kept)."""
        usable = self._apply_anim_set_tab()
        self._loaded_tabs.discard(self._anim_set_widget)
        if usable and self._tabs.currentWidget() is self._anim_set_widget:
            self._ensure_tab_loaded(self._anim_set_widget)
        self._shrink_tabs_to_current(self._tabs)

    def _update_section_tab_labels(self):
        et = self.ifrit_manager.enemy.entity_type
        self._tabs.setTabText(self._tabs.indexOf(self._3d_widget),
                              f"{_3D_SECTIONS_BY_ENTITY.get(et, '1/2/3')} - 3D")
        self._tabs.setTabText(self._tabs.indexOf(self._seq_widget),
                              f"{_SEQ_SECTION_BY_ENTITY.get(et, 5)} - Sequence")
        self._tabs.setTabText(self._tabs.indexOf(self._camera_widget),
                              f"{_CAMERA_SECTION_BY_ENTITY.get(et, 6)} - Camera")
        self._tabs.setTabText(self._tabs.indexOf(self._dynamic_texture_widget),
                              f"{_DYNAMIC_TEXTURE_SECTION_BY_ENTITY.get(et, 4)} - Dynamic Texture")
        self._tabs.setTabText(self._tabs.indexOf(self._entrance_widget),
                              f"{self.ifrit_manager.entrance_section_index() or 7} - Entrance")
        # c0m127 (no model) holds its stats and AI as sections 1 and 2
        for widget, name, label in ((self._stat_container, 'info_stat', "Stat"),
                                    (self._ai_container, 'battle_script', "AI"),
                                    (self._texture_widget, 'texture', "Static Texture")):
            section = _section_of(et, name)
            if section is not None:
                self._tabs.setTabText(self._tabs.indexOf(widget), f"{section} - {label}")

    def _order_tabs_by_section(self):
        """Put the tabs in the order of the sections they edit for this file type (its first
        section; tabs this type has not, last). The type never changes for a pane: done once."""
        sections = {}
        for section, widget in self._section_to_tab_map().items():
            sections[id(widget)] = min(section, sections.get(id(widget), section))
        order = sorted(range(self._tabs.count()),
                       key=lambda index: (sections.get(id(self._tabs.widget(index)), 1000), index))
        widgets = [self._tabs.widget(index) for index in order]
        for target, widget in enumerate(widgets):
            self._tabs.tabBar().moveTab(self._tabs.indexOf(widget), target)

    def _shrink_tabs_to_current(self, tabs: QTabWidget):
        _shrink_stack_to_current(tabs, self._tab_size_policies)

    # ── Lazy tab loading ──────────────────────────────────────────────

    def _on_3d_full_view(self, on: bool):
        """The 3D tab's "Full view": drop the tab bar here, the shell drops its list and toolbar."""
        self._tabs.tabBar().setVisible(not on)
        self.full_view_toggled.emit(on)

    def _on_tab_changed(self, index: int):
        self.settings.setValue("ifrit/current_tab", self._tabs.currentIndex())
        self._ensure_tab_loaded(self._tabs.currentWidget())

    def refresh_linked_parts(self):
        """Draw the monsters linked to this one (AnimSeq opcode 90 chain, e.g. Seifer's Gunblade)
        in the 3D view, as the game draws them with it. Only once the 3D tab is loaded."""
        if (getattr(self, "_linked_parts_shown", False)
                and self.ifrit_manager.enemy.entity_type == EntityType.MONSTER
                and self._linked_parts_provider is not None):
            self._3d_widget.set_linked_parts(self._linked_parts_provider(self.path))

    def _load_tab(self, widget, is_reload=False):
        """Populate one tab from the model. `is_reload` = this tab was already loaded and is being
        refreshed after an undo/redo, so the tab keeps what the user set up in it (the 3D view its
        camera, animation/frame and selected bone) instead of starting from the defaults."""
        et = self.ifrit_manager.enemy.entity_type
        path = self.path
        if widget is self._3d_widget:
            if et in _3D_SECTIONS_BY_ENTITY:
                # Expand the animation + build matrices up front so the 3D tab is fully ready the
                # moment it's shown (rather than on the first paint), keeping the tab switch clean.
                self.ifrit_manager._ensure_matrices()
                self._3d_widget.load_file(keep_view=is_reload)
                # A character body can display one of the session's loaded weapons in its hand,
                # played on the same animation (see CompositeCharacterWeaponAnimation).
                if et == EntityType.CHARACTER and self._weapon_provider is not None:
                    result = self._weapon_provider(path)
                    if result is not None:
                        options, default_index = result
                        self._3d_widget.set_weapon_options(options, default_index)
                self._linked_parts_shown = True
                self.refresh_linked_parts()
        elif widget is self._entrance_widget:
            if self.ifrit_manager.entrance_section_index() is not None:
                self._entrance_widget.ifrit_manager._ensure_matrices()
                self._entrance_widget.load_file(keep_view=is_reload)
                # The weapon plays its own entrance block in lockstep with the body's.
                if et == EntityType.CHARACTER and self._weapon_provider is not None:
                    result = self._weapon_provider(path)
                    if result is not None:
                        options, default_index = result
                        options = [(label, manager.entrance_view()
                                    if manager is not None and manager.entrance_section_index()
                                    is not None else manager) for label, manager in options]
                        self._entrance_widget.set_weapon_options(options, default_index)
        elif widget is self._texture_widget:
            if _section_of(et, 'texture') is not None:
                self._texture_widget.show_current()   # textures already in the manager
        elif widget is self._seq_widget:
            self._seq_widget.load_file(path)
        elif widget is self._camera_widget:
            self._camera_widget.load_file(path)
        elif widget is self._dynamic_texture_widget:
            if et in _DYNAMIC_TEXTURE_SECTION_BY_ENTITY:
                self._dynamic_texture_widget.load_file(path)
        elif widget is self._stat_container:
            if et in _STAT_AI_CAPABLE_ENTITY_TYPES:
                self._stat_widget.load_data()   # loads its Name sub-tab too
        elif widget is self._ai_container:
            if et in _STAT_AI_CAPABLE_ENTITY_TYPES:
                self._ai_widget.load_file(path)
                self._battle_text_widget.load_data()
        elif widget is self._anim_set_widget:
            if self._anim_set_widget.has_sets():
                self._anim_set_widget.load(path)

    def _ensure_tab_loaded(self, widget):
        if widget is None or widget in self._loaded_tabs:
            return
        self._loaded_tabs.add(widget)
        is_reload = widget in self._ever_loaded_tabs   # loaded before -> an undo/redo invalidated it
        self._ever_loaded_tabs.add(widget)
        nested = self._loading
        self._loading = True
        try:
            self._load_tab(widget, is_reload=is_reload)
            self._connect_dirty_signals(widget)   # scope to THIS tab: scanning the whole pane's
                                                  # widget tree on every (re)load costs ~0.2 s
        except Exception as e:
            # One tab failing to load (e.g. a file with no/broken textures) must not stop the
            # monster from opening now that every tab loads on open. Log it and let a later click
            # retry that one tab.
            print(f"[pane] tab load failed for {type(widget).__name__}: {e}")
            self._loaded_tabs.discard(widget)
            if not is_reload:
                self._ever_loaded_tabs.discard(widget)   # never loaded: a retry is still a first load
        finally:
            if not nested:
                defer(self, self._end_loading)   # tied to the pane: see _load_all_tabs

    # ── Dirty tracking ────────────────────────────────────────────────

    def _connect_3d_edit_signals(self):
        for view in (self._3d_widget, self._entrance_widget):
            self._connect_3d_view_edit_signals(view)

    def _connect_3d_view_edit_signals(self, view):
        bone_editor = getattr(view, 'bone_editor', None)
        if bone_editor is not None:
            for sig_name in ('bone_length_changed', 'bone_parent_changed', 'add_bone_requested',
                             'reset_skeleton_requested', 'animation_rotation_changed',
                             'animation_position_changed', 'animation_scale_changed',
                             'frame_scale_mode_changed'):
                sig = getattr(bone_editor, sig_name, None)
                if sig is not None:
                    sig.connect(self._on_edit)
        # Everything that edits the model bytes through the 3D view but none of the signals above -
        # frame/animation authoring (add/delete/duplicate), fps conversion, direct in-view bone
        # dragging (rotate ring / Ctrl+drag length), and glTF mesh import - fires this one on a
        # real, committed change ONLY (a click that ends in a cancelled dialog never emits it, so
        # cancelling never dirties the file).
        # An action of the 3D view that rewrote other sections (the 30 fps conversion: sequences,
        # camera): reload their tabs, connected BEFORE model_edited so the undo step lists them.
        sections_rewritten = getattr(view, 'sections_rewritten', None)
        if sections_rewritten is not None:
            sections_rewritten.connect(self._on_sections_rewritten)
        model_edited = getattr(view, 'model_edited', None)
        if model_edited is not None:
            model_edited.connect(self._on_edit)

    def _on_sections_rewritten(self, sections):
        self.reload_from_model(changed_sections=set(sections))
        self._edited_sections.update(sections)

    def _connect_dirty_signals(self, root=None):
        """(Re)connect edit signals of the currently-built editable controls. Only user-interaction
        signals are used. Skipped: the 3D / seq / camera / dyntex widgets and the AI command rows
        (they report their own edits), camera/texture PREVIEW panels (read-only, moved by a timer),
        read-only controls (previews filled from the selection) and controls registered as
        view-only (_VIEW_ONLY_PROPERTY). Whether a control edits the file is thus known up front.

        `root` scopes the scan to one just-(re)loaded tab; without it the whole pane's widget tree is
        walked, which is ~0.2 s and pointless when only one tab changed (undo/redo)."""
        scope = root if root is not None else self._tabs
        excluded_roots = [self._3d_widget, self._entrance_widget, self._seq_widget,
                          self._camera_widget, self._dynamic_texture_widget, self._anim_set_widget]
        excluded_roots += scope.findChildren(CameraPreviewPanel)
        excluded_roots += scope.findChildren(TexturePreviewWidget)
        excluded_roots += scope.findChildren(CommandWidget)
        for widget in scope.findChildren(QWidget):
            if widget.property(_DIRTY_WIRED_PROPERTY) or widget.property(_VIEW_ONLY_PROPERTY):
                continue
            if getattr(widget, 'isReadOnly', None) is not None and widget.isReadOnly():
                continue                                   # a display, filled by code
            if isinstance(widget, QLineEdit) and isinstance(widget.parent(), (QSpinBox, QDoubleSpinBox)):
                continue                                   # a spin box's own text: its valueChanged counts
            if any(self._is_descendant(widget, root) for root in excluded_roots):
                continue
            signal = None
            if isinstance(widget, EditableTextureWidget):
                # Static Texture image/palette swapped (or reset) from a PNG: without this the
                # 'texture' key is never set and Save silently skips the texture inject
                widget.imageRefreshed.connect(self._on_edit)
                signal = widget.imageChanged
            elif isinstance(widget, QLineEdit):
                signal = widget.textEdited
            elif isinstance(widget, QComboBox):
                signal = widget.activated
            elif isinstance(widget, (QSpinBox, QDoubleSpinBox)):
                signal = widget.valueChanged               # guarded by _loading
            elif isinstance(widget, QAbstractButton) and widget.isCheckable():
                signal = widget.clicked
            elif isinstance(widget, (QPlainTextEdit, QTextEdit)):
                signal = widget.textChanged                # guarded by _loading
            if signal is not None:
                signal.connect(self._on_edit)
                widget.setProperty(_DIRTY_WIRED_PROPERTY, True)

    @staticmethod
    def _is_descendant(widget, root) -> bool:
        node = widget
        while node is not None:
            if node is root:
                return True
            node = node.parent()
        return False

    def _edited_key_for(self, sender):
        # AI / Stat / Name / 3D / Seq / Camera / DynTex edit the enemy live, so no commit key. Only
        # the Static Texture inject is still deferred.
        if sender is None:
            return None
        if self._is_descendant(sender, self._texture_widget):
            return 'texture'
        return None

    def _sections_for_tab(self, tab_widget):
        """The .dat section number(s) a tab edits (3D spans 1/2/3), inverse of _section_to_tab_map.
        The 3D and Entrance tabs edit the same skeleton and mesh, and a skeleton edit reshapes both
        animation blocks: each counts for the other's sections too."""
        tabs = {tab_widget}
        if tab_widget in (self._3d_widget, self._entrance_widget):
            tabs = {self._3d_widget, self._entrance_widget}
        return [sec for sec, w in self._section_to_tab_map().items() if w in tabs]

    def _on_edit(self, *args):
        if self._loading:
            return
        # The user has to be on a tab to edit it, so the current tab IS the edited one. Record its
        # section(s) so the undo step knows exactly what to restore (just those, not the whole file),
        # and its index so Ctrl+Z brings that tab back up.
        self._last_edited_tab_index = self._tabs.currentIndex()
        self._edited_sections.update(self._sections_for_tab(self._tabs.currentWidget()))
        key = self._edited_key_for(self.sender())
        if key is not None:
            self._edited.add(key)
        if not self.dirty:
            self.dirty = True
            self.dirty_changed.emit()
        self.edited.emit()   # every real edit (not just the first) -> drives undo snapshots

    # ── Commit / save ─────────────────────────────────────────────────

    def _commit(self, include_texture=True):
        """Fold the edited commit-needing widgets into this file's enemy bytes. Only the sections
        actually changed are folded. Stat/Name/AI/3D edit the enemy live, so nothing to do for them.

        include_texture=False skips the Static Texture inject (VincentTim - too heavy to run on
        every undo snapshot); the seq/camera/dyntex folds are cheap in-memory serializations, so an
        undo snapshot folds those to capture their widget-held edits before serializing the model."""
        et = self.ifrit_manager.enemy.entity_type
        # Seq/Camera/DynTex/Stat/Name/AI/3D all write the model live - only the Static Texture inject
        # (VincentTim) is still deferred, because it is far too heavy to run on every edit/snapshot.
        if include_texture and 'texture' in self._edited and _section_of(et, 'texture') is not None:
            self._texture_widget.save_file()

    def save(self):
        """Fold pending edits into the enemy and write this file to disk."""
        self._commit()
        self.ifrit_manager.save_file(self.path)
        self.dirty = False
        self._edited = set()

    # ── Section files (one file per .dat section, see FF8GameData/dat/sectionfiles) ────

    def _section_tools(self) -> SectionTools:
        return SectionTools(self.ifrit_manager.game_data, self.ifrit_manager.compiler,
                            self.ifrit_manager.decompiler)

    def export_section_folder(self, parent_folder, names=None):
        """Write the selected sections in <parent_folder>/<file name>/ (default: all).
        Returns (folder, names written)."""
        self._commit()   # fold what is still held in the widgets (texture inject) before exporting
        folder = pathlib.Path(parent_folder) / folder_name_for(self.path)
        written = export_sections(self.ifrit_manager.enemy, folder, self._section_tools(), names=names)
        return folder, written

    def apply_section_file_list(self, paths) -> list:
        """Apply the chosen section files onto this file (one path per section, in any folder),
        refresh the tabs that changed and mark the file edited (which records one undo step).
        Returns the names applied."""
        self._commit()
        manager = self.ifrit_manager
        applied = apply_section_files(manager.enemy, paths, self._section_tools())
        if not applied:
            return []
        layout = MonsterAnalyser.SECTION_INDEX_BY_ENTITY[manager.enemy.entity_type]
        sections = {layout[section_file.section] for section_file in SECTION_FILES
                    if section_file.name in applied}
        if "info_stat" in applied:
            # The xlsx carries the battle texts too, and those live in the battle script section
            sections.add(layout['battle_script'])
        if "texture" in applied:
            # The Static Texture tab shows PNGs extracted by VincentTim, not the section bytes:
            # re-extract them from the model we just changed.
            texture_data, black_is_transparent = manager.extract_textures_from_memory(manager.enemy)
            manager.texture_data = list(texture_data)
            manager.texture_black_is_transparent = black_is_transparent
        self.reload_from_model(changed_sections=sections)
        self._edited_sections.update(sections)
        self._last_edited_tab_index = self._tabs.currentIndex()
        if not self.dirty:
            self.dirty = True
            self.dirty_changed.emit()
        self.edited.emit()   # one undo step for the whole apply
        return applied


class IfritMonsterWidget(QWidget):
    """Multi-file battle-model editor: holds several .dat files, each in its own IfritFilePane
    (a full editor with its own manager). Switching files is show/hide of pre-built panes.

    Like Alexander (battle stages), a model .dat has no fixed FF8 name and many open at once, so
    this tool has no per-file FileBinding: the shared header toolbar's Import routes to
    open_files(), Save to save_folder()/can_save_folder(), file_bindings_changed refreshes those
    buttons, and the loaded set is published to the Opened-files panel as one summary entry."""

    file_bindings_changed = pyqtSignal()
    # The one summary entry the loaded .dat set has in the Opened files panel.
    REGISTRY_NAME = "Ifrit battle model(s)"

    def __init__(self, settings: QSettings, icon_path="Resources", game_data_folder="FF8GameData",
                 file_registry=None):
        super().__init__()
        if file_registry is None:  # Used alone, it shares its files with nobody
            file_registry = FileRegistry()
        self.file_registry = file_registry
        file_registry.file_closed.connect(self._on_registry_file_closed)
        # kernel.bin, a complementary (read-only) file: when one is open - here or in any other
        # tool - its spell, item and enemy-attack names are the ones shown (Draw / Mug / Drop,
        # abilities, AI), so a modded kernel.bin's names and added spells appear.
        self.kernel_binding = FileBinding("kernel.bin", file_registry,
                                          load_callback=self._on_kernel_names_changed,
                                          file_filter="*kernel*.bin", read_only=True)
        self.kernel_binding.file_closed.connect(self._on_kernel_names_changed)
        # scene.out, complementary: which monsters the game links into one body (Seifer + his
        # Gunblade monster, Mobile Type 8 + probes...), so the 3D view draws them together.
        self.sceneout_binding = FileBinding("scene.out", file_registry, load_callback=self._on_sceneout_changed,
                                            file_filter="scene.out", read_only=True)
        self.sceneout_binding.file_closed.connect(lambda _path: self._set_encounters([]))
        # Side files of the Sequence tab's preview, complementary (read-only): its sounds
        # (audio.fmt) and the game font beside mngrp.bin for its text banner. The preview binds
        # them itself; they are offered here so the header imports them, as every other file.
        self.audio_binding = FileBinding("audio.fmt", file_registry, file_filter="audio.fmt", read_only=True)
        self.mngrp_binding = FileBinding("mngrp.bin", file_registry, file_filter="mngrp.bin", read_only=True)
        # The "Exe - Limit anim." tab's sets: the FF8 exe and/or FFNx effect_NNN.animset files,
        # complementary too (an .animset brings every effect_*.animset of its folder).
        self.anim_set_source = AnimSetSource(file_registry)
        self.anim_set_source.changed.connect(self._on_anim_set_source_changed)
        # an anim set becoming edited or saved changes has_unsaved_changes(): the header re-checks it
        self.anim_set_source.documents_changed.connect(self.file_bindings_changed.emit)
        # Battle stages a0stgNNN.x, complementary: the Camera tab and the 3D battle view draw the
        # encounter's stage under the actors (as Alexander, JumboCactuar and Fujin do), else a grid.
        self.stage_files = BattleSideFiles(self, file_registry, STAGE_FILES_KEY,
                                           _StageFilesSink(self._on_stage_files_changed), patterns=("a0stg*.x",))
        self._encounters = []
        # Ifrit is an Alexander-pattern tool with no per-file FileBinding, so the shared-toolbar
        # Reload button reaches it through the reload_files() / can_reload_files() hooks below
        # rather than through a binding (otherwise Reload would be a no-op for it).
        self.settings = settings
        self.icon_path = icon_path
        self.file_loaded = ""
        self._file_dialog_folder = ""

        # One manager owns the shared GameData (loaded once, ~0.5s) and the Cronos AI-data
        # selection. Every file's own IfritManager reuses this GameData object, so opening N
        # files pays that cost once, not N times.
        self._shared_manager = IfritManager(game_data_folder)
        self._game_data = self._shared_manager.game_data

        # One dict per loaded file: {'path', 'manager', 'pane' (None until built), 'name'}.
        # Opening files only parses each one LEAN (structure + name for the list, no textures, no
        # expanded animation, no editor widgets). Exactly ONE file is ever "fully loaded" at a time:
        # clicking a file in the list builds its whole editor (textures + expanded animation + all
        # tabs + the 3D GL viewer) and tears the previous one down. Simple and light - no preload,
        # no LRU, no RAM budget, and never more than one heavy 3D viewer alive.
        self._files = []
        self._active_index = -1
        self._stack_size_policies = {}     # id(widget) -> real QSizePolicy, see _shrink_stack_to_current

        # ── Undo/redo (snapshot based, one stack per open file - see Common/undo.py) ──
        # Every edit fires the pane's `edited` signal; a short debounce collapses a burst (typing,
        # dragging) into ONE undo step, then a snapshot of the file's saved bytes is recorded.
        self._undo_debounce = QTimer(self)
        self._undo_debounce.setSingleShot(True)
        self._undo_debounce.setInterval(500)
        self._undo_debounce.timeout.connect(self._commit_active_undo)
        self._restoring_undo = False       # guard: applying an undo must not record a new edit
        # NOTE: no QShortcut here. Ctrl+Z/Ctrl+Shift+Z are bound ONCE at the main window (like
        # Ctrl+S) and routed to the active tool's undo()/redo() - a window-level shortcut fires
        # regardless of which child has focus and takes precedence over a focused spin/text field's
        # own field-level undo, which a sub-widget shortcut does not.

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Toolbar ──────────────────────────────────────────────────
        toolbar = QWidget()
        self._toolbar = toolbar
        tl = QHBoxLayout(toolbar)
        tl.setContentsMargins(6, 4, 6, 4)
        tl.setSpacing(4)

        self._fps_batch_btn = QPushButton("Files to 30/60 FPS...")
        self._fps_batch_btn.setToolTip("Convert the animations of several .dat files at once to\n"
                                       "30 or 60 fps, without opening them one by one.")
        self._fps_batch_btn.clicked.connect(self._convert_files_to_fps)

        # Import / Save both run from the shared header toolbar (open_files / save_folder /
        # can_save_folder below), the same wiring Alexander uses. Ctrl+S also saves. The loaded
        # file's name/monster is shown in the left side list, so no label is needed here.
        # Section files: each .dat section as its own editable file, one folder per .dat.
        self._extract_sections_btn = QPushButton("Extract sections...")
        self._extract_sections_btn.setToolTip("Write the selected sections of the open file as separate files\n"
                                              "(ai.md, camera.xml, anim_seq.xml, info_stat.xlsx,\n"
                                              "texture_00.tim...) in a folder named after it.\n"
                                              "Right-click to define which sections to export for all models.")
        self._extract_sections_btn.clicked.connect(self._extract_sections)
        self._extract_sections_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._extract_sections_btn.customContextMenuRequested.connect(self._extract_sections_menu)

        self._apply_sections_btn = QPushButton("Apply sections...")
        self._apply_sections_btn.setToolTip("Apply a section folder onto the open file. You choose\n"
                                            "which sections to take; the others are left as they are.")
        self._apply_sections_btn.clicked.connect(self._apply_sections)

        for w in [self._fps_batch_btn, self._extract_sections_btn,
                  self._apply_sections_btn]:
            tl.addWidget(w)
        tl.addStretch()

        # ── Stack of per-file panes + placeholder ────────────────────
        self._stack = QStackedWidget()
        self._placeholder = QLabel("No file loaded — use Import to open one or more battle model "
                                   "(.dat) files.")
        self._placeholder.setWordWrap(True)   # else its own minimumSizeHint is its full unwrapped
                                              # single-line width - see _shrink_stack_to_current
        self._placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._placeholder.setStyleSheet("color:#888;")
        self._stack.addWidget(self._placeholder)
        # Like a pane's own tabs, this stack reports the size of its LARGEST page (the pane or the
        # placeholder) as its own minimumSizeHint - even the one not currently shown - which would
        # floor the file list's max width. Keep only the active page counted; re-applied whenever
        # the active page changes AND whenever a new pane is added (in _build_pane - adding a widget
        # doesn't fire currentChanged by itself).
        self._stack.currentChanged.connect(
            lambda _idx=None: _shrink_stack_to_current(self._stack, self._stack_size_policies))
        _shrink_stack_to_current(self._stack, self._stack_size_policies)

        # ── Loaded-files side list ───────────────────────────────────
        self._file_list = QListWidget()
        self._file_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._file_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._file_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self._file_list.setToolTip("Files loaded in memory. Click one to edit it; a leading * "
                                   "marks a file with unsaved changes. The cross (or a middle-click) "
                                   "closes a file.")
        self._file_list.currentRowChanged.connect(self._on_file_list_changed)
        self._file_list.setItemDelegate(_ClosableItemDelegate(self._file_list, self._close_file))
        model = self._file_list.model()
        for signal in (model.rowsInserted, model.rowsRemoved, model.modelReset, model.dataChanged):
            signal.connect(self._fit_file_list_width)
        left_panel = QWidget()
        self._left_panel = left_panel
        lp = QVBoxLayout(left_panel)
        lp.setContentsMargins(4, 4, 0, 4)
        lp.setSpacing(2)
        self._file_search = ListSearchBar(self._file_list)  # Ctrl+F over the loaded files
        lp.addWidget(QLabel("Loaded files"))
        lp.addWidget(self._file_search)
        lp.addWidget(self._file_list, 1)

        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.addWidget(left_panel)
        self._splitter.setCollapsible(0, False)
        self._splitter.addWidget(self._stack)
        self._splitter.setStretchFactor(0, 0)
        self._splitter.setStretchFactor(1, 1)
        self._splitter.setSizes([220, 900])

        root.addWidget(toolbar)
        root.addWidget(self._splitter, 1)

        # Ctrl+S is a single global shortcut on the main window (FF8UltimateEditorWidget) that saves
        # the active tool through the shared toolbar - no per-tool shortcut, to avoid an ambiguous
        # Ctrl+S when Ifrit has focus.

        # Load the Cronos AI tables and names once at startup (no file to reload yet).
        cronos_mode = file_registry.cronos_mode   # the editor's Cronos box
        self._apply_cronos_data(cronos_mode.enabled)
        cronos_mode.changed.connect(self._on_cronos_changed)
        self._update_section_buttons()   # nothing shown yet -> both off
        self.kernel_binding.load_opened_file()   # another tool may have opened a kernel.bin already
        self.anim_set_source.load_opened_files()   # the exe may be open in Fujin, Cid...

    def file_bindings(self):
        """The fixed-name files of this tool, all complementary (read-only): kernel.bin, scene.out
        and the Sequence preview's audio.fmt and mngrp.bin. The .dat models have no fixed name -
        they go through open_files() / save_folder()."""
        return [self.kernel_binding, self.sceneout_binding, self.audio_binding, self.mngrp_binding,
                *self.anim_set_source.bindings()]

    def complementary_entries(self):
        """The header's Import complementary: the fixed-name files (file_bindings) and the battle
        stages, which have no fixed name."""
        entries = [(binding.file_name, (lambda b=binding: b.open_remembered(self))) for binding in self.file_bindings()]
        entries.append(("Battle stages: a0stg###.x (drawn under the encounter in the Camera tab and the 3D battle "
                        "view; several, Ctrl+A for all)", self.stage_files.import_stages))
        return entries

    def _on_stage_files_changed(self):
        for f in self._files:
            if f.get('pane') is not None:
                f['pane'].set_stage_source(self.stage_files.path)

    def _on_anim_set_source_changed(self):
        for f in self._files:
            if f.get('pane') is not None:
                f['pane'].refresh_anim_sets()

    STAT_CURVES = ('hp', 'str', 'vit', 'mag', 'spr', 'spd', 'eva')

    def battle_setup_monsters(self):
        """The monsters opened here, for SolomonRing's damage formula popups: {'name', 'curves'}
        with each stat's 4 curve bytes, as currently edited. Files without monster stats (a
        character or weapon model, an empty file) are left out."""
        monsters = []
        for f in self._files:
            if f.get('blank'):
                continue
            info = getattr(f['manager'].enemy, 'info_stat_data', None) or {}
            curves = {stat: list(info.get(stat) or []) for stat in self.STAT_CURVES}
            if any(len(curve) != 4 for curve in curves.values()):
                continue
            label = os.path.basename(f['path'])
            monsters.append({'name': f"{f['name']} ({label})" if f['name'] else label, 'curves': curves})
        return monsters

    # ── Shared header toolbar hooks (Alexander pattern) ───────────────

    def auto_import_sources(self):
        return [AutoImportSource("battle model (.dat)",
                                 ("*.dat",), self.open_files, selection_only=True,
                                 selection_key=SESSION_SELECTION_KEY),
                self.stage_files.auto_import_source()]

    def open_files(self, paths=None):
        """Open one or more model .dat files at once (shared header Import routes here). Non-model
        files (b0wave.dat, r0win.dat...) are rejected on the name."""
        key = "battle model (.dat)"  # per file type: re-open where models were last found (persisted)
        folder = (self.file_registry.last_folder(key) or self._file_dialog_folder
                  or (os.path.dirname(self.file_loaded) if self.file_loaded else os.getcwd()))
        if paths is None:
            paths, _ = QFileDialog.getOpenFileNames(
                self, "Open battle model files", folder,
                f"{IfritManager.BATTLE_MODEL_FILE_FILTER};;All .dat (*.dat)")
        if not paths:
            return
        self.file_registry.remember_folder(key, os.path.dirname(paths[0]))
        good = [p for p in paths if IfritManager.is_openable_model_file(p)]
        skipped = [os.path.basename(p) for p in paths if not IfritManager.is_openable_model_file(p)]
        if skipped:
            QMessageBox.information(
                self, "Some files skipped",
                "These are known non-model battle files (magic effects, wave/victory) and were "
                "skipped:\n\n" + "\n".join(skipped))
        if not good:
            return
        # Add to the current session rather than replacing it: opening more models keeps the
        # ones already open (and their unsaved edits) and appends the new ones to the list.
        self._append_to_session(good)

    def save_folder(self):
        """Write every changed file back to disk - the shared header Save button routes here."""
        self._save_file()

    def can_save_folder(self) -> bool:
        return any(f['pane'] is not None and f['pane'].dirty for f in self._files)

    def has_unsaved_changes(self) -> bool:
        # A changed .dat (the header Save writes it), or an edited anim set of the "Exe - Limit anim."
        # tab (saved by that tab's own buttons, as an .animset file or into the exe): both count for
        # the window-title * and the close-window prompt.
        return self.can_save_folder() or self.anim_set_source.has_modified()

    # ── Loading ───────────────────────────────────────────────────────

    def load_file(self, path):
        """Load a single .dat (replaces the session with just it)."""
        if path:
            self._file_dialog_folder = os.path.dirname(path)
            self._build_session([path])

    def _remember_session(self):
        """Auto-upload reopens the whole session: every file in the list, whichever Import (or
        auto-loaded weapon) brought it in, saved again each time the list changes. Closing the
        last file keeps the previous list (an empty selection is never stored)."""
        self.file_registry.remember_files(SESSION_SELECTION_KEY, [f['path'] for f in self._files])

    def _read_file_entries(self, paths):
        """Lean-parse each .dat into a session entry (structure + name for the list only - no
        textures, no expanded animation, no editor widgets). The heavy work (textures + animation
        + all tabs + 3D viewer) is done per file when it's clicked, one at a time (_activate_index).
        Each file gets its OWN manager sharing the one GameData. Shows a cancelable progress dialog.
        Returns (files, skipped): the entries and the basenames of the empty/unreadable ones.
        Shared by _build_session (replace) and _append_to_session (add)."""
        progress = QProgressDialog("Reading files...", "Cancel", 0, len(paths), self)
        progress.setWindowTitle("Load files")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)        # show at once and stay up (a load is always >0.3s),
        progress.setAutoClose(False)          # rather than flashing/vanishing; we close it by hand
        progress.setAutoReset(False)          # (so reaching a phase's max doesn't dismiss it early)
        progress.setValue(0)
        QApplication.processEvents()
        files = []
        skipped = []                          # empty / unreadable placeholder .dat
        for index, path in enumerate(paths):
            progress.setValue(index)
            progress.setLabelText(f"{os.path.basename(path)}  ({index + 1}/{len(paths)})")
            QApplication.processEvents()
            if progress.wasCanceled():
                break
            # Some battle .dat are empty placeholders (e.g. Squall's unused weapon slot d0w007.dat
            # is 0 bytes). Rather than skip them, open them as a blank model of the kind the
            # filename implies (an empty weapon/character/monster): all the type's tabs are there,
            # just showing nothing, so the slot can be filled in and saved. Only a filename we
            # can't classify falls through to being skipped.
            if os.path.getsize(path) == 0:
                manager = IfritManager(game_data=self._game_data)
                enemy = manager.create_blank_enemy(path)
                if enemy is None:
                    skipped.append(os.path.basename(path))
                    continue
                manager.set_active_enemy(enemy, path, textures=([], True))
                files.append({'path': path, 'manager': manager, 'pane': None,
                              'name': 'empty', 'blank': True})
                continue
            manager = IfritManager(game_data=self._game_data)
            try:
                # free_animation=True: keep the loaded file lean (~0.5 MB anim vs ~30 MB); the
                # animation re-expands when the file is clicked and its pane is built.
                enemy = manager.parse_file(path, free_animation=True)
            except GarbageFileError:
                skipped.append(os.path.basename(path))   # empty/corrupt model data
                continue
            except Exception as e:
                print(f"[load] Could not parse {path}: {e}")
                skipped.append(os.path.basename(path))
                continue
            # Bind the parsed enemy to its manager cheaply (compiler + empty textures, NO VincentTim
            # extraction). Textures are extracted later, only when this file is the one being shown.
            manager.set_active_enemy(enemy, path, textures=([], True))
            name = ""
            try:
                name = enemy.info_stat_data['monster_name'].get_str().strip('\x00')
            except Exception:
                pass
            files.append({'path': path, 'manager': manager, 'pane': None, 'name': name})
        progress.close()
        return files, skipped

    def _build_session(self, paths):
        """Open a set of files, REPLACING any previous session, and show the first one.
        (Adding to an existing session instead is _append_to_session.)"""
        files, skipped = self._read_file_entries(paths)
        if not files:
            if skipped:
                QMessageBox.information(self, "No files loaded",
                    "The selected file(s) are empty or unreadable:\n\n" + "\n".join(skipped))
            return
        self._discard_panes()
        self._files = files
        self._active_index = -1
        self._file_dialog_folder = os.path.dirname(files[0]['path'])
        self._populate_file_list()
        self._activate_index(0, show_busy=True)   # fully load + show the first file
        if skipped:
            QMessageBox.information(self, "Some files skipped",
                "These files are empty or unreadable and were skipped:\n\n" + "\n".join(skipped))
        self.file_registry.open_file(
            self.REGISTRY_NAME,
            FileRegistry.summarize_paths([f['path'] for f in files], "model"))
        self._remember_session()
        self.file_bindings_changed.emit()

    def _append_to_session(self, paths):
        """Add files to the current session WITHOUT replacing it: the files already open stay in
        the list, the new ones are appended to it and the first of them is shown. Files already in
        the session are skipped (no duplicate entries). Falls back to a fresh session when nothing
        is open yet."""
        if not self._files:
            self._build_session(paths)
            return
        loaded = {os.path.normcase(os.path.abspath(f['path'])) for f in self._files}
        already = [os.path.basename(p) for p in paths
                   if os.path.normcase(os.path.abspath(p)) in loaded]
        new_paths = [p for p in paths
                     if os.path.normcase(os.path.abspath(p)) not in loaded]
        if not new_paths:
            if already:
                QMessageBox.information(self, "Already open",
                    "The selected file(s) are already in the session:\n\n" + "\n".join(already))
            return
        files, skipped = self._read_file_entries(new_paths)
        if not files:
            if skipped:
                QMessageBox.information(self, "No files added",
                    "The selected file(s) are empty or unreadable:\n\n" + "\n".join(skipped))
            return
        first_new = len(self._files)
        self._files.extend(files)
        for i in range(first_new, len(self._files)):
            self._file_list.addItem(self._list_label(i))
        self._file_dialog_folder = os.path.dirname(files[0]['path'])
        self.file_registry.open_file(
            self.REGISTRY_NAME,
            FileRegistry.summarize_paths([f['path'] for f in self._files], "model"))
        self._remember_session()
        self.file_bindings_changed.emit()
        notes = []
        if already:
            notes.append("Already open (skipped):\n" + "\n".join(already))
        if skipped:
            notes.append("Empty or unreadable (skipped):\n" + "\n".join(skipped))
        if notes:
            QMessageBox.information(self, "Some files skipped", "\n\n".join(notes))
        # Opening a file means wanting to look at it: show the first one just opened rather than
        # staying on the file that happened to be open (the others wait in the list).
        self._activate_index(first_new, show_busy=True)


    def _discard_panes(self):
        """Tear down the built pane (when replacing the session)."""
        for f in self._files:
            pane = f.get('pane')
            if pane is not None:
                self._stack.removeWidget(pane)
                self._stack_size_policies.pop(id(pane), None)   # avoid a stale entry if id() is reused
                sip.delete(pane)   # synchronous, see _destroy_current_pane
        self._files = []

    def _on_registry_file_closed(self, file_name, _path):
        """The .dat set was removed from the Opened files panel: close the whole session."""
        if file_name == self.REGISTRY_NAME:
            self._close_session()

    def _close_session(self):
        """Drop every open file (and its unsaved edits / undo history) and show the placeholder."""
        self._undo_debounce.stop()
        self._stack.setCurrentWidget(self._placeholder)
        self._discard_panes()
        self._active_index = -1
        self.file_loaded = ""
        self._populate_file_list()
        self._update_section_buttons()
        self.file_bindings_changed.emit()

    def _fit_file_list_width(self, *_args):
        """Reserve the widest complete label, its close cross, and the scrollbar gutter."""
        listing = self._file_list
        option = QStyleOptionViewItem()
        option.initFrom(listing)
        option.widget = listing
        width = max((listing.itemDelegate().sizeHint(option, listing.model().index(row, 0)).width()
                     for row in range(listing.count())), default=0)
        if width:
            width += 2 * listing.frameWidth() + listing.verticalScrollBar().sizeHint().width()
        listing.setMinimumWidth(width)

    def _populate_file_list(self):
        self._file_list.blockSignals(True)
        self._file_list.clear()
        for index in range(len(self._files)):
            self._file_list.addItem(self._list_label(index))
        self._file_list.blockSignals(False)

    def _list_label(self, index) -> str:
        f = self._files[index]
        name = pathlib.Path(f['path']).name
        if f['name']:
            name = f"{name}  ({f['name']})"
        dirty = f['pane'] is not None and f['pane'].dirty
        return ("* " if dirty else "   ") + name

    def _refresh_list_item(self, index):
        item = self._file_list.item(index)
        if item is not None:
            item.setText(self._list_label(index))

    # ── Switching ─────────────────────────────────────────────────────

    def _on_file_list_changed(self, row: int):
        if row < 0 or row >= len(self._files) or row == self._active_index:
            return
        self._activate_index(row, show_busy=True)   # show "Opening..." if this file isn't built yet

    def _activate_index(self, index: int, show_busy: bool = False):
        """Fully load and show file[index]. Exactly one file is loaded at a time: this builds the
        clicked file's whole editor (textures + expanded animation + all tabs + the 3D viewer) and
        tears the previously-shown one down (freeing its 3D GL context + animation). If the file
        being left has unsaved edits, the user is asked to save / discard / cancel first. show_busy
        pops a brief "Opening..." indicator while the (always non-trivial) build runs."""
        if index < 0 or index >= len(self._files):
            return
        if index == self._active_index and self._files[index]['pane'] is not None:
            return                                     # already the shown file
        self._flush_pending_undo()                     # snapshot pending edits of the file being left
        if not self._confirm_leave_current("switching"):  # unsaved-edits guard -> keep list on current
            self._file_list.blockSignals(True)
            self._file_list.setCurrentRow(self._active_index)
            self._file_list.blockSignals(False)
            return
        self._destroy_current_pane()                   # only ever one pane alive
        self._active_index = index
        f = self._files[index]
        if show_busy:
            progress = _OpeningProgress(self, f['name'] or os.path.basename(f['path']))
            try:
                self._build_pane(index, progress)
            finally:
                progress.close()
        else:
            self._build_pane(index)
        f['pane'].show_saved_tab()
        self._stack.setCurrentWidget(f['pane'])
        self.file_loaded = f['path']
        self._file_list.blockSignals(True)
        self._file_list.setCurrentRow(index)
        self._file_list.blockSignals(False)
        self._update_section_buttons()

    def _confirm_leave_current(self, action="switching") -> bool:
        """Before switching away from (or closing) the shown file, guard its unsaved edits: Save
        writes them, Discard drops them (the file goes back to its on-disk content), Cancel keeps
        the file shown. Returns True to proceed, False to abort. `action` words the question."""
        if not (0 <= self._active_index < len(self._files)):
            return True
        f = self._files[self._active_index]
        pane = f['pane']
        if pane is None or not pane.dirty:
            return True
        name = f['name'] or os.path.basename(f['path'])
        resp = QMessageBox.question(
            self, "Unsaved changes",
            f"{name} has unsaved changes.\nSave them before {action}?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save)
        if resp == QMessageBox.StandardButton.Cancel:
            return False
        if resp == QMessageBox.StandardButton.Save:
            try:
                pane.save()
                if f.get('undo') is not None:
                    f['undo'].mark_saved()
                self._refresh_list_item(self._active_index)
                self.file_bindings_changed.emit()
            except Exception as e:
                QMessageBox.warning(self, "Save failed", f"Could not save {name}:\n{e}")
                return False
        else:
            # Every editor writes the model live, so leaving the edits in memory would bring them
            # back the next time the file is opened (and Save would write them after all).
            self._undo_debounce.stop()
            self._destroy_current_pane()
            self._reparse_entry(f)
            self._refresh_list_item(self._active_index)
            self.file_bindings_changed.emit()
        return True

    def _reparse_entry(self, f):
        """Re-read one session entry from disk, lean (as when opened): its manager gets the on-disk
        model back and its undo history restarts from it. The entry must have no built pane."""
        manager = f['manager']
        f['undo'] = None                  # baseline re-captured from the fresh model on next open
        try:
            if os.path.getsize(f['path']) == 0:       # 0-byte placeholder -> re-open as blank
                enemy = manager.create_blank_enemy(f['path'])
                if enemy is not None:
                    manager.set_active_enemy(enemy, f['path'], textures=([], True))
                    f['name'] = 'empty'
                return
            # Lean re-parse (name for the list); textures + animation re-load when shown.
            enemy = manager.parse_file(f['path'], free_animation=True)
            manager.set_active_enemy(enemy, f['path'], textures=([], True))
        except Exception as e:
            print(f"[reload] Could not reparse {f['path']}: {e}")
            return
        try:
            f['name'] = enemy.info_stat_data['monster_name'].get_str().strip('\x00')
        except Exception:
            f['name'] = ""

    def _close_file(self, index: int):
        """Close one file of the session (the cross of its row in the list). Unsaved edits of the
        shown file are guarded (Save / Discard / Cancel) - only the shown file can have any, the
        others were saved or discarded when switching away. Closing the shown file shows its
        neighbour; closing the last one empties the session."""
        if not (0 <= index < len(self._files)):
            return
        was_active = index == self._active_index
        if was_active:
            self._flush_pending_undo()
            if not self._confirm_leave_current("closing"):
                return
            self._undo_debounce.stop()
            self._destroy_current_pane()
            self._stack.setCurrentWidget(self._placeholder)
        del self._files[index]
        self._file_list.blockSignals(True)
        self._file_list.takeItem(index)
        self._file_list.blockSignals(False)
        if not self._files:
            self._close_session()
            self.file_registry.close_file(self.REGISTRY_NAME)
            return
        self.file_registry.open_file(
            self.REGISTRY_NAME,
            FileRegistry.summarize_paths([f['path'] for f in self._files], "model"))
        if was_active:
            self._active_index = -1
            self._activate_index(min(index, len(self._files) - 1), show_busy=True)
        else:
            if index < self._active_index:
                self._active_index -= 1
            self._file_list.blockSignals(True)
            self._file_list.setCurrentRow(self._active_index)
            self._file_list.blockSignals(False)
        self._remember_session()
        self.file_bindings_changed.emit()

    def _destroy_current_pane(self):
        """Tear down whichever single pane is currently built - freeing its 3D viewer + GL context
        and reclaiming its ~30 MB expanded animation. No-op if none is built.

        The pane is deleted SYNCHRONOUSLY (sip.delete), not with deleteLater(). deleteLater left
        the C++ pane alive (hidden, still a child of the stack) until the next event pump - a
        window in which the pane's Python side can become cyclic garbage the collector tears
        apart while the C++ half, with its still-armed child QTimers, lives on: the next pump
        then fires a timer into a cleared slot and the process dies on an access violation (the
        test_single_pane mid-run crash; see Common/deferredcall for the full mechanism). Every
        caller reaches this from outside the pane (file-list click, toolbar reload, Cronos
        toggle), never from one of the pane's own signals, so deleting it on the spot is safe -
        and it makes the teardown this method promises (GL context + RAM freed NOW) actually
        happen now instead of at some later pump."""
        self._set_full_view(False)        # the pane in full view is going away
        for f in self._files:
            pane = f.get('pane')
            if pane is None:
                continue
            self._stack.removeWidget(pane)
            self._stack_size_policies.pop(id(pane), None)   # avoid a stale entry if id() is reused
            sip.delete(pane)
            f['pane'] = None
            try:
                f['manager'].enemy.free_animation()         # drop the expanded animation
            except Exception:
                pass

    def _set_full_view(self, on: bool):
        """The 3D tab's "Full view": hide the file list and the toolbar around the active pane."""
        self._toolbar.setVisible(not on)
        self._left_panel.setVisible(not on)

    def _build_pane(self, index: int, progress=None):
        """Fully load file[index]: extract its textures (VincentTim), expand its animation, and
        build its editor pane (all tabs + the 3D viewer). This is the one heavy step, paid only
        for the file the user actually opens. progress: the Opening dialog, told each step."""
        f = self._files[index]
        manager = f['manager']
        enemy = manager.enemy
        step = progress.step if progress is not None else (lambda _text: None)
        if progress is not None:     # 3 steps of our own, then one per tab this file shows
            # (+ the anim set tab when it loads: a character file with sets, the exe or an .animset open)
            anim_sets = bool(model_set_infos(enemy, f['path'])) and self.anim_set_source.has_data()
            progress.set_steps(3 + sum(_shown_tabs(manager).values()) + int(anim_sets))
        step("Extracting textures")
        # Real textures now - skipped at open time to keep loading light. Blank placeholder files
        # (0-byte slots) have nothing to extract; they keep their empty texture set.
        if not f.get('blank') and enemy.entity_type != EntityType.MONSTER_NO_MODEL:
            try:
                textures = manager.extract_textures(enemy, f['path'])
                manager.set_active_enemy(enemy, f['path'], textures=textures)
            except Exception as e:
                print(f"[texture] {f['path']}: {e}")
        # Expand the animation before the pane's 3D view poses it (bone matrices must be ready,
        # incl. for a character's weapon overlay which reads the body's matrices).
        step("Expanding animations")
        try:
            enemy.ensure_animation_expanded()
        except Exception:
            pass
        step("Building the editor (tabs and 3D view)")
        pane = IfritFilePane(manager, f['path'], self.settings, self.icon_path,
                             weapon_provider=self._weapon_options_for,
                             file_registry=self.file_registry,
                             linked_parts_provider=self._linked_parts_for, progress=progress,
                             anim_set_source=self.anim_set_source)
        pane.dirty_changed.connect(lambda entry=f: self._on_pane_dirty(entry))
        pane.edited.connect(self._on_active_edited)          # every edit -> (debounced) undo snapshot
        pane.full_view_toggled.connect(self._set_full_view)
        pane.set_model_paths(self._opened_model_paths)
        pane.set_stage_source(self.stage_files.path)
        f['pane'] = pane
        self._ensure_undo_stack(f)   # baseline = the just-loaded (== on-disk) model; kept across rebuilds
        self._stack.addWidget(pane)
        # Adding a widget doesn't make it current (no currentChanged fires), so keep the stack's
        # min-size floored to the shown page (see _shrink_stack_to_current).
        _shrink_stack_to_current(self._stack, self._stack_size_policies)

    def _opened_model_paths(self):
        """The models opened in this session: the battle previews stand only these, never a file
        found on disk."""
        return [f['path'] for f in self._files if not f.get('blank')]

    def _autoload_character_weapons(self, body_path):
        """Bring a character's weapon .dat files into the session automatically.

        A character body only shows a weapon in its hand if that weapon model is loaded (see
        _weapon_options_for). So when a character's 3D view opens, lean-load the weapon files
        that sit next to it on disk (d0c000.dat -> d0w*.dat) but aren't in the session yet -
        the user no longer has to hunt down and open the weapon file separately for it to
        appear. Empty (0-byte) weapon slots and already-loaded files are skipped. Loaded
        weapons also show up in the file list, switchable/editable like any other. Textures
        are NOT extracted here - that is done by _ensure_weapon_textures when the weapon is
        actually offered, so it also covers weapons that were already in the session (e.g.
        loaded with the character from a folder) but never opened. Returns True if any file
        was added."""
        loaded = {os.path.normcase(os.path.abspath(f['path'])) for f in self._files}
        added = False
        for weapon_path in find_character_weapon_file_list(body_path):
            path = str(weapon_path)
            if os.path.normcase(os.path.abspath(path)) in loaded:
                continue
            if os.path.getsize(path) == 0:
                continue                               # empty weapon slot - nothing to overlay
            manager = IfritManager(game_data=self._game_data)
            try:
                # Lean parse (like _build_session); the animation re-expands on demand when the
                # weapon is posed as an overlay (Ifrit3DWidget._set_weapon_manager -> _ensure_matrices).
                enemy = manager.parse_file(path, free_animation=True)
            except Exception as e:
                print(f"[weapon autoload] {path}: {e}")
                continue
            manager.set_active_enemy(enemy, path, textures=([], True))   # bind (compiler); textures later
            self._files.append({'path': path, 'manager': manager, 'pane': None, 'name': ''})
            self._file_list.addItem(self._list_label(len(self._files) - 1))
            added = True
        if added:
            self._remember_session()
            self.file_bindings_changed.emit()
        return added

    def _ensure_weapon_textures(self, f):
        """Extract a weapon file's textures if they aren't loaded yet, so its overlay renders
        textured instead of merging in invisibly. A weapon loaded but never opened has empty
        textures (they're extracted only when its own pane is built) - THAT is the 'I have to
        click the weapon once, then go back to the character, to see it' symptom: the overlay
        needs the weapon's textures, and nothing had extracted them. Idempotent: a weapon whose
        textures are already loaded (opened before, or extracted here earlier) is skipped, so
        this costs one extraction per weapon per session."""
        manager = f['manager']
        if f.get('blank') or manager.texture_data:
            return
        try:
            textures = manager.extract_textures(manager.enemy, f['path'])
            manager.set_active_enemy(manager.enemy, f['path'], textures=textures)
        except Exception as e:
            print(f"[weapon texture] {f['path']}: {e}")

    def _weapon_options_for(self, body_path):
        """Weapon-selector options for a character body pane: every WEAPON model loaded in the
        session, the ones for THIS character (same dXc/dXw slot digit) listed first and the rest
        marked '(other char)', plus a 'None' entry. Returns (options, default_index) with the
        default on the character's first weapon, or None if no weapon is loaded (selector stays
        hidden). options entries are (label, manager_or_None)."""
        slot = IfritManager.character_slot_of(body_path)
        if slot is None:
            return None
        # Pull this character's weapon files in from disk first, so a character always opens
        # with its weapon available even when the weapon file wasn't loaded by hand.
        self._autoload_character_weapons(body_path)
        weapons = []                                   # (name, manager, matches_this_character)
        for f in self._files:
            if not IfritManager.is_weapon_file(f['path']):
                continue
            # WEAPON = full model with its own skeleton/animation; WEAPON_NO_ANIM = the reduced
            # form (Zell's gloves, Kiros's katals) whose mesh is skinned to the BODY's bones and
            # posed by the body's animation (see Ifrit3DWidget._current_weapon_verts).
            if f['manager'].enemy.entity_type not in (EntityType.WEAPON, EntityType.WEAPON_NO_ANIM):
                continue
            matches = (IfritManager.character_slot_of(f['path']) == slot)
            if matches:
                # This character's own weapons can be overlaid (default + switching), so make sure
                # they're textured. Other characters' weapons stay lazy (extracted if opened) - they
                # are only an occasional cross-dress pick and keeping them lazy bounds the cost to
                # this one character's handful of weapons.
                self._ensure_weapon_textures(f)
            weapons.append((os.path.basename(f['path']), f['manager'], matches))
        if not weapons:
            return None
        weapons.sort(key=lambda w: (not w[2], w[0]))   # this character's weapons first, then a-z
        options = [("None (body only)", None)]
        default_index = 0
        for i, (name, manager, matches) in enumerate(weapons):
            options.append((name if matches else f"{name} (other char)", manager))
            if matches and default_index == 0:
                default_index = i + 1                  # +1 for the leading "None" entry
        return options, default_index

    # -- Linked monster parts (scene.out + AnimSeq opcode 90) ---------

    def _on_sceneout_changed(self, path):
        from FF8GameData.sceneout import read_encounters
        try:
            with open(path, "rb") as file:
                encounters = read_encounters(file.read())
        except OSError as error:
            QMessageBox.warning(self, "Ifrit - scene.out", f"Could not read {path}: {error}")
            encounters = []
        self._set_encounters(encounters)

    def _set_encounters(self, encounters):
        self._encounters = encounters
        if 0 <= self._active_index < len(self._files):
            pane = self._files[self._active_index].get('pane')
            if pane is not None:
                pane.refresh_linked_parts()

    def _monster_file(self, monster_path, c0m):
        """(session entry or None, path or None) of c0mNNN.dat: the opened one, else the one next
        to the shown monster on disk (like a character's weapons, _autoload_character_weapons)."""
        name = f"c0m{c0m:03d}.dat"
        for f in self._files:
            if os.path.basename(f['path']).lower() == name:
                return f, f['path']
        path = os.path.join(os.path.dirname(monster_path), name)
        return None, (path if os.path.isfile(path) else None)

    def _linked_parts_for(self, monster_path):
        """[(IfritManager, {anim: part anim})] for a monster pane: the parts linked to it in its
        first encounter setup (scene.out), added to the session from next to it if needed."""
        c0m = c0m_number(monster_path)
        if c0m is None or not self._encounters:
            return []
        if not self._game_data.anim_sequence_data_json:
            self._game_data.load_anim_sequence_data()   # the AnimSeq op code sizes
        cache = {}

        def targets_of(number):
            if number not in cache:
                _entry, path = self._monster_file(monster_path, number)
                try:
                    with open(path, "rb") as file:
                        cache[number] = link_targets(self._game_data, read_sequences(file.read()))
                except (OSError, TypeError, ValueError, IndexError, struct_error):
                    cache[number] = None
            return cache[number]

        setups = linked_part_setups(self._encounters, c0m, targets_of)
        if not setups:
            return []
        with open(monster_path, "rb") as file:
            head_bytes = file.read()
        parts = []
        for number in setups[0][1]:
            entry, path = self._monster_file(monster_path, number)
            if path is None:
                continue
            if entry is None:
                entry = self._add_lean_file(path)
                if entry is None:
                    continue
            self._ensure_weapon_textures(entry)   # an overlay needs its textures
            with open(path, "rb") as file:
                parts.append((entry['manager'], animation_map(self._game_data, head_bytes, file.read())))
        return parts

    def _add_lean_file(self, path):
        """Add a .dat to the session, parsed lean (like _autoload_character_weapons)."""
        manager = IfritManager(game_data=self._game_data)
        try:
            enemy = manager.parse_file(path, free_animation=True)
        except Exception as e:
            print(f"[linked part] {path}: {e}")
            return None
        manager.set_active_enemy(enemy, path, textures=([], True))
        entry = {'path': path, 'manager': manager, 'pane': None, 'name': ''}
        self._files.append(entry)
        self._file_list.addItem(self._list_label(len(self._files) - 1))
        self._remember_session()
        self.file_bindings_changed.emit()
        return entry

    def _on_pane_dirty(self, entry):
        if entry in self._files:
            self._refresh_list_item(self._files.index(entry))
            self.file_bindings_changed.emit()

    # ── Undo / redo (snapshot based, one stack per file) ──────────────
    def _ensure_undo_stack(self, f):
        """Create this file's undo stack once, its baseline captured from the current (just-loaded,
        so == on-disk) model. Kept in the file entry so it survives pane rebuilds (an undo rebuilds
        the pane). Blank placeholder files carry no stack."""
        if f.get('undo') is None and not f.get('blank'):
            f['undo'] = UndoStack(capture=lambda ff=f: self._undo_capture(ff),
                                  restore=lambda snap, tag, ff=f: self._undo_restore(ff, snap, tag))

    def _undo_capture(self, f):
        """Snapshot = the file's serialized .dat bytes (the exact save encoding, a few tens of KB -
        far smaller than the ~30 MB expanded animation, so keeping many is cheap).

        Every editor now writes the model live except the Static Texture inject (VincentTim, too
        heavy per snapshot), so the fold is a cheap no-op here today; kept (skipping texture) so a
        future deferred section is captured automatically. The notes of the AI are not in the .dat
        bytes, so they travel beside them."""
        pane = f.get('pane')
        if pane is not None:
            pane._commit(include_texture=False)
        manager = f['manager']
        return _FileSnapshot(bytes(manager.enemy.get_bytes(self._game_data)),
                             ainotes.to_data(manager.enemy, manager.decompiler))

    def _undo_restore(self, f, snapshot, tag=None):
        """Restore a snapshot by re-deriving ONLY the sections the step changed. Every tab maps to a
        .dat section and an undo step is tagged (at commit time) with exactly the section(s) its edit
        touched, so we slice just those out of the snapshot and re-analyze them (seq/camera/... ~0 ms)
        instead of re-parsing the whole file - the animation section alone is ~0.5 s, and even
        serializing the current model to diff it would pay that. `tag` = (edited_sections, focus_tab):
        the pane jumps to the focus tab, so Ctrl+Z from any tab lands where the change is, and only
        the changed tabs refresh (widgets reused - a full pane rebuild would reconstruct every editor
        + the 3D GL view + re-decompile the AI, ~2 s). Falls back to a full re-parse when the tag or
        the section layout is unusable (should be rare)."""
        self._restoring_undo = True
        try:
            manager = f['manager']
            enemy = manager.enemy
            gd = self._game_data
            index = self._files.index(f)
            pane = f.get('pane')
            active = (index == self._active_index)
            sections, focus = tag if isinstance(tag, tuple) else (None, tag)
            if not sections:
                self._undo_restore_full(f, snapshot, focus, active, index)   # safe fallback
                return
            try:
                enemy.restore_sections_from_snapshot(snapshot.dat, sections, gd, manager.decompiler)
                if _section_of(enemy.entity_type, 'battle_script') in sections:
                    ainotes.apply_data(enemy, snapshot.ai_notes)
            except Exception as e:
                print(f"[undo] fast restore failed ({e}); falling back to full re-parse")
                self._undo_restore_full(f, snapshot, focus, active, index)
                return
            if pane is not None:
                if active:
                    pane.reload_from_model(changed_sections=sections, focus_tab_index=focus)
                pane.dirty = f['undo'].is_dirty()   # follows whether we're back at the saved state
            self._refresh_list_item(index)
            self.file_bindings_changed.emit()
        finally:
            self._restoring_undo = False

    def _undo_restore_full(self, f, snapshot, tag, active, index):
        """Fallback restore: re-parse the whole snapshot (used only if the fast section-diff path
        cannot match the layout). Kept as the proven, always-correct path."""
        manager = f['manager']
        scratch = manager.temp_path / "_undo_restore.dat"
        scratch.parent.mkdir(parents=True, exist_ok=True)
        with open(scratch, "wb") as fh:
            fh.write(snapshot.dat)
        try:
            enemy = manager.parse_file(str(scratch), free_animation=True)
        finally:
            try:
                os.remove(scratch)
            except OSError:
                pass
        enemy.ai_notes = manager.enemy.ai_notes       # read from the real file, not the scratch one
        ainotes.apply_data(enemy, snapshot.ai_notes)
        manager.set_active_enemy(
            enemy, f['path'],
            textures=(list(manager.texture_data), manager.texture_black_is_transparent))
        pane = f.get('pane')
        if pane is not None:
            if active:
                pane.reload_from_model(focus_tab_index=tag)   # changed_sections=None -> reload all
            pane.dirty = f['undo'].is_dirty()
        self._refresh_list_item(index)
        self.file_bindings_changed.emit()

    def _on_active_edited(self):
        """A real edit happened in the shown pane: (re)start the debounce so a burst collapses to
        one undo step. Ignored while an undo restore is repopulating (that must not record edits)."""
        if not self._restoring_undo:
            self._undo_debounce.start()

    def _commit_active_undo(self):
        """Fold the pending edits of the active file into one undo step (fired by the debounce, and
        flushed before a file switch / an undo so nothing is lost or mis-attributed)."""
        if self._restoring_undo or not (0 <= self._active_index < len(self._files)):
            return
        f = self._files[self._active_index]
        stack = f.get('undo')
        if stack is not None:
            pane = f.get('pane')
            # Tag the step with the section(s) the edit touched (so undo restores just those) and the
            # tab it happened on (so undo/redo jumps back to it). None -> full-restore fallback.
            if pane is not None:
                tag = (frozenset(pane._edited_sections), pane._last_edited_tab_index)
                pane._edited_sections = set()   # start accumulating the next step's sections fresh
            else:
                tag = None
            stack.commit(tag)

    def _flush_pending_undo(self):
        """Commit any not-yet-snapshotted edits now (before switching away from the file)."""
        if self._undo_debounce.isActive():
            self._undo_debounce.stop()
            self._commit_active_undo()

    def undo(self):
        """Public entry point (main-window Ctrl+Z routes here for the active tool)."""
        if not (0 <= self._active_index < len(self._files)):
            return
        stack = self._files[self._active_index].get('undo')
        if stack is None:
            return
        self._flush_pending_undo()   # make a pending (un-snapshotted) edit undoable first
        stack.undo()

    def redo(self):
        """Public entry point (main-window Ctrl+Shift+Z routes here for the active tool)."""
        if not (0 <= self._active_index < len(self._files)):
            return
        stack = self._files[self._active_index].get('undo')
        if stack is not None:
            stack.redo()

    # ── Saving ────────────────────────────────────────────────────────

    def _save_file(self):
        """Write every changed file back to disk (unedited files are left untouched). Only files
        with a built pane can be dirty - a file never opened was never edited."""
        if not self._files:
            return
        self._flush_pending_undo()
        saved = 0
        for index, f in enumerate(self._files):
            pane = f['pane']
            if pane is None or not pane.dirty:
                continue
            try:
                pane.save()
            except Exception as e:
                QMessageBox.warning(self, "Save failed",
                                    f"Could not save {os.path.basename(f['path'])}:\n{e}")
                continue
            if f.get('undo') is not None:
                f['undo'].mark_saved()   # the current state is now on disk -> undo back to it = clean
            self._refresh_list_item(index)
            saved += 1
        if saved:
            self.file_bindings_changed.emit()

    # ── Cronos ────────────────────────────────────────────────────────

    def _apply_cronos_data(self, checked):
        """Cronos changes the AI tables. Its names are not a Cronos matter here: they come from
        the kernel.bin opened as a complementary file (Cronos's own, when working on Cronos)."""
        self._game_data.load_ai_data("ai_cronos.json" if checked else "ai_vanilla.json")

    def _apply_kernel_names(self):
        """Put the names of the complementary kernel.bin, when one is open, over the current ones:
        every spell, item and enemy attack it names differently, and the spells it adds - and the
        devour effects, which only a kernel.bin names."""
        if not self.kernel_binding.is_loaded:
            return
        from FF8GameData.kernelnames import apply_names, name_changes, read_devour_names, read_names
        path = self.kernel_binding.current_path
        try:
            # The file's own lists, nothing else mixed in: the Stat tab's loot reads only these.
            self._game_data.kernel_names = read_names(self._game_data, path, keep_unnamed=True)
            apply_names(self._game_data, name_changes(self._game_data, path))
            # The devour effects have no built-in names at all: only a kernel.bin gives them.
            self._game_data.devour_data_json = {"devour": read_devour_names(self._game_data, path)}
        except Exception as error:  # noqa: BLE001 - a bad kernel.bin must not break the editor
            QMessageBox.warning(self, "Ifrit - kernel.bin",
                                f"Could not read the names of this kernel.bin:\n{path}\n\n{error}")

    def _on_kernel_names_changed(self, _path=None):
        """A kernel.bin was opened, reloaded or removed: rebuild the names from scratch (built-in,
        then this kernel.bin if still open) and refresh the shown file WITHOUT re-reading it from
        disk, so its unsaved edits stay."""
        self._game_data.load_names()
        self._apply_kernel_names()
        if 0 <= self._active_index < len(self._files):
            pane = self._files[self._active_index].get('pane')
            if pane is not None:
                pane._commit(include_texture=False)
                pane.reload_from_model()

    def _on_cronos_changed(self, enabled):
        """Cronos changes how AI is decompiled - reload the active file so it re-decompiles with
        the new tables (other files re-decompile when next reloaded). The box is every tool's: a file
        with unsaved edits is read again from its edited bytes, not from disk, so it keeps them."""
        f = self._files[self._active_index] if 0 <= self._active_index < len(self._files) else None
        pane = f['pane'] if f is not None else None
        if pane is None or not pane.dirty or f.get('undo') is None:
            self._apply_cronos_data(enabled)
            self._reload_active()
            return
        self._flush_pending_undo()
        edited = self._undo_capture(f)      # with the tables the shown AI was decompiled with
        self._apply_cronos_data(enabled)
        self._restoring_undo = True         # showing the same bytes again is no edit
        try:
            self._undo_restore_full(f, edited, None, True, self._active_index)
        finally:
            self._restoring_undo = False

    # ── Reload from disk (shared toolbar button) ──────────────────────

    def can_reload_files(self):
        """Whether Reload has anything to do here (the toolbar greys the button out if not)."""
        return bool(self._files)

    def reload_files(self):
        """Shared-toolbar Reload hook: re-read every file THIS tool has loaded from disk and
        rebuild. Ifrit has no per-file FileBinding, so the toolbar calls this hook directly.
        Drops uncommitted edits - that is what 'reload from disk' means."""
        if not self._files:
            return
        keep = self._active_index if 0 <= self._active_index < len(self._files) else 0
        progress = QProgressDialog("Reloading files from disk...", None, 0, len(self._files), self)
        progress.setWindowTitle("Reload")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.setValue(0)
        QApplication.processEvents()
        self._destroy_current_pane()           # drop the shown pane; it rebuilds from fresh data
        for i, f in enumerate(self._files):
            progress.setValue(i)
            progress.setLabelText(f"{os.path.basename(f['path'])}  ({i + 1}/{len(self._files)})")
            QApplication.processEvents()
            self._reparse_entry(f)
        self._active_index = -1
        self._populate_file_list()
        progress.close()
        self._activate_index(keep, show_busy=True)
        # Reload rebuilds every pane fresh (dirty=False). The file list is refreshed above, but the
        # shared toolbar's Save state / window-title '*' only re-evaluate on file_bindings_changed -
        # emit it so the '*' clears instead of lingering from before the reload.
        self.file_bindings_changed.emit()

    # ── Reload (Cronos toggle, after fps batch) ───────────────────────

    def _reload_active(self):
        """Re-parse the active file from disk and rebuild its pane (drops uncommitted edits)."""
        if self._active_index < 0:
            return
        index = self._active_index
        f = self._files[index]
        manager = f['manager']
        try:
            enemy = manager.parse_file(f['path'], free_animation=True)
        except Exception as e:
            print(f"[reload] Could not reparse {f['path']}: {e}")
            return
        # Lean bind now; textures + animation reload when _build_pane runs below.
        manager.set_active_enemy(enemy, f['path'], textures=([], True))
        try:
            f['name'] = enemy.info_stat_data['monster_name'].get_str().strip('\x00')
        except Exception:
            pass
        self._destroy_current_pane()
        self._active_index = -1               # force _activate_index to rebuild + show
        self._activate_index(index, show_busy=True)
        self._refresh_list_item(index)
        self.file_bindings_changed.emit()     # rebuilt pane is clean -> refresh toolbar Save / title '*'

    # ── FPS batch ─────────────────────────────────────────────────────

    # ── Section files ─────────────────────────────────────────────────

    def _active_pane(self):
        """The pane of the file being shown, or None (with a message) if there is none."""
        if 0 <= self._active_index < len(self._files):
            pane = self._files[self._active_index].get('pane')
            if pane is not None:
                return pane
        QMessageBox.information(self, "No file", "Open a .dat file first.")
        return None

    def _update_section_buttons(self):
        """Both buttons work on the shown file: off while none is shown."""
        has_pane = (0 <= self._active_index < len(self._files)
                    and self._files[self._active_index].get('pane') is not None)
        self._extract_sections_btn.setEnabled(has_pane)
        self._apply_sections_btn.setEnabled(has_pane)

    def _export_section_names(self):
        """One saved choice for every model, including files opened in later sessions."""
        names = self.settings.value("ifrit/export_sections",
                                    defaultValue=[s.name for s in SECTION_FILES], type=list)
        known = [s.name for s in SECTION_FILES if s.name in names]
        return known or [s.name for s in SECTION_FILES]

    def _extract_sections_menu(self, position):
        menu = QMenu(self)
        menu.addAction("Define sections...", self._define_export_sections)
        menu.exec(self._extract_sections_btn.mapToGlobal(position))

    def _define_export_sections(self):
        pane = self._active_pane()
        if pane is None:
            return
        enemy = pane.ifrit_manager.enemy
        saved_names = self._export_section_names()
        dialog = SectionExportDialog(self, saved_names, enemy.entity_type)
        if dialog.exec() == SectionExportDialog.DialogCode.Accepted:
            # Editing a monster's choice must retain sections only characters/weapons have.
            names = (set(saved_names) - set(layout_names(enemy))) | set(dialog.selected_names())
            self.settings.setValue("ifrit/export_sections", [s.name for s in SECTION_FILES if s.name in names])

    def _extract_sections(self):
        """Write the saved selection into <chosen folder>/<file name>/."""
        pane = self._active_pane()
        if pane is None:
            return
        names = self._export_section_names()
        if not set(names).intersection(layout_names(pane.ifrit_manager.enemy)):
            QMessageBox.information(self, "Extract sections",
                                    "This model has none of the selected sections.\n"
                                    "Right-click Extract sections and choose Define sections to change them.")
            return
        parent_folder = QFileDialog.getExistingDirectory(
            self, "Folder to write the section folder in", self._file_dialog_folder)
        if not parent_folder:
            return
        self._file_dialog_folder = parent_folder
        try:
            folder, written = pane.export_section_folder(parent_folder, names=names)
        except (SectionFileError, OSError) as e:
            QMessageBox.warning(self, "Extract sections",
                                f"Could not write the section files:\n{e}")
            return
        QMessageBox.information(self, "Extract sections",
                                f"{len(written)} section file(s) written in\n{folder}\n\n"
                                + ", ".join(written))

    def _apply_sections(self):
        """Apply section files onto the shown file: the user picks the files, so picking them IS
        choosing the sections - one file, or several, from anywhere."""
        pane = self._active_pane()
        if pane is None:
            return
        names_of_type = layout_names(pane.ifrit_manager.enemy)
        # Every section of this file type, so selecting all the files of a section folder works
        wanted = [section_file.file_pattern or section_file.path_name
                  for section_file in SECTION_FILES if section_file.name in names_of_type]
        chosen, _ = QFileDialog.getOpenFileNames(
            self, "Section file(s) to apply", self._file_dialog_folder,
            "Section files (" + " ".join(wanted) + ");;All files (*)")
        if not chosen:
            return
        self._file_dialog_folder = os.path.dirname(chosen[0])
        paths = {}
        unknown = []
        for path in chosen:
            section_file = section_file_for_path(path)
            if section_file is None or section_file.name not in names_of_type:
                unknown.append(os.path.basename(path))
                continue
            # A section written as several files (the textures) is read from its folder: picking
            # one texture file, or all of them, means the same thing - that folder's textures.
            paths[section_file.name] = (os.path.dirname(path) if section_file.is_multi_file() else path)
        if unknown:
            QMessageBox.warning(self, "Apply sections",
                                "Not a section file this model can use, ignored:\n" + ", ".join(unknown))
        if not paths:
            return
        self._flush_pending_undo()   # the apply becomes its own undo step
        try:
            applied = pane.apply_section_file_list(paths)
        except (SectionFileError, OSError) as e:
            QMessageBox.warning(self, "Apply sections",
                                f"Could not apply the section files:\n{e}")
            return
        self._refresh_list_item(self._active_index)
        self.file_bindings_changed.emit()
        QMessageBox.information(self, "Apply sections",
                                f"{len(applied)} section(s) applied: {', '.join(applied)}\n\n"
                                "Save the file to write them to disk.")

    def _convert_files_to_fps(self):
        """Convert the animations of several .dat files to 30 or 60 fps in one go."""
        folder = self._file_dialog_folder or (os.path.dirname(self.file_loaded)
                                              if self.file_loaded else os.getcwd())
        file_list = select_battle_model_file_list(
            self, folder, IfritManager.BATTLE_MODEL_FILE_FILTER,
            IfritManager.is_battle_model_file, IfritManager.get_file_family_list)
        if not file_list:
            return
        dialog = FpsBatchDialog(self, file_list)
        if dialog.exec() != FpsBatchDialog.DialogCode.Accepted:
            return
        file_list = dialog.get_file_list()
        target_fps = dialog.get_target_fps()
        split_when_too_long = dialog.get_split_when_too_long()
        interpolation_mode = dialog.get_interpolation_mode()

        progress = QProgressDialog(f"Converting to {target_fps} fps...", "Cancel",
                                   0, len(file_list), self)
        progress.setWindowTitle(f"Convert files to {target_fps} FPS")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)

        def on_progress(index, file_name):
            progress.setValue(index)
            progress.setLabelText(f"{file_name}  ({index + 1}/{len(file_list)})")
            QApplication.processEvents()
            return not progress.wasCanceled()

        try:
            report_list = self._shared_manager.convert_file_list_to_fps(
                file_list, target_fps, split_when_too_long, progress_callback=on_progress,
                mode=interpolation_mode)
        finally:
            progress.setValue(len(file_list))

        FpsBatchReportDialog(self, report_list, target_fps, interpolation_mode).exec()
        # The active file may be one of the converted ones - reload it from disk if so.
        if self.file_loaded and any(os.path.normcase(f) == os.path.normcase(self.file_loaded)
                                    for f in file_list):
            self._reload_active()

    def _show_info(self):
        msg = QMessageBox(self)
        msg.setWindowTitle("Ifrit Monster Tools")
        msg.setText("Combined 3D / Stat / AI / Seq / Texture monster editor.\nDone by Hobbitdur.")
        msg.exec()
