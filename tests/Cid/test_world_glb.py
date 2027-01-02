"""The 3D world map: wmx.obj to .glb and back (FF8GameData/world, Cid/worldglbmanager, the Cid window
and the `cid` command line).

The synthetic tests run everywhere: a small invented wmx.obj, and a .glb rewritten the way Blender
does it (faces in another order, triangles started from another corner). The ff8data ones check the
original files: what is not edited must come back byte for byte.
"""
import random
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from Cid.worldglbmanager import WorldGlbManager
from Cli.cid import CidCliTool
from FF8GameData.gamedata import GameData
from FF8GameData.gltf.glbbuilder import GlbBuilder, read_accessor_array, read_glb, write_glb
from FF8GameData.tim.timfile import PalettedTim
from FF8GameData.world.wmxfile import Block, WmxError, WmxFile, block_map_xy
from FF8GameData.world.worldexport import export_world_glb
from FF8GameData.world.worldimport import WorldImportError, import_world_glb
from FF8GameData.world.worldmesh import Material, face_id

ROOT = Path(__file__).resolve().parents[2]
WORLD = ROOT / "extracted_files" / "world" / "dat"
WORLD_FILES = [f"extracted_files/world/dat/{name}" for name in ("wmx.obj", "wmsetus.obj", "texl.obj")]


# ---- an invented world ---------------------------------------------------------------------------
def _block():
    """A flat square in four triangles around a middle vertex, plus a wall with two sides."""
    vertices = [(0, 0, 0), (2048, 0, 0), (2048, 0, -2048), (0, 0, -2048), (1024, 0, -1024), (1024, -300, -512),
                (1024, 0, -512)]
    triangles = [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4), (4, 5, 6), (6, 5, 4)]
    polygons = [(*triangle, 0, 0, 0, 10, 20, 30, 40, 50 + index, 60, 0xD2, index, 0x80, 0xB0 + index)
                for index, triangle in enumerate(triangles)]
    return Block(np.array(polygons, np.uint8), np.array([(*v, 0) for v in vertices], np.int16),
                 np.array([(0, -4096, 0, 0)], np.int16))


@pytest.fixture(scope="module")
def world():
    """(WmxFile, wmset bytes, texl bytes)"""
    blocks = [_block().to_bytes()] * 16
    offsets = [68 + index * len(blocks[0]) for index in range(16)]
    segment = (struct.pack("<17I", 5, *offsets) + b"".join(blocks)).ljust(0x9000, b"\0")

    def archive(tims):
        offset, table = 4 * (len(tims) + 1), []
        for tim in tims:
            table.append(offset)
            offset += len(tim)
        return struct.pack(f"<{len(table) + 1}I", *table, 0) + b"".join(tims)

    land = PalettedTim(0, 0, 224, [[0, 31] + [0] * 14] * 32, 0, 256, 256, 128, bytes([1]) * 32768).to_bytes()
    small = PalettedTim(1, 0, 0, [[0, 0x7C00] + [0] * 254], 768, 384, 64, 64, bytes([1]) * 4096).to_bytes()
    sections = {37: archive([land] * 16 + [small] * 8), 38: archive([small])}
    wmset = bytearray(192)
    for index in range(48):
        struct.pack_into("<I", wmset, index * 4, len(wmset))
        wmset += sections.get(index, bytes(4))
    page = PalettedTim(1, 0, 0, [[0, 0x1F] + [0] * 254] * 16, 0, 0, 256, 256, bytes([1]) * 65536).to_bytes()
    return WmxFile(segment * 768), bytes(wmset), page.ljust(0x12800, b"\0") * 20


class Face:
    def __init__(self, name, material, points, uvs, numbers):
        self.name, self.material = name, material
        self.points, self.uvs, self.numbers = points, uvs, numbers   # three corners each

    @property
    def id(self):
        return round(self.numbers[0][0])

    def copy(self):
        return Face(self.name, self.material, *(array.copy() for array in (self.points, self.uvs, self.numbers)))


