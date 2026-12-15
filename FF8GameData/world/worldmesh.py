"""What the world map's .glb export and import share: how a wmx polygon is named, numbered and placed.

Placement: 1 glTF unit is 1 block (2048 units of the game) and the map starts at 0,0, as in Cid. In
Blender the block x, y is then the square x..x+1, -y..-(y+1), with Z up.

Numbering: every polygon has one number for the whole file, face_id(), written with the corner in a
second UV map. Blender reorders faces and splits vertices, but keeps the UVs of each corner.

Naming: one object per segment ("wmx_segment_264 Deling City") and one material per texture.
"""
import re
from dataclasses import dataclass

import numpy as np

from FF8GameData.world.wmxfile import BLOCK_UNITS, BLOCKS_PER_SEGMENT, block_map_xy

# The corners of a polygon in the order written to the .glb: wmx winds its polygons clockwise seen
# from above, glTF counter-clockwise.
GLB_CORNERS = (0, 2, 1)
FACES_PER_BLOCK_ID = 256
TEXTURE_SIZE = 256   # every texture is written as a 256x256 page, what the UV bytes address

# Byte 14, bits 0x60: which texture byte 12 selects.
TEXTURE_MASK, LAND, SEA, ROAD = 0x60, 0x00, 0x40, 0x60

_SEGMENT_NAME = re.compile(r"wmx_segment_(\d+)")
_MATERIAL_NAME = re.compile(r"wmx_(?:p(\d+)_(\d+)|(sea|road)_(\d+))")
_GROUND_OVERRIDE = re.compile(r"\bground(\d+)\b", re.IGNORECASE)
_FLAGS_OVERRIDE = re.compile(r"\bflags([0-9a-f]{4})\b", re.IGNORECASE)


def face_id(segment, block, face):
    """At most 835 x 16 x 256: a 32-bit float holds it exactly."""
    return (segment * BLOCKS_PER_SEGMENT + block) * FACES_PER_BLOCK_ID + face


def segment_name(segment, label=""):
    return f"wmx_segment_{segment:03d} {label}".rstrip()


def segment_of_name(name):
    match = _SEGMENT_NAME.search(name or "")
    return int(match.group(1)) if match else None


def texture_kind(byte14):
    """LAND, SEA or ROAD (the engine tests 0x20 first, then 0x40). Works on arrays too."""
    return np.where(byte14 & 0x20, ROAD, np.where(byte14 & 0x40, SEA, LAND))


@dataclass(frozen=True)
class Material:
    """The texture of a polygon (texl page and palette, or a sea / road texture number), and the
    ground type and flags its name asks for, if any."""
    kind: int
    byte12: int
    ground: int | None = None
    flags: int | None = None   # byte 14 << 8 | byte 15

    @property
    def name(self):
        if self.kind == LAND:
            return f"wmx_p{self.byte12 >> 4:02d}_{self.byte12 & 15:02d}"
        return f"wmx_{'sea' if self.kind == SEA else 'road'}_{self.byte12:02d}"

    @classmethod
    def from_name(cls, name):
        """None when the name is not one of the world's materials."""
        match = _MATERIAL_NAME.match(name or "")
        if not match:
            return None
        page, palette, other, number = match.groups()
        if other:
            kind, byte12 = SEA if other == "sea" else ROAD, int(number)
        elif int(page) < 16 and int(palette) < 16:
            kind, byte12 = LAND, int(page) << 4 | int(palette)
        else:
            return None
        ground, flags = _GROUND_OVERRIDE.search(name), _FLAGS_OVERRIDE.search(name)
        ground = int(ground.group(1)) if ground else None
        if byte12 > 255 or (ground or 0) > 255:
            return None
        return cls(kind, byte12, ground, int(flags.group(1), 16) if flags else None)


@dataclass
class FaceTable:
    """Every polygon of some segments, one row each, in file order."""
    ids: np.ndarray        # (n,) int64, see face_id
    records: np.ndarray    # (n, 16) uint8, the stored polygon
    positions: np.ndarray  # (n, 3, 3) int64: its corners on the whole map, as x, height (up), y (down the map)


def block_origin(segment, block):
    """Map position of a block's top-left corner, in game units."""
    x, y = block_map_xy(segment, block)
    return np.array((x * BLOCK_UNITS, 0, y * BLOCK_UNITS), np.int64)


def to_map(points, segment, block):
    """Stored vertices -> map positions."""
    return np.asarray(points, np.int64)[..., :3] * (1, -1, -1) + block_origin(segment, block)


def to_block(points, segment, block):
    """Map positions -> the x, height, y a vertex of that block stores."""
    return (np.asarray(points, np.int64) - block_origin(segment, block)) * (1, -1, -1)


def read_faces(wmx, segments):
    ids, records, positions = [], [], []
    for segment in segments:
        for index in range(BLOCKS_PER_SEGMENT):
            block = wmx.block(segment, index)
            first = face_id(segment, index, 0)
            ids.append(np.arange(first, first + len(block.polygons)))
            records.append(block.polygons)
            positions.append(to_map(block.vertices, segment, index)[block.polygons[:, :3]])
    return FaceTable(np.concatenate(ids), np.concatenate(records), np.concatenate(positions))
