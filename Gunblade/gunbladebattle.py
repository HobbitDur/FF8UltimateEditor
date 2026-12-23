"""The Gunblade tool's battle: R1 pressed by the user while the action plays at the game's speed (the
results: FF8GameData.dat.gunbladesim), Squall in a scene.out encounter running to his target (Ifrit's
battle view), the target's reaction, the damage numbers, the cut and the Renzokuken trigger bar drawn
over the 3D view the way the game draws them (Gunblade.gunbladebar).

Squall's place on each frame of the action: his slot, plus the 9E transport (world x, z) the bake
moved him by, plus the sequence's own offset (E5 0D-0F: lateral, vertical, forward) turned by his
facing. He faces his target (yaw 0 faces -Z, toward the enemies); the bake runs with the target's
real distance and position, so the Attack's run lasts what it lasts in that encounter."""
import math

import numpy as np
from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen

from FF8GameData.dat.gunbladesim import (SCREEN_HEIGHT, SCREEN_WIDTH, bar_state, reaction_sequence, simulate)
from FF8GameData.dat.gunbladetrigger import UNITS_PER_FRAME, WINDOW_UNITS, ms

DAMAGE_SHOWN_UNITS = 60       # how long a damage number stays up in the preview (1 s)
DAMAGE_RISE_PIXELS = 12       # it rises this much (screen pixels of 240) while it shows
# A critical hit's screen flash: Effect_SpawnScreenFadeTask(0, 1, 0, 255) @0x5712C0 (Effect_ScreenFade_Tick
# @0x571300: no fade in, held 1 battle frame, no fade out): additive white 255 over the screen's top 320x216
CRIT_FLASH_UNITS = UNITS_PER_FRAME
CRIT_FLASH_LEVEL = 255
CRIT_FLASH_HEIGHT = 216
REACTION_MAX_FRAMES = 90      # a reaction sequence baked this far at most
FEEDBACK_UNITS = 40           # what an R1 press did stays on screen this long (2/3 s)
# The hit effect, drawn (not the game's particles) at the game's times: a Renzokuken's hit task
# (MAG333_Renzokuken8Hits_HitTask @0x58ACF0) fires at each cut's start - the slash, 3 flashes (its flash
# sequence: 16 frames) and 12 debris (11 frames); an Attack's sequence starts its hit effect (B4 0C) on the
# frame the damage shows. 15 fps effect frames: 4 clock units each.
HIT_EFFECT_OP = 0xB4
FLASH_UNITS, DEBRIS_UNITS = 16 * UNITS_PER_FRAME, 11 * UNITS_PER_FRAME
DEBRIS_COUNT = 12


def facing_yaw(origin, target) -> float:
    """The yaw (engine, radians) turning local -Z (an entity's forward) from origin toward target."""
    dx, dz = float(target[0]) - float(origin[0]), float(target[2]) - float(origin[2])
    if abs(dx) < 1e-6 and abs(dz) < 1e-6:
        return 0.
    return math.atan2(-dx, -dz)


def rotation(yaw):
    c, s = math.cos(yaw), math.sin(yaw)
    return np.array(((c, 0, s), (0, 1, 0), (-s, 0, c)))


def frame_offset(frame, yaw) -> np.ndarray:
    """Where a baked frame puts the entity from its slot, in battle units."""
    move = getattr(frame, 'move_position', (0, 0, 0)) or (0, 0, 0)
    local = np.asarray(getattr(frame, 'position', (0, 0, 0)) or (0, 0, 0), float)
    return np.array((move[0], 0., move[2] if len(move) > 2 else 0.)) + rotation(yaw) @ local


