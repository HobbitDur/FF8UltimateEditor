"""A "Game render": a battle action as the game draws it, recorded by Fujin's effect recorder
(Tools/fxrecorder, see Fujin/nativepreview.py): it maps the opened FF8_EN.exe, fakes the battle and runs
the ORIGINAL code tick by tick (15 a second) - an effect's and the battle's sequence code - recording
every frame, which FF8GameData.psxgpu draws back. Used by Gunblade: a Renzokuken (the effect, its anim
set's sequence) and the Attack (one sequence alone: seqonly=1).

A spec (GameRender.request) says what to record:
- effect_id: the effect to run (ignored with seq_only), effect_files {name: path} it loads (magic/),
  shared_textures: a8def.tim (or None);
- slots {slot: (body .dat, weapon .dat or None)}, positions {slot: xyz}, yaws {slot: radians}, caster,
  target: the battle (party 0-2, enemies 3-6);
- anim_set: (exe address, .animset bytes) played instead of the exe's set, or None;
- cast_sequence: the caster's sequence id run before the effect, or with seq_only the sequence recorded
  alone (no effect) for `ticks` ticks, its targets set first (its 9E move, its distance reads).

Ticks: a Renzokuken's controller starts Squall's sequence (and plays its sound) on its tick 1, so its
bake's frame f is the recording's tick f + 1 (TICK_OF_FIRST_FRAME); a sequence recorded alone too
(TICK_OF_SEQUENCE_ALONE: it is started before the first tick, and its first frame drawn on the next: Squall's
Attack applies its damage on the bake's frame 29, the recording's tick 30)."""
import hashlib
import math
import os
import tempfile

from PyQt6.QtCore import QObject, QProcess, pyqtSignal

IMAGE_BASE = 0x400000
TICK_OF_FIRST_FRAME = 1            # an effect's sequence (Gunblade's Renzokuken)
TICK_OF_SEQUENCE_ALONE = 1
SHARED_TEXTURES = "a8def.tim"
INITIAL_EYE, INITIAL_TARGET = (10000, -3000, 5000), (0, -500, 0)   # Fujin's: the battle camera words at the start


_STAGE_FOLDER = []


def _stage_folder():
    if not _STAGE_FOLDER:
        _STAGE_FOLDER.append(tempfile.mkdtemp(prefix="game_render_"))
    return _STAGE_FOLDER[0]


def staged_model(path, sequences) -> str:
    """`path` itself when its sequences are those given, else a private copy holding them (only its sequence
    section replaced; same file name: the recorder reads the actor's kind from it)."""
    from FF8GameData.dat.actoranimplan import SEQUENCE_SECTION
    from FF8GameData.dat.gunbladetrigger import dat_section, read_sequences_in_section, replace_dat_sequences
    with open(path, "rb") as file:
        data = file.read()
    section = SEQUENCE_SECTION.get(int.from_bytes(data[:4], "little"))
    if section is None:
        return path
    on_disk = read_sequences_in_section(dat_section(data, section - 1))
    changes = {seq_id: bytes(raw) for seq_id, raw in sequences.items()
               if bytes(raw).rstrip(b"\0") != on_disk.get(seq_id, b"").rstrip(b"\0")}
    if not changes:
        return path
    staged = replace_dat_sequences(data, changes, section - 1)
    folder = os.path.join(_stage_folder(), hashlib.sha1(staged).hexdigest()[:16])
    os.makedirs(folder, exist_ok=True)
    target = os.path.join(folder, os.path.basename(path))
    if not os.path.isfile(target):
        with open(target, "wb") as file:
            file.write(staged)
    return target