def _rewrite(source, output, edit=lambda faces: None, with_numbers=True):
    """Pass the faces of a .glb to edit(), then write them shuffled and with their corners turned."""
    gltf, binary = read_glb(source)
    faces = []
    for node in gltf["nodes"]:
        for primitive in gltf["meshes"][node["mesh"]]["primitives"]:
            points, uvs, numbers = (
                read_accessor_array(gltf, binary, primitive["attributes"][name]).astype(float).reshape(-1, 3, size)
                for name, size in (("POSITION", 3), ("TEXCOORD_0", 2), ("TEXCOORD_1", 2)))
            material = gltf["materials"][primitive["material"]]["name"]
            faces += [Face(node["name"], material, *corners)
                      for corners in zip(points + node["translation"], uvs, numbers)]
    edit(faces)
    shuffled = random.Random(8)
    shuffled.shuffle(faces)
    builder, meshes, nodes = GlbBuilder(), [], []
    materials = sorted({face.material for face in faces})
    for name in sorted({face.name for face in faces}):
        primitives = []
        for number, material in enumerate(materials):
            chosen = [(face, shuffled.randrange(3)) for face in faces if (face.name, face.material) == (name, material)]
            if not chosen:
                continue

            def accessor(attribute, kind):
                return builder.add_array_accessor(
                    np.concatenate([np.roll(getattr(face, attribute), turn, axis=0) for face, turn in chosen]), kind)
            attributes = {"POSITION": accessor("points", "VEC3"), "TEXCOORD_0": accessor("uvs", "VEC2")}
            if with_numbers:
                attributes["TEXCOORD_1"] = accessor("numbers", "VEC2")
            primitives.append({"attributes": attributes, "material": number})
        nodes.append({"name": name, "mesh": len(meshes)})
        meshes.append({"primitives": primitives})
    write_glb(output, {"nodes": nodes, "meshes": meshes, "materials": [{"name": name} for name in materials],
                       "bufferViews": builder.buffer_views, "accessors": builder.accessors}, builder.binary_data)


@pytest.fixture
def edited(world, tmp_path):
    """edited(edit, segments=..., with_numbers=...): the ImportResult of an edited export."""
    wmx, wmset, texl = world

    def run(edit=lambda faces: None, segments=(0,), **options):
        export_world_glb(wmx, wmset, texl, segments, tmp_path / "world.glb")
        _rewrite(tmp_path / "world.glb", tmp_path / "edited.glb", edit, **options)
        return import_world_glb(wmx, tmp_path / "edited.glb")
    return run


def _of(faces, block, *polygons, segment=0):
    return [face for polygon in polygons for face in faces if face.id == face_id(segment, block, polygon)]


def _move(faces, point, offset):
    """Move every corner at that position, as a merged vertex in Blender."""
    for face in faces:
        face.points[np.abs(face.points - point).max(axis=1) < 1e-6] += offset


def test_an_export_nobody_edited_comes_back_identical_whatever_the_order_of_its_faces(world, edited):
    result = edited(segments=(0, 1, 40))
    assert result.wmx.data == world[0].data
    assert not result.changes and not result.warnings


def test_moving_a_vertex_changes_its_block_only(world, edited):
    wmx = world[0]
    # The middle vertex of block 5 (glTF: x, up, y down the map)
    result = edited(lambda faces: _move(faces, (1.5, 0, 1.5), (.125, .25, 0)))
    assert [(change.segment, change.block, change.edited) for change in result.changes] == [(0, 5, [0, 1, 2, 3, 4, 5])]
    for block in range(16):
        same = result.wmx.block(0, block).to_bytes() == wmx.block(0, block).to_bytes()
        assert same == (block != 5)
    assert result.wmx.data[0x9000:] == wmx.data[0x9000:]
    before, after = wmx.block(0, 5), result.wmx.block(0, 5)
    assert (after.polygons[:, :3] == before.polygons[:, :3]).all()     # same vertices, same corners
    assert (after.polygons[:, 6:] == before.polygons[:, 6:]).all()     # UVs, texture, ground type, flags
    assert after.vertices[4].tolist() == [1280, -512, -1024, 0]
    assert np.delete(after.vertices, 4, 0).tolist() == np.delete(before.vertices, 4, 0).tolist()
    # The vertex got a normal of its own, pointing up; the others still have theirs.
    assert after.normals[0].tolist() == [0, -4096, 0, 0] and len(after.normals) == 2
    x, height, _y, _padding = after.normals[1].tolist()
    assert height < -3000 and x != 0
    assert set(after.polygons[:, 3].tolist()) == {0, 1}


