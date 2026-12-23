"""The Gunblade tool's timeline: the action from the trigger (AB) on, in clock units (1/60 s), with what
plays (the animations), each hit's gunblade swing, its cut, its R1 window (critical part darker) and when
its damage shows; a cursor that drives the 3D view. Drag a hit's window sideways to move it (whole
frames, as far as it can go); click elsewhere to move the cursor; right-click a window for more. The file's
own place of a moved window stays outlined, and the critical part the previous window eats is red. The R1
presses show on the window lane (green: critical, red: too early); the trigger bar itself is
Gunblade.gunbladebar, drawn over the 3D view.

Keys (once clicked): Left / Right one frame, Shift with them moves the selected window, Up / Down another hit,
Home / End, Space plays."""
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import QMenu, QSizePolicy, QWidget

from FF8GameData.dat.gunbladetrigger import CRITICAL_UNITS, UNITS_PER_FRAME, ms

LANE_ANIMATION, LANE_SWING, LANE_CUT, LANE_WINDOW, LANE_DAMAGE, LANE_SOUND = range(6)
LANE_NAMES = ("Animations", "Swing", "Cut", "R1 window", "Damage", "Sound")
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
COLOUR_LOST = QColor(226, 75, 74, 170)      # critical time the previous window takes
COLOUR_CURSOR = QColor("#185FA5")
COLOUR_SOUND = QColor("#5F5E5A")
HINT = ("Drag a window to move it (right-click: more)   \u00b7   \u2190 \u2192 one frame   \u00b7   Shift + \u2190 \u2192 moves the "
        "selected window   \u00b7   \u2191 \u2193 another hit   \u00b7   Space plays   \u00b7   R is R1")


def frames_text(units) -> str:
    """A move in words: "+2 frames (+133 ms)"."""
    frames = units // UNITS_PER_FRAME
    if not frames:
        return "the file's place"
    return f"{frames:+d} frame{'s' if abs(frames) != 1 else ''} ({ms(units):+.0f} ms)"


