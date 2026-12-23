"""The game render: the recorder's arguments for the tool's battle, the effect's texture name, one recording
per battle, and a real recording of Renzokuken 160 when the recorder and the game files are here."""
import pathlib

import pytest

from Common.gamerender import effect_texture_name, recorder_args, spec_key, yaw_word

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXE = ROOT / "extracted_files" / "FF8_EN.exe"
BATTLE = ROOT / "extracted_files" / "battle"
MAGIC = ROOT / "extracted_files" / "magic"
JSON = ROOT / "FF8GameData" / "Resources" / "json"


def _spec(tmp_path, data=b"set"):
    texture = tmp_path / "tex.tim"
    texture.write_bytes(b"tim")
    return dict(effect_id=160, exe=str(tmp_path / "FF8_EN.exe"), effect_files={"tex.tim": str(texture)},
                shared_textures=None, slots={0: ("d0c000.dat", "d0w003.dat"), 3: ("c0m028.dat", None)},
                positions={0: (0, 0, 1800), 3: (-800, 0, -700)}, yaws={0: 0.3, 3: 3.14159}, caster=0, target=3,
                anim_set=(0xEA1BA0, data))


def test_recorder_arguments(tmp_path):
    args, output = recorder_args(_spec(tmp_path), str(tmp_path / "stage"))
    assert args[0] == "160" and output.endswith("recording.txt")
    assert any(arg.startswith("weapon0=") and arg.endswith("d0w003.dat") for arg in args)
    assert "caster=0" in args and "target=3" in args and "sequences=1" in args and "gamecamera=1" in args
    assert "pos3=-800,0,-700" in args and "yaw3=2048" in args
    animset = next(arg for arg in args if arg.startswith("animset="))
    assert animset.startswith("animset=0xEA1BA0:") and pathlib.Path(animset.split(":", 1)[1]).read_bytes() == b"set"
    assert (tmp_path / "stage" / "effect" / "tex.tim").read_bytes() == b"tim"
    assert yaw_word(3.14159) == 2048 and yaw_word(-1.5707963) == 3072


def test_one_recording_per_battle(tmp_path):
    spec = _spec(tmp_path)
    assert spec_key(spec) == spec_key(dict(spec))
    assert spec_key(spec) != spec_key(dict(spec, anim_set=(0xEA1BA0, b"edited set")))   # an edit: recorded again
    assert spec_key(spec) != spec_key(dict(spec, target=4))


@pytest.mark.skipif(not EXE.exists(), reason="extracted_files/FF8_EN.exe is missing")
def test_the_effect_texture_name_is_read_in_the_exe():
    assert effect_texture_name(str(EXE), 160, str(JSON)) == "mag140-158-159-258-331-332.tim"


@pytest.mark.skipif(not (EXE.exists() and (MAGIC / "mag140-158-159-258-331-332.tim").exists()
                         and (BATTLE / "c0m028.dat").exists()), reason="the game files are missing")
def test_renzokuken_160_is_recorded(tmp_path):
    from Fujin.recorderbuild import RECORDER
    if not RECORDER.is_file():
        pytest.skip("the effect recorder is not built")
    import subprocess
    from FF8GameData.psxgpu.fxdump import load_recording
    spec = dict(effect_id=160, exe=str(EXE), effect_files={"mag140-158-159-258-331-332.tim":
                                                          str(MAGIC / "mag140-158-159-258-331-332.tim")},
                shared_textures=str(BATTLE / "a8def.tim"), slots={0: (str(BATTLE / "d0c000.dat"), str(BATTLE / "d0w000.dat")),
                                                                  3: (str(BATTLE / "c0m028.dat"), None)},
                positions={0: (0, 0, 1800), 3: (-800, 0, -700)}, yaws={0: 0., 3: 3.14159}, caster=0, target=3,
                anim_set=None)
    args, output = recorder_args(spec, str(tmp_path))
    subprocess.run([str(RECORDER), *args], cwd=str(RECORDER.parent), capture_output=True, timeout=120)
    recording = load_recording(output, 160)
    assert len(recording.ticks) == 58                       # the set's 57 frames, from the effect's tick 1
    assert recording.ticks[1].sounds                         # its sound on tick 1, with the sequence's start
