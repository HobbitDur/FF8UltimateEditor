"""A compact editor for a battle camera animation collection, shared by Watts (r0win.dat), Fujin
(spell cameras) and Alexander (battle stage cameras).

Reuses FF8GameData.dat.cameracollection (the same Qt-free model Ifrit's camera tab uses):
every value is a fixed-size field patched in place, so editing never changes the section
length. Its Preview buttons only ask (preview_requested): the host plays the animation in its
own preview.

Each set is built lazily the first time it is expanded: the collection has dozens of
animations and hundreds of keyframe fields, and building them all up front would be slow.

A host whose collection may change size (Fujin's effect cameras, a battle stage's camera) turns on
structure_edits: keyframes can then be duplicated or removed and slots filled or emptied. Those
edits rebuild the collection bytes (FF8GameData.dat.cameracollection) and hand them over with
collection_rebuilt; the host swaps its collection and builds a new widget.
"""
from PyQt6.QtCore import QPoint, pyqtSignal, Qt
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel,
                             QPushButton, QSpinBox, QGroupBox, QSizePolicy,
                             QGraphicsOpacityEffect, QMessageBox, QScrollArea)

from Common.cameramodecombo import CameraModeCombo, WidestEntryCombo
from FF8GameData.dat.cameracollection import (build_default_animation, clear_slot, insert_keyframe,
                                              remove_keyframe, set_block_control, set_slot_animation)
from FF8GameData.dat.cameramodes import FOV_MODES, LAYOUTS, ROLL_MODES, easing_choices, easing_help


class _NoWheelSpinBox(QSpinBox):
    """Ignores the wheel so scrolling the panel never changes a value by accident."""

    def wheelEvent(self, event):
        event.ignore()


class _CollapsibleBox(QWidget):
    """A titled toggle button over a content area built lazily on first expand."""

    def __init__(self, title: str, builder):
        QWidget.__init__(self)
        self._builder = builder
        self._built = False
        self._toggle = QPushButton(f"▶ {title}")
        self._toggle.setStyleSheet("text-align: left;")
        self._toggle.setCheckable(True)
        # Shrink each set header to its text width instead of stretching across the panel.
        self._toggle.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._toggle.clicked.connect(self._on_toggle)
        self._title = title
        self._content = QWidget()
        self._content_layout = QVBoxLayout()
        self._content_layout.setContentsMargins(12, 0, 0, 0)
        self._content.setLayout(self._content_layout)
        self._content.hide()
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._toggle)
        layout.addWidget(self._content)
        self.setLayout(layout)
        # Whole-box fade used to grey the set out; theme-independent, unlike relying on the
        # subtle default disabled look.
        self._dim = QGraphicsOpacityEffect(self)
        self._dim.setOpacity(1.0)
        self.setGraphicsEffect(self._dim)

    def _on_toggle(self, checked):
        if checked and not self._built:
            self._builder(self._content_layout)
            self._built = True
        self._content.setVisible(checked)
        self._toggle.setText(f"{'▼' if checked else '▶'} {self._title}")

    def set_available(self, available: bool):
        """Grey out and lock this box when it does not apply. Combines three cues so it reads
        as unavailable on any Qt theme, not just the subtle default disabled look: it locks
        interaction, fades the whole box, and appends the reason to the header text."""
        self.setEnabled(available)
        self._dim.setOpacity(1.0 if available else 0.35)
        title = self._title if available else f"{self._title}  [unavailable]"
        self._toggle.setStyleSheet("text-align: left;" if available
                                   else "text-align: left; color: gray;")
        if not available and self._toggle.isChecked():  # collapse it
            self._toggle.setChecked(False)
            self._content.hide()
        self._toggle.setText(f"{'▼' if self._toggle.isChecked() else '▶'} {title}")


