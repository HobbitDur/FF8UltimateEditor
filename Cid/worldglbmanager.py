"""The world map to .glb and back, as the Cid window and the command line both run it (Qt-free).

The work itself is in FF8GameData/world; here are the files it needs, the part of the map to export and
the draw points an import can break.
"""
from pathlib import Path

from Cid.worlddrawsection import WorldDrawSection
from Cid.worldlandmarks import read_landmarks
from FF8GameData.world.wmxfile import (
    BASE_SEGMENTS, MAP_COLUMNS, MAP_HEIGHT, MAP_WIDTH, STORY_BY_SEGMENT, STORY_STATES, WmxFile, block_map_xy,
)

FIRST_WORLD_DRAW_ID = 129
DEFAULT_RADIUS = 6


class WorldGlbManager:
    def __init__(self, game_data, wmx_path, wmset_path="", texl_path=""):
        """wmset is looked for next to wmx.obj when not given, texl next to either."""
        self.game_data = game_data
        self.wmx_path = Path(wmx_path)
        self.wmset_path = Path(wmset_path) if wmset_path else (
            _first_beside([self.wmx_path], "wmsetus.obj", "wmset??.obj"))
        self.texl_path = Path(texl_path) if texl_path else _first_beside([self.wmx_path, self.wmset_path], "texl.obj")
        self.wmx = WmxFile(self.wmx_path.read_bytes())

    def landmarks(self):
        """(name, block x, block y) of the places wmset names."""
        if self.wmset_path is None:
            raise ValueError("wmsetxx.obj is needed, and is not next to wmx.obj")
        return read_landmarks(self.wmset_path.read_bytes(), self.game_data)

    # ---- export ----------------------------------------------------------------------------------
    def select_segments(self, around="", radius=DEFAULT_RADIUS, numbers="", story=()):
        """The segments to export: those within `radius` blocks of `around` (a place, or "x,y" in
        blocks), else those of `numbers` ("264,300-303", "all" for the story ones too), else the base
        map. story: names of STORY_STATES whose segments replace those of the base map."""
        if around:
            x, y = self._position(around)
            segments = [cell for cell in range(BASE_SEGMENTS)
                        if cell % MAP_COLUMNS * 4 < x + radius and x - radius < cell % MAP_COLUMNS * 4 + 4
                        and cell // MAP_COLUMNS * 4 < y + radius and y - radius < cell // MAP_COLUMNS * 4 + 4]
        elif numbers.strip().lower() == "all":
            segments = range(self.wmx.segment_count)
        elif numbers.strip():
            segments = self._parse_numbers(numbers)
        else:
            segments = range(BASE_SEGMENTS)
        replaced = {}
        for name in story:
            state = next((state for state in STORY_STATES if state.name == name), None)
            if state is None:
                raise ValueError(f'unknown story state "{name}": use {", ".join(s.name for s in STORY_STATES)}')
            replaced.update(state.segment_of_cell())
        return sorted({replaced.get(segment, segment) for segment in segments})

    def _position(self, around):
        landmarks = self.landmarks()
        for name, x, y in landmarks:
            if name.lower() == around.strip().lower():
                return x, y
        try:
            x, y = (float(value) for value in around.split(","))
        except ValueError:
            names = ", ".join(sorted({name for name, _x, _y in landmarks}))
            raise ValueError(f'unknown place "{around}": use x,y in blocks or one of {names}') from None
        if not (0 <= x < MAP_WIDTH and 0 <= y < MAP_HEIGHT):
            raise ValueError(f"{around} is outside the map ({MAP_WIDTH} x {MAP_HEIGHT} blocks)")
        return x, y

    def _parse_numbers(self, numbers):
        segments = []
        for part in numbers.split(","):
            first, _dash, last = part.partition("-")
            try:
                first, last = int(first), int(last or first)
            except ValueError:
                raise ValueError(f'"{part.strip()}" is not a segment number (264) or a range (300-303)') from None
            if not 0 <= first <= last < self.wmx.segment_count:
                raise ValueError(f"segments go from 0 to {self.wmx.segment_count - 1}: {part.strip()}")
            segments += range(first, last + 1)
        return segments

    def export_glb(self, output_path, segments):
        """Returns the number of faces written."""
        from FF8GameData.world.worldexport import export_world_glb
        labels = {}
        for name, x, y in self.landmarks():
            labels.setdefault(int(y) // 4 * MAP_COLUMNS + int(x) // 4, name)
        labels.update({segment: state.label for segment, state in STORY_BY_SEGMENT.items()})
        if self.texl_path is None:
            raise ValueError("texl.obj (the textures of the ground) is needed, and is not next to wmx.obj")
        return export_world_glb(self.wmx, self.wmset_path.read_bytes(), self.texl_path.read_bytes(), segments,
                                output_path, labels)

    # ---- import ----------------------------------------------------------------------------------
    def import_glb(self, glb_path):
        """An ImportResult: nothing is written before save()."""
        from FF8GameData.world.worldimport import import_world_glb
        result = import_world_glb(self.wmx, glb_path)
        if self.wmset_path is not None:
            result.warnings[:0] = self._draw_point_warnings(result.changes)
        return result

    def _draw_point_warnings(self, changes):
        section = WorldDrawSection()
        section.load(str(self.wmset_path))
        points = {}
        for index, (x, y, polygon, _padding) in enumerate(section.records):
            if x or y or polygon:   # the last record is not used
                points.setdefault((x & 0x7F, 2 * y + (x >> 7)), []).append((index + FIRST_WORLD_DRAW_ID, polygon))
        warnings = []
        for change in changes:
            for draw_id, polygon in points.get(block_map_xy(change.segment, change.block), ()):
                where = f"draw point {draw_id}: its polygon {polygon} of segment {change.segment}, block {change.block}"
                if polygon in change.removed:
                    warnings.append(f"{where} was removed, place it again in Cid")
                elif polygon in change.renumbered:
                    warnings.append(f"{where} is now {change.renumbered[polygon]}, change its Triangle in Cid")
        return warnings

    @staticmethod
    def save(result, output_path):
        Path(output_path).write_bytes(result.wmx.data)


def _first_beside(paths, *patterns):
    """The first file matching one of the patterns in the folder of one of these paths, or None."""
    return next((found for path in paths if path for pattern in patterns for found in sorted(path.parent.glob(pattern))),
                None)


def describe_segments(segments):
    """For the messages of the window and of the command line."""
    story = sum(segment >= BASE_SEGMENTS for segment in segments)
    return f"{len(segments)} segment(s)" + (f", {story} of them for the story" if story else "")
