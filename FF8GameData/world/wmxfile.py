"""The world map mesh, wmx.obj: read it, and rebuild the segments that changed.

The map is 128 x 96 blocks of 2048 units, stored as 835 segments of 4 x 4 blocks and 0x9000 bytes
each: 768 for the base map (32 x 24 cells, row by row), then 67 that replace some cells while the
story is in a given state (STORY_STATES). Format: FF8ModdingWiki, WorldMap_wmx.

A segment nobody touches keeps its original bytes: only replace_blocks() writes.
"""
import struct
from dataclasses import dataclass

import numpy as np

BLOCK_UNITS = 2048
BLOCKS_PER_SEGMENT = 16
SEGMENT_SIZE = 0x9000
SEGMENT_HEADER_SIZE = 4 + 4 * BLOCKS_PER_SEGMENT   # group ID, then one offset per block
BASE_SEGMENTS = 768
MAP_COLUMNS, MAP_ROWS = 32, 24   # in segments
MAP_WIDTH, MAP_HEIGHT = 4 * MAP_COLUMNS, 4 * MAP_ROWS   # in blocks

MAX_COUNT = 255   # polygons, vertices and normals are counted on one byte
# The engine transforms the vertices of a block in a buffer of 90 entries. Above, it takes another
# routine, which was never finished on PC: it loops for ever on the first land or sea triangle.
MAX_VERTICES = 90

POLYGON_SIZE, VERTEX_SIZE, PADDING_SIZE = 16, 8, 4


class WmxError(ValueError):
    """The file (or what was about to be written) is not a valid wmx.obj."""


@dataclass(frozen=True)
class StoryState:
    """Segments standing in for base cells while the engine's world state flag is on."""
    name: str           # for the command line
    label: str
    flag: int
    first_cell: int     # top-left and bottom-right cells of the rectangle
    last_cell: int
    first_segment: int
    used: bool = True   # False: no story phase ever turns that flag on

    def segment_of_cell(self):
        """{base cell: replacement segment}"""
        (top, left), (bottom, right) = divmod(self.first_cell, MAP_COLUMNS), divmod(self.last_cell, MAP_COLUMNS)
        cells = [row * MAP_COLUMNS + column for row in range(top, bottom + 1) for column in range(left, right + 1)]
        return {cell: self.first_segment + index for index, cell in enumerate(cells)}


# FF8_EN.exe 0xC763D0 (cells) and 0xC763F0 (replacement segments)
STORY_STATES = (
    StoryState("esthar-hidden", "Esthar hidden", 0x01, 373, 572, 768),
    StoryState("trabia-garden", "Trabia Garden (same as the base map)", 0x02, 149, 150, 824, used=False),
    StoryState("galbadia-garden", "Galbadia Garden standing", 0x04, 267, 267, 826),
    StoryState("balamb-garden", "Balamb Garden standing", 0x08, 274, 275, 827),
    StoryState("missile-base", "Missile Base standing", 0x10, 327, 327, 829),
    StoryState("cells-214-247", "Cells 214-247 (same as the base map)", 0x20, 214, 247, 830, used=False),
    StoryState("desert-prison", "D-District Prison at full height", 0x40, 361, 361, 834),
)
STORY_BY_SEGMENT = {segment: state for state in STORY_STATES for segment in state.segment_of_cell().values()}
CELL_BY_STORY_SEGMENT = {segment: cell for state in STORY_STATES
                         for cell, segment in state.segment_of_cell().items()}


def segment_cell(segment):
    """The map cell a segment is drawn on (its own number for the base map)."""
    return segment if segment < BASE_SEGMENTS else CELL_BY_STORY_SEGMENT[segment]


def block_map_xy(segment, block):
    """Map column and row (0-127, 0-95) of a block of a segment."""
    row, column = divmod(segment_cell(segment), MAP_COLUMNS)
    return column * 4 + block % 4, row * 4 + block // 4


@dataclass
class Block:
    """One 2048 x 2048 block: polygon records, vertices and normals, as stored."""
    polygons: np.ndarray   # (n, 16) uint8: 3 vertex and 3 normal indexes, 3 UV pairs, bytes 12-15
    vertices: np.ndarray   # (n, 4) int16: x, height (down), -y, padding
    normals: np.ndarray    # (n, 4) int16, 4096 = 1.0

    def to_bytes(self):
        counts = len(self.polygons), len(self.vertices), len(self.normals)
        if max(counts) > MAX_COUNT:
            raise WmxError("more than 255 polygons, vertices or normals")
        return (bytes((*counts, 0)) + self.polygons.astype(np.uint8).tobytes()
                + self.vertices.astype("<i2").tobytes() + self.normals.astype("<i2").tobytes()
                + bytes(PADDING_SIZE))