def test_a_new_face_goes_last_and_inherits_from_the_face_it_was_copied_from(world, edited):
    def duplicate(faces):
        copy = _of(faces, 3, 1)[0].copy()
        copy.points[:, 1] += .1
        faces.append(copy)
    result = edited(duplicate)
    before, after = world[0].block(0, 3), result.wmx.block(0, 3)
    assert len(after.polygons) == 7 and (after.polygons[:6] == before.polygons).all()
    assert after.polygons[6, 6:].tolist() == before.polygons[1, 6:].tolist()
    assert result.changes[0].added == 1 and not result.changes[0].renumbered
    assert not result.warnings


def test_deleting_a_face_warns_about_the_indexes_and_a_new_one_takes_its_place(world, edited):
    result = edited(lambda faces: faces.remove(_of(faces, 2, 1)[0]))
    change = result.changes[0]
    assert change.removed == [1] and change.renumbered == {2: 1, 3: 2, 4: 3, 5: 4}
    assert "segment 0, block 2: polygon(s) 1 removed, 4 others have a new index" in result.warnings[0]
    assert result.wmx.block(0, 2).polygons[:, 13].tolist() == [0, 2, 3, 4, 5]

    def replace(faces):
        copy = _of(faces, 2, 0)[0].copy()
        copy.points[:, 1] += .1
        faces.append(copy)
        faces.remove(_of(faces, 2, 1)[0])
    result = edited(replace)
    assert result.changes[0].removed == [1] and not result.changes[0].renumbered
    assert result.wmx.block(0, 2).polygons[:, 13].tolist() == [0, 0, 2, 3, 4, 5]


def test_a_face_blender_cannot_hold_twice_is_not_taken_for_deleted(world, edited):
    """Polygons 4 and 5 are the two sides of one wall: Blender keeps one once vertices are merged."""
    assert edited(lambda faces: faces.remove(_of(faces, 7, 5)[0])).wmx.data == world[0].data

    def drop_and_move(faces):
        faces.remove(_of(faces, 7, 5)[0])
        _move(faces, (3.5, 300 / 2048, 1.25), (0, 100 / 2048, 0))
    result = edited(drop_and_move)
    assert result.changes[0].edited == [4, 5] and not result.changes[0].removed
    assert result.wmx.block(0, 7).vertices[5].tolist() == [1024, -400, -512, 0]

    def delete_both(faces):
        for face in _of(faces, 7, 4, 5):
            faces.remove(face)
    assert edited(delete_both).changes[0].removed == [4, 5]


def test_faces_without_number_are_recognised_by_their_shape(world, edited):
    result = edited(with_numbers=False)
    assert result.wmx.data == world[0].data
    assert "96 recognised by their shape, 0 taken as new" in result.warnings[0]


def test_the_material_sets_the_texture_and_its_name_can_set_the_ground(edited):
    def paint(faces):
        _of(faces, 0, 0)[0].material = "wmx_p03_07.001"
        _of(faces, 0, 1)[0].material = "wmx_road_12"
        _of(faces, 0, 2)[0].material = "wmx_p13_02 ground28 flags00A1"
    polygons = edited(paint).wmx.block(0, 0).polygons
    assert polygons[0, 12:].tolist() == [0x37, 0, 0x80, 0xB0]
    assert polygons[1, 12:].tolist() == [12, 1, 0xE0, 0xB1]
    assert polygons[2, 12:].tolist() == [0xD2, 28, 0x00, 0xA1]
    assert Material.from_name("Material.001") is None and Material.from_name("wmx_p16_00") is None


