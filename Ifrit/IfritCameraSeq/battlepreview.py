"""Read-only caster/target setup for the shared DAT camera preview.

A host (Ifrit's Camera tab, SolomonRing, Fujin's effect cameras) gives the model it films; the
setup places it with an opponent by hand or in a scene.out encounter. The other models are only
the ones the host's user opened one by one: `models` / `model_source` (file name -> manager: the
encounter's enemies, the default player), `party_models` (party slot -> (body, weapon)) and
`opponent_weapon`. Nothing is read from scene.out's folder or the loaded model's: an encounter
enemy whose file is not opened stays a marker at its scene.out place, named in the status. In an
encounter every battle slot is placed, and the caster/target slot spins pick any of them
(defaults: the loaded model and its opponent).

The encounter's battle stage is drawn under the actors when the host opened its a0stgNNN.x
(`stage_source`: file name -> path, None when not opened), read as BattleScenePreview reads it
(StageMesh); `stage` is the one drawn after build(), None for a ground grid."""
import math
from pathlib import Path

import numpy as np
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
                             QSpinBox, QSizePolicy)

from FF8GameData.dat.battlecamera import BattleCameraContext, CameraActor, CameraPose
from FF8GameData.monsterdata import EntityType
from Common.collapsiblesection import CollapsibleSection


# computeSomeStatusData (EN 47DBA0), table B81030..B81047. The game chooses
# a formation by occupied party count, then assigns entries in party-slot order.
PARTY_FORMATIONS = {
    1: ((0, 0, 1800),),
    2: ((-1000, 0, 1800), (1000, 0, 1800)),
    3: ((-1200, 0, 2100), (0, 0, 1500), (1200, 0, 2100)),
}


def model_scale(manager):
    raw = manager.enemy.section_raw_data[1]
    return max(1, int.from_bytes(raw[2:4], 'little'))


def model_root(manager, animation, tick):
    """Root in posed-vertex units. Engine root=raw*model_scale/256, vertex unit=model_scale/2."""
    frames = manager.enemy.animation_data.animations
    if not frames:
        return np.zeros(3)
    frames = frames[min(animation, len(frames) - 1)].frames
    if not frames:
        return np.zeros(3)
    pos = frames[tick % len(frames)].position
    return np.array([p.get_pos_raw() for p in pos[:3]]) * np.array((-1., -1., 1.)) / 128


def actor_from_model(manager, position=(0., 0., 0.), yaw=0., animation=0, animate=False):
    """Skeleton header F0..FE selectors match GetEffectSpawnPosition (EN 502170).

    The high bit picks the bone end; otherwise the camera uses its midpoint.
    Bone matrices are the same posed matrices already used by Ifrit3D.
    """
    scale = model_scale(manager)
    actor = CameraActor(position, yaw, scale / 512)
    raw = manager.enemy.section_raw_data[1]

    def anchor(selector, tick):
        if selector == 15:
            return np.asarray(position)
        frame = tick if animate else 0
        animations = manager.enemy.animation_data.animations
        shown = min(animation, len(animations) - 1) if animations else animation   # as model_root
        count = len(animations[shown].frames) if animations else 0
        matrices = manager._get_bone_matrices(shown, frame % max(1, count))
        selected = raw[4 + selector] if 4 + selector < 16 else 0
        bone_id = selected & 127
        bones = manager.enemy.bone_data.bones
        if bone_id >= len(matrices) or bone_id >= len(bones):
            return np.asarray(position)
        m, bone = matrices[bone_id], bones[bone_id]
        length = 0 if bone.parent_id & 0x8000 else bone.get_size() * (1 if selected & 128 else .5)
        point = np.array((m.M41 + m.M13 * length, m.M42 + m.M23 * length,
                          m.M43 + m.M33 * length)) + model_root(manager, animation, frame)
        engine = point * np.array((-1., -1., 1.)) * (scale / 2)
        return np.asarray(position) + actor.rotation @ engine

    actor.anchor = anchor
    return actor


