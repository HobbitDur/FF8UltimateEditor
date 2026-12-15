"""Export segments of the world map to a .glb with its textures (see worldmesh for the conventions,
worldimport for the way back). Qt-free."""
import io

import numpy as np
from PIL import Image

from FF8GameData.gltf.glbbuilder import (
    GlbBuilder, write_glb, FILTER_NEAREST, TARGET_ARRAY_BUFFER, WRAP_REPEAT,
)
from FF8GameData.world.wmxfile import BLOCK_UNITS
from FF8GameData.world.worldmesh import (
    GLB_CORNERS, LAND, SEA, TEXTURE_SIZE, Material, block_origin, read_faces, segment_name, texture_kind,
)
from FF8GameData.world.worldtextures import WorldTextureSet, texl_page


def _texture_png(material, wmset_textures, texl):
    if material.kind == LAND:
        rgba = texl_page(texl, material.byte12 >> 4, material.byte12 & 15)
    else:
        image = wmset_textures.sea() if material.kind == SEA else wmset_textures.road()
        rgba = np.zeros((TEXTURE_SIZE, TEXTURE_SIZE, 4), np.uint8)
        image = image[:TEXTURE_SIZE, :TEXTURE_SIZE]
        rgba[:image.shape[0], :image.shape[1]] = image
    buffer = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(rgba), "RGBA").save(buffer, "PNG")
    return buffer.getvalue()


def export_world_glb(wmx, wmset, texl, segments, path, labels=None):
    """Write `segments` of a WmxFile to `path`. wmset and texl are the bytes of wmsetxx.obj and
    texl.obj, labels {segment: text to add to its object's name}. Returns the number of faces."""
    labels = labels or {}
    wmset_textures = WorldTextureSet(wmset)
    builder = GlbBuilder()
    images, textures, materials, meshes, nodes = [], [], [], [], []
    texture_of = {}    # LAND byte 12, or SEA / ROAD: those materials share one picture
    material_of = {}   # (kind, byte 12)

    def material_index(kind, byte12):
        if (kind, byte12) not in material_of:
            material = Material(kind, byte12)
            picture = (kind, byte12 if kind == LAND else 0)
            if picture not in texture_of:
                texture_of[picture] = len(textures)
                textures.append({"sampler": 0, "source": len(images)})
                images.append({"name": material.name, "mimeType": "image/png", "bufferView":
                               builder.add_buffer_view(_texture_png(material, wmset_textures, texl))})
            material_of[kind, byte12] = len(materials)
            materials.append({
                "name": material.name,
                "pbrMetallicRoughness": {"baseColorTexture": {"index": texture_of[picture]},
                                         "metallicFactor": 0.0, "roughnessFactor": 1.0},
                "alphaMode": "MASK", "alphaCutoff": 0.5, "doubleSided": True,
            })
        return material_of[kind, byte12]

    nb_faces = 0
    for segment in segments:
        faces = read_faces(wmx, [segment])
        nb_faces += len(faces.ids)
        origin = block_origin(segment, 0)
        positions = (faces.positions[:, GLB_CORNERS] - origin) / BLOCK_UNITS
        uvs = faces.records[:, 6:12].reshape(-1, 3, 2)[:, GLB_CORNERS]
        uvs = (uvs + .5) / TEXTURE_SIZE   # the middle of the texel
        numbers = np.empty_like(uvs)
        numbers[..., 0] = faces.ids[:, None]
        numbers[..., 1] = GLB_CORNERS

        kinds, bytes12 = texture_kind(faces.records[:, 14]), faces.records[:, 12]
        primitives = []
        for kind, byte12 in np.unique(np.stack((kinds, bytes12), 1), axis=0).tolist():
            chosen = (kinds == kind) & (bytes12 == byte12)
            primitives.append({
                "attributes": {
                    "POSITION": builder.add_array_accessor(
                        positions[chosen].reshape(-1, 3).astype(np.float32), "VEC3", TARGET_ARRAY_BUFFER, True),
                    "TEXCOORD_0": builder.add_array_accessor(
                        uvs[chosen].reshape(-1, 2), "VEC2", TARGET_ARRAY_BUFFER),
                    "TEXCOORD_1": builder.add_array_accessor(
                        numbers[chosen].reshape(-1, 2), "VEC2", TARGET_ARRAY_BUFFER),
                },
                "material": material_index(kind, byte12),
            })
        name = segment_name(segment, labels.get(segment, ""))
        nodes.append({"name": name, "mesh": len(meshes), "translation": (origin / BLOCK_UNITS).tolist()})
        meshes.append({"name": name, "primitives": primitives})

    write_glb(path, {
        "asset": {"version": "2.0", "generator": "FF8UltimateEditor - Cid"},
        "scene": 0,
        "scenes": [{"name": "FF8 world map", "nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "textures": textures,
        "images": images,
        "samplers": [{"magFilter": FILTER_NEAREST, "minFilter": FILTER_NEAREST,
                      "wrapS": WRAP_REPEAT, "wrapT": WRAP_REPEAT}],
        "bufferViews": builder.buffer_views,
        "accessors": builder.accessors,
        "buffers": [{"byteLength": len(builder.binary_data)}],
    }, builder.binary_data)
    return nb_faces
