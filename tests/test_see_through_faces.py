"""Some battle model faces carry a 0xFE00 bit in their TPage word. The engine (ParsePolygons) draws
them semi-transparent, additively: Bite Bug's wings, the Tonberry's lantern, the blade of Lion Heart
(d0w006.dat, 65 of its 165 faces). They were long taken for hidden faces and left out of exports.
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication
_APP = QApplication.instance() or QApplication([])

from FF8GameData.gltf.glbbuilder import read_glb
from Ifrit.ifritmanager import IfritManager
from Ifrit.Ifrit3D.gltfexporter import GltfExporter
from Ifrit.Ifrit3D.gltfimporter import GltfImporter
from Ifrit.Ifrit3D.ifrit3dwidget import Ifrit3DWidget

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BATTLE = os.path.join(REPO, "extracted_files", "battle")
LION_HEART = os.path.join(BATTLE, "d0w006.dat")     # 44 of 68 triangles, 21 of 97 quads
REVOLVER = os.path.join(BATTLE, "d0w000.dat")        # none
BITE_BUG = os.path.join(BATTLE, "c0m028.dat")

pytestmark = pytest.mark.skipif(not all(map(os.path.isfile, (LION_HEART, REVOLVER, BITE_BUG))),
                                reason="d0w006.dat / d0w000.dat / c0m028.dat not available")


def _manager(path):
    manager = IfritManager("FF8GameData")
    manager.init_from_file(path)
    return manager


def test_geometry_returns_every_face_and_says_which_are_see_through():
    geometry = _manager(LION_HEART).enemy.geometry_data
    assert len(geometry.get_triangles()) == len(geometry.get_triangles_with_uv()) == 68
    assert len(geometry.get_quads()) == len(geometry.get_quads_with_uv()) == 97
    assert sum(geometry.get_triangles_see_through()) == 44
    assert sum(geometry.get_quads_see_through()) == 21


@pytest.mark.parametrize("path, marked", [(LION_HEART, True), (REVOLVER, False)])
def test_viewer_gets_the_see_through_faces(path, marked):
    widget = Ifrit3DWidget(_manager(path), show_controls=True)
    widget.load_file()
    assert (widget.gl_widget._tri_see_through is not None) is marked
    if marked:
        assert len(widget.gl_widget._tri_see_through) == len(widget.gl_widget.triangles_uv) == 68
        assert len(widget.gl_widget._quad_see_through) == len(widget.gl_widget.quads_uv) == 97


def test_gltf_round_trip_keeps_the_wings_see_through(tmp_path):
    manager = _manager(BITE_BUG)
    geometry = manager.enemy.geometry_data
    triangles = sum(geometry.get_triangles_see_through()) + 2 * sum(geometry.get_quads_see_through())
    assert triangles
    path = str(tmp_path / "bug.glb")
    manager.get_animated_vertices(0, 0)   # builds the bone matrices
    GltfExporter(manager).export(path)
    gltf, _binary = read_glb(path)
    material, = [m for m in gltf["materials"] if m["name"].endswith("_see_through")]
    assert material["alphaMode"] == "BLEND"
    back = GltfImporter().import_geometry(path, original_geometry=geometry)
    assert sum(back.get_triangles_see_through()) == triangles
    assert {f.tex_id_2 for o in back.object_data for f in o.triangles if f.is_see_through()} == \
        {f.tex_id_2 for o in geometry.object_data for f in (*o.triangles, *o.quads) if f.is_see_through()}