def effect_texture_name(exe_path, effect_id, json_folder):
    """The file name the effect loads its texture from (its exe_data res.texture_name), or None."""
    import json
    try:
        with open(os.path.join(json_folder, "effects", f"effect_{effect_id}.json"), encoding="utf-8") as file:
            block = json.load(file)["exe_data"]["res.texture_name"]
        with open(exe_path, "rb") as exe:
            exe.seek(int(block["address"], 16) - IMAGE_BASE)
            raw = exe.read(int(block["size"]))
    except (OSError, KeyError, ValueError):
        return None
    name = raw.split(b"\0", 1)[0].decode("ascii", "replace").strip()
    return name or None


def yaw_word(yaw):
    """A yaw (radians, CameraActor's) as the battle's 4096ths of a turn."""
    return int(round(yaw / (2 * math.pi) * 4096)) & 4095


def recorder_args(spec, folder):
    """(arguments, output path) of a recording of `spec` (GameRender.request), its files staged in `folder`."""
    effect_folder, battle_folder = os.path.join(folder, "effect"), os.path.join(folder, "battle")
    os.makedirs(effect_folder, exist_ok=True)
    os.makedirs(battle_folder, exist_ok=True)
    for name, path in spec.get("effect_files", {}).items():
        with open(path, "rb") as source, open(os.path.join(effect_folder, name), "wb") as target:
            target.write(source.read())
    if spec.get("shared_textures"):
        with open(spec["shared_textures"], "rb") as source, open(os.path.join(battle_folder, SHARED_TEXTURES), "wb") as target:
            target.write(source.read())
    output = os.path.join(folder, "recording.txt")
    args = [str(spec.get("effect_id", 0) or 0), f"exe={os.path.abspath(spec['exe'])}", f"magic={effect_folder}",
            f"battle={battle_folder}", f"out={output}"]
    for slot, (body, weapon) in sorted(spec["slots"].items()):
        args.append(f"slot{slot}={os.path.abspath(body)}")
        if weapon:
            args.append(f"weapon{slot}={os.path.abspath(weapon)}")
    args += [f"caster={spec['caster']}", f"target={spec['target']}"]
    for slot, xyz in sorted(spec["positions"].items()):
        args.append(f"pos{slot}={','.join(str(int(round(v))) for v in xyz)}")
        args.append(f"yaw{slot}={yaw_word(spec['yaws'].get(slot, 0.))}")
    args.append("sequences=1")
    if spec.get("cast_sequence") is not None:
        args.append(f"castseq={int(spec['cast_sequence'])}")
        if spec.get("seq_only"):
            args += ["seqonly=1", f"ticks={int(spec.get('ticks', 120))}"]
    if spec.get("anim_set"):
        address, data = spec["anim_set"]
        path = os.path.join(folder, "effect.animset")
        with open(path, "wb") as file:
            file.write(data)
        args.append(f"animset=0x{address:X}:{path}")
    args.append("castcam=" + ",".join(str(v) for v in (*INITIAL_EYE, *INITIAL_TARGET)))
    args.append("gamecamera=1")
    return args, output


def spec_key(spec) -> str:
    """What makes two recordings the same: the files (by path and change time), the cast and the set's bytes."""
    digest = hashlib.sha1()
    files = [spec["exe"], spec.get("shared_textures") or ""] + sorted(spec.get("effect_files", {}).values())
    files += sorted(path for body_weapon in spec["slots"].values() for path in body_weapon if path)
    for path in files:
        digest.update(path.encode())
        try:
            digest.update(str(os.stat(path).st_mtime_ns).encode())
        except OSError:
            pass
    digest.update(repr((spec.get("effect_id"), spec.get("cast_sequence"), spec.get("seq_only"), spec.get("ticks"),
                        sorted(spec["slots"].items()), spec["caster"], spec["target"],
                        sorted((k, tuple(round(v) for v in xyz)) for k, xyz in spec["positions"].items()),
                        sorted((k, round(v, 3)) for k, v in spec["yaws"].items()))).encode())
    if spec.get("anim_set"):
        digest.update(spec["anim_set"][1])
    return digest.hexdigest()


