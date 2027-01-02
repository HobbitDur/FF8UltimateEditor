from PIL.ImageQt import ImageQt
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QPixmap, QIcon, QValidator, QPalette, QColor, QPainter, QPainterPath, QFont, QPen
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QSpinBox, QLabel, QHBoxLayout, QComboBox, QAbstractSpinBox

from CCGroup.card import Card

# Same blue as the NPC tab's "differs from vanilla" rows.
CHANGED_COLOR = "rgb(40, 110, 210)"
CHANGED_STYLE = f"color: {CHANGED_COLOR}; font-weight: bold;"


def mark_changed(widget, changed: bool):
    """Blue bold text when changed. Through the palette and font, not a stylesheet, so spin boxes
    and combo boxes keep their native look and size; unchanged gets the widget's own back."""
    if widget.property("original_palette") is None:
        widget.setProperty("original_palette", QPalette(widget.palette()))
        widget.setProperty("original_font", widget.font())
    if changed:
        palette = QPalette(widget.property("original_palette"))
        for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
            palette.setColor(role, QColor(40, 110, 210))
        widget.setPalette(palette)
        font = widget.property("original_font")
        font.setBold(True)
        widget.setFont(font)
    else:
        widget.setPalette(widget.property("original_palette"))
        widget.setFont(widget.property("original_font"))
    widget.setProperty("changed_from_vanilla", changed)


def value_text(value: int) -> str:
    return {10: "A", 11: "S"}.get(value, str(value))  # S: new Cronos cards only


# Where the game prints each side on the card, as fractions of the card size: the four digits
# in a diamond in the top-left corner (center of each digit).
FACE_DIGITS = {"top": (0.20, 0.13), "left": (0.11, 0.26), "right": (0.29, 0.26), "down": (0.20, 0.39)}


def draw_card_face(card_pixmap: QPixmap, values: dict, element_image=None) -> QPixmap:
    """The card as the game shows it: its four values in the top-left diamond (white, outlined
    in black) and its element icon in the top-right corner. values: side -> 0..10, or a text."""
    face = QPixmap(card_pixmap)
    size = min(face.width(), face.height())
    painter = QPainter(face)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    font = QFont("Arial")
    font.setBold(True)
    font.setPixelSize(max(8, round(size * 0.15)))
    outline = QPen(QColor(0, 0, 0))
    outline.setWidthF(max(1.5, size * 0.03))
    outline.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    for side, (x, y) in FACE_DIGITS.items():
        text = values[side] if isinstance(values[side], str) else value_text(values[side])
        path = QPainterPath()
        path.addText(0, 0, font, text)
        box = path.boundingRect()
        path.translate(x * face.width() - box.center().x(), y * face.height() - box.center().y())
        painter.strokePath(path, outline)
        painter.fillPath(path, QColor(255, 255, 255))
    if element_image is not None:
        icon = round(size * 0.26)
        painter.drawPixmap(face.width() - icon - round(size * 0.06), round(size * 0.05), icon, icon, element_image)
    painter.end()
    return face


