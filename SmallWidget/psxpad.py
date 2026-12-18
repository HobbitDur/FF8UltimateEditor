"""PlayStation pad buttons for any tool: an icon per button (button_icon, for list items) and a controller drawing
that lights buttons (PsxPadView).

Buttons are FF8's pad bits, as the game reads them (kernel.bin's Duel inputs, the key config's 12 buttons):
L2 0x1, R2 0x2, L1 0x4, R1 0x8, Triangle 0x10, Circle 0x20, Cross 0x40, Square 0x80, Up 0x1000, Right 0x2000,
Down 0x4000, Left 0x8000. A value may hold several of them.

Icons are the game's own (icon.sp1 + icon.TEX, ids 128-143 = 128 + the button's bit, as the exe picks them) once a
tool calls GAME_ICONS.load(<icon.sp1>), typically from an icon.sp1 complementary FileBinding; until then they are
drawn by hand. GAME_ICONS is shared: every list and controller follows it (GAME_ICONS.changed)."""

import os

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import QSizePolicy, QWidget

L2, R2, L1, R1 = 0x1, 0x2, 0x4, 0x8
TRIANGLE, CIRCLE, CROSS, SQUARE = 0x10, 0x20, 0x40, 0x80
UP, RIGHT, DOWN, LEFT = 0x1000, 0x2000, 0x4000, 0x8000
BUTTONS = (L2, R2, L1, R1, TRIANGLE, CIRCLE, CROSS, SQUARE, UP, RIGHT, DOWN, LEFT)

SHOULDER_NAMES = {L2: "L2", R2: "R2", L1: "L1", R1: "R1"}
FACE_COLORS = {TRIANGLE: QColor(40, 200, 120), CIRCLE: QColor(235, 60, 60),
               CROSS: QColor(70, 150, 255), SQUARE: QColor(240, 110, 210)}
BUTTON_FACE = QColor(52, 52, 60)
OUTLINE = QColor(20, 20, 24)
LIT = QColor(255, 205, 60)


ICON_FIRST = 128             # icon.sp1: the pad's icons are 128 + the bit of the button
ICON_CANVAS = (32, 24)       # a list item's icon, in screen pixels: the game's sprites (at most 15 x 12) doubled


class GameIcons(QObject):
    """The game's sprites of the 12 buttons, shared by every list and controller (empty: drawn icons)."""

    changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.images = {}             # button -> QImage, the sprite at its own size

    def load(self, sp1_path):
        """icon.sp1 and the icon.TEX beside it (Minimog reads both)."""
        from FF8GameData.tex.texfile import TexFile
        from Minimog.minimogmanager import MinimogManager
        tex_path = os.path.join(os.path.dirname(sp1_path), "icon.TEX")
        if not os.path.exists(tex_path):
            raise FileNotFoundError(f"icon.TEX holds the pixels icon.sp1 points at, not found at: {tex_path}")
        sprites = MinimogManager()
        sprites.load_file(sp1_path)
        texture = TexFile.read(tex_path)
        images = {}
        for button in BUTTONS:
            icon_id = ICON_FIRST + button.bit_length() - 1
            image = sprites.render_icon(icon_id, texture) if icon_id < len(sprites.icons) else None
            if image is not None:
                image = image.convert("RGBA")
                image = image.crop(image.getbbox())         # its 16 x 16 quad has empty rows under the button
                data = image.tobytes("raw", "RGBA")
                images[button] = QImage(data, image.width, image.height, 4 * image.width,
                                        QImage.Format.Format_RGBA8888).copy()
        self.images = images
        self.changed.emit()

    def clear(self):
        self.images = {}
        self.changed.emit()

    def binding(self, file_registry, tool_name):
        """A read-only icon.sp1 complementary file for a tool (Minimog edits it) that loads these sprites, with the
        icon.TEX beside it. A file that cannot be read leaves the drawn icons."""
        from Common.filebinding import FileBinding

        def load(sp1_path):
            try:
                self.load(sp1_path)
            except (OSError, ValueError, IndexError) as error:
                self.clear()
                print(f"[{tool_name}] could not read the pad icons of {sp1_path}: {error}")

        binding = FileBinding("icon.sp1", file_registry, read_only=True)
        binding.file_opened.connect(load)
        binding.file_closed.connect(lambda _path=None: self.clear())
        return binding

    def draw(self, p: QPainter, button: int, rect: QRectF, max_scale: int = 2) -> bool:
        """The game's sprite centred in rect, at the largest whole scale that fits (pixel art), at most max_scale.
        False: no sprite."""
        image = self.images.get(button)
        if image is None:
            return False
        scale = max(1, min(max_scale, int(min(rect.width() / image.width(), rect.height() / image.height()))))
        w, h = image.width() * scale, image.height() * scale
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        p.drawImage(QRectF(rect.center().x() - w / 2, rect.center().y() - h / 2, w, h), image)
        p.restore()
        return True