class GunbladeBattle(QObject):
    """Presses, results and what the preview draws for one timing. The widget owns the view."""
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.presses = []
        self.simulation = simulate([], [])
        self.timing = None
        self.renzokuken = False
        self.base_damage = 1000
        self.target_dies = False
        self.sprites = None            # gunbladebar.BarSprites, when icon.sp1 is opened
        self.hit_effects = []          # [(clock, hit index)] the hit effects start at
        self._reaction_cache = {}

    # ------------------------------------------------------------------ R1
    def set_timing(self, timing, renzokuken):
        self.timing = timing
        self.renzokuken = renzokuken
        self.hit_effects = self._hit_effect_clocks()
        self.update_results()

    def _hit_effect_clocks(self):
        """[(clock, hit index)] the hit effects start at."""
        timing = self.timing
        if timing is None:
            return []
        if self.renzokuken:
            return [(hit.cut[0], hit.index) for hit in timing.hits if hit.cut is not None]
        result = []
        if timing.bake is not None and timing.ab_frame is not None:
            for frame in timing.bake.frame_list[timing.ab_frame:]:
                if any(command.op_code == HIT_EFFECT_OP for command in frame.command_list):
                    result.append((timing.clock_of_frame(frame.index), len(result)))
        return result

    def hit_effect_at(self, clock):
        """[(age in units, hit index)] of the hit effects lit at `clock`."""
        return [(clock - start, index) for start, index in self.hit_effects if 0 <= clock - start < FLASH_UNITS]

    def update_results(self):
        hits = self.timing.hits if self.timing is not None else []
        self.simulation = simulate(hits, self.presses)
        self.changed.emit()

    def press(self, clock):
        self.presses.append(int(clock))
        self.update_results()

    def clear_presses(self):
        self.presses = []
        self.update_results()

    def result(self, index):
        results = self.simulation.results
        return results[index] if 0 <= index < len(results) else None

    def damage(self, index) -> int:
        """The sample damage of hit `index` (base damage for a normal hit, 1.5 times for a critical)."""
        result = self.result(index)
        factor = result.damage_factor if result is not None else 2
        return self.base_damage * factor // 2

    # ------------------------------------------------------------------ the target's reaction
    def reaction_at(self, clock):
        """(sequence id, units since it started) the target plays at `clock`, or None (its idle)."""
        if self.timing is None:
            return None
        hits = self.timing.hits
        current = None
        for position, hit in enumerate(hits):
            result = self.result(hit.index)
            if hit.apply is None or result is None or clock < hit.apply:
                continue
            seq_id = reaction_sequence(result, position == len(hits) - 1, self.renzokuken, self.target_dies)
            if seq_id is not None:
                current = (seq_id, clock - hit.apply)
        return current

    def reaction_pose(self, manager, clock):
        """(animation, frame) the target manager plays at `clock`, or None (its idle)."""
        reaction = self.reaction_at(clock)
        if reaction is None or manager is None:
            return None
        seq_id, elapsed = reaction
        frames = self._reaction_frames(manager, seq_id)
        index = elapsed // UNITS_PER_FRAME
        if not frames or index >= len(frames):
            return None
        return frames[index]

    def _reaction_frames(self, manager, seq_id):
        key = (id(manager), seq_id)
        if key not in self._reaction_cache:
            frames = []
            try:
                from FF8GameData.dat.sequencebake import bake_sequence, sequence_dict_from_section
                from FF8GameData.dat.sequencevm import entity_sequence_vm
                sequences = sequence_dict_from_section(manager.enemy.seq_animation_data)
                if seq_id in sequences:
                    animations = manager.enemy.animation_data.animations
                    counts = [len(animation.frames) for animation in animations]
                    bake = bake_sequence(entity_sequence_vm(manager.game_data), sequences, seq_id, counts,
                                         max_frame=REACTION_MAX_FRAMES, follow_chain=False)
                    frames = [(frame.anim_id, frame.anim_frame or 0) for frame in bake.frame_list
                              if frame.anim_id is not None and 0 <= frame.anim_id < len(animations)]
            except Exception:   # noqa: BLE001 - a monster the bake cannot run: no reaction shown
                frames = []
            self._reaction_cache[key] = frames
        return self._reaction_cache[key]

    # ------------------------------------------------------------------ what is drawn over the 3D view
    def bar_image(self, clock):
        if not self.renzokuken or self.timing is None:
            return None
        from Gunblade.gunbladebar import render_bar
        return render_bar(bar_state(self.timing.hits, self.simulation, clock), self.sprites)

    def numbers_at(self, clock):
        """[(text, critical, age in units)] of the damage numbers up at `clock`."""
        result = []
        if self.timing is None:
            return result
        for hit in self.timing.hits:
            if hit.apply is not None and 0 <= clock - hit.apply < DAMAGE_SHOWN_UNITS:
                hit_result = self.result(hit.index)
                result.append((str(min(9999, self.damage(hit.index))), bool(hit_result and hit_result.critical),
                               clock - hit.apply))
        return result

    def cut_at(self, clock):
        """Life (1 -> 0) of the Renzokuken cut lit at `clock`, or None."""
        if self.timing is None:
            return None
        for hit in self.timing.hits:
            cut = hit.cut
            if cut is not None and cut[0] <= clock < cut[1]:
                return 1. - (clock - cut[0]) / max(1, cut[1] - cut[0])
        return None

    def window_at(self, clock):
        """The hit R1 is for at `clock` (the game waits for one hit at a time, from the previous close to its
        own): dict(hit, count, phase 'waiting' / 'open' / 'critical', open, close, critical_from, press,
        outcome), or None after the last close."""
        if self.timing is None or not self.timing.hits:
            return None
        hits = self.timing.hits
        hit = next((hit for hit in hits if clock <= hit.close), None)
        if hit is None:
            return None
        elapsed = clock - hit.open
        phase = "waiting" if elapsed <= 0 else ("critical" if clock >= hit.critical_from else "open")
        result = self.result(hit.index)
        return dict(hit=hit.index, count=len(hits), phase=phase, open=hit.open, close=hit.close,
                    critical_from=hit.critical_from, clock=clock,
                    press=result.press if result is not None else None,
                    outcome=result.outcome if result is not None else "none")

    def press_feedback(self, clock):
        """(text, outcome) of the last R1 press for a moment after it (FEEDBACK_UNITS), or None: what it did
        - critical, too early, or nothing (its hit already decided, or no hit left)."""
        recent = [press for press in self.presses if 0 <= clock - press < FEEDBACK_UNITS]
        if not recent:
            return None
        press = max(recent)
        for result in self.simulation.results:
            if result.press == press:
                if result.outcome == "critical":
                    return f"R1 hit {result.index + 1}: CRITICAL!", "critical"
                return f"R1 hit {result.index + 1}: too early", "early"
        hits = self.timing.hits if self.timing is not None else []
        if hits and press > hits[-1].close:
            return "R1: no hit left", "none"
        return "R1: not counted (this hit was already decided)", "none"

    def white_flash_at(self, clock) -> int:
        """The additive white of a critical hit's screen flash at `clock` (0: none)."""
        if self.timing is None:
            return 0
        level = 0
        for hit in self.timing.hits:
            result = self.result(hit.index)
            if hit.apply is not None and result is not None and result.critical and 0 <= clock - hit.apply < CRIT_FLASH_UNITS:
                level = CRIT_FLASH_LEVEL
        return level


