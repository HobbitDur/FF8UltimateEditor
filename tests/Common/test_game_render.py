"""Common.gamerender: a model staged with the edited sequences, and a real recording of Squall's Attack
alone (the recorder's sequence-only mode, Gunblade's Attack)."""
import pathlib
import shutil

import pytest

from Common.gamerender import TICK_OF_SEQUENCE_ALONE, recorder_args, staged_model
from FF8GameData.dat.actoranimplan import SEQUENCE_SECTION
from FF8GameData.dat.gunbladetrigger import dat_section, read_sequences_in_section

ROOT = pathlib.Path(__file__).resolve().parents[2]
BATTLE = ROOT / "extracted_files" / "battle"
EXE = ROOT / "extracted_files" / "FF8_EN.exe"


def _sequences(path):
    data = pathlib.Path(path).read_bytes()
    count = int.from_bytes(data[:4], "little")
    return read_sequences_in_section(dat_section(data, SEQUENCE_SECTION[count] - 1)), data


@pytest.mark.skipif(not (BATTLE / "c0m028.dat").exists(), reason="extracted_files/battle is missing")
def test_the_model_is_staged_only_when_edited(tmp_path):
    path = tmp_path / "c0m028.dat"
    shutil.copy(BATTLE / "c0m028.dat", path)
    sequences, data = _sequences(path)
    assert staged_model(str(path), sequences) == str(path)              # as on disk: the file itself
    edited = dict(sequences)
    seq_id = next(iter(edited))
    edited[seq_id] = bytes([0xA2])
    staged = staged_model(str(path), edited)
    assert staged != str(path) and pathlib.Path(staged).name == "c0m028.dat"
    new_sequences, _new_data = _sequences(staged)
    assert new_sequences[seq_id].rstrip(b"\0") == b"\xa2"
    assert all(new_sequences[key].rstrip(b"\0") == value.rstrip(b"\0")      # (the last one carries the padding)
               for key, value in sequences.items() if key != seq_id)
    assert path.read_bytes() == data                                    # the opened file is untouched


@pytest.mark.skipif(not EXE.exists() or not (BATTLE / "c0m028.dat").exists(), reason="the game files are missing")
def test_squall_s_attack_is_recorded_alone(tmp_path):
    from Fujin.recorderbuild import RECORDER
    if not RECORDER.is_file():
        pytest.skip("the effect recorder is not built")
    import subprocess
    from FF8GameData.psxgpu.fxdump import load_recording
    spec = dict(effect_id=0, exe=str(EXE), effect_files={}, shared_textures=None,
                slots={0: (str(BATTLE / "d0c000.dat"), str(BATTLE / "d0w000.dat")), 3: (str(BATTLE / "c0m028.dat"), None)},
                positions={0: (0, 0, 1800), 3: (-800, 0, -700)}, yaws={0: 0., 3: 3.14159}, caster=0, target=3,
                anim_set=None, cast_sequence=13, seq_only=True, ticks=46)
    args, output = recorder_args(spec, str(tmp_path))
    run = subprocess.run([str(RECORDER), *args], cwd=str(RECORDER.parent), capture_output=True, timeout=120, text=True)
    if "usage" in run.stdout:
        pytest.skip("this recorder has no seqonly mode yet (rebuild Tools/fxrecorder)")
    recording = load_recording(output)
    assert len(recording.ticks) == 46
    hit = next(tick.index for tick in recording.ticks if tick.results)
    assert hit == 29 + TICK_OF_SEQUENCE_ALONE                            # the Attack's AA: the bake's frame 29