GAME_ICONS = GameIcons()


def draw_symbol(p: QPainter, button: int, rect: QRectF):
    """The PlayStation mark of one button, filling rect (its own dark button shape included)."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = min(rect.width(), rect.height())
    c = rect.center()
    if button in FACE_COLORS:
        p.setPen(QPen(OUTLINE, max(1.0, s * 0.06)))
        p.setBrush(BUTTON_FACE)
        p.drawEllipse(c, s * 0.47, s * 0.47)
        pen = QPen(FACE_COLORS[button], max(1.5, s * 0.11))
        pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        r = s * 0.22
        if button == TRIANGLE:
            p.drawPolygon(QPolygonF([QPointF(c.x(), c.y() - r * 1.1), QPointF(c.x() + r * 1.05, c.y() + r * 0.75),
                                     QPointF(c.x() - r * 1.05, c.y() + r * 0.75)]))
        elif button == CIRCLE:
            p.drawEllipse(c, r, r)
        elif button == CROSS:
            p.drawLine(QPointF(c.x() - r, c.y() - r), QPointF(c.x() + r, c.y() + r))
            p.drawLine(QPointF(c.x() + r, c.y() - r), QPointF(c.x() - r, c.y() + r))
        else:
            p.drawRect(QRectF(c.x() - r * 0.9, c.y() - r * 0.9, r * 1.8, r * 1.8))
    elif button in SHOULDER_NAMES:
        box = QRectF(c.x() - s * 0.5, c.y() - s * 0.36, s, s * 0.72)
        p.setPen(QPen(OUTLINE, max(1.0, s * 0.06)))
        p.setBrush(BUTTON_FACE)
        p.drawRoundedRect(box, s * 0.14, s * 0.14)
        font = QFont()
        font.setBold(True)
        font.setPixelSize(max(6, round(s * 0.42)))
        p.setFont(font)
        p.setPen(QColor(235, 235, 240))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, SHOULDER_NAMES[button])
    elif button in (UP, RIGHT, DOWN, LEFT):
        # on a dark button, as the game draws it: the direction's arm white, the others grey
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(BUTTON_FACE)
        p.drawRoundedRect(QRectF(c.x() - s * 0.5, c.y() - s * 0.5, s, s), s * 0.2, s * 0.2)
        draw_dpad(p, c, s * 0.92, {button})
    p.restore()


def dpad_arm(c: QPointF, size: float, button: int) -> QPainterPath:
    """One arm of a d-pad of total width size centred on c, pointing out (a little arrow at its end)."""
    w, l = size * 0.34, size * 0.5
    tip = {UP: (0, -1), RIGHT: (1, 0), DOWN: (0, 1), LEFT: (-1, 0)}[button]
    dx, dy = tip
    nx, ny = -dy, dx                                       # across the arm
    base = QPointF(c.x() + dx * w * 0.5, c.y() + dy * w * 0.5)
    end = QPointF(c.x() + dx * l, c.y() + dy * l)
    poly = [QPointF(base.x() + nx * w / 2, base.y() + ny * w / 2),
            QPointF(end.x() + nx * w / 2 - dx * w * 0.25, end.y() + ny * w / 2 - dy * w * 0.25),
            QPointF(end.x(), end.y()),
            QPointF(end.x() - nx * w / 2 - dx * w * 0.25, end.y() - ny * w / 2 - dy * w * 0.25),
            QPointF(base.x() - nx * w / 2, base.y() - ny * w / 2)]
    path = QPainterPath()
    path.addPolygon(QPolygonF(poly))
    path.closeSubpath()
    return path


def draw_dpad(p: QPainter, c: QPointF, size: float, white: set, colors: dict = None):
    """A d-pad: the arms in white are drawn white (the game's way of showing one direction), colors gives others."""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    w = size * 0.34
    p.setPen(QPen(OUTLINE, max(1.0, size * 0.05)))
    p.setBrush(QColor(95, 95, 110))
    centre = QRectF(c.x() - w / 2, c.y() - w / 2, w, w)
    p.drawRect(centre)
    for button in (UP, RIGHT, DOWN, LEFT):
        color = (colors or {}).get(button) or (QColor(250, 250, 250) if button in white else QColor(95, 95, 110))
        p.setBrush(color)
        p.drawPath(dpad_arm(c, size, button))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(95, 95, 110))
    p.drawRect(centre.adjusted(1, 1, -1, -1))
    p.restore()