class WmxFile:
    def __init__(self, data):
        self.data = bytes(data)
        self.segment_count = len(self.data) // SEGMENT_SIZE
        if (len(self.data) % SEGMENT_SIZE
                or not BASE_SEGMENTS <= self.segment_count <= BASE_SEGMENTS + len(STORY_BY_SEGMENT)):
            raise WmxError("wmx.obj must be 768 to 835 whole segments of 0x9000 bytes")

    def _block_span(self, segment, block):
        """Start, polygon/vertex/normal counts of a block, checked to fit in its segment."""
        if not (0 <= segment < self.segment_count and 0 <= block < BLOCKS_PER_SEGMENT):
            raise WmxError(f"no block {block} in segment {segment}")
        base = segment * SEGMENT_SIZE
        offset = struct.unpack_from("<I", self.data, base + 4 + 4 * block)[0] & ~3
        if SEGMENT_HEADER_SIZE <= offset <= SEGMENT_SIZE - 4:
            counts = tuple(self.data[base + offset:base + offset + 3])
            if offset + 4 + counts[0] * POLYGON_SIZE + sum(counts[1:]) * VERTEX_SIZE <= SEGMENT_SIZE:
                return base + offset, counts
        raise WmxError(f"segment {segment}, block {block}: its data does not fit in the segment")

    def block(self, segment, block):
        start, (polygons, vertices, normals) = self._block_span(segment, block)
        vertex_start = start + 4 + polygons * POLYGON_SIZE
        points = np.frombuffer(self.data, "<i2", (vertices + normals) * 4, vertex_start).reshape(-1, 4)
        parsed = Block(np.frombuffer(self.data, np.uint8, polygons * POLYGON_SIZE, start + 4).reshape(-1, 16),
                       points[:vertices], points[vertices:])
        if polygons and (parsed.polygons[:, :3].max() >= vertices or parsed.polygons[:, 3:6].max() >= normals):
            raise WmxError(f"segment {segment}, block {block}: a polygon uses a vertex or normal that does not exist")
        return parsed

    def replace_blocks(self, changes):
        """A new WmxFile with {(segment, block): Block} in place of the original blocks. Every
        other block keeps its bytes, every other segment is left alone. The result is read back
        before it is returned, so an invalid file never gets out of here."""
        data = bytearray(self.data)
        errors = []
        for segment in sorted({segment for segment, _block in changes}):
            parts = []
            for block in range(BLOCKS_PER_SEGMENT):
                if (segment, block) in changes:
                    parts.append(changes[segment, block].to_bytes())
                else:
                    start, (polygons, vertices, normals) = self._block_span(segment, block)
                    size = 4 + polygons * POLYGON_SIZE + (vertices + normals) * VERTEX_SIZE
                    parts.append(self.data[start:start + size] + bytes(PADDING_SIZE))
            total = SEGMENT_HEADER_SIZE + sum(map(len, parts))
            if total > SEGMENT_SIZE:
                edited = ", ".join(str(block) for other, block in sorted(changes) if other == segment)
                errors.append(f"segment {segment} takes {total} bytes, {total - SEGMENT_SIZE} more than its "
                              f"{SEGMENT_SIZE}: simplify its blocks (edited: {edited})")
                continue
            base = segment * SEGMENT_SIZE
            offsets, offset = [], SEGMENT_HEADER_SIZE
            for part in parts:
                offsets.append(offset)
                offset += len(part)
            content = data[base:base + 4] + struct.pack(f"<{BLOCKS_PER_SEGMENT}I", *offsets) + b"".join(parts)
            data[base:base + SEGMENT_SIZE] = content.ljust(SEGMENT_SIZE, b"\0")
        if errors:
            raise WmxError("\n".join(errors))
        rebuilt = WmxFile(data)
        for segment in {segment for segment, _block in changes}:
            for block in range(BLOCKS_PER_SEGMENT):
                rebuilt.block(segment, block)
        return rebuilt
