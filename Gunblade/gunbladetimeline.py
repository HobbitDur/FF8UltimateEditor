"""The Gunblade tool's timeline: the action from the trigger (AB) on, in clock units (1/60 s), with what
plays (the animations), each hit's gunblade swing, its cut, its R1 window (critical part darker) and when
its damage shows; a cursor that drives the 3D view. Drag a hit's window sideways to move it (whole
frames); click elsewhere to move the cursor. TriggerBarWidget draws the trigger bar as the game does at
the cursor's clock (Renzokuken)."""
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QSizePolicy, QWidget

from FF8GameData.dat.gunbladetrigger import (CRITICAL_UNITS, UNITS_PER_FRAME, WINDOW_UNITS, ms)

LANE_ANIMATION, LANE_SWING, LANE_CUT, LANE_WINDOW, LANE_DAMAGE = range(5)
LANE_NAMES = ("Animations", "Swing", "Cut", "R1 window", "Damage")
LANE_HEIGHT = 22
AXIS_HEIGHT = 18
LABEL_WIDTH = 78
MARGIN = 6

COLOUR_ANIMATION = QColor("#7fa650")
COLOUR_HIT_ANIMATION = QColor("#4f8f3a")
COLOUR_SWING = QColor("#7F77DD")
COLOUR_CUT = QColor("#D85A30")
COLOUR_WINDOW = QColor(29, 158, 117, 70)
COLOUR_CRITICAL = QColor("#1D9E75")
COLOUR_SELECTED = QColor("#185FA5")
COLOUR_DAMAGE = QColor("#BA7517")
COLOUR_LATE = QColor("#E24B4A")
COLOUR_CURSOR = QColor("#185FA5")


