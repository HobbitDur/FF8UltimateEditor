"""
The Cronos new cards (cards.csv of MoreCards.dll) in the Card values tab: each one is a CardWidget (its four
sides, element, power and face, like a vanilla card) over a NewCardAdapter that writes its values into the
cronoscards.NewCard, plus its rarity, category, an Edit... dialog for the rest of its line (name, source,
picture card, place, Card Mod recipe) and Remove.
"""
from PIL import Image
from PIL.ImageQt import ImageQt
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                             QMessageBox, QPushButton, QSpinBox, QCheckBox, QVBoxLayout)

from CCGroup import cronoscards
from CCGroup.cardwidget import CardWidget

NEW_CARD_COLOR = "rgb(40, 150, 60)"


class NewCardAdapter:
    """What CardWidget reads and writes on a Card, for a new card: its values go to the NewCard."""

    def __init__(self, game_data, new_card: cronoscards.NewCard, picture_source, mod: int = 0, card_size: int = 64):
        self.game_data = game_data
        self.new_card = new_card
        self.picture_source = picture_source  # card_id -> PIL image (its own picture, or its art card's)
        self.offset = None
        self.card_info = {"name": new_card.name}
        self._image = None
        self.change_card_mod(mod, card_size)

    # the values CardWidget edits
    top_value = property(lambda self: self.new_card.top, lambda self, value: setattr(self.new_card, "top", value))
    down_value = property(lambda self: self.new_card.down, lambda self, value: setattr(self.new_card, "down", value))
    left_value = property(lambda self: self.new_card.left, lambda self, value: setattr(self.new_card, "left", value))
    right_value = property(lambda self: self.new_card.right,
                           lambda self, value: setattr(self.new_card, "right", value))
    power_value = property(lambda self: self.new_card.power,
                           lambda self, value: setattr(self.new_card, "power", value))

    def get_id(self):
        return self.new_card.card_id

    def get_name(self):
        return self.new_card.name

    def get_type_int(self):
        return cronoscards.element_bits(self.new_card.element)

    def set_elemental(self, elem_id: int):
        self.new_card.element = cronoscards.element_of_bits(elem_id)

    def get_image(self):
        return self._image

    def change_card_mod(self, mod=0, size=64):
        self._size = size
        image = self.picture_source(self.new_card.card_id).convert("RGBA").resize((size, size), Image.BILINEAR)
        self._image = QPixmap.fromImage(ImageQt(image))
        self.card_info["name"] = self.new_card.name


