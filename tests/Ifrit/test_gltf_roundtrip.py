"""
End-to-end glTF round-trip for the Ifrit3D export/import subtool:
    load monster .dat  ->  export .glb  ->  import the .glb back  ->  check the
    rebuilt mesh is valid and stable across a second export, and that saving the
    result back to disk rewrites the geometry section and nothing else.

This needs a real monster .dat (copyright, gitignored under extracted_files/),
so the whole module skips when that file is not present — matching the project's
"no committed game data" convention (see the top-level conftest.py).
"""
import pathlib
import sys
from collections import Counter

import pytest
from PyQt6.QtWidgets import QApplication

from FF8GameData.gamedata import GameData
from FF8GameData.dat.monsteranalyser import MonsterAnalyser
from Ifrit.IfritAI.AICompiler.AIDecompiler import AIDecompiler
from Ifrit.Ifrit3D.gltfexporter import GltfExporter
from Ifrit.Ifrit3D.gltfimporter import GltfImporter

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent
BATTLE_DIR = PROJECT_ROOT / "extracted_files" / "battle"
DAT_FILE = BATTLE_DIR / "c0m003.dat"

HEADER_SECTION = MonsterAnalyser.DAT_FILE_SECTION_LIST.index("header")
GEOMETRY_SECTION = MonsterAnalyser.DAT_FILE_SECTION_LIST.index("model_geometry")

# A spread of monsters rather than c0m003 alone: different bone counts, object
# counts and primitive mixes exercise different paths through the importer.
ROUNDTRIP_IDS = ["001", "002", "003", "010", "020"]

pytestmark = pytest.mark.skipif(
    not DAT_FILE.exists(),
    reason="monster .dat not available (copyright, not committed): "
           "extracted_files/battle/c0m003.dat")


class _Holder:
    """Minimal stand-in for IfritManager so GltfExporter can read the model (the CLI's
    own). The exporter decodes the textures itself from the model's texture section
    (Qt-free), so no texture list is needed."""

    def __init__(self, enemy):
        self.enemy = enemy


def _load(dat_path, game_data, decompiler):
    monster = MonsterAnalyser(game_data)
    monster.load_file_data(str(dat_path), game_data)
    monster.analyse_loaded_data(game_data, decompiler)
    return monster


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture(scope="module")
def game_data():
    gd = GameData(str(PROJECT_ROOT / "FF8GameData"))
    gd.load_all()
    return gd


@pytest.fixture(scope="module")
def decompiler(game_data):
    return AIDecompiler(game_data, [], None)


@pytest.fixture(scope="module")
def enemy(game_data, decompiler):
    return _load(DAT_FILE, game_data, decompiler)


def test_export_creates_glb(qapp, enemy, tmp_path):
    glb = tmp_path / "model.glb"
    GltfExporter(_Holder(enemy)).export(str(glb))
    assert glb.exists()
    assert glb.read_bytes()[:4] == b"glTF"


def test_import_rebuilds_nonempty_geometry(qapp, enemy, tmp_path):
    glb = tmp_path / "model.glb"
    GltfExporter(_Holder(enemy)).export(str(glb))

    importer = GltfImporter()
    geometry = importer.import_geometry(str(glb), original_end=enemy.geometry_data.end)

    assert geometry.nb_object == 1
    assert importer.stats["vertices"] > 0
    assert importer.stats["triangles"] > 0
    # geometry must re-serialize to bytes without error
    assert isinstance(geometry.get_byte(), (bytes, bytearray))


