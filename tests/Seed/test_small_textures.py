"""The world map's models (world/esk/chara.one) have textures smaller than 128x128, while the viewer and the
glTF export divide every texture position by 128 (UV.get_u_norm): the picture they get must have each texel
where that division expects it. The Ragnarok was smeared: half of its textures, drawn twice too large."""
import pathlib

import numpy as np
import pytest
from PIL import Image
from PyQt6.QtWidgets import QApplication

from FF8GameData.mch.mchanalyser import mch_texture_group
from Seed.seedmanager import SeedManager, UV_PAGE_SIZE

ESK_CHARA_ONE_REL = "extracted_files/world/esk/chara.one"
ESK_CHARA_ONE = pathlib.Path(__file__).parent.parent.parent / ESK_CHARA_ONE_REL
RAGNAROK = 1


def test_small_texture_keeps_its_texels_and_scale():
    small = Image.fromarray(np.random.default_rng(0).integers(0, 256, (64, 12, 4), dtype=np.uint8), "RGBA")
    page = np.asarray(SeedManager._on_uv_page(small))
    assert page.shape == (UV_PAGE_SIZE, UV_PAGE_SIZE, 4)
    assert np.array_equal(page[:64, :12], np.asarray(small))
    assert (page[:64, 12:] == page[:64, 11:12]).all()  # the edge goes on: nothing else for a filter to mix in


def test_full_size_texture_is_left_alone():
    image = Image.new("RGBA", (UV_PAGE_SIZE, UV_PAGE_SIZE))
    assert SeedManager._on_uv_page(image) is image


@pytest.mark.ff8data(ESK_CHARA_ONE_REL)
def test_ragnarok_faces_read_their_own_texels():
    app = QApplication.instance() or QApplication([])  # noqa: F841 - the viewer's textures are QPixmaps
    manager = SeedManager()
    manager.load_chara_one(str(ESK_CHARA_ONE))
    manager.load_entry(RAGNAROK)
    model = manager.enemy
    faces = [(t.tex_id_1, (t.vta, t.vtb, t.vtc)) for obj in model.geometry_data.object_data for t in obj.triangles]
    faces += [(q.tex_id_1, (q.vta, q.vtb, q.vtc, q.vtd)) for obj in model.geometry_data.object_data for q in obj.quads]
    images = dict(zip(sorted({tex_id for tex_id, _ in faces}), manager.gltf_texture_images()))
    assert len({model.tim_images[mch_texture_group(tex_id)].image.size for tex_id in images}) > 1
    for tex_id, corners in faces:
        raw, page = model.tim_images[mch_texture_group(tex_id)].image, images[tex_id]
        for uv in corners:
            shown = page.getpixel((int(uv.get_u_norm() * page.width), int(uv.get_v_norm() * page.height)))
            assert uv._u < raw.width and uv._v < raw.height
            assert shown[:3] == raw.getpixel((uv._u, uv._v))[:3]
