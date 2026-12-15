"""What part of the world map to export to .glb."""
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QGroupBox,
                             QLabel, QLineEdit, QRadioButton, QSpinBox, QVBoxLayout)

from Cid.worldglbmanager import DEFAULT_RADIUS
from FF8GameData.world.wmxfile import STORY_STATES


class WorldGlbExportDialog(QDialog):
    def __init__(self, place_names, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Cid - Export the world map to .glb")
        self.whole_button = QRadioButton("The whole map")
        self.place_button = QRadioButton("Around")
        self.numbers_button = QRadioButton("Segments")
        self._areas = QButtonGroup(self)
        for button in (self.whole_button, self.place_button, self.numbers_button):
            self._areas.addButton(button)
        self.place_button.setChecked(True)

        self.place_combo = QComboBox()
        self.place_combo.setEditable(True)
        self.place_combo.addItems(sorted(set(place_names)))
        self.place_combo.setToolTip("A place of the map, or x,y in blocks (33,32)")
        self.radius_spin = QSpinBox()
        self.radius_spin.setRange(1, 64)
        self.radius_spin.setValue(DEFAULT_RADIUS)
        self.radius_spin.setSuffix(" blocks")
        self.numbers_edit = QLineEdit()
        self.numbers_edit.setPlaceholderText("264, 300-303, or all (with the story segments 768-834)")
        self.place_combo.activated.connect(lambda: self.place_button.setChecked(True))
        self.numbers_edit.textEdited.connect(lambda: self.numbers_button.setChecked(True))

        areas = QGridLayout()
        areas.addWidget(self.whole_button, 0, 0)
        areas.addWidget(self.place_button, 1, 0)
        areas.addWidget(self.place_combo, 1, 1)
        areas.addWidget(self.radius_spin, 1, 2)
        areas.addWidget(self.numbers_button, 2, 0)
        areas.addWidget(self.numbers_edit, 2, 1, 1, 2)

        story_group = QGroupBox("Story state (replaces these places of the base map)")
        story_layout = QVBoxLayout(story_group)
        self.story_checks = {}
        for state in STORY_STATES:
            if state.used:
                self.story_checks[state.name] = QCheckBox(state.label)
                story_layout.addWidget(self.story_checks[state.name])

        help_label = QLabel(
            "In Blender, import the .glb with <b>Merge Vertices</b> ticked, so that faces stay joined when you move "
            "a vertex, and export it back as .glb. Whole segments (4 x 4 blocks) are exported, one object each; "
            "delete the objects you do not change. Keep the second UV map: it says which polygon each face is.")
        help_label.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(areas)
        layout.addWidget(story_group)
        layout.addWidget(help_label)
        layout.addWidget(buttons)

    def selection(self):
        """The arguments of WorldGlbManager.select_segments."""
        return {
            "around": self.place_combo.currentText() if self.place_button.isChecked() else "",
            "radius": self.radius_spin.value(),
            "numbers": self.numbers_edit.text() if self.numbers_button.isChecked() else "",
            "story": [name for name, check in self.story_checks.items() if check.isChecked()],
        }