class CameraCollectionWidget(QWidget):
    """Editor for one CameraCollection: sets -> animation slots -> blocks -> keyframes."""

    data_changed = pyqtSignal()
    preview_requested = pyqtSignal(object)      # a CameraAnimation to play in the preview
    collection_rebuilt = pyqtSignal(object)     # new collection bytes after a structural edit

    # (label, attribute on CameraFrame) in display order. The labels are the game's axes: the attributes
    # keep their old names (pos_z is X, pos_x the height, pos_y is Z) because the exported files use them.
    _FRAME_COLUMNS = [
        ("Frames", "duration"),
        ("PosMode", "pos_interp_mode"),
        ("PosX", "pos_z"), ("PosY", "pos_x"), ("PosZ", "pos_y"),
        ("LookMode", "look_interp_mode"),
        ("LookX", "look_z"), ("LookY", "look_x"), ("LookZ", "look_y"),
    ]
    _BLOCK_VALUE_TOOLTIPS = {
        "FOV start": "FOV at the start of the block (the only one when Fixed): projection distance, "
                     "bigger = zoomed in. 512 is the default.",
        "FOV end": "FOV at the end of the block.",
        "Roll start": "Roll (tilt) at the start of the block (the only one when Fixed); 4096 = a full turn.",
        "Roll end": "Roll (tilt) at the end of the block; 4096 = a full turn.",
    }
    _MODE_COLUMNS = ("pos_interp_mode", "look_interp_mode")    # a named list, not a number
    # Hover help per keyframe column (shown on both the header and each field).
    _COLUMN_TOOLTIPS = {
        "duration": "Frames (1/15 s each) from this keyframe to the next one. On the block's last "
                    "keyframe: how long the block holds it before the next block starts.",
        "pos_interp_mode": "Coordinate mode of the camera position: the reference frame its X/Y/Z "
                           "are in (an entity's bone scaled by its size, the current view, the "
                           "world...).",
        "pos_z": "Camera position X: to the side.",
        "pos_x": "Camera position Y: the height. Up is negative.",
        "pos_y": "Camera position Z: the depth. Relative to an entity, negative is in front of it.",
        "look_interp_mode": "Coordinate mode of the look-at target: the reference frame its X/Y/Z "
                            "are in.",
        "look_z": "Look-at target X (what the camera aims at): to the side.",
        "look_x": "Look-at target Y: the height. Up is negative.",
        "look_y": "Look-at target Z: the depth.",
    }

    def __init__(self, collection, set_notes=None, show_preview_buttons=True, structure_edits=False,
                 expanded_sets=(), slot_notes=None):
        QWidget.__init__(self)
        self._collection = collection
        self._show_preview_buttons = show_preview_buttons
        self._structure_edits = structure_edits
        # (set index, slot) -> a note shown with the slot, e.g. which encounters start with it
        self._slot_notes = slot_notes or {}
        set_notes = set_notes or {}
        self._set_boxes = {}  # set index -> _CollapsibleBox, for enabling/greying out
        self._slot_groups = {}  # (set index, slot) -> its QGroupBox, once its set is unfolded
        self._highlighted = None  # (set index, slot) marked by highlight_slot
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        for camera_set in collection.sets:
            frame_total = sum(len(block.frames)
                              for animation in camera_set.animations
                              for block in animation.blocks)
            note = set_notes.get(camera_set.index, "")
            title = f"Set {camera_set.index}"
            if note:
                title += f" - {note}"
            title += f" ({frame_total} keyframes)"
            box = _CollapsibleBox(title, self._make_set_builder(camera_set))
            self._set_boxes[camera_set.index] = box
            layout.addWidget(box)
        layout.addStretch(1)
        self.setLayout(layout)
        for index in expanded_sets:
            if index in self._set_boxes:
                self._set_boxes[index]._toggle.setChecked(True)
                self._set_boxes[index]._on_toggle(True)

    def highlight_slot(self, set_index, slot, note="played by the script"):
        """Mark one slot (unfolding its set and scrolling to it), e.g. the animation a camera script
        chose; None clears the mark."""
        previous = self._slot_groups.get(self._highlighted)
        if previous is not None:
            previous.setTitle(previous.property("plain_title"))
            previous.setStyleSheet("")
        self._highlighted = (set_index, slot) if set_index is not None else None
        box = self._set_boxes.get(set_index)
        if box is None:
            return
        if not box._toggle.isChecked():
            box._toggle.setChecked(True)
            box._on_toggle(True)
        group = self._slot_groups.get(self._highlighted)
        if group is None:
            return
        group.setTitle(f"{group.property('plain_title')}  ◀ {note}")
        group.setStyleSheet("QGroupBox { border: 2px solid #3d7bd9; border-radius: 4px; margin-top: 8px; }"
                            "QGroupBox::title { color: #3d7bd9; font-weight: bold; }")
        scroll = self.parentWidget()
        while scroll is not None and not isinstance(scroll, QScrollArea):
            scroll = scroll.parentWidget()
        if scroll is not None and scroll.widget() is not None:
            # vertically only: ensureWidgetVisible also scrolled sideways, hiding the left columns
            scroll.widget().layout().activate()
            top = group.mapTo(scroll.widget(), QPoint(0, 0)).y()
            scroll.verticalScrollBar().setValue(max(0, top - 40))

    def expanded_set_indices(self):
        """The sets currently unfolded (to unfold them again in a rebuilt widget)."""
        return [index for index, box in self._set_boxes.items() if box._toggle.isChecked()]

    def set_enabled_set_indices(self, indices):
        """Grey out the sets whose index is not in `indices` (None = all enabled), e.g. to
        show only the sets that match the number of imported party members."""
        for index, box in self._set_boxes.items():
            box.set_available(indices is None or index in indices)

    def _make_set_builder(self, camera_set):
        def build(target_layout):
            for animation in camera_set.animations:
                if animation.empty or not animation.blocks:
                    if self._structure_edits:
                        target_layout.addLayout(self._empty_slot_row(camera_set.index, animation.slot))
                    continue
                frames = sum(len(block.frames) for block in animation.blocks)
                note = self._slot_notes.get((camera_set.index, animation.slot))
                slot_group = QGroupBox(f"Slot {animation.slot} - {frames} keyframes"
                                       + (f" - {note}" if note else ""))
                slot_group.setProperty("plain_title", slot_group.title())
                self._slot_groups[(camera_set.index, animation.slot)] = slot_group
                slot_layout = QVBoxLayout()
                button_row = QHBoxLayout()      # the slot's buttons share one row
                if self._show_preview_buttons:
                    preview_button = QPushButton("▶ Preview")
                    preview_button.setToolTip("Play this camera animation as is in the 3D preview "
                                              "(right panel)")
                    preview_button.setMaximumWidth(110)
                    preview_button.clicked.connect(
                        lambda _checked, anim=animation: self.preview_requested.emit(anim))
                    button_row.addWidget(preview_button)
                if self._structure_edits:
                    clear_button = QPushButton("Clear slot")
                    clear_button.setToolTip("Remove this camera animation (the slot plays nothing)")
                    clear_button.setMaximumWidth(110)
                    clear_button.clicked.connect(lambda _checked, s=camera_set.index, a=animation.slot:
                                                 self._rebuild(clear_slot, s, a))
                    button_row.addWidget(clear_button)
                if button_row.count():
                    button_row.addStretch(1)
                    slot_layout.addLayout(button_row)
                for block_index, block in enumerate(animation.blocks):
                    slot_layout.addWidget(self._build_block(block_index, block,
                                                            (camera_set.index, animation.slot)))
                slot_group.setLayout(slot_layout)
                # As wide as its keyframes, not the whole panel
                slot_group.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Maximum)
                target_layout.addWidget(slot_group, 0, Qt.AlignmentFlag.AlignLeft)
        return build

    def _empty_slot_row(self, set_index, slot):
        row = QHBoxLayout()
        note = self._slot_notes.get((set_index, slot))
        row.addWidget(QLabel(f"Slot {slot} - empty" + (f" - {note}" if note else "")))
        add_button = QPushButton("Add camera")
        add_button.setToolTip("Put a new 2-keyframe camera animation in this slot, ready to edit")
        add_button.clicked.connect(lambda _checked: self._rebuild(set_slot_animation, set_index, slot,
                                                                  build_default_animation()))
        row.addWidget(add_button)
        row.addStretch(1)
        return row

    def _rebuild(self, edit, *args):
        """Run a structural edit on the collection bytes and hand the result to the host."""
        try:
            data = edit(self._collection.get_bytes(), *args)
        except ValueError as error:
            QMessageBox.warning(self, "Camera keyframes", str(error))
            return
        self.collection_rebuilt.emit(data)

    def _build_block(self, block_index: int, block, slot_key=None) -> QWidget:
        """One frame per block: its settings (Motion, FOV, Roll) over the keyframes they apply to."""
        container = QGroupBox(f"Block {block_index}")
        container.setToolTip("One camera move: the settings on top apply to the keyframes below, "
                             "played in order. The block lasts as long as their Frames added up; "
                             "the next block starts when it ends.")
        container_layout = QVBoxLayout()
        container_layout.setContentsMargins(6, 4, 6, 6)

        container_layout.addLayout(self._block_row(block_index, block, slot_key))

        grid = QGridLayout()
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(2)
        for column, (label, _attribute) in enumerate(self._FRAME_COLUMNS):
            header = QLabel(label)
            header.setToolTip(self._COLUMN_TOOLTIPS.get(_attribute, ""))
            grid.addWidget(header, 0, column + 1)
        for row, frame in enumerate(block.frames):
            grid.addWidget(self._frame_label(row, block, (*slot_key, block_index, row)
                                             if self._structure_edits and slot_key is not None else None),
                           row + 1, 0)
            for column, (label, _attribute) in enumerate(self._FRAME_COLUMNS):
                field = getattr(frame, _attribute)
                if _attribute in self._MODE_COLUMNS:
                    editor = CameraModeCombo(field.get(), self._COLUMN_TOOLTIPS[_attribute])
                    editor.valueChanged.connect(lambda value, f=field: self._on_field_changed(f, value))
                else:
                    editor = self._spin_for(field)
                    editor.setToolTip(self._COLUMN_TOOLTIPS.get(_attribute, ""))
                grid.addWidget(editor, row + 1, column + 1)
        # Absorb all slack in a trailing empty column so the fields stay packed left
        grid.setColumnStretch(len(self._FRAME_COLUMNS) + 1, 1)
        grid_row = QHBoxLayout()
        grid_row.addLayout(grid)
        grid_row.addStretch(1)
        container_layout.addLayout(grid_row)
        container.setLayout(container_layout)
        container.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Maximum)
        return container

    def _block_row(self, block_index, block, slot_key):
        """A block's settings, grouped: Motion (easing, layout), FOV and Roll, each mode with the
        values it stores next to it (lists when the structure can be edited: a change rebuilds the
        collection). Every group keeps its width whatever the mode, so blocks line up."""
        row = QHBoxLayout()
        editable = self._structure_edits and slot_key is not None
        values = dict(block.optional_fields())

        def setting(choices, current, help_of, edit_key):
            if editable:
                combo = WidestEntryCombo()
                for value, name in choices:
                    combo.addItem(name, value)
                    combo.setItemData(combo.count() - 1, help_of(value), Qt.ItemDataRole.ToolTipRole)
                combo.setCurrentIndex(combo.findData(current))
                combo.setToolTip(help_of(current))
                combo.currentIndexChanged.connect(lambda _index, c=combo: self._rebuild(
                    lambda data: set_block_control(data, *slot_key, block_index, **{edit_key: c.currentData()})))
                return combo
            widget = QLabel(dict(choices)[current])
            widget.setToolTip(help_of(current))
            return widget

        def group(title_text, tooltip, *widgets):
            box = QGroupBox(title_text)
            box.setToolTip(tooltip)
            box_layout = QHBoxLayout(box)
            box_layout.setContentsMargins(6, 2, 6, 4)
            for widget in widgets:
                box_layout.addWidget(widget)
            box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            row.addWidget(box)

        def mode_list(names):
            return [(index, name) for index, (name, _help) in enumerate(names)]

        def value_cells(name, mode, unstored):
            """Two cells of a fixed width: 'Start'/'End' spins, one 'Value' spin when Fixed, or a
            grey note saying what the mode uses when it stores nothing."""
            cells = []
            for index in range(2):
                cell = QWidget()
                cell_layout = QHBoxLayout(cell)
                cell_layout.setContentsMargins(0, 0, 0, 0)
                label = f"{name} {('start', 'end')[index]}"
                if label in values:
                    caption = QLabel(("Value" if mode == 2 else "Start") if index == 0 else "End")
                    spin = self._spin_for(values[label])
                    spin.setToolTip(self._BLOCK_VALUE_TOOLTIPS[label])
                    caption.setToolTip(spin.toolTip())
                    cell_layout.addWidget(caption)
                    cell_layout.addWidget(spin)
                elif index == 0 and unstored:
                    note = QLabel(unstored)
                    note.setStyleSheet("color: gray")
                    cell_layout.addWidget(note)
                cell_layout.addStretch(1)
                cell.setFixedWidth(self._value_cell_width())
                cells.append(cell)
            return cells

        group("Motion", "How the camera moves from one keyframe to the next.",
              QLabel("Easing"), setting(easing_choices(), block.easing, easing_help, "easing"),
              QLabel("Layout"), setting(mode_list(LAYOUTS), block.layout, lambda v: LAYOUTS[v][1], "layout"))
        group("FOV", "Field of view (projection distance, bigger = zoomed in) over the block. The mode "
              "says which values the block stores: Start → end two, Fixed one, Keep and Default none.",
              setting(mode_list(FOV_MODES), block.fov_mode, lambda v: FOV_MODES[v][1], "fov_mode"),
              *value_cells("FOV", block.fov_mode, ("previous FOV", "512")[block.fov_mode]
                           if block.fov_mode < 2 else ""))
        group("Roll", "Camera tilt over the block (4096 = a full turn). The mode says which values the "
              "block stores: Start → end two, Fixed one, Keep and None none.",
              setting(mode_list(ROLL_MODES), block.roll_mode, lambda v: ROLL_MODES[v][1], "roll_mode"),
              *value_cells("Roll", block.roll_mode, ("current roll", "0")[block.roll_mode]
                           if block.roll_mode < 2 else ""))
        row.addStretch(1)
        return row

    def _value_cell_width(self):
        """Width of a FOV/roll value cell: its widest caption and a 16-bit spin box."""
        if getattr(self, "_cell_width", None) is None:
            probe = QSpinBox()
            probe.setRange(0, 0xFFFF)
            caption = QLabel()
            metrics = caption.fontMetrics()
            captioned = max(metrics.horizontalAdvance(text) for text in ("Start", "Value", "End"))
            notes = max(metrics.horizontalAdvance(text) for text in ("previous FOV", "current roll"))
            self._cell_width = max(captioned + probe.sizeHint().width(), notes) + 8
        return self._cell_width

    def _frame_label(self, row, block, key=None) -> QWidget:
        """'#row', with the duplicate (+) / remove (-) buttons in front when structure edits are on
        (left of the fields, so a narrow panel never hides them)."""
        if key is None:
            return QLabel(f"#{row}")
        cell = QWidget()
        cell_layout = QHBoxLayout(cell)
        cell_layout.setContentsMargins(0, 0, 0, 0)
        cell_layout.setSpacing(1)
        add_button = QPushButton("+")
        add_button.setToolTip("Duplicate this keyframe right after it")
        add_button.setFixedWidth(22)
        add_button.clicked.connect(lambda _checked: self._rebuild(insert_keyframe, *key))
        remove_button = QPushButton("−")
        remove_button.setToolTip("Remove this keyframe (a block keeps at least one)")
        remove_button.setFixedWidth(22)
        remove_button.setEnabled(len(block.frames) > 1)
        remove_button.clicked.connect(lambda _checked: self._rebuild(remove_keyframe, *key))
        cell_layout.addWidget(add_button)
        cell_layout.addWidget(remove_button)
        cell_layout.addWidget(QLabel(f"#{row}"))
        return cell

    def _spin_for(self, field) -> QSpinBox:
        spin = _NoWheelSpinBox()
        spin.setRange(field.minimum, field.maximum)
        spin.setValue(field.get())
        # The style's own size for the longest value of its range next to the arrows (a fixed
        # 70 px left two digits visible with the Windows 11 style)
        spin.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        spin.valueChanged.connect(lambda value, f=field: self._on_field_changed(f, value))
        return spin

    def _on_field_changed(self, field, value):
        field.set(value)
        self.data_changed.emit()
