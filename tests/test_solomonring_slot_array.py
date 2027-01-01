"""SolomonRing > Slot Array: Selphie's Slot set ids by row and column, the vanilla 12 columns or Cronos's 18."""
import csv
import json
import pathlib
import struct

import pytest
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication

from Cli.common import DEFAULT_DELIMITER, read_csv, write_csv
from Cli.solomon_ring import SolomonRingCliTool, _KernelFile
from SolomonRing.slot_array_panel import (CRISIS_LEVELS, CRONOS_COLUMNS, MAX_LEVEL, PACKED_WITHOUT_BOX, ROW_WEIGHTS,
                                          UNPACKED_WITH_BOX, VANILLA_COLUMNS, levels_of_column)
from SolomonRing.solomonringwidget import SolomonRingWidget

PROJECT_ROOT = pathlib.Path(__file__).parent.parent
KERNEL = PROJECT_ROOT / "extracted_files" / "main" / "kernel.bin"
SECTION = 27
ROWS = [[(row * 5 + column) % 15 + 1 for column in range(CRONOS_COLUMNS)] for row in range(5)]      # any sets
PACKED = b"".join(bytes(row[i] << 4 | row[i + 1] for i in range(0, CRONOS_COLUMNS, 2)) + bytes(3) for row in ROWS)


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


def _array(path):
    kernel = pathlib.Path(path).read_bytes()
    start = struct.unpack_from("<I", kernel, 4 * SECTION)[0]
    return start, kernel


@pytest.fixture
def kernel(tmp_path):
    """The kernel.bin once saved by the editor: a save rewrites the texts of the game's file (a few bytes shorter), and the
    tests below compare whole files."""
    path = tmp_path / "kernel.bin"
    _KernelFile(str(KERNEL)).manager.save_file(str(path))
    return path


@pytest.fixture
def packed_kernel(kernel):
    start, data = _array(kernel)
    kernel.write_bytes(data[:start] + PACKED + data[start + 60:])
    return kernel


@pytest.fixture
def open_widget(qapp):
    opened = []

    def _open(path, cronos):
        widget = SolomonRingWidget(icon_path="Resources", game_data_folder=str(PROJECT_ROOT / "FF8GameData"))
        opened.append(widget)
        widget._set_cronos(cronos)
        widget.load_file(str(path))
        return widget, widget._section_tabs[SECTION]._slot_panel
    yield _open
    for widget in opened:
        widget.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


def test_the_levels_are_those_of_the_formula():
    for crisis in CRISIS_LEVELS:
        for column in range(CRONOS_COLUMNS):
            reached = [level for level in range(1, MAX_LEVEL + 1) if column in {part + level // 10 + crisis - 1 for part in range(5)}]
            assert levels_of_column(column, crisis) == ((reached[0], reached[-1]) if reached else None)
    assert 4 + MAX_LEVEL // 10 + CRISIS_LEVELS[-1] - 1 == CRONOS_COLUMNS - 1
    assert sum(ROW_WEIGHTS) == 256


def test_the_cronos_fields_are_the_halves_of_each_row():
    fields = json.loads((PROJECT_ROOT / "FF8GameData/Resources/json/kernel_section_fields.json").read_text(encoding="utf-8"))
    cells = [f for f in fields[str(SECTION)]["fields"] if f.get("cronos_only")]
    assert [(f["offset"], f["mask"], f["shift"]) for f in cells] == [
        (12 * row + column // 2, 0x0F if column % 2 else 0xF0, 0 if column % 2 else 4) for row in range(5) for column in range(18)]


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_without_the_cronos_box_each_list_is_a_byte(open_widget, kernel):
    widget, panel = open_widget(kernel, False)
    start, before = _array(kernel)
    combos = panel.vanilla.combos
    assert [combo.currentData() for combo in combos] == list(before[start:start + 60])
    assert not panel.vanilla.isHidden() and panel.cronos.isHidden() and not panel.warning.text()
    at = VANILLA_COLUMNS * 3 + 7
    new = (combos[at].currentData() + 1) % 16
    combos[at].setCurrentIndex(combos[at].findData(new))
    widget._save_kernel()
    after = _array(kernel)[1]
    assert [i - start for i in range(len(before)) if after[i] != before[i]] == [at] and after[start + at] == new


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
def test_with_the_cronos_box_each_list_is_half_a_byte(open_widget, packed_kernel):
    widget, panel = open_widget(packed_kernel, True)
    combos = panel.cronos.combos
    assert [combo.currentData() for combo in combos] == [value for row in ROWS for value in row]
    assert panel.vanilla.isHidden() and not panel.cronos.isHidden() and not panel.warning.text()
    start, before = _array(packed_kernel)
    for column, byte in ((16, 0xA0 | ROWS[2][17]), (17, 0xAA)):                   # an even column, then the odd one beside it
        combo = combos[CRONOS_COLUMNS * 2 + column]
        combo.setCurrentIndex(combo.findData(10))
        widget._save_kernel()
        after = _array(packed_kernel)[1]
        assert after == before[:start + 32] + bytes((byte,)) + before[start + 33:]


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
@pytest.mark.parametrize("packed", [False, True])
def test_the_wrong_box_warns_and_changes_no_byte(open_widget, request, packed):
    path = request.getfixturevalue("packed_kernel" if packed else "kernel")
    before = path.read_bytes()
    widget, panel = open_widget(path, not packed)
    assert panel.warning.text() == (PACKED_WITHOUT_BOX if packed else UNPACKED_WITH_BOX)
    for cronos in (packed, not packed, packed):
        widget._set_cronos(cronos)
        assert bool(panel.warning.text()) == (cronos != packed)
        widget._save_kernel()
        assert path.read_bytes() == before


@pytest.mark.ff8data("extracted_files/main/kernel.bin")
@pytest.mark.parametrize("name, value, byte", [("slot_r1_c4", 9, 0x90), ("slot_12", 0x77, 0x77)])
def test_csv_import_writes_the_field_that_was_edited(packed_kernel, tmp_path, name, value, byte):
    """The same byte is in the CSV as a vanilla cell and as two Cronos ones: the ones left alone must not undo the edit."""
    table, out = tmp_path / "slot.csv", tmp_path / "out.bin"
    tool = SolomonRingCliTool()
    run = lambda *args: tool.execute(tool.build_parser().parse_args([str(a) for a in args]))
    assert run("export-csv", "-i", packed_kernel, "-s", SECTION, "-o", table) == 0
    with open(table, encoding="utf-8-sig", newline="") as file:
        header = next(csv.reader(file, delimiter=DEFAULT_DELIMITER))
    row = list(next(iter(read_csv(str(table)))))
    row[header.index(name)] = value
    write_csv(str(table), header, [row])
    assert run("import-csv", "-i", packed_kernel, "-s", SECTION, "-c", table, "-o", out) == 0
    start, before = _array(packed_kernel)
    after = out.read_bytes()
    at = {"slot_r1_c4": 14, "slot_12": 12}[name]
    expected = byte | ROWS[1][5] if name == "slot_r1_c4" else byte
    assert after == before[:start + at] + bytes((expected,)) + before[start + at + 1:]