class GunbladeTimelineWidget(QWidget):
    cursor_changed = pyqtSignal(int)          # clock units from the AB
    hit_selected = pyqtSignal(int)
    window_moved = pyqtSignal(int, int)       # hit index, units (a multiple of UNITS_PER_FRAME)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(AXIS_HEIGHT + LANE_HEIGHT * len(LANE_NAMES) + 2 * MARGIN)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.timing = None
        self.swings = []
        self.cursor = 0
        self.selected = 0
        self._drag = None          # (hit index, x where it started, units moved so far)
        self._segments = []        # (start clock, end clock, anim id, is a hit's animation)
        self._span = (0, 1)

    # ------------------------------------------------------------------ data
    def set_timing(self, timing, swings=()):
        self.timing = timing
        self.swings = list(swings)
        self._segments = []
        if timing is not None and timing.bake is not None:
            unit = 2 if timing.real30 else UNITS_PER_FRAME
            start = timing.ab_frame or 0
            hit_anims = {(hit.anim_id, hit.anim_start) for hit in timing.hits}
            current = None
            for frame in timing.bake.frame_list[start:]:
                clock = timing.clock_of_frame(frame.index)
                key = (frame.anim_id, frame.index - (frame.anim_frame or 0))
                if current is None or current[3] != key:
                    if current is not None:
                        self._segments.append(tuple(current[:3]) + (current[4],))
                    anim_start = timing.clock_of_frame(key[1])
                    current = [clock, clock + unit, frame.anim_id, key, (frame.anim_id, anim_start) in hit_anims]
                else:
                    current[1] = clock + unit
            if current is not None:
                self._segments.append(tuple(current[:3]) + (current[4],))
        last = 0
        if timing is not None:
            for hit in timing.hits:
                last = max(last, hit.close, hit.apply or 0)
        if self._segments:
            last = max(last, self._segments[-1][1])
        self._span = (min(0, min((hit.open for hit in timing.hits), default=0)) if timing else 0, max(last, 1) + 8)
        self.selected = min(self.selected, max(len(timing.hits) - 1, 0)) if timing else 0
        self.update()

    def set_cursor(self, clock):
        if clock != self.cursor:
            self.cursor = clock
            self.update()

    def set_selected(self, index):
        if index != self.selected:
            self.selected = index
            self.update()

    # ------------------------------------------------------------------ geometry
    def _scale(self) -> float:
        width = max(self.width() - LABEL_WIDTH - 2 * MARGIN, 10)
        return width / max(self._span[1] - self._span[0], 1)

    def x_of(self, clock) -> float:
        return LABEL_WIDTH + MARGIN + (clock - self._span[0]) * self._scale()

    def clock_of(self, x) -> float:
        return self._span[0] + (x - LABEL_WIDTH - MARGIN) / self._scale()

    def lane_rect(self, lane, start, end) -> QRectF:
        top = MARGIN + AXIS_HEIGHT + lane * LANE_HEIGHT + 3
        left, right = self.x_of(start), self.x_of(end)
        return QRectF(left, top, max(right - left, 2), LANE_HEIGHT - 6)

    def _window_hit_at(self, x, y):
        if self.timing is None:
            return None
        lane = int((y - MARGIN - AXIS_HEIGHT) // LANE_HEIGHT)
        if lane != LANE_WINDOW:
            return None
        clock = self.clock_of(x)
        found = None
        for hit in self.timing.hits:
            if hit.open <= clock <= hit.close:
                found = hit.index   # the later window wins where two overlap
        return found

    # ------------------------------------------------------------------ painting
    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        text = palette.windowText().color()
        faint = QColor(text)
        faint.setAlpha(60)
        font = QFont(self.font())
        font.setPointSizeF(max(font.pointSizeF() - 1, 7))
        painter.setFont(font)
        for lane, name in enumerate(LANE_NAMES):
            top = MARGIN + AXIS_HEIGHT + lane * LANE_HEIGHT
            painter.setPen(text)
            painter.drawText(QRectF(2, top, LABEL_WIDTH - 4, LANE_HEIGHT), Qt.AlignmentFlag.AlignVCenter, name)
            painter.setPen(QPen(faint, 1))
            painter.drawLine(QPointF(LABEL_WIDTH, top + LANE_HEIGHT), QPointF(self.width() - MARGIN, top + LANE_HEIGHT))
        if self.timing is None:
            return
        # axis: ms from the trigger (AB)
        painter.setPen(QPen(faint, 1))
        pixels_per_ms = self._scale() * 60 / 1000
        step_ms = next((step for step in (50, 100, 200, 250, 500, 1000) if step * pixels_per_ms >= 56), 2000)
        first_ms = int(ms(self._span[0]) // step_ms) * step_ms
        value = first_ms
        while ms(self._span[0]) + value - first_ms <= ms(self._span[1]) + step_ms:
            clock = value * 60 / 1000
            x = self.x_of(clock)
            if x >= LABEL_WIDTH:
                painter.setPen(QPen(faint, 1))
                painter.drawLine(QPointF(x, MARGIN + AXIS_HEIGHT - 4), QPointF(x, self.height() - MARGIN))
                painter.setPen(text)
                painter.drawText(QPointF(x + 2, MARGIN + AXIS_HEIGHT - 6), f"{value} ms")
            value += step_ms
        # animations
        for start, end, anim_id, is_hit in self._segments:
            if anim_id is None:
                continue
            rect = self.lane_rect(LANE_ANIMATION, start, end)
            painter.setPen(QPen(text, 0.5))
            painter.setBrush(COLOUR_HIT_ANIMATION if is_hit else COLOUR_ANIMATION)
            painter.drawRect(rect)
            if rect.width() > 14:
                painter.setPen(QColor("white"))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, str(anim_id))
        for index, hit in enumerate(self.timing.hits):
            selected = index == self.selected
            moved = self._drag[2] if self._drag is not None and self._drag[0] == index else 0
            # swing and cut
            swing = self.swings[index] if index < len(self.swings) else None
            if swing is not None:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(COLOUR_SWING)
                painter.drawRect(self.lane_rect(LANE_SWING, *swing))
            cut = hit.cut
            if cut is not None:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(COLOUR_CUT)
                painter.drawRect(self.lane_rect(LANE_CUT, cut[0] + moved, cut[1] + moved))
            # window, critical part
            painter.setPen(QPen(COLOUR_SELECTED, 2) if selected else Qt.PenStyle.NoPen)
            painter.setBrush(COLOUR_WINDOW)
            painter.drawRect(self.lane_rect(LANE_WINDOW, hit.open + moved, hit.close + moved))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(COLOUR_CRITICAL)
            critical = self.lane_rect(LANE_WINDOW, hit.critical_from + moved, hit.close + moved)
            painter.drawRect(critical)
            painter.setPen(QColor("white"))
            painter.drawText(critical, Qt.AlignmentFlag.AlignCenter, str(index + 1))
            # damage
            if hit.apply is not None:
                late = hit.apply < hit.close + moved
                rect = self.lane_rect(LANE_DAMAGE, hit.apply, hit.apply)
                x, y = rect.left(), rect.center().y()
                painter.setPen(QPen(text, 0.5))
                painter.setBrush(COLOUR_LATE if late else COLOUR_DAMAGE)
                painter.drawPolygon(QPolygonF([QPointF(x, y - 7), QPointF(x + 6, y), QPointF(x, y + 7), QPointF(x - 6, y)]))
                painter.setPen(text)
                painter.drawText(QPointF(x + 8, y + 4), str(index + 1))
        # cursor
        x = self.x_of(self.cursor)
        painter.setPen(QPen(COLOUR_CURSOR, 1.5))
        painter.drawLine(QPointF(x, MARGIN), QPointF(x, self.height() - MARGIN))

    # ------------------------------------------------------------------ mouse
    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.timing is None:
            return
        position = event.position()
        index = self._window_hit_at(position.x(), position.y())
        if index is not None:
            self.selected = index
            self.hit_selected.emit(index)
            self._drag = (index, position.x(), 0)
            self.update()
            return
        self._move_cursor(position.x())

    def mouseMoveEvent(self, event):
        position = event.position()
        if self._drag is not None:
            index, start_x, _moved = self._drag
            units = (position.x() - start_x) / self._scale()
            step = UNITS_PER_FRAME
            self._drag = (index, start_x, int(round(units / step)) * step)
            self.update()
            return
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._move_cursor(position.x())
            return
        index = self._window_hit_at(position.x(), position.y())
        self.setCursor(Qt.CursorShape.SizeHorCursor if index is not None else Qt.CursorShape.ArrowCursor)
        if index is not None and self.timing is not None:
            hit = self.timing.hits[index]
            self.setToolTip(f"Hit {index + 1}: R1 critical from {ms(hit.critical_from):.0f} to {ms(hit.close):.0f} ms "
                            f"after the trigger (window {ms(hit.open):.0f}-{ms(hit.close):.0f} ms). "
                            "Drag to move it by whole frames.")
        else:
            self.setToolTip("")

    def mouseReleaseEvent(self, event):
        if self._drag is not None:
            index, _start_x, moved = self._drag
            self._drag = None
            self.update()
            if moved:
                self.window_moved.emit(index, moved)

    def _move_cursor(self, x):
        if self.timing is None:
            return
        unit = 2 if self.timing.real30 else UNITS_PER_FRAME
        clock = int(round(self.clock_of(x) / unit)) * unit
        clock = max(0, min(clock, self._span[1]))
        self.set_cursor(clock)
        self.cursor_changed.emit(clock)


class TriggerBarWidget(QWidget):
    """The trigger bar at one clock, drawn the vanilla way (Renzokuken_DrawTriggerWindow 0x4BAB00): window
    k's block at x = 4 * (HitWindowEnd[k] - clock + 16) + 88 (HitWindowEnd = the window's opening), the box
    from x 44 to 88, "Trigger!" while a window is in its critical part."""
    BOX_LEFT, BOX_RIGHT = 44, 88
    VIEW_LEFT, VIEW_RIGHT = 0, 200          # the bar's x range drawn

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(46)
        self.setMinimumWidth(220)
        self.timing = None
        self.clock = 0

    def set_state(self, timing, clock):
        self.timing = timing
        self.clock = clock
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        scale = self.width() / (self.VIEW_RIGHT - self.VIEW_LEFT)
        text = self.palette().windowText().color()
        top, height = 6, 20

        def x_of(value):
            return (value - self.VIEW_LEFT) * scale

        painter.setPen(QPen(text, 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRectF(x_of(0), top, x_of(self.VIEW_RIGHT) - 1, height))
        painter.setPen(QPen(COLOUR_CRITICAL, 2))
        painter.drawRect(QRectF(x_of(self.BOX_LEFT), top + 1, x_of(self.BOX_RIGHT) - x_of(self.BOX_LEFT), height - 2))
        if self.timing is None:
            return
        trigger = False
        for hit in self.timing.hits:
            x = UNITS_PER_FRAME * (hit.open - self.clock + 16) + 88
            if self.VIEW_LEFT - 8 <= x <= self.VIEW_RIGHT:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(COLOUR_DAMAGE)
                painter.drawRect(QRectF(x_of(x), top + 4, 6 * scale, height - 8))
            elapsed = self.clock - hit.open
            if CRITICAL_UNITS and WINDOW_UNITS - CRITICAL_UNITS <= elapsed <= WINDOW_UNITS:
                trigger = True
        painter.setPen(COLOUR_CRITICAL if trigger else text)
        painter.drawText(QRectF(0, top + height, self.width(), 18), Qt.AlignmentFlag.AlignCenter,
                         "Trigger! (critical)" if trigger else f"{ms(self.clock):.0f} ms")