class BattlePreviewSetup(QWidget):
    changed = pyqtSignal()

    def __init__(self, manager, parent=None, file_registry=None, host_cast=False, model_view=False, cast=None):
        """cast: the host's own battle setup panel (Fujin's: it shows it itself, with its caster and
        target); None builds this setup's own, shown in its group. host_cast: the host places the
        actors (implied by cast).
        model_view: no camera is played (Ifrit3D's battle view, a free camera on the encounter),
        so the camera-only controls - game/free camera, caster/target, starting view - are hidden."""
        super().__init__(parent)
        self.manager = manager
        self.host_cast = host_cast or cast is not None
        self.opponent = None
        self.context = None
        self._main = None               # the loaded model's actor, after build()
        self.unit = 1.
        self._asset_cache = {}
        self._scene_mesh_actors = []
        self._scene_weapons = []        # [(weapon manager, actor, body manager)] drawn with the scene
        self._mesh = None
        self._pose_cache = {}
        self.main_position = (0., 0., 0.)
        self.main_yaw = 0.
        self.models = {}                # lower-case file name -> manager imported by the host
        # or a callable: lower-case file name -> a manager or the path of a file the host opened
        # (its model list), None when not opened
        self.model_source = None
        self.party_models = {}          # party slot -> (body manager, weapon manager or None)
        self.opponent_weapon = None     # weapon of a character opponent (manual / monster encounters)
        self._kind = None               # whether the defaults below were set for a monster
        self.model_paths = None         # callable -> the .dat paths the host loaded (the cast panel)
        self.stage_source = None        # callable: a0stgNNN.x -> the path the host opened, or None
        self._stage_cache = {}          # (path, mtime) -> StageMesh or the error reading it
        self.stage = None               # the StageMesh drawn, after build(); None: a ground grid
        self.stage_note = ''            # why no stage is drawn in an encounter ('' when one is)
        # callable(manager) -> (animation, frame) that actor plays instead of its idle loop, or None
        # (Gunblade: the target's hit reaction)
        self.pose_override = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.view_mode = QComboBox()
        self.view_mode.addItems(['Game camera', 'Free camera'])
        self.view_mode.setToolTip('Free camera: orbit with the mouse to inspect the scene.')
        row.addWidget(self.view_mode)
        row.addStretch(1)
        self.group = CollapsibleSection('Battle setup', expanded=False)
        self.group.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.options = QWidget()
        self.group.content_layout().addWidget(self.options)
        layout.addLayout(row)
        layout.addWidget(self.group)
        options = QVBoxLayout(self.options)
        options.setContentsMargins(0, 0, 0, 0)
        # Who stands where: the shared cast panel (the host's own for host_cast, Fujin's). These
        # are its state, set by it (BattleCastPanel.apply), never shown.
        self.party_size, self.party_slot = QSpinBox(self), QSpinBox(self)
        self.party_size.setRange(1, 3)
        self.party_size.setValue(3)
        self.party_slot.setRange(0, 2)
        self.party_size.valueChanged.connect(self._party_changed)
        self.party_slot.valueChanged.connect(lambda _v: self._roles_changed())
        self.role = QComboBox(self)
        self.role.addItems(['Caster', 'Target'])
        self.caster_slot, self.target_slot = QSpinBox(self), QSpinBox(self)
        is_monster = getattr(self.manager.enemy.entity_type, 'name', '').startswith('MONSTER')
        self._kind = is_monster
        for spin, default in ((self.caster_slot, 3 if is_monster else 0), (self.target_slot, 0 if is_monster else 3)):
            spin.setRange(0, 10)
            spin.setValue(default)
            spin.valueChanged.connect(lambda _value: self.changed.emit())
        for state in (self.party_size, self.party_slot, self.role, self.caster_slot, self.target_slot):
            state.hide()
        # The battle setup panel - encounter, party, caster / target or other model: the same widget
        # in every battle preview. A host with its own (Fujin) shows it itself.
        if cast is None:
            from .battlecast import BattleCastPanel
            cast = BattleCastPanel(getattr(manager, 'game_data', None), lambda: (self.model_paths() if
                                   self.model_paths is not None else []),
                                   mode="other" if model_view else "role", main_manager=manager,
                                   file_registry=file_registry)
            cast.changed.connect(self._cast_changed)
            options.addWidget(cast)
        self.cast = cast
        cast.attach(self)
        self.encounters = cast.encounters
        self.encounters.changed.connect(self._encounter_changed)
        # Manual placement (no encounter): where the other model stands
        position_row = QHBoxLayout()
        self._position_row = position_row
        self.position_label = QLabel('Other model position:')
        position_row.addWidget(self.position_label)
        self.position = []
        for axis, default in zip('XYZ', (0, 0, 5000 if is_monster else -5000)):
            position_row.addWidget(QLabel(axis))
            spin = QSpinBox()
            spin.setRange(-30000, 30000)
            spin.setValue(default)
            spin.setSingleStep(250)
            spin.setKeyboardTracking(False)
            spin.setToolTip('Manual placement: where the other model stands, in battle world units; Y points down.')
            spin.valueChanged.connect(lambda _value: self.changed.emit())
            position_row.addWidget(spin)
            self.position.append(spin)
        position_row.addStretch(1)
        options.addLayout(position_row)
        initial_row = QHBoxLayout()
        initial_row.addWidget(QLabel('Starting view:'))
        self.initial_view = QComboBox()
        self.initial_view.addItems(['Battle overview', 'Loaded model'])
        initial_row.addWidget(self.initial_view)
        initial_row.addStretch(1)
        options.addLayout(initial_row)
        self.status = QLabel('')  # the scene's notes are the encounter picker's and the cast panel's
        self.status.hide()
        if model_view:
            self.view_mode.setCurrentIndex(1)
            for camera_row in (row, initial_row):
                for index in range(camera_row.count()):
                    if camera_row.itemAt(index).widget() is not None:
                        camera_row.itemAt(index).widget().hide()
        self.role.currentIndexChanged.connect(lambda _value: self._roles_changed())
        self.initial_view.currentIndexChanged.connect(lambda _value: self.changed.emit())
        self.view_mode.currentIndexChanged.connect(lambda _value: self.changed.emit())

    def _party_changed(self, value):
        self.party_slot.blockSignals(True)
        self.party_slot.setMaximum(value - 1)
        self.party_slot.blockSignals(False)
        self._roles_changed()

    def _roles_changed(self):
        self.reset_encounter_slots()
        self.changed.emit()

    def _encounter_changed(self):
        active = self.encounters.selected is not None
        for spin in self.position:
            spin.setEnabled(not active)
        self.position_label.setEnabled(not active)
        self.reset_encounter_slots()
        self.changed.emit()

    def encounter_roles(self):
        """(loaded model's slot, opponent's slot) in the selected encounter, or None."""
        selected = self.encounters.selected_slot
        if selected is None and self.encounters.selected is not None and not self.encounters.is_monster:
            return self.party_slot.value(), self.party_slot.value()    # no monster shown: the player alone
        if self.encounters.selected is None or selected is None:
            return None
        enemy, player = 3 + selected.slot_index, self.party_slot.value()
        return (enemy, player) if self.encounters.is_monster else (player, enemy)

    def reset_encounter_slots(self):
        """Point the caster/target slot spins at the loaded model and its opponent (by the role)
        when the encounter, the loaded model's slot or the role changes. They stay editable."""
        roles = self.encounter_roles()
        if roles is None:
            return
        ids = roles if self.role.currentIndex() == 0 else roles[::-1]
        for spin, value in zip((self.caster_slot, self.target_slot), ids):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)

    def _sync_kind(self):
        """The loaded model changed kind (monster <-> character): the opponent stands on the
        other side and the default slots swap, as for a setup built for that kind."""
        is_monster = self.encounters.is_monster
        if is_monster == self._kind:
            return
        self._kind = is_monster
        defaults = [(self.position[2], 5000 if is_monster else -5000)]
        if self.encounter_roles() is None and not self.host_cast:  # an encounter / the host sets them
            defaults += [(self.caster_slot, 3 if is_monster else 0), (self.target_slot, 0 if is_monster else 3)]
        for spin, value in defaults:
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)

    @staticmethod
    def _load_model(path, game_data, weapon=False):
        """A read-only model with its textures. weapon=True also accepts the reduced weapons
        with no skeleton of their own (Zell's gloves: posed by the body's bones)."""
        from Ifrit.ifritmanager import IfritManager
        manager = IfritManager(game_data=game_data)
        manager.enemy = manager.parse_file(str(path))
        reduced = weapon and manager.enemy.entity_type == EntityType.WEAPON_NO_ANIM
        if not reduced and (not manager.enemy.bone_data.bones or not manager.enemy.animation_data.nb_animations):
            raise ValueError('select a monster or character with skeletal animations')
        manager._ensure_matrices()
        manager.texture_data, manager.texture_black_is_transparent = manager.extract_textures(manager.enemy, str(path))
        return manager

    def _cast_changed(self):
        # the actors are stood (and their models read) when the scene is built: a preview not
        # shown reads nothing
        self.changed.emit()

    def set_manual_position_visible(self, visible):
        """Show the manual placement's position row (a host using its own default distance hides it)."""
        for index in range(self._position_row.count()):
            if self._position_row.itemAt(index).widget() is not None:
                self._position_row.itemAt(index).widget().setVisible(visible)

    def set_model_paths(self, model_paths):
        """The .dat files the host loaded (callable -> paths): the only models the scene stands."""
        self.model_paths = model_paths
        if self.cast is not None:
            self.cast.refresh()

    def set_stage_source(self, source):
        """The battle stages the host opened (callable: a0stgNNN.x -> path or None): the scene is
        built again, with the encounter's stage under it."""
        self.stage_source = source
        self.changed.emit()

    def _load_stage(self, stage_id):
        """The encounter's stage when the host opened its file, else None (and stage_note says why)."""
        from Common.battlescenepreview import StageMesh, stage_file_name
        name = stage_file_name(stage_id)
        path = self.stage_source(name) if self.stage_source is not None else None
        if not path:
            self.stage_note = (f'{name} not imported: a ground grid' if self.stage_source is not None else '')
            return None
        try:
            key = (str(path), Path(path).stat().st_mtime_ns)
        except OSError as error:
            self.stage_note = f'{name}: {error}'
            return None
        if key not in self._stage_cache:
            if len(self._stage_cache) >= 4:   # a stage is big: keep only the last few
                self._stage_cache.pop(next(iter(self._stage_cache)))
            try:
                self._stage_cache[key] = StageMesh(path, stage_id)
            except Exception as error:
                self._stage_cache[key] = f'{name}: {error}'
        stage = self._stage_cache[key]
        if isinstance(stage, str):
            self.stage_note = stage
            return None
        self.stage_note = ''
        return stage

    def build(self, animation=0, animate=False):
        if self.cast is not None:
            blocked = self.blockSignals(True)   # its state set again, not a change to rebuild for
            try:
                self.cast.apply(self)
            finally:
                self.blockSignals(blocked)
        self.unit = 2 / model_scale(self.manager)
        self._scene_mesh_actors = []
        self._scene_weapons = []
        self._mesh = None
        self._pose_cache = {}
        self.stage, self.stage_note = None, ''
        self.main_position, self.main_yaw = (0., 0., 0.), 0.
        self._sync_kind()
        if self.encounters.selected is not None and (self.encounters.selected_slot is not None or not self.encounters.is_monster):
            return self._build_encounter(animation, animate)
        self.status.setText('Opponent: ' + (f'{self.opponent.enemy.origin_file_name}.'
                            if self.opponent else 'model not loaded.') + ' Manual placement.')
        self.main_yaw = math.pi if self.encounters.is_monster else 0.
        other_yaw = 0. if self.encounters.is_monster else math.pi
        main = actor_from_model(self.manager, yaw=self.main_yaw, animation=animation, animate=animate)
        self._main = main
        position = tuple(spin.value() for spin in self.position)
        ids = (self.caster_slot.value(), self.target_slot.value())
        main_id, other_id = ids if self.role.currentIndex() == 0 else ids[::-1]
        same_side = main_id != other_id and (main_id < 3) == (other_id < 3)
        formation, origin = None, np.zeros(3)
        if main_id < 3:
            # The party stands in the game's formation, every member facing the enemies (yaw 0):
            # the loaded model at the origin, the others where the formation puts them
            size = max(self.party_size.value(), main_id + 1, other_id + 1 if other_id < 3 else 0)
            formation = PARTY_FORMATIONS[min(3, size)]
            origin = np.asarray(formation[main_id], float)
        if same_side:
            # Two allies (a party member casting on another, a monster on a monster): side by
            # side, looking the same way - not face to face
            other_yaw = self.main_yaw
            position = (tuple((np.asarray(formation[other_id], float) - origin).tolist()) if formation else
                        (1600. if other_id > main_id else -1600., 0., 0.))
            self.status.setText(self.status.text().replace('Manual placement.', 'Manual placement: allies side by '
                                                           'side (battle formation).' if formation else
                                                           'Manual placement: allies side by side.'))
        if main_id == other_id:                 # the caster targets itself
            other = main
        else:
            other = (actor_from_model(self.opponent, position, other_yaw, animate=animate)
                     if self.opponent is not None else CameraActor(position, other_yaw))
            if self.opponent is None:
                other.anchor = lambda selector, tick: np.asarray(position) + np.array((0., -800. if selector == 0 else -400., 0.))
        caster, target = (main, other) if self.role.currentIndex() == 0 else (other, main)
        centre = (main.point(0, 0) + other.point(0, 0)) / 2
        if self.initial_view.currentIndex() == 1:
            centre = main.point(0, 0)
        eye = centre + np.array((-4000., -2000., -7000.))
        slots = {self.caster_slot.value(): caster, self.target_slot.value(): target}
        if formation is not None:
            # the host's other party members in their formation places, for context
            for party_slot, (body, weapon) in self.party_models.items():
                if party_slot in slots or party_slot >= len(formation) or body is None:
                    continue
                actor = actor_from_model(body, tuple((np.asarray(formation[party_slot], float) - origin).tolist()),
                                         animate=animate)
                self._scene_mesh_actors.append((body, actor))
                if weapon is not None:
                    self._scene_weapons.append((weapon, actor, body))
                slots[party_slot] = actor
        self.context = BattleCameraContext(caster, target, CameraPose(tuple(eye), tuple(centre)), slots)
        self._other = other
        if self.opponent is not None and other is not main:
            self._scene_mesh_actors.append((self.opponent, other))
            if self.opponent_weapon is not None:
                self._scene_weapons.append((self.opponent_weapon, other, self.opponent))
        return self.context

    def _asset(self, name):
        """The model of a file the host opened (`models`, then `model_source`), or None: never a
        file looked up in a folder."""
        if name.lower() in self.models:  # imported by the host
            return self.models[name.lower()]
        found = self.model_source(name.lower()) if self.model_source is not None else None
        if found is None or not isinstance(found, (str, Path)):
            return found
        path = Path(found)
        key = (path, path.stat().st_mtime_ns)
        if key not in self._asset_cache:
            manager = self._load_model(path, self.manager.game_data)
            # Keep revisiting encounters cheap without retaining an entire battle
            # archive's expanded skeletons over a long editing session.
            if len(self._asset_cache) >= 16:
                self._asset_cache.pop(next(iter(self._asset_cache)))
            self._asset_cache[key] = manager
        return self._asset_cache[key]

    def _build_encounter(self, animation, animate):
        encounter, selected = self.encounters.selected, self.encounters.selected_slot
        monster = self.encounters.is_monster
        player_slot = self.party_slot.value()
        player_position = PARTY_FORMATIONS[self.party_size.value()][player_slot]
        self.main_position = selected.position if monster else player_position
        # BattleEntity_ResetRotation (EN 502070): party=0, monster=2048.
        self.main_yaw = math.pi if monster else 0.
        main = actor_from_model(self.manager, self.main_position, self.main_yaw, animation, animate)
        self._main = main
        slots, notes = {}, []
        self.stage = self._load_stage(encounter.stage_id)
        if self.stage_note:
            notes.append(self.stage_note)
        for slot in self.encounters.present_slots():
            if monster and slot.slot_index == selected.slot_index:
                actor, manager = main, None
            else:
                name = f'c0m{slot.com_file_id:03}.dat'
                try:
                    manager = self.manager if monster and slot.com_file_id == self.encounters.com_id else self._asset(name)
                    if manager is None:
                        notes.append(f'{name}: not imported (a marker)')
                except Exception as error:
                    manager = None
                    notes.append(f'{name}: {error}')
                actor = (actor_from_model(manager, slot.position, math.pi, animate=animate) if manager else
                         CameraActor(slot.position, math.pi))
                if manager is not None:
                    self._scene_mesh_actors.append((manager, actor))
            slots[3 + slot.slot_index] = actor
        party = dict(self.party_models)
        if monster and player_slot not in party:
            player = self.opponent
            if player is None:
                try:
                    player = self._asset('d0c000.dat')
                except Exception as error:
                    notes.append(f'Player model: {error}')
            party[player_slot] = (player, self.opponent_weapon if player is self.opponent else None)
            if player is None:
                notes.append('Player: d0c000.dat not imported (a marker); load a player DAT')
        for party_slot, position in enumerate(PARTY_FORMATIONS[self.party_size.value()]):
            if not monster and party_slot == player_slot:
                slots[party_slot] = main
                continue
            body, weapon = party.get(party_slot, (None, None))
            actor = actor_from_model(body, position, animate=animate) if body else CameraActor(position)
            if body is not None:
                self._scene_mesh_actors.append((body, actor))
                if weapon is not None:
                    self._scene_weapons.append((weapon, actor, body))
            slots[party_slot] = actor
        main_slot, other_slot = self.encounter_roles()
        defaults = (main_slot, other_slot) if self.role.currentIndex() == 0 else (other_slot, main_slot)
        # The spins pick any placed slot; one naming an empty slot falls back to its default
        ids = tuple(spin.value() if spin.value() in slots else default
                    for spin, default in zip((self.caster_slot, self.target_slot), defaults))
        for spin, value in zip((self.caster_slot, self.target_slot), ids):
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)
        caster, target = slots[ids[0]], slots[ids[1]]
        other = target if caster is main else caster
        centre = (main.point(0, 0) + other.point(0, 0)) / 2
        if self.initial_view.currentIndex() == 1:
            centre = main.point(0, 0)
        eye = centre + np.array((-4000., -2000., -7000.))
        self.context = BattleCameraContext(caster, target, CameraPose(tuple(eye), tuple(centre)), slots)
        self._other = other
        self.encounters.status.setText(
            f'Encounter {encounter.index}. Party {self.party_size.value()}, player slot {player_slot}: '
            f'{player_position}. ' + '; '.join(notes))
        self.status.setText('Player: the loaded opponent, else an opened d0c000.dat.' if monster else
                            'Enemies: the opened models of the encounter; the others are markers.')
        return self.context

    def marker_positions(self):
        """Battle positions of the slots placed but not drawn (no model opened for them), after
        build(): the loaded model and the drawn actors are left out."""
        if self.context is None:
            return []
        drawn = {id(actor) for _manager, actor in self._scene_mesh_actors} | {id(self._main)}
        return [actor.position for _slot, actor in sorted(self.context.slots.items()) if id(actor) not in drawn]

    def to_viewer(self, point):
        return np.asarray(point) * np.array((-1., -1., 1.)) * self.unit

    def opponent_mesh(self, tick=0, animate=False):
        """The scene drawn with the loaded model: the stage (when one is drawn) and the other actors
        posed at this tick, as one mesh in viewer space. None when there is nothing else to draw."""
        if not self._scene_mesh_actors and not self._scene_weapons and self.stage is None:
            return None
        if self._mesh is None:
            from FF8GameData.battlestage.battlestageanalyser import VERTEX_SCALE
            from Ifrit.Ifrit3D.previewmesh import PreviewMesh, prepare_batches
            batches, self._mesh_slices, offset = [], [], 0
            stage_vertices = None
            if self.stage is not None:
                # read in BattleScenePreview's viewer space (VERTEX_SCALE per battle unit): rescaled
                # to this scene's unit (the loaded model's), it stands where the slots are
                stage_vertices = self.stage.vertices * np.float32(self.unit / VERTEX_SCALE)
                batches.extend(self.stage.batches)   # built at vertex 0
                offset = len(stage_vertices)
            drawn = ([(manager, actor, None) for manager, actor in self._scene_mesh_actors]
                     + list(self._scene_weapons))
            for manager, actor, body in drawn:
                count = len(manager.enemy.geometry_data.get_vertices())
                batches.extend(prepare_batches(manager.enemy.geometry_data, manager.texture_data,
                                               manager.texture_black_is_transparent, offset))
                self._mesh_slices.append((manager, actor, body, slice(offset, offset + count)))
                offset += count
            self._mesh = PreviewMesh(np.empty((offset, 3), dtype=np.float32), batches)
            if stage_vertices is not None:
                self._mesh.vertices[:len(stage_vertices)] = stage_vertices   # the stage never moves
        for manager, actor, body, dest in self._mesh_slices:
            pose = self.pose_override(body or manager) if self.pose_override is not None else None
            key = (id(manager), id(body), pose if pose is not None else self._pose_frame(body or manager, tick, animate))
            if key not in self._pose_cache:
                if len(self._pose_cache) >= 120:
                    self._pose_cache.pop(next(iter(self._pose_cache)))
                self._pose_cache[key] = self._posed(manager, body, tick, animate, pose)
            engine = self._pose_cache[key]
            engine = engine @ actor.rotation.T + actor.position
            self._mesh.vertices[dest] = self.to_viewer(engine)
        return self._mesh

    @staticmethod
    def _pose_frame(manager, tick, animate):
        animations = manager.enemy.animation_data.animations
        count = len(animations[0].frames) if animations else 0
        return tick % max(1, count) if animate else 0

    def _posed(self, manager, body, tick, animate, pose=None):
        """Engine-space vertices of a scene model on animation 0 (or `pose`: (animation, frame)),
        before its actor transform.

        Each model is placed by its own root (a weapon's root track is the hand: see
        Ifrit3DWidget._current_attached_verts); a reduced weapon (no skeleton) is posed by the
        body's bones at the body's frame."""
        if body is not None and manager.enemy.entity_type == EntityType.WEAPON_NO_ANIM:
            animation, frame = pose if pose is not None else (0, self._pose_frame(body, tick, animate))
            vertices = (np.asarray(body.get_animated_vertices(animation, frame, geometry=manager.enemy.geometry_data))
                        + model_root(body, animation, frame))
            return vertices * np.array((-1., -1., 1.)) * (model_scale(body) / 2)
        animation, frame = pose if pose is not None else (0, self._pose_frame(manager, tick, animate))
        vertices = np.asarray(manager.get_animated_vertices(animation, frame)) + model_root(manager, animation, frame)
        return vertices * np.array((-1., -1., 1.)) * (model_scale(manager) / 2)