def screen_rect(width, height):
    """The 4:3 game screen inside a width x height view (centred), as a QRectF."""
    scale = min(width / SCREEN_WIDTH, height / SCREEN_HEIGHT)
    w, h = SCREEN_WIDTH * scale, SCREEN_HEIGHT * scale
    return QRectF((width - w) / 2, (height - h) / 2, w, h)


HUD_COLOUR_WINDOW = QColor(29, 158, 117, 150)
HUD_COLOUR_CRITICAL = QColor(60, 220, 120)
HUD_COLOUR_EARLY = QColor(226, 75, 74)
HUD_BEFORE = WINDOW_UNITS        # the HUD's bar shows this much before the window opens
HUD_AFTER = 8


def _draw_window_hud(painter, screen, scale, window):
    """The R1 window of the hit R1 is for (the preview's, not the game's: the game shows none for the
    Attack): a frame round the screen while it is open (brighter in its critical part), and top left the
    hit, its state and a bar - the window, its critical part, R1's press and the cursor."""
    if window is None:
        return
    phase = window["phase"]
    if phase in ("open", "critical"):
        colour = HUD_COLOUR_CRITICAL if phase == "critical" else HUD_COLOUR_WINDOW
        painter.setPen(QPen(colour, max(2., (3 if phase == "critical" else 2) * scale)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(screen.adjusted(1, 1, -1, -1))
    left, top = screen.left() + 8 * scale, screen.top() + 8 * scale
    font = QFont()
    font.setBold(True)
    font.setPixelSize(max(9, int(9 * scale)))
    painter.setFont(font)
    clock, opening, close = window["clock"], window["open"], window["close"]
    if phase == "waiting":
        state = f"opens in {ms(opening - clock):.0f} ms"
    elif phase == "open":
        state = f"open - critical in {ms(window['critical_from'] - clock):.0f} ms"
    else:
        state = f"CRITICAL - closes in {ms(close - clock):.0f} ms"
    text = f"Hit {window['hit'] + 1}/{window['count']}  R1 window {state}"
    path = QPainterPath()
    path.addText(left, top + font.pixelSize(), font, text)
    painter.setPen(QPen(QColor(0, 0, 0, 200), max(2., 1.2 * scale)))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)                       # a dark outline under the text, then the text
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(HUD_COLOUR_CRITICAL if phase == "critical" else QColor(255, 255, 255))
    painter.drawPath(path)
    # the bar: from HUD_BEFORE before the opening to HUD_AFTER after the close
    width, height = 140 * scale, 6 * scale
    bar_top = top + font.pixelSize() + 4 * scale
    start, end = opening - HUD_BEFORE, close + HUD_AFTER

    def x_of(value):
        return left + width * (min(max(value, start), end) - start) / (end - start)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(0, 0, 0, 150))
    painter.drawRect(QRectF(left, bar_top, width, height))
    painter.setBrush(HUD_COLOUR_WINDOW)
    painter.drawRect(QRectF(x_of(opening), bar_top, x_of(close) - x_of(opening), height))
    painter.setBrush(HUD_COLOUR_CRITICAL)
    painter.drawRect(QRectF(x_of(window["critical_from"]), bar_top, x_of(close) - x_of(window["critical_from"]), height))
    if window["press"] is not None:
        painter.setPen(QPen(HUD_COLOUR_CRITICAL.darker(140) if window["outcome"] == "critical" else HUD_COLOUR_EARLY,
                            max(2., 2 * scale)))
        x = x_of(window["press"])
        painter.drawLine(QPointF(x, bar_top - 2 * scale), QPointF(x, bar_top + height + 2 * scale))
    painter.setPen(QPen(QColor(255, 255, 255), max(1., scale)))
    x = x_of(clock)
    painter.drawLine(QPointF(x, bar_top - 3 * scale), QPointF(x, bar_top + height + 3 * scale))