def button_icon(button: int) -> QIcon:
    """An icon for a combo box item: the game's sprite at its own size, else a drawn one; an empty one keeps the
    texts lined up for None."""
    w, h = ICON_CANVAS
    pix = QPixmap(w * 2, h * 2)                            # twice the size: sharp on high-dpi screens
    pix.setDevicePixelRatio(2.0)
    pix.fill(Qt.GlobalColor.transparent)
    if button in BUTTONS:
        p = QPainter(pix)
        if not GAME_ICONS.draw(p, button, QRectF(0, 0, w, h)):
            draw_symbol(p, button, QRectF(w / 2 - h / 2, 0, h, h))
        p.end()
    return QIcon(pix)


class PsxPadView(QWidget):
    """A PlayStation controller drawing, at a fixed size (W x H); set_lit(value) lights the buttons of value
    (SolomonRing's Duel tab lights the button of the list under the mouse)."""

    W, H = 340, 210
    POSITIONS = {
        L2: (78, 18), L1: (78, 50), R2: (262, 18), R1: (262, 50),
        TRIANGLE: (262, 92), SQUARE: (228, 124), CIRCLE: (296, 124), CROSS: (262, 156),
    }
    DPAD = (78, 124)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self.W, self.H)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._lit = 0
        GAME_ICONS.changed.connect(self.update)

    def set_lit(self, value):
        """The button(s) to light: a pad value, 0 / None / an unused slot for none."""
        value = 0 if value in (None, 0xFFFF, 0xF0FF) else value
        if value != self._lit:
            self._lit = value
            self.update()

    def button_rect(self, button) -> QRectF:
        if button in self.POSITIONS:
            x, y = self.POSITIONS[button]
            if button in SHOULDER_NAMES:
                return QRectF(x - 24, y - 12, 48, 24)
            return QRectF(x - 17, y - 17, 34, 34)
        cx, cy = self.DPAD
        dx, dy = {UP: (0, -1), RIGHT: (1, 0), DOWN: (0, 1), LEFT: (-1, 0)}[button]
        return QRectF(cx + dx * 26 - 12, cy + dy * 26 - 12, 24, 24)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for button in (L2, R2, L1, R1):                 # shoulders, behind the body
            rect = self.button_rect(button)
            if self._lit & button:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(LIT)
                p.drawRoundedRect(rect.adjusted(-5, -5, 5, 5), 10, 10)
            if not GAME_ICONS.draw(p, button, rect):
                draw_symbol(p, button, rect)
        body = QPainterPath()
        body.addRoundedRect(QRectF(22, 66, 296, 104), 46, 46)
        grips = QPainterPath()
        grips.addEllipse(QRectF(22, 110, 104, 94))
        grips.addEllipse(QRectF(214, 110, 104, 94))
        body = body.united(grips)
        p.setPen(QPen(OUTLINE, 2.5))
        p.setBrush(QColor(176, 176, 186))
        p.drawPath(body)
        p.setBrush(QColor(150, 150, 162))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(*self.DPAD), 44, 44)
        p.drawEllipse(QPointF(262, 124), 54, 54)
        p.setBrush(QColor(110, 110, 120))                # select / start, never Duel inputs
        p.drawRoundedRect(QRectF(140, 116, 22, 8), 3, 3)
        p.drawRoundedRect(QRectF(178, 116, 22, 8), 3, 3)
        lit_arms = {b: LIT for b in (UP, RIGHT, DOWN, LEFT) if self._lit & b}
        draw_dpad(p, QPointF(*self.DPAD), 74, set(), lit_arms)
        for button in (TRIANGLE, SQUARE, CIRCLE, CROSS):
            rect = self.button_rect(button)
            if self._lit & button:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(LIT)
                p.drawEllipse(rect.center(), 24, 24)
            if button in GAME_ICONS.images:              # the game's sprite on a plain dark button
                p.setPen(QPen(OUTLINE, 2))
                p.setBrush(BUTTON_FACE)
                p.drawEllipse(rect.center(), 17, 17)
                GAME_ICONS.draw(p, button, rect)
            else:
                draw_symbol(p, button, rect)
        for button in BUTTONS:                           # a ring too, for a small d-pad arm to be seen at once
            if self._lit & button:
                rect = self.button_rect(button)
                p.setPen(QPen(QColor(255, 150, 0), 3.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                if button in SHOULDER_NAMES:
                    p.drawRoundedRect(rect.adjusted(-8, -8, 8, 8), 12, 12)
                else:
                    p.drawEllipse(rect.center(), rect.width() / 2 + 8, rect.height() / 2 + 8)
        p.end()