def test_roundtrip_is_stable_on_second_pass(qapp, enemy, tmp_path):
    """Export -> import -> re-export -> import should converge to the same
    vertex/triangle counts (the lossy quad->tri split happens only once)."""
    exporter = GltfExporter(_Holder(enemy))
    glb1 = tmp_path / "pass1.glb"
    exporter.export(str(glb1))
    first = GltfImporter()
    geo1 = first.import_geometry(str(glb1), original_end=enemy.geometry_data.end)

    # Feed the rebuilt geometry back into the model and export again.
    enemy.geometry_data = geo1
    if len(enemy.section_raw_data) > 2:
        enemy.section_raw_data[2] = geo1.get_byte()

    glb2 = tmp_path / "pass2.glb"
    GltfExporter(_Holder(enemy)).export(str(glb2))
    second = GltfImporter()
    second.import_geometry(str(glb2), original_end=geo1.end)

    assert second.stats["vertices"] == first.stats["vertices"]
    assert second.stats["triangles"] == first.stats["triangles"]


def _texture_words(geometry):
    """Faces counted per (CLUT, TPage), a quad as the two triangles it is exported as."""
    words = Counter()
    for obj in geometry.object_data:
        for faces, triangles in ((obj.triangles, 1), (obj.quads, 2)):
            for face in faces:
                words[(face.tex_id_1, face.tex_id_2)] += triangles
    return words


@pytest.mark.parametrize("monster_id", ROUNDTRIP_IDS)
def test_section_trailer_covers_the_rebuilt_mesh(qapp, game_data, decompiler, monster_id, tmp_path):
    """The game reserves 8 bytes per vertex of the biggest object, read from the section trailer.
    The import merges the objects (c0m001: 9 objects, 570 vertices, trailer 146): keeping the old
    value would make the game write past this memory."""
    dat = BATTLE_DIR / f"c0m{monster_id}.dat"
    if not dat.exists():
        pytest.skip(f"{dat.name} not available")
    monster = _load(dat, game_data, decompiler)
    original = monster.geometry_data
    biggest = max(sum(len(group.vertices) for group in obj.vertices_data) for obj in original.object_data)
    assert original.end == biggest
    glb = tmp_path / "model.glb"
    GltfExporter(_Holder(monster)).export(str(glb))
    rebuilt = GltfImporter().import_geometry(str(glb), original_end=original.end)
    assert rebuilt.end >= max(sum(len(group.vertices) for group in obj.vertices_data) for obj in rebuilt.object_data)


# c0m121: five textures over the pages 0xAA, 0xAB and 0xAC; c0m089: has see-through faces
@pytest.mark.parametrize("monster_id", ROUNDTRIP_IDS + ["089", "121"])
@pytest.mark.parametrize("zeroed", [False, True], ids=["original", "saved_by_old_import"])
def test_import_keeps_the_clut_and_tpage_of_every_face(qapp, game_data, decompiler, monster_id,
                                                       zeroed, tmp_path):
    """The import used to write TPage 0 on every face: the game then read the texture from the
    wrong VRAM page and drew the model white and striped. Importing into a file that such an
    import already zeroed must repair it."""
    dat_path = BATTLE_DIR / f"c0m{monster_id}.dat"
    if not dat_path.exists():
        pytest.skip(f"monster .dat not available (copyright, not committed): {dat_path.name}")
    monster = _load(dat_path, game_data, decompiler)
    expected = _texture_words(monster.geometry_data)
    glb = tmp_path / "model.glb"
    GltfExporter(_Holder(monster)).export(str(glb))
    if zeroed:
        for obj in monster.geometry_data.object_data:
            for face in (*obj.triangles, *obj.quads):
                face.tex_id_2 = 0

    GltfImporter().import_into_enemy(str(glb), monster)
    saved = tmp_path / "saved.dat"
    monster.write_data_to_file(game_data, str(saved))
    assert _texture_words(_load(saved, game_data, decompiler).geometry_data) == expected


