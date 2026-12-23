"""The action's sounds: MS-ADPCM decoded from audio.dat, the effect sound of each Renzokuken, the cues."""
import pathlib
import struct

import pytest

from Gunblade.gunbladesound import VANILLA_EFFECT_SOUND, effect_sound_id, envelope, msadpcm_decode, pcm_wav

ROOT = pathlib.Path(__file__).resolve().parents[2]
AUDIO = ROOT / "extracted_files" / "Sound" / "audio.fmt"
EXE = ROOT / "extracted_files" / "FF8_EN.exe"


def test_msadpcm_block_header_and_nibbles():
    # one mono block: predictor 0 (coefs 256, 0), delta 16, sample1 100, sample2 50, then nibbles 0x10
    extra = struct.pack("<HH", 4, 1) + struct.pack("<hh", 256, 0)
    block = bytes([0]) + struct.pack("<hhh", 16, 100, 50) + bytes([0x10])
    samples = msadpcm_decode(block, 1, len(block), extra)
    assert samples[:2] == [50, 100]
    assert samples[2] == 100 + 1 * 16           # nibble 1: predictor (s1 * 256 >> 8) + 1 * delta
    assert samples[3] == samples[2]             # nibble 0: the prediction itself


def test_envelope_and_wav():
    assert envelope([0, 32767, 0, -16384], 4, per_second=2) == [32767 / 32768, 16384 / 32768]
    wav = pcm_wav([0, 1, -1], 44100)
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE" and len(wav) == 44 + 6


@pytest.mark.skipif(not EXE.exists(), reason="extracted_files/FF8_EN.exe is missing")
def test_effect_sounds_read_in_the_exe_are_vanilla():
    folder = ROOT / "FF8GameData" / "Resources" / "json"
    for effect_id, archive_id in VANILLA_EFFECT_SOUND.items():
        assert effect_sound_id(effect_id, str(EXE), str(folder)) == archive_id
    assert effect_sound_id(160) == 989                         # no exe: vanilla's


@pytest.mark.skipif(not AUDIO.exists(), reason="extracted_files/Sound/audio.fmt is missing")
def test_the_renzokuken_sound_decodes():
    from Gunblade.gunbladesound import SoundBank
    bank = SoundBank()
    bank.load(str(AUDIO))
    samples, rate = bank.samples(989)
    assert rate == 44100 and len(samples) > 150000
    assert bank.duration_units(989) == len(samples) * 60 // 44100
    assert max(bank.envelope(989)) > 0.9