class GunbladeTimelineWidget(QWidget):
    cursor_changed = pyqtSignal(int)          # clock units from the AB
    hit_selected = pyqtSignal(int)
    window_moved = pyqtSignal(int, int)       # hit index, units (a multiple of UNITS_PER_FRAME)
    align_requested = pyqtSignal(int)         # hit index: its window on the swing
    put_back_requested = pyqtSignal(int)      # hit index: its window where the file has it
    play_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(AXIS_HEIGHT + LANE_HEIGHT * len(LANE_NAMES) + 2 * MARGIN)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.originals = None      # the windows' closes in the file (None: not known)
        self.limits = None         # callable(hit index) -> (earliest, latest) clocks its window can close at
        self.timing = None
        self.swings = []
        self.cursor = 0
        self.selected = 0
        self._drag = None          # (hit index, x where it started, units moved so far)
        self._segments = []        # (start clock, end clock, anim id, is a hit's animation)
        self._span = (0, 1)
        self.presses = []          # (clock, outcome) of the R1 presses ('critical', 'early', 'none')
        self.sounds = []           # (start clock, envelope per clock unit 0..1, label)

    # ------------------------------------------------------------------ data
    def set_timing(self, timing, swings=(), keep_span=False):
        """keep_span: the same action edited - its time axis stays put (only grows), so a window moved does
        not shift everything else on screen."""
        previous = self._span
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
        if keep_span and timing is not None:
            self._span = (min(previous[0], self._span[0]), max(previous[1], self._span[1]))
        self.selected = min(self.selected, max(len(timing.hits) - 1, 0)) if timing else 0
        self.update()

    def set_originals(self, closes):
        """The windows' closes as the file has them: outlined where a window left its place."""
        self.originals = list(closes) if closes is not None else None
        self.update()

    def set_presses(self, presses):
        """The R1 presses to mark on the window lane: [(clock, outcome)]."""
        self.presses = list(presses)
        self.update()

    def set_sounds(self, sounds):
        """The sounds to draw on the Sound lane: [(start clock, envelope, label)]."""
        self.sounds = list(sounds)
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
                if x + 2 + painter.fontMetrics().horizontalAdvance(f"{value} ms") <= self.width():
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
            # window, critical part (red where the previous window is still the one R1 is for)
            painter.setPen(QPen(COLOUR_SELECTED, 2) if selected else Qt.PenStyle.NoPen)
            painter.setBrush(COLOUR_WINDOW)
            painter.drawRect(self.lane_rect(LANE_WINDOW, hit.open + moved, hit.close + moved))
            painter.setPen(Qt.PenStyle.NoPen)
            critical = self.lane_rect(LANE_WINDOW, hit.critical_from + moved, hit.close + moved)
            start = self._critical_start(index, moved)
            if start > hit.critical_from + moved:
                lost = QRectF(critical)
                lost.setRight(self.x_of(min(start, hit.close + moved)))
                painter.setBrush(COLOUR_LOST)
                painter.drawRect(lost)
            painter.setBrush(COLOUR_CRITICAL)
            if start < hit.close + moved:
                painter.drawRect(self.lane_rect(LANE_WINDOW, start, hit.close + moved))
            painter.setPen(QColor("white"))
            painter.drawText(critical, Qt.AlignmentFlag.AlignCenter, str(index + 1))
            original = self.originals[index] if self.originals and index < len(self.originals) else None
            if original is not None and original != hit.close + moved:
                painter.setPen(QPen(text, 1, Qt.PenStyle.DashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(self.lane_rect(LANE_WINDOW, original - CRITICAL_UNITS, original))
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
        # sounds: each one's level, from its start
        for start, levels, label in self.sounds:
            top = MARGIN + AXIS_HEIGHT + LANE_SOUND * LANE_HEIGHT + 2
            middle, half = top + (LANE_HEIGHT - 4) / 2, (LANE_HEIGHT - 4) / 2
            painter.setPen(QPen(COLOUR_SOUND, max(1., self._scale())))
            for offset, level in enumerate(levels):
                x = self.x_of(start + offset)
                if x > self.width():
                    break
                painter.drawLine(QPointF(x, middle - half * level), QPointF(x, middle + half * level))
            painter.setPen(QPen(text, 1))
            x = self.x_of(start)
            painter.drawLine(QPointF(x, top), QPointF(x, top + LANE_HEIGHT - 4))
            painter.drawText(QPointF(x + 3, top + 9), label)
        # R1 presses: green when they made a hit critical, red when too early, grey when they counted for nothing
        for clock, outcome in self.presses:
            rect = self.lane_rect(LANE_WINDOW, clock, clock)
            colour = {"critical": COLOUR_CRITICAL, "early": COLOUR_LATE}.get(outcome, faint)
            painter.setPen(QPen(colour.darker(130) if outcome == "critical" else colour, 3))
            painter.drawLine(QPointF(rect.left(), rect.top() - 2), QPointF(rect.left(), rect.bottom() + 2))
        if self._drag is not None and self._drag[2]:
            self._draw_drag(painter, text)
        # cursor
        x = self.x_of(self.cursor)
        painter.setPen(QPen(COLOUR_CURSOR, 1.5))
        painter.drawLine(QPointF(x, MARGIN), QPointF(x, self.height() - MARGIN))

    def _critical_start(self, index, moved=0):
        """TriggerTiming.critical_start, with the window being dragged where the mouse holds it."""
        hits = self.timing.hits
        start = hits[index].critical_from + moved
        if index:
            dragged = self._drag[2] if self._drag is not None and self._drag[0] == index - 1 else 0
            start = max(start, hits[index - 1].close + dragged)
        return start

    def _draw_drag(self, painter, text):
        """The window being dragged: a line through every lane at each end of its critical part, and how far."""
        index, _x, moved = self._drag
        hit = self.timing.hits[index]
        painter.setPen(QPen(COLOUR_CRITICAL, 1, Qt.PenStyle.DashLine))
        for clock in (hit.critical_from + moved, hit.close + moved):
            x = self.x_of(clock)
            painter.drawLine(QPointF(x, MARGIN + AXIS_HEIGHT), QPointF(x, self.height() - MARGIN))
        original = self.originals[index] if self.originals and index < len(self.originals) else hit.close
        label = frames_text(hit.close + moved - original)         # from the file's place, as the table
        metrics = painter.fontMetrics()
        rect = QRectF(self.x_of(hit.close + moved) + 6, MARGIN + AXIS_HEIGHT + LANE_WINDOW * LANE_HEIGHT + 2,
                      metrics.horizontalAdvance(label) + 10, LANE_HEIGHT - 4)
        if rect.right() > self.width() - MARGIN:
            rect.moveRight(self.x_of(hit.open + moved) - 6)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.palette().toolTipBase().color())
        painter.drawRoundedRect(rect, 3, 3)
        painter.setPen(self.palette().toolTipText().color())
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)

    # ------------------------------------------------------------------ mouse and keys
    def contextMenuEvent(self, event):
        index = self._window_hit_at(event.pos().x(), event.pos().y())
        if index is None:
            return
        self.set_selected(index)
        self.hit_selected.emit(index)
        menu = QMenu(self)
        align = menu.addAction("Align to the swing")
        align.setEnabled(index < len(self.swings) and self.swings[index] is not None)
        align.triggered.connect(lambda: self.align_requested.emit(index))
        back = menu.addAction("Put back where the file has it")
        back.setEnabled(bool(self.originals) and self.originals[index] != self.timing.hits[index].close)
        back.triggered.connect(lambda: self.put_back_requested.emit(index))
        menu.exec(event.globalPos())

    def keyPressEvent(self, event):
        key, hits = event.key(), self.timing.hits if self.timing is not None else []
        if key == Qt.Key.Key_Space and not event.isAutoRepeat():
            self.play_requested.emit()
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right) and self.timing is not None:
            way = 1 if key == Qt.Key.Key_Right else -1
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                if hits:
                    self.window_moved.emit(self.selected, way * UNITS_PER_FRAME)
            else:
                self.move_cursor_to(self.cursor + way * (2 if self.timing.real30 else UNITS_PER_FRAME))
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and hits:
            index = max(0, min(len(hits) - 1, self.selected + (1 if key == Qt.Key.Key_Down else -1)))
            self.set_selected(index)
            self.hit_selected.emit(index)
            self.move_cursor_to(hits[index].critical_from)
        elif key == Qt.Key.Key_Home:
            self.move_cursor_to(0)
        elif key == Qt.Key.Key_End:
            self.move_cursor_to(self._span[1])
        else:
            super().keyPressEvent(event)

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
            moved = int(round(units / step)) * step
            if self.limits is not None:                 # it stops where it can go no further
                close = self.timing.hits[index].close
                low, high = self.limits(index)
                moved = max(low - close, min(high - close, moved))
            self._drag = (index, start_x, moved)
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
                            "Drag to move it by whole frames, right-click for more.")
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
        self.move_cursor_to(self.clock_of(x))

    def move_cursor_to(self, clock):
        """Put the cursor on the frame at `clock` (and say so: the 3D view follows)."""
        if self.timing is None:
            return
        unit = 2 if self.timing.real30 else UNITS_PER_FRAME
        clock = int(round(clock / unit)) * unit
        clock = max(0, min(clock, self._span[1]))
        self.set_cursor(clock)
        self.cursor_changed.emit(clock)