def _draw_feedback(painter, screen, scale, feedback, key_hint):
    """What the last R1 press did, large, under the HUD; else which key is R1."""
    font = QFont()
    font.setBold(True)
    if feedback is None:
        if not key_hint:
            return
        font.setPixelSize(max(9, int(8 * scale)))
        text, colour = key_hint, QColor(255, 255, 255, 200)
        point = QPointF(screen.right() - 8 * scale - len(text) * font.pixelSize() * .55, screen.top() + 16 * scale)
    else:
        text, outcome = feedback
        font.setPixelSize(max(12, int(14 * scale)))
        colour = {"critical": HUD_COLOUR_CRITICAL, "early": HUD_COLOUR_EARLY}.get(outcome, QColor(200, 200, 200))
        point = QPointF(screen.left() + 8 * scale, screen.top() + 46 * scale)
    path = QPainterPath()
    path.addText(point, font, text)
    painter.setPen(QPen(QColor(0, 0, 0, 200), max(2., 1.5 * scale)))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(colour)
    painter.drawPath(path)


def _draw_hit_effects(painter, point, scale, effects):
    """Each hit effect at the target: a flash growing then fading (16 frames) and 12 debris flying out (11)."""
    from PyQt6.QtGui import QRadialGradient
    for age, index in effects:
        life = 1. - age / FLASH_UNITS
        radius = (10 + 30 * min(1., age / 8)) * scale
        gradient = QRadialGradient(point, radius)
        gradient.setColorAt(0., QColor(255, 250, 220, int(230 * life)))
        gradient.setColorAt(.4, QColor(255, 200, 120, int(140 * life)))
        gradient.setColorAt(1., QColor(255, 160, 60, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawEllipse(point, radius, radius)
        if age < DEBRIS_UNITS:
            fly = age / DEBRIS_UNITS
            painter.setPen(QPen(QColor(255, 230, 160, int(255 * (1 - fly))), max(1.5, 1.5 * scale)))
            for ray in range(DEBRIS_COUNT):
                angle = 2 * math.pi * (ray + .37 * index) / DEBRIS_COUNT
                near, far = (8 + 40 * fly) * scale, (14 + 60 * fly) * scale
                direction = QPointF(math.cos(angle), math.sin(angle))
                painter.drawLine(point + direction * near, point + direction * far)


def compose_overlay(width, height, bar=None, numbers=(), anchor=None, cut=None, window=None, feedback=None,
                    key_hint="", effects=()):
    """The overlay QImage of a width x height view: the bar (a 320x240 PIL screen), the damage numbers
    above `anchor` (view pixels of the target, None: the screen's middle), the cut across it, the R1
    window HUD (window: GunbladeBattle.window_at), what the last R1 press did (feedback:
    GunbladeBattle.press_feedback) or else which key is R1 (key_hint)."""
    image = QImage(max(1, int(width)), max(1, int(height)), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    screen = screen_rect(width, height)
    scale = screen.width() / SCREEN_WIDTH
    _draw_window_hud(painter, screen, scale, window)
    _draw_feedback(painter, screen, scale, feedback, key_hint)
    if bar is not None:
        data = bar.tobytes("raw", "RGBA")
        bar_image = QImage(data, bar.width, bar.height, QImage.Format.Format_RGBA8888)
        painter.drawImage(screen, bar_image)
    point = QPointF(*anchor) if anchor is not None else QPointF(screen.center().x(), screen.top() + screen.height() * .4)
    _draw_hit_effects(painter, QPointF(point.x(), point.y() + 20 * scale), scale, effects)
    if cut is not None:
        length = 40 * scale
        pen = QPen(QColor(255, 255, 255, int(255 * cut)), max(2., 3 * scale * cut))
        painter.setPen(pen)
        painter.drawLine(QPointF(point.x() - length, point.y() - length * .6),
                         QPointF(point.x() + length, point.y() + length * .6))
    font = QFont()
    font.setBold(True)
    font.setPixelSize(max(10, int(14 * scale)))
    for order, (text, critical, age) in enumerate(numbers):
        rise = DAMAGE_RISE_PIXELS * scale * min(1., age / 16)
        path = QPainterPath()
        path.addText(point.x() - len(text) * font.pixelSize() * .3, point.y() - rise - order * font.pixelSize(),
                     font, text)
        painter.setPen(QPen(QColor(0, 0, 0), max(2., scale)))
        painter.setBrush(QColor(255, 230, 90) if critical else QColor(255, 255, 255))
        painter.drawPath(path)
    painter.end()
    return image


def white_image(width, height, level):
    """The additive image of a critical hit's flash: white over the game screen's top 216 lines."""
    if level <= 0:
        return None
    image = QImage(max(1, int(width)), max(1, int(height)), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(0, 0, 0))
    screen = screen_rect(width, height)
    painter = QPainter(image)
    painter.fillRect(QRectF(screen.left(), screen.top(), screen.width(),
                            screen.height() * CRIT_FLASH_HEIGHT / SCREEN_HEIGHT), QColor(level, level, level))
    painter.end()
    return image