@pytest.mark.parametrize("edit, message", [
    (lambda faces: _move(faces, (1.5, 0, 1.5), (.75, 0, 0)), r"segment 0, block 5: the face at X .* sticks out"),
    (lambda faces: setattr(_of(faces, 4, 0)[0], "material", "Brick"), '1 face.s. use "Brick", which is not a texture'),
    (lambda faces: _of(faces, 4, 0)[0].uvs.__iadd__(1), "segment 0, block 4: the face at X .* has UVs outside"),
    (lambda faces: _move(faces, (.5, 0, .5), (0, 20, 0)), "segment 0, block 0: has a vertex more than 15.99 units"),
    (lambda faces: [faces.remove(face) for face in _of(faces, 9, *range(6))], "segment 0, block 9: has no face left"),
])
def test_what_the_game_cannot_hold_is_refused_with_its_block(edited, edit, message):
    with pytest.raises(WorldImportError, match=message):
        edited(edit)


def _add_copies(faces, block, count, segment=0, heights=1000):
    """Each copy is a little lower than the one before; after `heights` copies, they share vertices again."""
    source = _of(faces, block, 0, segment=segment)[0]
    for index in range(count):
        copy = source.copy()
        copy.points[:, 1] += (index % heights + 1) / 2048
        faces.append(copy)


def test_more_than_255_polygons_in_a_block_are_refused(edited):
    with pytest.raises(WorldImportError) as error:
        edited(lambda faces: _add_copies(faces, 6, 250))
    assert "segment 0, block 6: has 256 polygons, the format allows 255" in str(error.value)


def test_a_block_over_90_vertices_is_refused_since_it_freezes_the_game(edited):
    """7 vertices in the invented block, and 3 more for each copy."""
    assert len(edited(lambda faces: _add_copies(faces, 6, 27)).wmx.block(0, 6).vertices) == 88
    with pytest.raises(WorldImportError, match="segment 0, block 6: has 91 vertices: the game freezes above 90"):
        edited(lambda faces: _add_copies(faces, 6, 28))


@pytest.mark.ff8data("extracted_files/world/dat/wmx.obj")
def test_no_block_of_the_original_map_is_over_90_vertices():
    wmx = WmxFile((WORLD / "wmx.obj").read_bytes())
    assert max(len(wmx.block(segment, block).vertices) for segment in range(835) for block in range(16)) == 90


def test_a_segment_over_its_size_is_refused(edited):
    with pytest.raises(WorldImportError, match=r"segment 0 takes \d+ bytes, \d+ more than its 36864"):
        edited(lambda faces: [_add_copies(faces, block, 120, heights=20) for block in range(16)])


def test_moving_an_edge_vertex_in_one_segment_only_warns_about_the_crack(edited):
    def one_side(faces):
        _move([face for face in faces if face.name.startswith("wmx_segment_000")], (4, 0, 2), (0, .1, 0))
    warnings = "\n".join(edited(one_side, segments=(0, 1)).warnings)
    assert "segment 0, block 7: 1 edge vertices moved without those of segment 1, block 4" in warnings
    both = edited(lambda faces: _move(faces, (4, 0, 2), (0, .1, 0)), segments=(0, 1))
    assert len(both.changes) == 4 and not both.warnings


def test_wmx_refuses_a_block_that_does_not_fit(world):
    data = bytearray(world[0].data)
    struct.pack_into("<I", data, 4, 0x9000)
    with pytest.raises(WmxError, match="segment 0, block 0"):
        WmxFile(data).block(0, 0)
    with pytest.raises(WmxError, match="0x9000"):
        WmxFile(data[:-1])


def test_the_core_runs_without_qt():
    code = ("import sys, Cid.worldglbmanager, FF8GameData.world.worldexport, FF8GameData.world.worldimport;"
            "sys.exit('PyQt6' in sys.modules)")
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT).returncode == 0


