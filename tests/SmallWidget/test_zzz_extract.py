"""FF8 Remastered's .zzz archives: the reader gets every file back with its path, refuses a damaged
or unsafe table, and the header's Extract .zzz button extracts through its worker thread."""
import os
import struct
import sys

import pytest
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication

import SmallWidget.zzzextractwidget as zzzextract
from FF8GameData.fs import zzzarchive

FILES = {
    "data\\lang-en\\battle.fi": b"\x01\x02\x03\x04" * 3,
    "data\\lang-en\\battle.fs": bytes(range(256)) * 40,
    "credits.avi": b"",
}


def _archive(tmp_path):
    source = tmp_path / "source"
    for name, data in FILES.items():
        path = source.joinpath(*name.split("\\"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    zzz = tmp_path / "main.zzz"
    zzzarchive.write(str(zzz), str(source), list(FILES))
    return zzz


def _raw_archive(path, entries, data=b""):
    """A .zzz written by hand: entries are (name bytes, offset, size)."""
    table = struct.pack("<I", len(entries))
    for name, offset, size in entries:
        table += struct.pack("<I", len(name)) + name + struct.pack("<QI", offset, size)
    path.write_bytes(table + data)
    return path


def test_table_lists_every_file_in_order(tmp_path):
    entries = zzzarchive.read_entries(str(_archive(tmp_path)))
    assert [entry.name for entry in entries] == list(FILES)
    assert [entry.size for entry in entries] == [len(data) for data in FILES.values()]


def test_extract_writes_every_file_under_its_path(tmp_path):
    out = tmp_path / "out"
    seen = []
    count = zzzarchive.extract(str(_archive(tmp_path)), str(out), lambda done, total: seen.append((done, total)))
    assert count == len(FILES)
    for name, data in FILES.items():
        assert out.joinpath(*name.split("\\")).read_bytes() == data
    total = sum(len(data) for data in FILES.values())
    assert seen[0] == (0, total) and seen[-1] == (total, total)


def test_rebuilt_archive_is_byte_identical(tmp_path):
    zzz = _archive(tmp_path)
    out = tmp_path / "out"
    zzzarchive.extract(str(zzz), str(out))
    again = tmp_path / "again.zzz"
    zzzarchive.write(str(again), str(out), [entry.name for entry in zzzarchive.read_entries(str(zzz))])
    assert again.read_bytes() == zzz.read_bytes()


@pytest.mark.parametrize("name", [b"..\\evil.txt", b"data\\..\\..\\evil.txt", b"C:\\evil.txt", b"\\evil.txt"])
def test_names_leaving_the_output_folder_are_refused(tmp_path, name):
    header = 4 + 4 + len(name) + 12
    zzz = _raw_archive(tmp_path / "bad.zzz", [(name, header, 4)], b"evil")
    with pytest.raises(ValueError, match="unsafe"):
        zzzarchive.extract(str(zzz), str(tmp_path / "out"))
    assert not (tmp_path / "evil.txt").exists() and not (tmp_path / "out").exists()


def test_damaged_table_is_refused(tmp_path):
    with pytest.raises(ValueError, match="past the end"):
        zzzarchive.read_entries(str(_raw_archive(tmp_path / "short.zzz", [(b"a.bin", 0, 10_000)])))
    (tmp_path / "cut.zzz").write_bytes(struct.pack("<I", 3) + b"\x05\x00")
    with pytest.raises(ValueError, match="table ends"):
        zzzarchive.read_entries(str(tmp_path / "cut.zzz"))
    (tmp_path / "tiny.zzz").write_bytes(b"\x01")
    with pytest.raises(ValueError, match="too small"):
        zzzarchive.read_entries(str(tmp_path / "tiny.zzz"))


def _run_button(monkeypatch, zzz, dest):
    QApplication.instance() or QApplication(sys.argv)
    results = []
    monkeypatch.setattr(zzzextract.QFileDialog, "getOpenFileName", lambda *a, **k: (str(zzz), ""))
    monkeypatch.setattr(zzzextract.QFileDialog, "getExistingDirectory", lambda *a, **k: str(dest))
    monkeypatch.setattr(zzzextract.QMessageBox, "information", lambda _p, title, text: results.append((title, text)))
    monkeypatch.setattr(zzzextract.QMessageBox, "critical", lambda _p, title, text: results.append((title, text)))
    button = zzzextract.ZzzExtractWidget("Resources")
    button.click()
    worker = button._worker
    if worker is not None:
        loop = QEventLoop()
        worker.finished.connect(loop.quit)
        QTimer.singleShot(10000, loop.quit)
        if not worker.isFinished():
            loop.exec()
        QApplication.processEvents()
    return button, results


def test_button_extracts_the_archive(tmp_path, monkeypatch):
    dest = tmp_path / "out"
    dest.mkdir()
    button, results = _run_button(monkeypatch, _archive(tmp_path), dest)
    assert results and results[0][0] == "Extraction complete" and f"{len(FILES)} files" in results[0][1]
    assert (dest / "data" / "lang-en" / "battle.fs").read_bytes() == FILES["data\\lang-en\\battle.fs"]
    assert button.isEnabled() and button.text() == "Extract .zzz" and button._worker is None


def test_button_reports_a_file_that_is_not_an_archive(tmp_path, monkeypatch):
    not_zzz = tmp_path / "notes.zzz"
    not_zzz.write_bytes(b"\xff\xff\xff\xff hello")
    button, results = _run_button(monkeypatch, not_zzz, tmp_path)
    assert results and results[0][0] == "Extraction failed"
    assert button.isEnabled() and button._worker is None
    assert sorted(os.listdir(tmp_path)) == ["notes.zzz"]
