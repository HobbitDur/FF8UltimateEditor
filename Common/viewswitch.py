"""A two-state switch that names both its states: [ 3D | Game ], the current one lit. A click anywhere on it
goes to the other state. It is a checkable button: unchecked = the left state, checked = the right one."""
from PyQt6.QtCore import QRectF, QSize, Qt
from PyQt6.QtGui import QFontMetrics, QPainter, QPainterPath, QPalette, QPen
from PyQt6.QtWidgets import QAbstractButton, QSizePolicy

PADDING_X, PADDING_Y, RADIUS = 14, 5, 5


class ViewSwitch(QAbstractButton):
    def __init__(self, left="3D", right="Game", parent=None):
        super().__init__(parent)
        self.labels = (left, right)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)      # a click leaves the keys to the view (R1, Space)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.toggled.connect(lambda _checked: self._name_state())
        self._name_state()

    def current_label(self) -> str:
        return self.labels[int(self.isChecked())]

    def _name_state(self):
        self.setAccessibleName(f"{self.labels[0]} / {self.labels[1]}: {self.current_label()} shown")
        self.update()

    def _segment_width(self) -> int:
        """Both halves as wide as the longer name, in bold: the switch does not move when it flips."""
        font = self.font()
        font.setBold(True)
        metrics = QFontMetrics(font)
        return max(metrics.horizontalAdvance(label) for label in self.labels) + 2 * PADDING_X

    def sizeHint(self):
        return QSize(2 * self._segment_width() + 2, self.fontMetrics().height() + 2 * PADDING_Y + 2)

    minimumSizeHint = sizeHint

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        group = QPalette.ColorGroup.Active if self.isEnabled() else QPalette.ColorGroup.Disabled
        frame = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        outline = QPainterPath()
        outline.addRoundedRect(frame, RADIUS, RADIUS)
        painter.fillPath(outline, palette.color(group, QPalette.ColorRole.Button))
        halves = [QRectF(frame.left() + side * frame.width() / 2, frame.top(), frame.width() / 2, frame.height())
                  for side in (0, 1)]
        current = int(self.isChecked())
        lit = palette.color(group, QPalette.ColorRole.Highlight)
        painter.save()
        painter.setClipPath(outline)
        painter.fillRect(halves[current], lit.darker(110) if self.isDown() else lit)
        painter.restore()
        for side, label in enumerate(self.labels):
            font = self.font()
            font.setBold(side == current)
            painter.setFont(font)
            role = QPalette.ColorRole.HighlightedText if side == current else QPalette.ColorRole.ButtonText
            painter.setPen(palette.color(group, role))
            painter.drawText(halves[side], Qt.AlignmentFlag.AlignCenter, label)
        border = lit if self.underMouse() or self.hasFocus() else palette.color(group, QPalette.ColorRole.Mid)
        painter.setPen(QPen(border, 1))
        painter.drawPath(outline)

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)