# ---- the original files --------------------------------------------------------------------------
def _cli(*arguments):
    tool = CidCliTool()
    return tool.execute(tool.build_parser().parse_args([str(argument) for argument in arguments]))


@pytest.fixture(scope="module")
def game_data():
    return GameData(str(ROOT / "FF8GameData"))


@pytest.mark.ff8data(*WORLD_FILES)
def test_the_selection_by_place_numbers_and_story(game_data):
    manager = WorldGlbManager(game_data, WORLD / "wmx.obj")
    assert manager.select_segments() == list(range(768))
    assert manager.select_segments(numbers="all") == list(range(835))
    assert manager.select_segments(numbers="264, 300-302") == [264, 300, 301, 302]
    assert manager.select_segments(around="deling city", radius=1) == [232, 264]
    assert manager.select_segments(around="76,34", radius=1, story=["balamb-garden"]) == [827, 828]
    assert block_map_xy(834, 0) == (36, 44)
    for wrong in ({"numbers": "835"}, {"numbers": "x"}, {"around": "Midgar"}, {"story": ["moon"]}):
        with pytest.raises(ValueError):
            manager.select_segments(**wrong)


@pytest.mark.ff8data(*WORLD_FILES)
@pytest.mark.parametrize("selection", [
    ("--around", "Deling City"),
    ("--around", "Balamb Garden", "--story", "balamb-garden"),
    (),
], ids=["deling", "story", "whole"])
def test_the_real_map_round_trips_byte_for_byte(tmp_path, selection):
    glb, output = tmp_path / "world.glb", tmp_path / "wmx.obj"
    assert _cli("export-world-glb", "--wmx", WORLD / "wmx.obj", "--output", glb, *selection) == 0
    assert _cli("import-world-glb", "--wmx", WORLD / "wmx.obj", "--glb", glb, "--output", output) == 0
    assert output.read_bytes() == (WORLD / "wmx.obj").read_bytes()


@pytest.mark.ff8data(*WORLD_FILES)
def test_the_textures_are_found_beside_wmset_once_wmx_is_saved_elsewhere(game_data, tmp_path):
    (tmp_path / "wmx.obj").write_bytes((WORLD / "wmx.obj").read_bytes())
    assert WorldGlbManager(game_data, tmp_path / "wmx.obj", WORLD / "wmsetus.obj").texl_path == WORLD / "texl.obj"
    alone = WorldGlbManager(game_data, tmp_path / "wmx.obj")
    assert alone.wmset_path is None and alone.texl_path is None
    with pytest.raises(ValueError, match="wmsetxx.obj is needed"):
        alone.landmarks()


@pytest.mark.ff8data(*WORLD_FILES)
def test_a_draw_point_whose_polygon_moves_is_named(game_data, tmp_path):
    from Cid.worlddrawsection import WorldDrawSection
    section = WorldDrawSection()
    section.load(str(WORLD / "wmsetus.obj"))
    x, y, polygon, _padding = section.records[0]   # draw ID 129
    column, row = x & 0x7F, 2 * y + (x >> 7)
    segment, block = row // 4 * 32 + column // 4, row % 4 * 4 + column % 4
    assert polygon > 0
    manager = WorldGlbManager(game_data, WORLD / "wmx.obj")
    manager.export_glb(tmp_path / "world.glb", [segment])
    _rewrite(tmp_path / "world.glb", tmp_path / "edited.glb",
             lambda faces: faces.remove(_of(faces, block, 0, segment=segment)[0]))
    warnings = manager.import_glb(tmp_path / "edited.glb").warnings
    assert any(warning.startswith("draw point 129: ") and warning.endswith(
        f"is now {polygon - 1}, change its Triangle in Cid") for warning in warnings), warnings


