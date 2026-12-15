"""Rebuild the edited blocks of wmx.obj from a .glb made by worldexport (and edited in Blender).

How a face of the .glb finds its way back:
- Its number (second UV map) says which polygon it was. That polygon keeps its place in its block,
  its ground type, its flags and, where its corners did not move, its vertices and normals. A block
  with no difference at all is not rewritten, whatever order Blender gave its faces.
- The same number twice (a face that was cut, duplicated or extruded) is the polygon once, and new
  polygons for the rest, which inherit its ground type and flags.
- Without a number (the second UV map was lost, or a mesh made from scratch), it is matched with a
  polygon of same shape and texture; failing that it is new, and takes the ground type and flags of
  the closest polygon, one with the same texture first.
- The material gives the texture. Words added to its name change its faces: "ground28" sets the
  ground type (byte 13), "flags40B1" bytes 14 and 15.
- A new polygon goes to the block it stands on. It takes the place of a deleted one if there is one,
  so the next ones keep their index (draw points refer to polygons by index), else the end.

Segments that are not in the .glb keep their bytes. Qt-free.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import numpy as np

from FF8GameData.gltf.glbbuilder import read_accessor_array, read_glb
from FF8GameData.world.wmxfile import (
    BLOCK_UNITS, BLOCKS_PER_SEGMENT, MAP_COLUMNS, MAP_HEIGHT, MAP_WIDTH, MAX_COUNT, NEAR_DRAW_VERTICES,
    STORY_BY_SEGMENT, STORY_STATES, Block, WmxError, block_map_xy, segment_cell,
)
from FF8GameData.world.worldmesh import (
    FACES_PER_BLOCK_ID, GLB_CORNERS, TEXTURE_MASK, TEXTURE_SIZE, Material, face_id, read_faces,
    segment_of_name, texture_kind, to_block, to_map,
)

_TRIANGLES = 4
_HARMLESS_EXTENSIONS = ("KHR_materials_", "KHR_texture_", "EXT_texture_")   # they do not change the mesh
_MAX_ERRORS_PER_BLOCK = 3
_UP = (0, -4096, 0)
_NOWHERE = np.iinfo(np.int64).min


class WorldImportError(ValueError):
    """The .glb cannot become a valid wmx.obj. One line per problem, naming the block."""


@dataclass
class BlockChange:
    """What the import did to one block. Polygons are named by their index in the original file."""
    segment: int
    block: int
    edited: list = field(default_factory=list)
    removed: list = field(default_factory=list)
    renumbered: dict = field(default_factory=dict)   # old index -> new index
    added: int = 0

    def __str__(self):
        x, y = block_map_xy(self.segment, self.block)
        counts = ((len(self.edited), "edited"), (self.added, "added"), (len(self.removed), "removed"))
        return (f"{_where(self.segment, self.block)} (map {x}, {y}): "
                + ", ".join(f"{count} polygons {what}" for count, what in counts if count))


@dataclass
class ImportResult:
    wmx: object      # the new WmxFile
    changes: list    # BlockChange, only for the blocks that differ
    warnings: list

    def lines(self):
        return ([f"{len(self.changes)} block(s) changed"] + [str(change) for change in self.changes]
                + [f"Warning: {warning}" for warning in self.warnings])


def import_world_glb(wmx, path):
    """Apply the .glb at `path` to a WmxFile and return an ImportResult, or raise WorldImportError."""
    return _Import(wmx, _GlbFaces(path)).run()


def _where(segment, block):
    return f"segment {segment}, block {block}"


class _GlbFaces:
    """The triangles of the .glb, corners in wmx order, placed on the whole map in game units."""

    def __init__(self, path):
        gltf, binary = read_glb(path)
        unknown = [name for name in gltf.get("extensionsRequired", []) if not name.startswith(_HARMLESS_EXTENSIONS)]
        if unknown:
            raise WorldImportError(f"the .glb needs {', '.join(unknown)}: export it without compression")
        self.material_names = [material.get("name", "") for material in gltf.get("materials", [])]
        self.materials = [Material.from_name(name) for name in self.material_names]
        self.named_segments = set()   # by the name of an object
        positions, uvs, numbers, materials, segments = [], [], [], [], []
        for name, matrix, mesh in _mesh_nodes(gltf):
            segment = segment_of_name(name)
            if segment is not None:
                self.named_segments.add(segment)
            for primitive in mesh.get("primitives", []):
                attributes = primitive["attributes"]
                if primitive.get("mode", _TRIANGLES) != _TRIANGLES or "POSITION" not in attributes:
                    continue   # loose edges and vertices
                points = read_accessor_array(gltf, binary, attributes["POSITION"]).astype(np.float64)
                points = points @ matrix[:3, :3].T + matrix[:3, 3]
                order = (read_accessor_array(gltf, binary, primitive["indices"])[:, 0].astype(np.int64)
                         if "indices" in primitive else np.arange(len(points)))
                order = order[:len(order) // 3 * 3].reshape(-1, 3)
                if np.linalg.det(matrix[:3, :3]) < 0:
                    order = order[:, ::-1]   # glTF turns over the triangles of a mirrored object
                order = order[:, GLB_CORNERS]
                positions.append(points[order])
                uvs.append(self._uv(gltf, binary, attributes, "TEXCOORD_0", order))
                numbers.append(self._uv(gltf, binary, attributes, "TEXCOORD_1", order))
                materials.append(np.full(len(order), primitive.get("material", -1)))
                segments.append(np.full(len(order), -1 if segment is None else segment))
        if not sum(map(len, positions)):
            raise WorldImportError("the .glb has no face")
        positions = np.concatenate(positions) * BLOCK_UNITS
        if not np.abs(positions).max() < 1 << 24:
            raise WorldImportError("the .glb has vertices far outside the map: was an object scaled or moved?")
        self.positions = np.rint(positions).astype(np.int64)
        self.uvs = np.concatenate(uvs) * TEXTURE_SIZE - .5
        self.numbers = np.concatenate(numbers)
        self.material = np.concatenate(materials)
        self.segment = np.concatenate(segments)

    @staticmethod
    def _uv(gltf, binary, attributes, name, order):
        if name not in attributes:
            return np.full((*order.shape, 2), -1.0)
        return read_accessor_array(gltf, binary, attributes[name]).astype(np.float64)[order]


def _mesh_nodes(gltf):
    """(object name, 4x4 world matrix, mesh) of every object of the scene."""
    nodes = gltf.get("nodes", [])
    scenes = gltf.get("scenes") or [{"nodes": range(len(nodes))}]
    pending = [(index, np.eye(4)) for index in scenes[gltf.get("scene", 0)].get("nodes", [])]
    while pending:
        index, parent = pending.pop()
        node = nodes[index]
        matrix = parent @ _node_matrix(node)
        pending += [(child, matrix) for child in node.get("children", [])]
        if "mesh" in node:
            yield node.get("name", ""), matrix, gltf["meshes"][node["mesh"]]


def _node_matrix(node):
    if "matrix" in node:
        return np.array(node["matrix"], np.float64).reshape(4, 4).T   # stored column by column
    x, y, z, w = node.get("rotation", (0, 0, 0, 1))
    matrix = np.eye(4)
    matrix[:3, :3] = np.array((
        (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
        (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
        (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
    )) * node.get("scale", (1, 1, 1))
    matrix[:3, 3] = node.get("translation", (0, 0, 0))
    return matrix


class _Import:
    """Works on arrays with one row per face of the .glb, then block by block on the edited ones."""

    def __init__(self, wmx, faces):
        self.wmx, self.faces = wmx, faces
        self.errors = defaultdict(list)   # (segment, block), or None for the whole file -> messages
        self.warnings = []
        self.changes = {}                 # (segment, block) -> BlockChange
        self.blocks = {}                  # (segment, block) -> Block
        self.torn_blocks = 0              # where a vertex followed only some of its faces

    def run(self):
        self._match_numbers()
        self._match_shapes()
        self._final_records()
        self._raise_errors()
        self._pick_polygons()
        self._place_new_faces()
        self._raise_errors()
        self._new_normals()
        for key in self._edited_blocks():
            self._build_block(key)
        self._raise_errors()
        try:
            result = self.wmx.replace_blocks(self.blocks)
        except WmxError as error:
            raise WorldImportError(str(error)) from error
        self._warn_about_polygons()
        self._warn_about_seams(result)
        self._warn_about_story_copies()
        return ImportResult(result, list(self.changes.values()), self.warnings)

    def _raise_errors(self):
        lines = []
        for key in sorted(self.errors, key=lambda key: key or (-1, -1)):
            prefix = f"{_where(*key)}: " if key else ""
            messages = self.errors[key]
            lines += [prefix + message for message in messages[:_MAX_ERRORS_PER_BLOCK]]
            if len(messages) > _MAX_ERRORS_PER_BLOCK:
                lines.append(f"{prefix}and {len(messages) - _MAX_ERRORS_PER_BLOCK} more problems")
        if lines:
            raise WorldImportError("\n".join(lines))

    def _error(self, index, message, key=None):
        """A problem with one face, placed as Blender shows it."""
        x, height, y = self.positions[index].mean(axis=0) / BLOCK_UNITS
        self.errors[key or self._block_of_row(self.row[index])].append(
            f"the face at X {x:.3f}, Y {-y:.3f}, Z {height:.3f} {message}")

    def _block_of_row(self, row):
        return divmod(int(self.original.ids[row]) // FACES_PER_BLOCK_ID, BLOCKS_PER_SEGMENT)

    # ---- which polygon is each face --------------------------------------------------------------
    def _match_numbers(self):
        """self.row: the original polygon (a row of self.original) of each face, or -1.
        self.source_row, self.source_corner: the original corner of each corner, or -1."""
        faces = self.faces
        ids = np.rint(faces.numbers[..., 0]).astype(np.int64)
        corners = np.rint(faces.numbers[..., 1]).astype(np.int64)
        ids_per_segment = face_id(1, 0, 0)
        nb_ids = self.wmx.segment_count * ids_per_segment
        valid = (ids >= 0) & (ids < nb_ids)
        # A segment the .glb has a trace of is there whole: what is missing was deleted.
        segments = {segment for segment in faces.named_segments if segment < self.wmx.segment_count}
        segments.update(np.unique(ids[valid] // ids_per_segment).tolist())
        if not segments:
            raise WorldImportError("no object of the .glb is a segment of the world map (wmx_segment_...)")
        self.segments = sorted(segments)
        self.original = read_faces(self.wmx, self.segments)
        row_of_id = np.full(nb_ids, -1)
        row_of_id[self.original.ids] = np.arange(len(self.original.ids))
        source = np.where(valid, row_of_id[np.where(valid, ids, 0)], -1)
        # Triangles joined into a quad have corners of both: take the polygon of most corners.
        self.row = np.where(source[:, 1] == source[:, 2], source[:, 1], source[:, 0])
        self.row = np.where(self.row < 0, source.max(axis=1), self.row)
        # On a face that was cut, the corners made on the way have no whole corner number.
        whole = (np.abs(faces.numbers[..., 1] - corners) < .01) & (corners >= 0) & (corners <= 2)
        source_row = np.where(whole, source, -1)
        source_corner = np.where(source_row >= 0, corners, -1)

        # Start each face from the polygon's first corner again: Blender may have turned it.
        order = (np.argmax(source_corner == 0, axis=1)[:, None] + np.arange(3)) % 3
        complete = (np.take_along_axis(source_corner, order, 1) == (0, 1, 2)).all(axis=1)
        order = np.where(complete[:, None], order, (0, 1, 2))
        self.positions = np.take_along_axis(faces.positions, order[..., None], 1)
        self.uvs = np.take_along_axis(faces.uvs, order[..., None], 1)
        self.source_row = np.take_along_axis(source_row, order, 1)
        self.source_corner = np.take_along_axis(source_corner, order, 1)

        # ...unless the quad was cut again along the same line: the triangle is the polygon it was.
        for index in np.flatnonzero((source != source[:, :1]).any(axis=1)).tolist():
            for row in set(source[index].tolist()) - {-1}:
                if self._take_shape(index, row):
                    break

    def _take_shape(self, index, row):
        """Make the face that polygon, corner by corner, if it has the same shape and winding."""
        corners, mine = self.original.positions[row].tolist(), self.positions[index].tolist()
        for start in range(3):
            order = [start, (start + 1) % 3, (start + 2) % 3]
            if [mine[corner] for corner in order] == corners:
                self.positions[index], self.uvs[index] = self.positions[index][order], self.uvs[index][order]
                self.row[index] = self.source_row[index] = row
                self.source_corner[index] = (0, 1, 2)
                return True
        return False

    def _match_shapes(self):
        """Faces without a number: same corners and same UVs as a polygon no other face is."""
        lost = np.flatnonzero(self.row < 0).tolist()
        if not lost:
            return
        taken = set(self.row.tolist())
        original_uvs = self.original.records[:, 6:12].reshape(-1, 3, 2)
        by_shape = defaultdict(list)
        for row in range(len(self.original.ids)):
            if row not in taken:
                by_shape[_shape(self.original.positions[row], original_uvs[row])].append(row)
        uvs = np.rint(np.nan_to_num(self.uvs)).astype(np.int64)
        matched = 0
        for index in lost:
            rows = by_shape.get(_shape(self.positions[index], uvs[index]))
            if not rows:
                continue
            # The base map and a story segment can have the same polygon: the object's name decides.
            row = next((row for row in rows if self._block_of_row(row)[0] == self.faces.segment[index]), rows[0])
            if self._take_shape(index, row):
                rows.remove(row)
                matched += 1
        self.warnings.append(f"{len(lost)} faces have no polygon number (second UV map): {matched} recognised by "
                             f"their shape, {len(lost) - matched} taken as new")
        centres = self.original.positions.mean(axis=1)
        for index in lost:
            if self.row[index] < 0:
                self.row[index] = self._closest_polygon(index, centres)

    def _closest_polygon(self, index, centres):
        distances = np.abs(centres - self.positions[index].mean(axis=0)).sum(axis=1)
        number = self.faces.material[index]
        material = self.faces.materials[number] if number >= 0 else None
        if material is not None:
            records = self.original.records
            alike = (texture_kind(records[:, 14]) == material.kind) & (records[:, 12] == material.byte12)
            alike &= distances < 4 * BLOCK_UNITS   # further away it says nothing about this ground
            if alike.any():
                distances = np.where(alike, distances, np.inf)
        return int(np.argmin(distances))

    # ---- the bytes of each face ------------------------------------------------------------------
    def _final_records(self):
        """self.records: the UVs and bytes 12-15 of each face (the indexes come with the block).
        self.source_position: where each corner was. self.same: the faces nothing happened to."""
        self.records = self.original.records[self.row].copy()
        self.source_position = np.where(
            self.source_row[..., None] >= 0, self.original.positions[self.source_row, self.source_corner], _NOWHERE)

        with np.errstate(invalid="ignore"):
            outside = ~((self.uvs >= -1) & (self.uvs <= TEXTURE_SIZE)).all(axis=(1, 2))
        for index in np.flatnonzero(outside).tolist():
            self._error(index, "has UVs outside its texture: they go from 0 to 255 in the game, so a texture cannot "
                               "repeat on a face (cut the face where it does)")
        self.records[:, 6:12] = np.clip(np.rint(np.nan_to_num(self.uvs)), 0, 255).reshape(-1, 6)

        for number in np.unique(self.faces.material).tolist():
            chosen = self.faces.material == number
            material = self.faces.materials[number] if number >= 0 else None
            if material is not None:
                self._apply_material(chosen, material)
            elif number >= 0 or (self.source_row[chosen] < 0).all(axis=1).any():
                name = f'"{self.faces.material_names[number]}"' if number >= 0 else "no material"
                self.errors[None].append(
                    f"{int(chosen.sum())} face(s) use {name}, which is not a texture of the world map: use one of "
                    "the wmx_... materials (wmx_p13_02 = page 13, palette 2 of texl.obj)")

        self.same = ((self.positions == self.source_position).all(axis=(1, 2))
                     & (self.source_row == self.row[:, None]).all(axis=1)
                     & (self.source_corner == (0, 1, 2)).all(axis=1)
                     & (self.records == self.original.records[self.row]).all(axis=1))

    def _apply_material(self, chosen, material):
        records = self.records[chosen]
        records[:, 12] = material.byte12
        if material.flags is not None:
            records[:, 14], records[:, 15] = material.flags >> 8, material.flags & 0xFF
        if material.ground is not None:
            records[:, 13] = material.ground
        other_kind = texture_kind(records[:, 14]) != material.kind
        records[other_kind, 14] = records[other_kind, 14] & (0xFF ^ TEXTURE_MASK) | material.kind
        self.records[chosen] = records

    # ---- the polygon each face becomes -----------------------------------------------------------
    def _pick_polygons(self):
        """self.kept {row: face}: the face that stays each original polygon. self.dropped: the faces
        left out because they have no surface."""
        a, b, c = (self.positions[:, corner] for corner in range(3))
        self.dropped = (np.cross(b - a, c - a) == 0).all(axis=1) & ~self.same
        if self.dropped.any():
            self.warnings.append(f"{int(self.dropped.sum())} face(s) without surface were left out")
        self.kept = {}
        for index in np.flatnonzero(self.same).tolist():
            self.kept.setdefault(int(self.row[index]), index)
        # Of the pieces of a polygon, the one with most corners where they were
        in_place = (self.positions == self.source_position).all(axis=2).sum(axis=1)
        numbered = (self.source_row == self.row[:, None]).any(axis=1)
        best = {}
        for index in np.flatnonzero(~self.same & numbered & ~self.dropped).tolist():
            row = int(self.row[index])
            if (row not in self.kept and self._stands_on(index, row)
                    and (row not in best or in_place[index] > in_place[best[row]])):
                best[row] = index
        self.kept.update(best)
        self._restore_hidden_polygons()

    def _restore_hidden_polygons(self):
        """Blender drops the polygons it cannot hold once the vertices are merged: those on the same
        three corners as another of the segment (walls with two sides, mostly) and those without surface.
        Missing from the .glb, they are not deleted: they stay with the one that hides them, and move
        with it."""
        missing = np.ones(len(self.original.ids), bool)
        missing[list(self.kept)] = False
        if not missing.any():
            return
        segments = self.original.ids // face_id(1, 0, 0)
        twins, corners_of = defaultdict(list), self.original.positions
        for row in np.flatnonzero(np.isin(segments, segments[missing])).tolist():
            twins[int(segments[row]), _shape(corners_of[row])].append(row)
        restored, positions = [], []
        for row in np.flatnonzero(missing).tolist():
            corners = corners_of[row].tolist()
            alike = twins[int(segments[row]), _shape(corners_of[row])]
            twin = next((other for other in alike if other in self.kept), None)
            if twin is None and len(set(map(tuple, corners))) == 3:
                continue
            if twin is not None and (self.source_row[self.kept[twin]] == twin).all():
                now = self.positions[self.kept[twin]].tolist()
                before = self.source_position[self.kept[twin]].tolist()
                corners = [now[before.index(corner)] for corner in corners]
            restored.append(row)
            positions.append(corners)
        if not restored:
            return
        first = len(self.positions)
        rows, positions = np.array(restored), np.array(positions, np.int64)
        same = (positions == corners_of[rows]).all(axis=(1, 2))
        self.kept.update(zip(restored, range(first, first + len(restored))))
        for name, added in (("positions", positions), ("source_position", corners_of[rows]), ("row", rows),
                            ("source_row", np.repeat(rows[:, None], 3, axis=1)),
                            ("source_corner", np.tile((0, 1, 2), (len(rows), 1))),
                            ("records", self.original.records[rows]), ("same", same),
                            ("dropped", np.zeros(len(rows), bool))):
            setattr(self, name, np.concatenate((getattr(self, name), added)))

    def _stands_on(self, index, row):
        """Whether the middle of the face is still over the block of that polygon."""
        x, _height, y = to_block(self.positions[index], *self._block_of_row(row)).mean(axis=0)
        return 0 <= x <= BLOCK_UNITS and -BLOCK_UNITS <= y <= 0

    def _place_new_faces(self):
        """self.new {(segment, block): the faces to add}, by where they stand."""
        self.new = defaultdict(list)
        is_new = ~self.dropped
        is_new[list(self.kept.values())] = False
        for index in np.flatnonzero(is_new).tolist():
            own = self._block_of_row(self.row[index])
            # On the edge of two blocks (a wall), the block of the face it was made from
            if not _outside(to_block(self.positions[index], *own)).any():
                self.new[own].append(index)
                continue
            x, _height, y = np.floor(self.positions[index].mean(axis=0) / BLOCK_UNITS).astype(int).tolist()
            if not (0 <= x < MAP_WIDTH and 0 <= y < MAP_HEIGHT):
                self._error(index, "is outside the map")
                continue
            cell = y // 4 * MAP_COLUMNS + x // 4
            there = [segment for segment in self.segments if segment_cell(segment) == cell]
            if not there:
                self._error(index, f"is over segment {cell}, which is not in the .glb: export that segment too")
                continue
            same_story = STORY_BY_SEGMENT.get(own[0])
            segment = next((segment for segment in there if segment == self.faces.segment[index]
                            or STORY_BY_SEGMENT.get(segment) == same_story), there[0])
            self.new[segment, y % 4 * 4 + x % 4].append(index)

    def _edited_blocks(self):
        edited = set(self.new)
        edited.update(self._block_of_row(row) for row, index in self.kept.items() if not self.same[index])
        missing = np.ones(len(self.original.ids), bool)
        missing[list(self.kept)] = False
        edited.update(self._block_of_row(row) for row in np.flatnonzero(missing).tolist())
        return sorted(edited)

    # ---- one block -------------------------------------------------------------------------------
    def _new_normals(self):
        """self.normal_at {map position: normal} for the corners that moved or are new: the average of
        the faces around, those of the next blocks included so the light has no step at the edge."""
        self.normal_at = {}
        moved = (self.positions != self.source_position).any(axis=2).reshape(-1)
        if not moved.any():
            return
        points, number = np.unique(self.positions.reshape(-1, 3), axis=0, return_inverse=True)
        number = number.reshape(-1)
        a, b, c = (self.positions[:, corner].astype(np.float64) for corner in range(3))
        upwards = np.cross(c - a, b - a)   # wmx polygons are clockwise seen from above
        lengths = np.linalg.norm(upwards, axis=1, keepdims=True)
        upwards = np.divide(upwards, lengths, out=np.zeros_like(upwards), where=lengths > 0)
        sums = np.zeros((len(points), 3))
        np.add.at(sums, number, np.repeat(upwards, 3, axis=0))
        for point in np.unique(number[moved]).tolist():
            length = np.linalg.norm(sums[point])
            x, height, y = np.rint(sums[point] / length * 4096).astype(int).tolist() if length else (0, 0, 0)
            self.normal_at[tuple(points[point].tolist())] = (x, -height, -y) if length else _UP

    def _build_block(self, key):
        """Fill self.blocks[key] and self.changes[key], or self.errors[key]."""
        original = self.wmx.block(*key)
        change = BlockChange(*key)
        first_row = int(np.searchsorted(self.original.ids, face_id(*key, 0)))
        new = list(self.new.get(key, ()))
        change.added = len(new)
        faces = []
        for polygon in range(len(original.polygons)):
            index = self.kept.get(first_row + polygon)
            if index is None:
                change.removed.append(polygon)
                if new:
                    faces.append(new.pop(0))
                continue
            if not self.same[index]:
                change.edited.append(polygon)
            if len(faces) != polygon:
                change.renumbered[polygon] = len(faces)
            faces.append(index)
        faces += new
        if not faces:
            self.errors[key].append("has no face left: the game needs ground in every block")
            return
        self._check_inside(key, faces)

        vertices, normals = _Pool(original.vertices), _Pool(original.normals)
        vertex_corners, normal_corners = [], []
        for index in faces:
            for corner, position in enumerate(to_block(self.positions[index], *key).tolist()):
                vertex = normal = value = None
                moved = (self.positions[index, corner] != self.source_position[index, corner]).any()
                if self.source_row[index, corner] >= 0:
                    source_key = self._block_of_row(self.source_row[index, corner])
                    record = self.original.records[self.source_row[index, corner]]
                    source_corner = self.source_corner[index, corner]
                    if source_key == key:
                        vertex = int(record[source_corner])
                        normal = int(record[3 + source_corner])
                    elif not moved:   # a vertex on the edge, taken from the next block
                        value = tuple(self.wmx.block(*source_key).normals[record[3 + source_corner], :3].tolist())
                if moved:
                    normal, value = None, self.normal_at[tuple(self.positions[index, corner].tolist())]
                vertex_corners.append((tuple(position), vertex))
                normal_corners.append((value, normal))
        if not change.added and vertices.is_torn(vertex_corners):
            self.torn_blocks += 1
        vertex_indexes = vertices.place(vertex_corners, can_move=True)
        normal_indexes = normals.place(normal_corners)

        for name, count in (("polygons", len(faces)), ("vertices", len(vertices.items)),
                            ("normals", len(normals.items))):
            if count > MAX_COUNT:
                self.errors[key].append(f"has {count} {name}, the format allows {MAX_COUNT}")
        limits = np.iinfo(np.int16)
        if any(not limits.min <= value <= limits.max for vertex in vertices.items for value in vertex[:3]):
            self.errors[key].append("has a vertex more than 15.99 units above or below the sea")
        if key in self.errors:
            return
        records = self.records[faces]
        records[:, 0:3] = np.reshape(vertex_indexes, (-1, 3))
        records[:, 3:6] = np.reshape(normal_indexes, (-1, 3))
        self.blocks[key] = Block(records, np.array(vertices.items, np.int16), np.array(normals.items, np.int16))
        self.changes[key] = change

    def _check_inside(self, key, faces):
        """The game looks for the ground only in the block under the player, so a face must not stick
        out of its block. The few corners the original file has outside may stay there."""
        x, y = block_map_xy(*key)
        for index in faces:
            moved = (self.positions[index] != self.source_position[index]).any(axis=1)
            if (_outside(to_block(self.positions[index], *key)) & moved).any():
                self._error(index, f"sticks out of its block (X {x} to {x + 1}, Y {-y} to {-y - 1}), and the player "
                                   "cannot stand on that part: cut it along the edge of the block", key)

    # ---- warnings --------------------------------------------------------------------------------
    def _warn_about_polygons(self):
        crowded = []
        for key, change in self.changes.items():
            vertices = len(self.blocks[key].vertices)
            if vertices > NEAR_DRAW_VERTICES >= len(self.wmx.block(*key).vertices):
                crowded.append(f"{_where(*key)} ({vertices})")
            if change.removed:
                text = f"polygon(s) {_list(change.removed)} removed"
                if change.renumbered:
                    text += f", {len(change.renumbered)} others have a new index"
                self.warnings.append(f"{_where(*key)}: {text}. Draw points refer to polygons by index")
        if crowded:
            self.warnings.append(f"more than {NEAR_DRAW_VERTICES} vertices, so the game draws the block with the "
                                 f"slower routine of the distant ones: {_list(crowded)}")
        if self.torn_blocks:
            self.warnings.append(f"in {self.torn_blocks} block(s), vertices moved away from faces that shared them: "
                                 "there are holes. Import the .glb in Blender with Merge Vertices ticked")
        added = [index for faces in self.new.values() for index in faces]
        x, y = self.positions[added][..., 0], self.positions[added][..., 2]
        area = (x[:, 1] - x[:, 0]) * (y[:, 2] - y[:, 0]) - (y[:, 1] - y[:, 0]) * (x[:, 2] - x[:, 0])
        if (area < 0).any():
            self.warnings.append(f"{int((area < 0).sum())} new face(s) look down: the game does not show them from "
                                 "above, nor lets anyone walk on them (Blender: Mesh > Normals > Flip)")

    def _warn_about_seams(self, result):
        """Edge vertices a block shared with the next one, moved in only one of them."""
        cracks = Counter()
        for key in self.changes:
            after = set(_map_points(result, key))
            edge = [point for point in _map_points(self.wmx, key)
                    if point not in after and (point[0] % BLOCK_UNITS == 0 or point[2] % BLOCK_UNITS == 0)]
            if not edge:
                continue
            for other in _neighbours(*key, self.wmx.segment_count):
                cracks[key, other] += len(set(edge).intersection(_map_points(result, other)))
        for (key, other), count in cracks.items():
            if count:
                self.warnings.append(f"{_where(*key)}: {count} edge vertices moved without those of "
                                     f"{_where(*other)} that touched them: there is a crack between the two")

    def _warn_about_story_copies(self):
        edited = {segment for segment, _block in self.changes}
        for state in STORY_STATES:
            for cell, segment in state.segment_of_cell().items():
                if state.used and segment < self.wmx.segment_count and (cell in edited) != (segment in edited):
                    done, other = (cell, segment) if cell in edited else (segment, cell)
                    self.warnings.append(f"segment {done} changed, not segment {other}: the game shows {segment} "
                                         f"there for {state.label}, else {cell}")


class _Pool:
    """The vertices, or the normals, of a block. Those still used keep their index, new ones take the
    free indexes, and what nobody uses any more is removed."""

    def __init__(self, items):
        self.items = [tuple(item) for item in items.tolist()]

    def _unmoved(self, value, index):
        return index is not None and value in (None, self.items[index][:3])

    def is_torn(self, corners):
        """Whether a vertex moved for some of its corners only."""
        stayed = {index for value, index in corners if self._unmoved(value, index)}
        return any(index in stayed for value, index in corners if not self._unmoved(value, index))

    def place(self, corners, can_move=False):
        """corners: (value, index it had or None); a value of None is the one it had. Returns the index
        of each corner. With can_move, an item that all its corners left moves with them."""
        places = {item[:3]: index for index, item in reversed(list(enumerate(self.items)))}
        indexes = [index if self._unmoved(value, index) else places.get(value) for value, index in corners]
        used = {index for index in indexes if index is not None}
        waiting = [number for number, index in enumerate(indexes) if index is None]
        if can_move:
            for number in waiting:
                value, index = corners[number]
                if value not in places and index is not None and index not in used:
                    self.items[index] = (*value, self.items[index][3])
                    places[value] = index
                    used.add(index)
        free = [index for index in range(len(self.items)) if index not in used]
        for number in waiting:
            value, _index = corners[number]
            if value not in places:
                if free:
                    places[value] = free.pop(0)
                    self.items[places[value]] = (*value, 0)
                else:
                    places[value] = len(self.items)
                    self.items.append((*value, 0))
                used.add(places[value])
            indexes[number] = places[value]
        kept = sorted(used)
        self.items = [self.items[index] for index in kept]
        new_index = {index: new for new, index in enumerate(kept)}
        return [new_index[index] for index in indexes]


def _shape(*corner_values):
    """What identifies a triangle by its corners' values (positions, UVs...), whatever their order."""
    return tuple(sorted(tuple(corner) for corner in np.hstack(corner_values).tolist()))


