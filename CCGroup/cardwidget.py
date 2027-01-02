from functools import partial

from PIL import Image
from PIL.ImageQt import ImageQt
from PyQt6.QtCore import QPoint, Qt, pyqtSignal
from PyQt6.QtGui import QPixmap, QIcon, QValidator, QPalette, QColor, QPainter, QPainterPath, QFont, QPen
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QSpinBox, QLabel, QHBoxLayout, QComboBox, QAbstractSpinBox, QSizePolicy, QToolTip

from CCGroup import cronoscards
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
    return {10: "A", 11: "S"}.get(value, str(value))  # S: with Cronos's MoreCards.dll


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


# A level is 11 cards on one row, which has to fit a 1080p screen: a card is its picture, a side box each way and
# these gaps.
SIDE_WIDTH = 28
MARGIN = 2
OTHER_PICTURE_SIZE = 32
SPACING = 2


def picture_size_for(card_width: int) -> int:
    """The picture size that gives a card this width."""
    return card_width - 2 * (SIDE_WIDTH + SPACING + MARGIN)


class CardValueSpinBox(QSpinBox):
    """A card side, 0 to 10, with 10 shown as "A" like in the game. Typing A (or a) gives 10. With the Cronos options
    (allow_cronos), also S (11) and a side its MoreCards.dll draws for each match, typed 5-9, or ? for any value: the
    value is then the byte of the exe's tables (cronoscards.side_byte)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cronos = False
        self.setRange(0, 10)
        self.wheelEvent = lambda event: None
        # No arrows: type the value (0-9 or A); the Up/Down keys still step it.
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedWidth(SIDE_WIDTH)

    def textFromValue(self, value: int) -> str:
        return cronoscards.side_byte_text(value)

    def valueFromText(self, text: str) -> int:
        text = text.strip()
        if text == self.textFromValue(self.value()):  # two bytes can be the same range: the card's own stays
            return self.value()
        value = cronoscards.parse_side_byte(text)
        return 0 if value is None else value  # 0: in the exe's tables, never a side cronoscards writes

    def allow_cronos(self, allowed: bool):
        """Without the Cronos options, a side it already has (an S) stays, but only 0 to A can be typed."""
        self.cronos = allowed
        self.setMaximum(cronoscards.ANY_SIDE if allowed or self.value() > 10 else 10)

    def stepBy(self, steps: int):
        """Up and Down: from 0 to A or S; a side drawn for each match is typed."""
        if self.value() <= cronoscards.HIGHEST_SIDE:
            self.setValue(min(max(self.value() + steps, 0), cronoscards.HIGHEST_SIDE if self.cronos else 10))

    def validate(self, text: str, pos: int):
        stripped = text.strip()
        if stripped == "":
            return QValidator.State.Intermediate, text, pos
        value = 0 if stripped == "0" else cronoscards.parse_side_byte(stripped)
        if value is not None:
            known = value <= 10 or self.cronos or stripped == self.textFromValue(self.value())
            return (QValidator.State.Acceptable if known else QValidator.State.Invalid), text, pos
        low, dash, high = stripped.partition("-")  # not finished (5-), or a range with no byte (5-8, see fixup)
        if self.cronos and dash and all(not part.strip() or cronoscards.parse_side(part) for part in (low, high)):
            return QValidator.State.Intermediate, text, pos
        return QValidator.State.Invalid, text, pos

    def fixup(self, text: str) -> str:
        """Left on a range that cannot be written: say why, the side goes back to what it was."""
        side = cronoscards.parse_side(text)
        if side is not None and side[1]:
            low, high = side
            QToolTip.showText(self.mapToGlobal(self.rect().bottomLeft()),
                              f"{cronoscards.side_text(low, high)} has no value in its middle: on an original card, type "
                              f"{cronoscards.side_text(low, high - 1) if high - 1 > low else low} or "
                              f"{cronoscards.side_text(low, high + 1)}.", self)
        return super().fixup(text)


class PictureLabel(QLabel):
    """A picture that can be clicked."""
    clicked = pyqtSignal()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        else:
            super().mousePressEvent(event)  # the right click: the card's menu


class CardWidget(QWidget):
    """One card: its four sides around the image, then name, total, power and element.

    A value that differs from vanilla shows in blue, with the vanilla value in its tooltip.
    values_changed fires on every edit, so the level row can refresh its summary."""
    values_changed = pyqtSignal()
    menu_requested = pyqtSignal(QPoint)  # right click, where on the screen

    SIDES = (("top", "Top"), ("down", "Bottom"), ("left", "Left"), ("right", "Right"))
    SIDE_BOX = CardValueSpinBox  # what edits a side

    def __init__(self, card: Card):
        QWidget.__init__(self)
        self.card = card
        self.vanilla = card.card_info.get("vanilla")  # None for a card the JSON does not know
        self.__main_layout = QVBoxLayout()
        self.__main_layout.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        self.__main_layout.setSpacing(SPACING)
        self.setLayout(self.__main_layout)

        self.side_widgets = {}
        for side, _label in self.SIDES:
            spin = self.SIDE_BOX()
            value = getattr(self.card, f"{side}_value")
            spin.setMaximum(max(spin.maximum(), value))  # an exe with an S
            spin.setValue(value)
            spin.valueChanged.connect(lambda value, side=side: self.__side_changed(side, value))
            self.side_widgets[side] = spin

        self.__other_pictures = []  # [(number, element)] the game also shows, see show_other_pictures
        self.__picture_source = lambda number: None
        self.__look = 0             # the one shown here: 0 = the card's own, then the others
        self.picture_label = PictureLabel()
        self.picture_label.clicked.connect(self.next_picture)

        self.__name_label_widget = QLabel(self.card.get_name())
        self.__name_label_widget.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.__name_label_widget.setStyleSheet("font-weight: bold;")
        self.__name_label_widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.__name_label_widget.setToolTip(f"Card {self.card.get_id()}")

        self.total_label = QLabel()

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

        self.element_widget = QComboBox()
        self.__type_ids = [el["id"] for el in self.card.game_data.card_data_json["card_type"]]
        for el in self.card.game_data.card_data_json["card_type"]:
            self.element_widget.addItem(QIcon(QPixmap.fromImage(ImageQt(el["img"]))), el["name"])
        if self.card.get_type_int() in self.__type_ids:  # show the card's own element, not the first entry
            self.element_widget.setCurrentIndex(self.__type_ids.index(self.card.get_type_int()))
        self.element_widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.element_widget.wheelEvent = lambda event: None
        self.element_widget.currentIndexChanged.connect(self.__elemental_changed)

        self.__power_layout = QHBoxLayout()  # "Total 11 ... Power [21]"
        self.__power_layout.addWidget(self.total_label)
        self.__power_layout.addStretch(1)
        self.__power_layout.addWidget(self.__power_label_widget)
        self.__power_layout.addWidget(self.power_widget)

        # Compact layout, so a whole level (11 cards) fits on one row: the four sides around the
        # card image, then the name, total and power, and element under it.
        self.__left_layout = QVBoxLayout()
        self.__middle_layout = QVBoxLayout()
        self.__right_layout = QVBoxLayout()
        self.__cross_layout = QHBoxLayout()
        self.__cross_layout.addLayout(self.__left_layout)
        self.__cross_layout.addLayout(self.__middle_layout)
        self.__cross_layout.addLayout(self.__right_layout)
        self.__text_layout = QVBoxLayout()
        for layout in (self.__left_layout, self.__middle_layout, self.__right_layout, self.__cross_layout,
                       self.__text_layout, self.__power_layout):
            layout.setSpacing(SPACING)
        self.__main_layout.addLayout(self.__cross_layout)
        self.__main_layout.addLayout(self.__text_layout)
        self.__main_layout.addStretch(1)

        self.__left_layout.addStretch(1)
        self.__left_layout.addWidget(self.side_widgets["left"])
        self.__left_layout.addStretch(1)

        self.__middle_layout.addWidget(self.side_widgets["top"], alignment=Qt.AlignmentFlag.AlignHCenter)
        self.__middle_layout.addWidget(self.picture_label, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.__middle_layout.addWidget(self.side_widgets["down"], alignment=Qt.AlignmentFlag.AlignHCenter)

        self.__right_layout.addStretch(1)
        self.__right_layout.addWidget(self.side_widgets["right"])
        self.__right_layout.addStretch(1)

        self.__text_layout.addWidget(self.__name_label_widget)
        self.__text_layout.addLayout(self.__power_layout)
        self.__text_layout.addWidget(self.element_widget)
        self.others_label = QLabel()  # its other pictures (Cronos), one line of small cards
        self.others_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.others_label.setVisible(False)
        self.__others = QHBoxLayout()
        self.__others.setSpacing(SPACING)
        self.__text_layout.addWidget(self.others_label)
        self.__text_layout.addLayout(self.__others)

        self.refresh()

    def name_label(self) -> QLabel:
        return self.__name_label_widget

    # --- what the level row reads -------------------------------------------------------------

    def side_range(self, side: str):
        """(lowest, highest) value of a side: the same twice unless it is drawn for each match."""
        return cronoscards.side_byte_range(getattr(self.card, f"{side}_value"))

    def total(self) -> float:
        """The sum of the four sides, a quick look at how strong the card is; on average when some are drawn."""
        total = sum(sum(self.side_range(side)) for side, _label in self.SIDES) / 2
        return int(total) if total == int(total) else total

    def allow_cronos(self, allowed: bool):
        """S and ? can be typed on the card's sides (the Cronos options are on)."""
        for box in self.side_widgets.values():
            box.allow_cronos(allowed)
        self.refresh()

    def total_text(self) -> str:
        lowest, highest = (sum(self.side_range(side)[end] for side, _label in self.SIDES) for end in (0, 1))
        return str(lowest) if lowest == highest else f"{lowest}-{highest}"

    def face_value(self, side: str):
        """What the game prints for a side: its value, or ? while it is not drawn."""
        value = getattr(self.card, f"{side}_value")
        return "?" if value >> 4 else value

    def side_help(self) -> str:
        if self.side_widgets["top"].cronos:
            return ("value (A = 10, S = stronger than A, with Cronos),\nor a range such as 5-9, ? for any value:"
                    " drawn for each match, ? until it starts")
        return "value (A = 10)"

    def vanilla_total(self):
        if self.vanilla is None:
            return None
        return sum(self.vanilla[side] for side, _label in self.SIDES)

    def changed_fields(self) -> list:
        """The fields that differ from vanilla: top, down, left, right, power, type."""
        if self.vanilla is None:
            return []
        current = {side: getattr(self.card, f"{side}_value") for side, _label in self.SIDES}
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
        picture, type_id = self.card.get_image(), self.card.get_type_int()
        if self.__look:
            number, element = self.__other_pictures[self.__look - 1]
            image = self.__picture_source(number)
            if image is not None:
                size = picture.width()
                picture = QPixmap.fromImage(ImageQt(image.convert("RGBA").resize((size, size), Image.BILINEAR)))
            if element:  # the element follows the picture
                type_id = cronoscards.element_bits(element)
        element_image = None
        for el in self.card.game_data.card_data_json["card_type"]:
            if el["id"] == type_id and el["id"] != 0:
                element_image = QPixmap.fromImage(ImageQt(el["img"]))
        self.face = draw_card_face(picture, values, element_image)
        self.picture_label.setPixmap(self.face)

    def next_picture(self):
        """A click on the card: the next of its pictures, as in the game where it changes by itself. Only what is shown here."""
        if self.__other_pictures:
            self.show_picture((self.__look + 1) % (len(self.__other_pictures) + 1))

    def show_picture(self, look: int):
        """0: the card's own picture, 1...: the others."""
        self.__look = look
        self.__update_face()

    def show_other_pictures(self, pictures, source):
        """The other pictures Cronos shows for this card (the U.F.O., the Propagator): [(number, its element then, "" = the
        card's)]; source: number -> PIL image, None when there is none."""
        while self.__others.count():
            widget = self.__others.takeAt(0).widget()
            if widget is not None:
                widget.deleteLater()
        if pictures != self.__other_pictures:
            self.__look = 0
        self.__other_pictures, self.__picture_source = list(pictures), source
        self.__update_face()
        self.picture_label.setCursor(Qt.CursorShape.PointingHandCursor if pictures else Qt.CursorShape.ArrowCursor)
        self.picture_label.setToolTip("The card as the game shows it: its four values and its element."
                                      + ("\nClick: its next picture." if pictures else ""))
        self.others_label.setVisible(bool(pictures))
        if not pictures:
            return
        self.others_label.setText("Also shown as")
        self.others_label.setToolTip("The game shows another of its pictures each time the player looks at it, and when"
                                     " it is flipped."
                                     + ("\nThe element of the card follows the picture." if any(e for _n, e in pictures) else ""))
        self.__others.addStretch(1)
        for look, (number, element) in enumerate(pictures, 1):
            label = PictureLabel()
            label.setCursor(Qt.CursorShape.PointingHandCursor)
            label.clicked.connect(partial(self.show_picture, look))
            image = source(number)
            if image is not None:
                small = image.convert("RGBA").resize((OTHER_PICTURE_SIZE, OTHER_PICTURE_SIZE), Image.BILINEAR)
                label.setPixmap(QPixmap.fromImage(ImageQt(small)))
            else:
                label.setText(str(number))
            label.setToolTip(f"Picture {number}" + (f": {element}" if element else ""))
            self.__others.addWidget(label)
        self.__others.addStretch(1)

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
            total_text += f" ({vanilla_total})"
            self.total_label.setStyleSheet(CHANGED_STYLE)
        else:
            self.total_label.setStyleSheet("")
        self.total_label.setText(total_text)
        self.total_label.setToolTip("Top + Bottom + Left + Right"
                                    + (f"\nVanilla: {vanilla_total}" if vanilla_total is not None else ""))

    def contextMenuEvent(self, event):
        self.menu_requested.emit(event.globalPos())

    # --- edits ----------------------------------------------------------------------------------

    def set_values(self, top, down, left, right, type_id, power) -> bool:
        """Set the card as if typed in its boxes (an imported .hext). Returns True when it changed.
        The caller checks the values first: sides 0-10 (S or ? with the Cronos options), power 0-255, a known element."""
        before = (self.card.top_value, self.card.down_value, self.card.left_value, self.card.right_value,
                  self.card.get_type_int(), self.card.power_value)
        for side, value in zip(("top", "down", "left", "right"), (top, down, left, right)):
            self.side_widgets[side].setValue(value)
        self.power_widget.setValue(power)
        self.element_widget.setCurrentIndex(self.__type_ids.index(type_id))
        return before != (top, down, left, right, type_id, power)

    def known_type(self, type_id) -> bool:
        return type_id in self.__type_ids

    def __side_changed(self, side, value):
        setattr(self.card, f"{side}_value", value)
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