@pytest.mark.parametrize("monster_id", ROUNDTRIP_IDS)
def test_glb_import_touches_only_the_geometry_section(qapp, game_data, decompiler,
                                                      monster_id, tmp_path):
    """The whole round-trip, through a real save: load -> export .glb -> import
    back -> write_data_to_file -> reload and diff the rebuilt file section by
    section.

    Only the mesh is rebuilt from the .glb, so the geometry section is expected
    to change (quads split to triangles, per-corner vertices merged) and the header follows it, since a resized section 2 shifts every
    offset after it. Everything else — skeleton, animations, stats, AI, sounds —
    must come through the save untouched.

    The diff is against a plain no-glb load+save of the same file, not against
    the original bytes: a no-edit save already rewrites the alignment padding at
    the tail of each animation's bit-stream, which is expected and covered by
    test_realfile_monster.py. Using it as the baseline keeps this test about what
    the glTF import itself perturbs.
    """
    dat_path = BATTLE_DIR / f"c0m{monster_id}.dat"
    if not dat_path.exists():
        pytest.skip(f"monster .dat not available (copyright, not committed): {dat_path.name}")

    baseline_path = tmp_path / f"c0m{monster_id}_baseline.dat"
    _load(dat_path, game_data, decompiler).write_data_to_file(game_data, str(baseline_path))

    glb_path = tmp_path / f"c0m{monster_id}.glb"
    rebuilt_path = tmp_path / f"c0m{monster_id}_rebuilt.dat"
    GltfExporter(_Holder(_load(dat_path, game_data, decompiler))).export(str(glb_path))

    # Import into a freshly loaded original so every other section is untouched.
    rebuilt = _load(dat_path, game_data, decompiler)
    stats = GltfImporter().import_into_enemy(str(glb_path), rebuilt)
    assert stats["vertices"] > 0 and stats["triangles"] > 0
    rebuilt.write_data_to_file(game_data, str(rebuilt_path))

    # Reload both files so each is sliced by its own header: a size change in one
    # section must not smear into the ones after it.
    baseline_sections = _load(baseline_path, game_data, decompiler).section_raw_data
    rebuilt_sections = _load(rebuilt_path, game_data, decompiler).section_raw_data
    assert len(rebuilt_sections) == len(baseline_sections)

    changed = [index for index, (before, after)
               in enumerate(zip(baseline_sections, rebuilt_sections))
               if bytes(before) != bytes(after)]
    unexpected = [f"{index} ({MonsterAnalyser.DAT_FILE_SECTION_LIST[index]})"
                  for index in changed if index not in (HEADER_SECTION, GEOMETRY_SECTION)]
    assert not unexpected, f"c0m{monster_id}: sections changed by a mesh-only import: " \
                           f"{', '.join(unexpected)}"


# ----------------------------------------------------------------------
# Textures: the CLI and the GUI export embed the same images, decoded without Qt
# ----------------------------------------------------------------------

# number of TIMs in the file's texture section
TEXTURED_MONSTERS = {"078": 2, "001": 3}


def _glb_images(glb_path):
    """(gltf json, [RGBA numpy array per embedded image])."""
    import io

    import numpy as np
    from PIL import Image

    from FF8GameData.gltf.glbbuilder import bufferview_bytes, read_glb
    gltf, binary = read_glb(str(glb_path))
    images = [np.asarray(Image.open(io.BytesIO(bufferview_bytes(gltf, binary, image["bufferView"])))
                         .convert("RGBA"))
              for image in gltf.get("images", [])]
    return gltf, images


def _cli_export(dat_path, glb_path):
    from Cli.ifrit_model import IfritModelCliTool
    tool = IfritModelCliTool()
    args = tool.build_parser().parse_args(["export-gltf", "--input", str(dat_path), "--output", str(glb_path)])
    assert tool.execute(args) == 0


