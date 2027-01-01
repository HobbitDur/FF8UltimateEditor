"""The names of the variables of the open monster, over its AI: a row for its own ones, a row for the
battle ones (see FF8GameData/dat/ainotes.py). Also the comments whose line no longer exists."""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from FF8GameData.dat import ainotes


class NotesPanel(QWidget):
    changed = pyqtSignal()   # the user edited the notes

    def __init__(self, ifrit_manager, parent: QWidget):
        super().__init__(parent)
        self.ifrit_manager = ifrit_manager

        self.name_edits = {}
        names_layout = QGridLayout()
        names_layout.setVerticalSpacing(2)
        for index, variable in enumerate(ainotes.VARIABLES):
            row, column = divmod(index, len(ainotes.LOCAL_VARIABLES))
            name_edit = QLineEdit()
            name_edit.setPlaceholderText("name")
            name_edit.setMinimumWidth(50)
            name_edit.textEdited.connect(lambda text, v=variable: self._name_typed(v, text))
            # Shows the name as the code writes it ("Damage type" -> Damage_type)
            name_edit.editingFinished.connect(self.refresh)
            self.name_edits[variable] = name_edit
            names_layout.addWidget(QLabel(variable.replace("BattleVar", "bvar")), row, 2 * column)
            names_layout.addWidget(name_edit, row, 2 * column + 1)
            names_layout.setColumnStretch(2 * column + 1, 1)

        self.unreadable_label = QLabel()
        self.unreadable_label.setWordWrap(True)
        self.lost_button = QPushButton()
        self.lost_button.setToolTip("Comments whose line no longer exists: the .dat was changed without its notes")
        self.lost_button.clicked.connect(self._show_lost)

        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(names_layout)
        layout.addWidget(self.unreadable_label)
        layout.addWidget(self.lost_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.refresh()

    @property
    def _notes(self) -> ainotes.AINotes:
        return self.ifrit_manager.enemy.ai_notes      # an undo replaces it: never keep it

    def refresh(self):
        notes = self._notes
        for variable, name_edit in self.name_edits.items():
            name = notes.name(variable)
            if name_edit.text() != name:
                name_edit.setText(name)
            if not name_edit.hasFocus():
                name_edit.setCursorPosition(0)        # a name too long for the field shows its start
            name_edit.setToolTip(f"{notes.shown(variable)}: what this monster uses {variable} for")
        self.unreadable_label.setVisible(notes.unreadable)
        if notes.unreadable:
            self.unreadable_label.setText(f"{notes.source.name} cannot be read. If you save notes for this monster, "
                                          f"that file is kept as {notes.source.name}.bak.")
        self.lost_button.setVisible(bool(notes.lost))
        self.lost_button.setText(f"Lost comments ({len(notes.lost)})")

    def _name_typed(self, variable, text):
        before = self._notes.name(variable)
        self._notes.set_name(variable, text)
        if self._notes.name(variable) != before:
            self.changed.emit()

    def _show_lost(self):
        LostCommentsDialog(self._notes, self).exec()
        self.refresh()


class LostCommentsDialog(QDialog):
    """Lists the lost comments, to copy one back in the code or to delete it."""

    def __init__(self, notes: ainotes.AINotes, panel: NotesPanel):
        super().__init__(panel)
        self.setWindowTitle("Lost comments")
        self.resize(700, 300)
        self._notes = notes
        self._panel = panel
        self.list_widget = QListWidget()
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list_widget.addItems([f"{lost['section']}, {lost['code']}: {lost['text']}" for lost in notes.lost])
        copy_button = QPushButton("Copy the comment")
        copy_button.clicked.connect(self.copy_selected)
        delete_button = QPushButton("Delete")
        delete_button.clicked.connect(self.delete_selected)
        buttons = QHBoxLayout()
        buttons.addWidget(copy_button)
        buttons.addWidget(delete_button)
        buttons.addStretch(1)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("The line of these comments no longer exists. Copy one to put it on another line."))
        layout.addWidget(self.list_widget)
        layout.addLayout(buttons)

    def _selected_rows(self) -> list:
        return sorted(index.row() for index in self.list_widget.selectedIndexes())

    def copy_selected(self):
        rows = self._selected_rows()
        if rows:
            QApplication.clipboard().setText("\n".join("// " + self._notes.lost[row]["text"] for row in rows))

    def delete_selected(self):
        rows = self._selected_rows()
        for row in reversed(rows):
            del self._notes.lost[row]
            self.list_widget.takeItem(row)
        if rows:
            self._panel.changed.emit()