def _outside(stored):
    """For each stored position, whether it is out of the block's square."""
    return (stored[:, 0] < 0) | (stored[:, 0] > BLOCK_UNITS) | (stored[:, 2] > 0) | (stored[:, 2] < -BLOCK_UNITS)


def _map_points(wmx, key):
    """The vertices of a block on the map, whose opposite sides are joined."""
    points = to_map(wmx.block(*key).vertices, *key) % (MAP_WIDTH * BLOCK_UNITS, 1 << 32, MAP_HEIGHT * BLOCK_UNITS)
    return [tuple(point) for point in points.tolist()]


def _neighbours(segment, block, segment_count):
    """The blocks the game can draw next to a block: those of its story state, else of the base map;
    for a base block, also those of the story segments around it."""
    x, y = block_map_xy(segment, block)
    own_state = STORY_BY_SEGMENT.get(segment)
    for dx, dy in ((dx, dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dx or dy):
        other_x, other_y = (x + dx) % MAP_WIDTH, (y + dy) % MAP_HEIGHT
        cell, index = other_y // 4 * MAP_COLUMNS + other_x // 4, other_y % 4 * 4 + other_x % 4
        if own_state:
            yield own_state.segment_of_cell().get(cell, cell), index
            continue
        yield cell, index
        for state in STORY_STATES:
            story = state.segment_of_cell()
            if state.used and cell in story and segment not in story and story[cell] < segment_count:
                yield story[cell], index


def _list(values):
    return ", ".join(map(str, values[:12])) + (", ..." if len(values) > 12 else "")