class CardValueSpinBox(QSpinBox):
    """A card side, 0 to 10, with 10 shown as "A" like in the game. Typing A (or a) gives 10. Up to 11, typed S,
    when a Cronos card table can keep it (allow_s)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setRange(0, 10)
        self.wheelEvent = lambda event: None
        # No arrows: type the value (0-9 or A); the Up/Down keys still step it.
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedWidth(30)

    def textFromValue(self, value: int) -> str:
        return value_text(value)

    def valueFromText(self, text: str) -> int:
        text = text.strip()
        return {"A": 10, "S": 11}.get(text.upper()) or int(text)

    def allow_s(self, allowed: bool):
        self.setMaximum(11 if allowed else 10)

    def validate(self, text: str, pos: int):
        stripped = text.strip()
        if stripped == "":
            return QValidator.State.Intermediate, text, pos
        if (stripped.upper() == "A" or (stripped.upper() == "S" and self.maximum() == 11)
                or (stripped.isdigit() and 0 <= int(stripped) <= self.maximum())):
            return QValidator.State.Acceptable, text, pos
        return QValidator.State.Invalid, text, pos


class CardWidget(QWidget):
    """One card: its four sides around the image, then name, total, power and element.

    A value that differs from vanilla shows in blue, with the vanilla value in its tooltip.
    values_changed fires on every edit, so the level row can refresh its summary."""
    values_changed = pyqtSignal()

    SIDES = (("top", "Top"), ("down", "Bottom"), ("left", "Left"), ("right", "Right"))
    SIDE_BOX = CardValueSpinBox  # what edits a side

    def __init__(self, card: Card):
        QWidget.__init__(self)
        self.card = card
        self.vanilla = card.card_info.get("vanilla")  # None for a card the JSON does not know
        self.__table_side_changed = None  # (side, value or None): the open Cronos table keeps a side
        self.__main_layout = QVBoxLayout()
        self.setLayout(self.__main_layout)

        self.side_widgets = {}
        for side, _label in self.SIDES:
            spin = self.SIDE_BOX()
            spin.setValue(self.side_value(side))
            spin.valueChanged.connect(lambda value, side=side: self.__side_changed(side, value))
            self.side_widgets[side] = spin

        self.__card_image_location_drawer = QLabel()
        self.__card_image_location_drawer.setToolTip("The card as the game shows it: its four values and its element.")

        self.__name_label_widget = QLabel(self.card.get_name())
        self.__name_label_widget.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.__name_label_widget.setStyleSheet("font-weight: bold;")
        self.__name_label_widget.setToolTip(f"Card {self.card.get_id()}")

        self.total_label = QLabel()
        self.total_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self.__power_label_widget = QLabel("Power")
        power_help = "When the player loses a game, the NPC takes the card with the highest power."
        self.__power_label_widget.setToolTip(power_help)
        self.power_widget = QSpinBox()
        self.power_widget.setMaximum(255)
        self.power_widget.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.power_widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.power_widget.setFixedWidth(40)
        self.power_widget.setValue(self.card.power_value)
        self.power_widget.wheelEvent = lambda event: None
        self.power_widget.valueChanged.connect(self.__power_changed)

        self.__elemental_label_widget = QLabel("Element")
        self.element_widget = QComboBox()
        self.__type_ids = [el["id"] for el in self.card.game_data.card_data_json["card_type"]]
        for el in self.card.game_data.card_data_json["card_type"]:
            self.element_widget.addItem(QIcon(QPixmap.fromImage(ImageQt(el["img"]))), el["name"])
        if self.card.get_type_int() in self.__type_ids:  # show the card's own element, not the first entry
            self.element_widget.setCurrentIndex(self.__type_ids.index(self.card.get_type_int()))
        self.element_widget.wheelEvent = lambda event: None
        self.element_widget.currentIndexChanged.connect(self.__elemental_changed)

        self.__element_layout = QHBoxLayout()
        self.__element_layout.addWidget(self.__elemental_label_widget)
        self.__element_layout.addWidget(self.element_widget, 1)

        self.__power_layout = QHBoxLayout()
        self.__power_layout.addWidget(self.__power_label_widget)
        self.__power_layout.addStretch(1)
        self.__power_layout.addWidget(self.power_widget)

        # Compact layout, so a whole level (11 cards) fits on one row: the four sides around the
        # card image, then the name, total, power and element under it.
        self.__left_layout = QVBoxLayout()
        self.__middle_layout = QVBoxLayout()
        self.__right_layout = QVBoxLayout()
        self.__cross_layout = QHBoxLayout()
        self.__cross_layout.addLayout(self.__left_layout)
        self.__cross_layout.addLayout(self.__middle_layout)
        self.__cross_layout.addLayout(self.__right_layout)
        self.__text_layout = QVBoxLayout()
        self.__main_layout.addLayout(self.__cross_layout)
        self.__main_layout.addLayout(self.__text_layout)
        self.__main_layout.addStretch(1)

        self.__left_layout.addStretch(1)
        self.__left_layout.addWidget(self.side_widgets["left"])
        self.__left_layout.addStretch(1)

        self.__middle_layout.addWidget(self.side_widgets["top"], alignment=Qt.AlignmentFlag.AlignHCenter)
        self.__middle_layout.addWidget(self.__card_image_location_drawer, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.__middle_layout.addWidget(self.side_widgets["down"], alignment=Qt.AlignmentFlag.AlignHCenter)

        self.__right_layout.addStretch(1)
        self.__right_layout.addWidget(self.side_widgets["right"])
        self.__right_layout.addStretch(1)

        self.__text_layout.addWidget(self.__name_label_widget)
        self.__text_layout.addWidget(self.total_label)
        self.__text_layout.addLayout(self.__power_layout)
        self.__text_layout.addLayout(self.__element_layout)

        self.refresh()

    # --- what the level row reads -------------------------------------------------------------

    def total(self) -> int:
        """The sum of the four sides, a quick look at how strong the card is."""
        return sum(self.side_value(side) for side, _label in self.SIDES)

    def side_value(self, side: str) -> int:
        """A side as the game has it: the card table's (an original card in Cronos's cards.csv), else the card's."""
        return getattr(self.card, "table_sides", {}).get(side, getattr(self.card, f"{side}_value"))

    def set_table_sides(self, sides: dict, changed=None):
        """The sides a Cronos table gives this original card, and what keeps one (side, value or None = the exe's);
        without a table (changed None) there is no S."""
        if sides == self.card.table_sides and (changed is None) == (self.__table_side_changed is None):
            self.__table_side_changed = changed
            return
        for side, _label in self.SIDES:
            box = self.side_widgets[side]
            box.blockSignals(True)
            box.allow_s(changed is not None)
            box.setValue(sides.get(side, getattr(self.card, f"{side}_value")))
            box.blockSignals(False)
        self.card.table_sides = dict(sides)
        self.__table_side_changed = changed
        self.refresh()

    def total_text(self) -> str:
        return str(self.total())

    def face_value(self, side: str):
        """What the game prints for a side: its value."""
        return self.side_value(side)

    def side_help(self) -> str:
        if self.__table_side_changed is not None:
            return "value (A = 10, S = stronger than A, kept in Cronos's cards.csv)"
        return "value (A = 10)"

    def vanilla_total(self):
        if self.vanilla is None:
            return None
        return sum(self.vanilla[side] for side, _label in self.SIDES)

    def changed_fields(self) -> list:
        """The fields that differ from vanilla: top, down, left, right, power, type."""
        if self.vanilla is None:
            return []
        current = {side: self.side_value(side) for side, _label in self.SIDES}
        current["power"] = self.card.power_value
        current["type"] = self.card.get_type_int()
        return [field for field, value in current.items() if value != self.vanilla[field]]

    def is_changed(self) -> bool:
        return bool(self.changed_fields())

    def matches(self, text: str) -> bool:
        """Name filter: the card's name (the game's too, for a card a table renames) or its id."""
        text = text.strip().lower()
        if not text:
            return True
        names = (self.card.get_name(), self.card.card_info.get("name", ""))
        return any(text in name.lower() for name in names) or text == str(self.card.get_id())

    # --- display --------------------------------------------------------------------------------

    def change_card_mod(self, mod: int, size):
        self.card.change_card_mod(mod, size)
        self.__update_face()
        self.__name_label_widget.setText(self.card.get_name())

    def __element_name(self, type_id):
        for el in self.card.game_data.card_data_json["card_type"]:
            if el["id"] == type_id:
                return el["name"]
        return str(type_id)

    def __update_face(self):
        values = {side: self.face_value(side) for side, _label in self.SIDES}
        element_image = None
        for el in self.card.game_data.card_data_json["card_type"]:
            if el["id"] == self.card.get_type_int() and el["id"] != 0:
                element_image = QPixmap.fromImage(ImageQt(el["img"]))
        self.face = draw_card_face(self.card.get_image(), values, element_image)
        self.__card_image_location_drawer.setPixmap(self.face)

    def refresh(self):
        self.__update_face()
        changed = set(self.changed_fields())
        for side, label in self.SIDES:
            widget = self.side_widgets[side]
            tooltip = f"{label} {self.side_help()}"
            if self.vanilla is not None:
                tooltip += f"\nVanilla: {widget.textFromValue(self.vanilla[side])}"
            widget.setToolTip(tooltip)
            mark_changed(widget, side in changed)

        power_tooltip = "When the player loses a game, the NPC takes the card with the highest power."
        if self.vanilla is not None:
            power_tooltip += f"\nVanilla: {self.vanilla['power']}"
        self.power_widget.setToolTip(power_tooltip)
        mark_changed(self.power_widget, "power" in changed)

        element_tooltip = "The card's element, for the Elemental rule."
        if self.vanilla is not None:
            element_tooltip += f"\nVanilla: {self.__element_name(self.vanilla['type'])}"
        self.element_widget.setToolTip(element_tooltip)
        mark_changed(self.element_widget, "type" in changed)

        total_text = f"Total {self.total_text()}"
        vanilla_total = self.vanilla_total()
        if vanilla_total is not None and vanilla_total != self.total():
            total_text += f" (vanilla {vanilla_total})"
            self.total_label.setStyleSheet(CHANGED_STYLE)
        else:
            self.total_label.setStyleSheet("")
        self.total_label.setText(total_text)
        self.total_label.setToolTip("Top + Bottom + Left + Right")

    # --- edits ----------------------------------------------------------------------------------

    def set_values(self, top, down, left, right, type_id, power) -> bool:
        """Set the card as if typed in its boxes (an imported .hext). Returns True when it changed.
        The caller checks the values first: sides 0-10 (11 with a Cronos table), power 0-255, a known element."""
        before = (*(self.side_value(side) for side in ("top", "down", "left", "right")),
                  self.card.get_type_int(), self.card.power_value)
        for side, value in zip(("top", "down", "left", "right"), (top, down, left, right)):
            self.side_widgets[side].setValue(value)
        self.power_widget.setValue(power)
        self.element_widget.setCurrentIndex(self.__type_ids.index(type_id))
        return before != (top, down, left, right, type_id, power)

    def known_type(self, type_id) -> bool:
        return type_id in self.__type_ids

    def __side_changed(self, side, value):
        if self.__table_side_changed is None:
            setattr(self.card, f"{side}_value", value)
        elif value > 10:  # S: the exe keeps its value, the table has the S
            self.card.table_sides[side] = value
            self.__table_side_changed(side, value)
        else:
            setattr(self.card, f"{side}_value", value)
            if self.card.table_sides.pop(side, None) is not None:
                self.__table_side_changed(side, None)
        self.refresh()
        self.values_changed.emit()

    def __power_changed(self):
        self.card.power_value = self.power_widget.value()
        self.refresh()
        self.values_changed.emit()

    def __elemental_changed(self, index):
        self.card.set_elemental(self.__type_ids[index])
        self.refresh()
        self.values_changed.emit()