@pytest.mark.parametrize("monster_id, nb_texture", TEXTURED_MONSTERS.items())
def test_cli_export_embeds_the_textures(monster_id, nb_texture, tmp_path):
    """The CLI .glb carries the model's textures: one PNG image and one texture per TIM, every
    material samples one of them (it used to be a flat material: no QApplication, no texture)."""
    dat_path = BATTLE_DIR / f"c0m{monster_id}.dat"
    if not dat_path.exists():
        pytest.skip(f"monster .dat not available (copyright, not committed): {dat_path.name}")
    glb = tmp_path / f"c0m{monster_id}.glb"
    _cli_export(dat_path, glb)

    gltf, images = _glb_images(glb)
    assert len(gltf["images"]) == nb_texture
    assert all(image["mimeType"] == "image/png" for image in gltf["images"])
    assert len(gltf["textures"]) == nb_texture
    assert gltf["samplers"]
    assert gltf["materials"]
    for material in gltf["materials"]:
        texture = material["pbrMetallicRoughness"]["baseColorTexture"]
        assert 0 <= texture["index"] < nb_texture
        assert material["alphaMode"] in ("MASK", "BLEND")
    # every texture is used by a material
    assert {m["pbrMetallicRoughness"]["baseColorTexture"]["index"] for m in gltf["materials"]} \
        == set(range(nb_texture))
    assert all(image.shape[2] == 4 and image.size for image in images)


def test_cli_export_does_not_load_qt(tmp_path):
    """No QApplication / display for the CLI export: Qt is not even imported."""
    import subprocess
    dat_path = BATTLE_DIR / "c0m078.dat"
    if not dat_path.exists():
        pytest.skip(f"monster .dat not available (copyright, not committed): {dat_path.name}")
    glb = tmp_path / "c0m078.glb"
    code = ("import sys\n"
            "from Cli.ifrit_model import IfritModelCliTool\n"
            "tool = IfritModelCliTool()\n"
            f"args = tool.build_parser().parse_args(['export-gltf', '-i', {str(dat_path)!r}, '-o', {str(glb)!r}])\n"
            "assert tool.execute(args) == 0\n"
            "print('QT_LOADED' if any(m.startswith('PyQt6') for m in sys.modules) else 'QT_FREE')\n")
    result = subprocess.run([sys.executable, "-c", code], cwd=str(PROJECT_ROOT),
                            capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    assert "QT_FREE" in result.stdout
    assert len(_glb_images(glb)[1]) == 2


def _qpixmap_rgba(pixmap):
    import numpy as np
    from PyQt6.QtGui import QImage
    image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    ptr = image.bits()
    ptr.setsize(image.sizeInBytes())
    rows = np.frombuffer(bytes(ptr), dtype=np.uint8).reshape(image.height(), image.bytesPerLine())
    return rows[:, :image.width() * 4].reshape(image.height(), image.width(), 4)


@pytest.mark.parametrize("monster_id", TEXTURED_MONSTERS)
def test_gui_and_cli_exports_are_the_same(qapp, game_data, monster_id, tmp_path):
    """The Ifrit 3D view's export (a loaded IfritManager, Ifrit3DWidget.export_gltf) and the CLI
    write the same file, and its images are exactly what the viewer shows (its QPixmaps, real
    CLUT alpha: the pixels the export embedded before it went Qt-free)."""
    from Ifrit.ifritmanager import IfritManager
    dat_path = BATTLE_DIR / f"c0m{monster_id}.dat"
    if not dat_path.exists():
        pytest.skip(f"monster .dat not available (copyright, not committed): {dat_path.name}")
    manager = IfritManager(game_data=game_data)
    manager.init_from_file(str(dat_path))
    manager._ensure_matrices()          # as export_gltf does
    gui_glb = tmp_path / "gui.glb"
    GltfExporter(manager).export(str(gui_glb))
    cli_glb = tmp_path / "cli.glb"
    _cli_export(dat_path, cli_glb)

    assert gui_glb.read_bytes() == cli_glb.read_bytes()
    viewer = [_qpixmap_rgba(texture.texture_image) for texture in manager.texture_data]
    _gltf, embedded = _glb_images(gui_glb)
    assert len(embedded) == len(viewer) == TEXTURED_MONSTERS[monster_id]
    for shown, written in zip(viewer, embedded):
        assert shown.shape == written.shape
        assert (shown == written).all()