class NewCardWidget(CardWidget):
    """A new card of cards.csv: a CardWidget, its rarity and category, Edit... and Remove.
    edited fires on any change (values_changed too); placement_changed when it moved or was removed."""
    edited = pyqtSignal()
    placement_changed = pyqtSignal()

    def __init__(self, adapter: NewCardAdapter, table: cronoscards.CardTable, card_names):
        CardWidget.__init__(self, adapter)
        self.table = table
        self.card_names = card_names  # id -> name, for the "after" list
        self.new_card = adapter.new_card
        self.values_changed.connect(self.edited)
        self.setToolTip(f"New card {self.new_card.card_id} (Cronos cards.csv)")

        self.rarity_widget = QComboBox()
        self.rarity_widget.addItems(["Normal", "Rare"])
        self.rarity_widget.setCurrentIndex(cronoscards.RARITIES.index(self.new_card.rarity))
        self.rarity_widget.setToolTip("Normal: counted, up to 100 copies. Rare: one copy, held by the player or an NPC.")
        self.rarity_widget.wheelEvent = lambda event: None
        self.rarity_widget.currentIndexChanged.connect(self.__rarity_changed)
        self.category_widget = QComboBox()
        self.category_widget.addItem("Default")
        self.category_widget.addItems([cronoscards.CATEGORY_LABELS[name] for name in cronoscards.CATEGORIES])
        self.category_widget.setCurrentIndex(cronoscards.CATEGORIES.index(self.new_card.category) + 1
                                             if self.new_card.category else 0)
        self.category_widget.setToolTip("The Cards menu's label and the total it counts in.\n"
                                        "Default: Monster for a normal card, Boss for a rare one.")
        self.category_widget.wheelEvent = lambda event: None
        self.category_widget.currentIndexChanged.connect(self.__category_changed)
        kind_layout = QHBoxLayout()
        kind_layout.addWidget(self.rarity_widget)
        kind_layout.addWidget(self.category_widget)

        edit_button = QPushButton("Edit...")
        edit_button.setToolTip("Name, where it comes from, the picture it borrows, its place (level) and its"
                               " Card Mod recipe")
        edit_button.clicked.connect(self.edit)
        remove_button = QPushButton("Remove")
        remove_button.setToolTip("Take this card out of cards.csv")
        remove_button.clicked.connect(self.remove)
        buttons = QHBoxLayout()
        buttons.addWidget(edit_button)
        buttons.addWidget(remove_button)
        self.new_label = QLabel(f"New card {self.new_card.card_id}")
        self.new_label.setStyleSheet(f"color: {NEW_CARD_COLOR}; font-weight: bold;")
        layout = self.layout()
        layout.insertWidget(0, self.new_label)
        layout.insertLayout(layout.count() - 1, kind_layout)
        layout.insertLayout(layout.count() - 1, buttons)

    def is_changed(self) -> bool:
        return False  # no vanilla to differ from

    def matches(self, text: str) -> bool:
        text = text.strip().lower()
        return not text or text in self.new_card.name.lower() or text == str(self.new_card.card_id)

    def __rarity_changed(self, index):
        self.new_card.rarity = cronoscards.RARITIES[index]
        self.table.rebuild()
        self.edited.emit()

    def __category_changed(self, index):
        self.new_card.category = "" if index == 0 else cronoscards.CATEGORIES[index - 1]
        self.edited.emit()

    def edit(self):
        dialog = NewCardDialog(self.new_card, self.table, self.card_names, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        moved = dialog.apply()
        self.change_card_mod(0, self.card._size)  # its name and picture (an art card change)
        self.edited.emit()
        if moved:
            self.placement_changed.emit()

    def remove(self):
        answer = QMessageBox.question(self, "Remove a new card",
                                      f"Remove {self.new_card.name} (card {self.new_card.card_id}) from cards.csv?\n"
                                      "The cards placed after it keep their place.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.table.remove_new_card(self.new_card.card_id)
        self.edited.emit()
        self.placement_changed.emit()


class NewCardDialog(QDialog):
    """The columns of a new card's line not edited on the card itself."""

    def __init__(self, new_card: cronoscards.NewCard, table: cronoscards.CardTable, card_names, parent=None,
                 title=None):
        QDialog.__init__(self, parent)
        self.new_card = new_card
        self.table = table
        self.setWindowTitle(title or f"New card {new_card.card_id}")
        form = QFormLayout()
        self.name_edit = QLineEdit(new_card.name)
        self.name_edit.setMaxLength(cronoscards.NAME_MAX)
        self.name_edit.setToolTip("Up to 20 characters: letters, digits, space and ! - . , ' :")
        form.addRow("Name", self.name_edit)
        self.source_edit = QLineEdit(new_card.source)
        self.source_edit.setMaxLength(cronoscards.SOURCE_MAX)
        self.source_edit.setPlaceholderText("its name")
        self.source_edit.setToolTip("Normal cards: where the card comes from, shown in the Cards menu.\n"
                                    "Empty: its name.")
        form.addRow("Comes from", self.source_edit)
        self.art_combo = QComboBox()
        for card_id in range(cronoscards.VANILLA_CARDS):
            self.art_combo.addItem(f"{card_id} - {card_names[card_id]}")
        self.art_combo.setCurrentIndex(new_card.art)
        self.art_combo.setToolTip("The vanilla card whose picture it shows until it has its own\n"
                                  "(cronos/cardart, made with Cronos DllCreator/MoreCards/tools).")
        form.addRow("Picture of", self.art_combo)
        self.after_combo = QComboBox()
        self.after_ids = [None] + [card_id for card_id in table.order if card_id != new_card.card_id]
        self.after_combo.addItem("The very first place (level 1)")
        for card_id in self.after_ids[1:]:
            self.after_combo.addItem(f"Lv{table.level_of(card_id)} - {card_names[card_id]} ({card_id})")
        self.after_combo.setCurrentIndex(self.after_ids.index(new_card.after) if new_card.after in self.after_ids else 0)
        self.after_combo.setToolTip("The card it comes right after in the Cards menu: that decides its level.\n"
                                    "Every card after it moves one place on.")
        form.addRow("Comes after", self.after_combo)
        self.refine_check = QCheckBox("Can be refined (Card Mod)")
        self.refine_check.setChecked(new_card.refine_item is not None)
        self.refine_item = QSpinBox()
        self.refine_item.setRange(1, 255)
        self.refine_item.setValue(new_card.refine_item or 1)
        self.refine_item.setToolTip("Kernel item id")
        self.refine_amount = QSpinBox()
        self.refine_amount.setRange(1, 255)
        self.refine_amount.setValue(new_card.refine_amount or 1)
        self.refine_cost = QSpinBox()
        self.refine_cost.setRange(1, 100)
        self.refine_cost.setValue(new_card.refine_cost or 1)
        refine = QHBoxLayout()
        refine.addWidget(self.refine_cost)
        refine.addWidget(QLabel("card(s) give"))
        refine.addWidget(self.refine_amount)
        refine.addWidget(QLabel("x item"))
        refine.addWidget(self.refine_item)
        form.addRow(self.refine_check)
        form.addRow("Recipe", refine)
        self.refine_check.toggled.connect(self.__refine_toggled)
        self.__refine_toggled(self.refine_check.isChecked())

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def __refine_toggled(self, checked):
        for widget in (self.refine_item, self.refine_amount, self.refine_cost):
            widget.setEnabled(checked)

    def accept(self):
        name = self.name_edit.text().strip()
        source = self.source_edit.text().strip()
        if not cronoscards.valid_name(name):
            QMessageBox.warning(self, "Name", "The name needs 1-20 characters among letters, digits, space"
                                " and ! - . , ' :")
            return
        if source and not cronoscards.valid_name(source, cronoscards.SOURCE_MAX):
            QMessageBox.warning(self, "Comes from", "Up to 40 characters among letters, digits, space"
                                " and ! - . , ' :")
            return
        QDialog.accept(self)

    def after(self):
        return self.after_ids[self.after_combo.currentIndex()]

    def apply(self) -> bool:
        """Write the dialog into the card (and its place into the table). Returns True when it moved."""
        card = self.new_card
        card.name = self.name_edit.text().strip()
        card.source = self.source_edit.text().strip()
        card.art = self.art_combo.currentIndex()
        if self.refine_check.isChecked():
            card.refine_item = self.refine_item.value()
            card.refine_amount = self.refine_amount.value()
            card.refine_cost = self.refine_cost.value()
        else:
            card.refine_item = None
        if self.after() != card.after:
            self.table.move(card.card_id, self.after())
            return True
        return False