class GameRender(QObject):
    """Records the action on request (one recorder at a time: the last request waits) and draws its ticks."""
    changed = pyqtSignal()           # a recording is ready, failed or started (see status)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.recording = None
        self.key = None
        self.status = ""
        self._process = None
        self._scratch = None
        self._pending = None
        self._running_key = None
        self._frames = {}

    @property
    def busy(self):
        return self._process is not None

    def request(self, spec):
        """Record `spec` unless the shown recording already is it."""
        key = spec_key(spec)
        if key == self.key and self.recording is not None:
            return
        if self._process is not None:
            if key != self._running_key:
                self._pending = spec
            return
        self._start(spec, key)

    def _start(self, spec, key):
        from Fujin.recorderbuild import RECORDER
        if not RECORDER.is_file():
            self.status = f"The effect recorder is not built ({RECORDER}): Fujin builds it when the editor starts."
            self.changed.emit()
            return
        self._scratch = tempfile.TemporaryDirectory(prefix="gunblade_render_", ignore_cleanup_errors=True)
        try:
            args, output = recorder_args(spec, self._scratch.name)
        except OSError as error:
            self._scratch.cleanup()
            self._scratch = None
            self.status = f"Could not prepare the game render: {error}"
            self.changed.emit()
            return
        self._running_key = key
        self._process = QProcess(self)
        self._process.setWorkingDirectory(str(RECORDER.parent))
        what = (f"sequence {spec['cast_sequence']}" if spec.get("seq_only") else f"effect {spec['effect_id']}")
        self._process.finished.connect(lambda code, _status, out=output, k=key, e=spec.get("effect_id"), w=what:
                                       self._finished(out, k, e, code, w))
        self._process.errorOccurred.connect(self._error)
        self.status = f"Recording {what} with the game's code…"
        self.changed.emit()
        self._process.start(str(RECORDER), args)

    def _error(self, error):
        if error != QProcess.ProcessError.FailedToStart or self._process is None:
            return
        self.status = f"Could not start the effect recorder: {self._process.errorString()}"
        self._done()

    def _finished(self, output, key, effect_id, code, what=""):
        log = bytes(self._process.readAllStandardOutput()).decode("ascii", "replace") if self._process else ""
        try:
            from FF8GameData.psxgpu.fxdump import load_recording
            recording = load_recording(output, effect_id) if os.path.isfile(output) else None
        except Exception as error:   # noqa: BLE001 - shown, not raised
            recording, log = None, f"{log}\n{error}"
        if recording is not None and recording.ticks:
            self.recording, self.key, self._frames = recording, key, {}
            self.status = f"Game render: {what}, {len(recording.ticks)} ticks recorded by the game's code."
        else:
            lines = [line for line in log.splitlines() if "missing" in line or "fault" in line]
            self.status = "The game render failed: " + ("; ".join(lines) or f"the recorder ended with code {code}")
        self._done()

    def _done(self):
        if self._process is not None:
            self._process.deleteLater()
        self._process = None
        self._running_key = None
        if self._scratch is not None:
            self._scratch.cleanup()
            self._scratch = None
        self.changed.emit()
        pending, self._pending = self._pending, None
        if pending is not None:
            self.request(pending)

    def frame(self, tick):
        """The QImage of a recorded tick (the game's window, 640 x 448), or None."""
        if self.recording is None or not self.recording.ticks:
            return None
        tick = max(0, min(tick, len(self.recording.ticks) - 1))
        if tick not in self._frames:
            from PyQt6.QtGui import QImage
            from Fujin.nativepreview import GAME_SCALE, gl_renderer
            from FF8GameData.psxgpu.gpu import GAME_WINDOW
            image, _gpu = self.recording.frame(tick, view=GAME_WINDOW, scale=GAME_SCALE, renderer=gl_renderer())
            height, width = image.shape[:2]
            self._frames[tick] = QImage(image.tobytes(), width, height, width * 3, QImage.Format.Format_RGB888).copy()
        return self._frames[tick]
