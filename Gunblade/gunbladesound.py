"""The sounds of the Gunblade tool's action, on the trigger clock (1/60 s units from the AB).

What plays (FF8_EN.exe):
- the sequence's own sound commands (B5/B6/B8/97/98), on the frame the bake reaches them, resolved to an
  audio.dat entry by FF8GameData.dat.sequencesound (Squall's actor sounds: d0w000's row);
- a Renzokuken's effect sound: its controller (e.g. MAG333_Renzokuken8Hits_ControllerTask @0x589CD0) plays
  ONE sound block (BdPlaySE) on its first tick, the tick it starts Squall's sequence: every slash sound is
  in that one sample, so it starts with the action (the sequence's first frame here) and does not follow
  the windows. The block's address is in the effect's description (Resources/json/effects/effect_NNN.json,
  exe_data "sound"); VANILLA_EFFECT_SOUND gives the entries when no exe is open.

The samples are MS-ADPCM in audio.dat: decoded here to 16-bit PCM, to draw their envelope on the timeline and
to start one part way through (Play from the cursor). Playback is optional (Qt multimedia): without it the
timeline still shows the sounds."""
import json
import os
import struct
import tempfile
from dataclasses import dataclass

GAME_CLOCK_HZ = 60
VANILLA_EFFECT_SOUND = {160: 989, 141: 1136, 259: 1175, 332: 1178, 333: 1172, 159: 998, 161: 1001, 334: 1184,
                        335: 1181, 336: 1193, 337: 1199, 339: 1190, 340: 1196, 341: 1187, 342: 1211, 343: 1214}
_ADAPTATION = (230, 230, 230, 230, 307, 409, 512, 614, 768, 614, 512, 409, 307, 230, 230, 230)
WAVE_FORMAT_PCM, WAVE_FORMAT_ADPCM = 1, 2


@dataclass
class SoundCue:
    clock: int          # when it starts, trigger clock units
    archive_id: int     # audio.dat entry
    label: str


def msadpcm_decode(raw: bytes, channels: int, block_align: int, extra: bytes) -> list:
    """MS-ADPCM (WAVE_FORMAT_ADPCM) to 16-bit samples, mono (the first channel of a stereo sound)."""
    if len(extra) < 4:
        return []
    count = struct.unpack_from("<H", extra, 2)[0]
    coefs = [struct.unpack_from("<hh", extra, 4 + 4 * index) for index in range(count)
             if 4 + 4 * index + 4 <= len(extra)]
    samples = []
    header = 7 * channels
    for start in range(0, len(raw) - header + 1, block_align):
        block = raw[start:start + block_align]
        if len(block) < header:
            break
        predictor = block[0]
        delta, sample1, sample2 = struct.unpack_from("<hhh", block, channels)
        if channels == 2:
            delta, sample1, sample2 = (struct.unpack_from("<h", block, 2)[0], struct.unpack_from("<h", block, 6)[0],
                                       struct.unpack_from("<h", block, 10)[0])
        c1, c2 = coefs[predictor] if predictor < len(coefs) else (256, 0)
        samples.append(sample2)
        samples.append(sample1)
        nibbles = []
        for byte in block[header:]:
            nibbles.append(byte >> 4)
            nibbles.append(byte & 0x0F)
        if channels == 2:
            nibbles = nibbles[0::2]          # left channel only
        for nibble in nibbles:
            signed = nibble - 16 if nibble >= 8 else nibble
            value = ((sample1 * c1 + sample2 * c2) >> 8) + signed * delta
            value = max(-32768, min(32767, value))
            samples.append(value)
            sample2, sample1 = sample1, value
            delta = max(16, (_ADAPTATION[nibble] * delta) >> 8)
    return samples


def pcm_wav(samples, rate) -> bytes:
    data = struct.pack(f"<{len(samples)}h", *samples)
    return (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, WAVE_FORMAT_PCM, 1, rate, rate * 2, 2, 16) +
            b"data" + struct.pack("<I", len(data)) + data)