@pytest.mark.ff8data(*WORLD_FILES)
def test_a_refused_import_writes_nothing(tmp_path, capsys):
    glb, output = tmp_path / "world.glb", tmp_path / "wmx.obj"
    assert _cli("export-world-glb", "--wmx", WORLD / "wmx.obj", "--segments", "264", "--output", glb) == 0
    _rewrite(glb, tmp_path / "edited.glb", lambda faces: _add_copies(faces, 6, 250, segment=264))
    assert _cli("import-world-glb", "--wmx", WORLD / "wmx.obj", "--glb", tmp_path / "edited.glb",
                "--output", output) == 1
    assert not output.exists()
    assert "the format allows 255" in capsys.readouterr().err


@pytest.mark.ff8data(*WORLD_FILES)
def test_the_window_and_the_command_line_write_the_same_files(tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox
    from Cid import cidwidget
    app = QApplication.instance() or QApplication([])
    widget = cidwidget.CidWidget(str(ROOT / "Resources"), str(ROOT / "FF8GameData"))
    assert not widget._glb_export_button.isEnabled() and not widget._glb_import_button.isEnabled()
    widget.wmset_binding.open_path(str(WORLD / "wmsetus.obj"))   # opens the wmx.obj beside it
    assert widget._glb_export_button.isEnabled() and widget._glb_import_button.isEnabled()

    def accept(dialog):
        assert "Deling City" in [dialog.place_combo.itemText(i) for i in range(dialog.place_combo.count())]
        dialog.place_combo.setCurrentText("Balamb Garden")
        dialog.radius_spin.setValue(2)
        dialog.story_checks["balamb-garden"].setChecked(True)
        return True

    class ManagerWithoutTexl(WorldGlbManager):
        def __init__(self, *args):
            super().__init__(*args)
            self.texl_path = None   # the window then asks for it
    messages = []
    monkeypatch.setattr(cidwidget, "WorldGlbManager", ManagerWithoutTexl)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *args: (str(WORLD / "texl.obj"), "")))
    monkeypatch.setattr(cidwidget.WorldGlbExportDialog, "exec", accept)
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *args: messages.append(args[2])))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *args: (str(tmp_path / "gui.glb"), "")))
    widget._glb_export_button.click()
    assert _cli("export-world-glb", "--wmx", WORLD / "wmx.obj", "--around", "Balamb Garden", "--radius", "2",
                "--story", "balamb-garden", "--output", tmp_path / "cli.glb") == 0
    assert (tmp_path / "gui.glb").read_bytes() == (tmp_path / "cli.glb").read_bytes()
    assert "2 of them for the story" in messages[0]

    def raise_a_vertex(faces):
        inside = next(point for face in faces if face.name.startswith("wmx_segment_827") for point in face.points
                      if all(abs(value - round(value)) > .01 for value in (point[0], point[2])))
        _move(faces, inside.copy(), (0, .05, 0))
    _rewrite(tmp_path / "gui.glb", tmp_path / "edited.glb", raise_a_vertex)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", staticmethod(lambda *args: (str(tmp_path / "edited.glb"), "")))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *args: (str(tmp_path / "gui.obj"), "")))
    monkeypatch.setattr(QMessageBox, "question",
                        staticmethod(lambda *args: messages.append(args[2]) or QMessageBox.StandardButton.Save))
    widget._glb_import_button.click()
    assert _cli("import-world-glb", "--wmx", WORLD / "wmx.obj", "--glb", tmp_path / "edited.glb",
                "--output", tmp_path / "cli.obj") == 0
    saved = (tmp_path / "gui.obj").read_bytes()
    assert saved == (tmp_path / "cli.obj").read_bytes()
    original = (WORLD / "wmx.obj").read_bytes()
    assert saved != original
    assert saved[:827 * 0x9000] == original[:827 * 0x9000] and saved[828 * 0x9000:] == original[828 * 0x9000:]
    assert messages[-1].startswith("1 block(s) changed") and "segment 827" in messages[-1]
    assert widget.wmx_binding.current_path == str(tmp_path / "gui.obj")   # the map shows the saved file
    widget.wmx_binding.registry.close_file("wmx.obj")
    assert not widget._glb_export_button.isEnabled()
    widget.close()
    app.processEvents()