def envelope(samples, rate, per_second=GAME_CLOCK_HZ) -> list:
    """The peak level (0..1) of each 1/per_second slice."""
    step = max(1, rate // per_second)
    return [max((abs(value) for value in samples[start:start + step]), default=0) / 32768
            for start in range(0, len(samples), step)]


def effect_sound_id(effect_id, exe_path=None, json_folder=None):
    """The audio.dat entry a Renzokuken effect plays, read in the exe when given, else vanilla's."""
    if exe_path and json_folder:
        try:
            with open(os.path.join(json_folder, "effects", f"effect_{effect_id}.json"), encoding="utf-8") as file:
                data = json.load(file)
            block = data.get("exe_data", {}).get("sound")
            if isinstance(block, dict):
                from Fujin.battleevents import sound_archive_id
                found = sound_archive_id(exe_path, int(block["address"], 16))
                if found is not None:
                    return found
        except (OSError, ValueError, KeyError):
            pass
    return VANILLA_EFFECT_SOUND.get(effect_id)


def sequence_cues(timing, resolver) -> list:
    """The sound commands the bake reaches, as cues (background sequences' too: they play)."""
    from FF8GameData.dat.sequencesound import SOUND_OP_CODES
    cues = []
    if timing is None or timing.bake is None or resolver is None:
        return cues
    for frame in timing.bake.frame_list:
        for command in frame.command_list:
            if command.op_code in SOUND_OP_CODES:
                archive_id = resolver.resolve(command.op_code, command.parameters)
                if archive_id is not None:
                    cues.append(SoundCue(timing.clock_of_frame(frame.index), archive_id,
                                         f"{command.op_code:02X} {bytes(command.parameters[:1]).hex()}"))
    return cues


class SoundBank:
    """audio.fmt / audio.dat: decoded samples (cached) and the players that play them."""

    def __init__(self):
        self.julia = None
        self._samples = {}          # archive id -> (samples, rate)
        self._files = {}            # (archive id, start unit) -> temp wav path
        self._effects = []          # the QSoundEffect pool
        self._folder = None

    def load(self, fmt_path):
        from Julia.juliamanager import JuliaManager
        julia = JuliaManager()
        julia.load(fmt_path)
        self.julia = julia
        self._samples = {}
        self._files = {}

    @property
    def loaded(self):
        return self.julia is not None

    def samples(self, archive_id):
        """(16-bit samples, rate) of an entry, or ([], 0)."""
        if archive_id not in self._samples:
            result = ([], 0)
            try:
                sound = self.julia.sounds[archive_id]
                raw = self.julia.get_raw(archive_id)
                if sound.is_adpcm:
                    result = (msadpcm_decode(raw, sound.channels, sound.wave_format[4], sound.extra), sound.sample_rate)
                elif sound.bits_per_sample == 16:
                    values = struct.unpack(f"<{len(raw) // 2}h", raw[:len(raw) // 2 * 2])
                    result = (list(values[::max(1, sound.channels)]), sound.sample_rate)
            except Exception:   # noqa: BLE001 - a sound the archive cannot serve: silent
                result = ([], 0)
            self._samples[archive_id] = result
        return self._samples[archive_id]

    def envelope(self, archive_id):
        samples, rate = self.samples(archive_id)
        return envelope(samples, rate) if rate else []

    def duration_units(self, archive_id):
        samples, rate = self.samples(archive_id)
        return len(samples) * GAME_CLOCK_HZ // rate if rate else 0

    def play(self, archive_id, from_unit=0):
        """Play an entry from `from_unit` (1/60 s) into it. False without multimedia or sound."""
        samples, rate = self.samples(archive_id)
        if not rate or from_unit * rate // GAME_CLOCK_HZ >= len(samples):
            return False
        try:
            from PyQt6.QtCore import QUrl
            from PyQt6.QtMultimedia import QSoundEffect
        except ImportError:
            return False
        key = (archive_id, int(from_unit))
        if key not in self._files:
            if self._folder is None:
                self._folder = tempfile.mkdtemp(prefix="gunblade_sound_")
            path = os.path.join(self._folder, f"{archive_id}_{int(from_unit)}.wav")
            with open(path, "wb") as file:
                file.write(pcm_wav(samples[from_unit * rate // GAME_CLOCK_HZ:], rate))
            self._files[key] = path
        effect = QSoundEffect()
        effect.setSource(QUrl.fromLocalFile(self._files[key]))
        effect.setVolume(1.0)
        effect.play()
        self._effects = [one for one in self._effects if one.isPlaying()] + [effect]
        return True

    def stop(self):
        for effect in self._effects:
            effect.stop()
        self._effects = []
