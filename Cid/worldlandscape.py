"""Read-only terrain metadata and low-resolution world textures from wmset.

Format references: FF8ModdingWiki worldmap-wmsetxx-file-format and Deling's
WmxFile/MapPoly. The texture decoding itself is in FF8GameData/world/worldtextures.py,
shared with the world map's .glb export. Live previews decode the loaded game files;
the bundled default map is a rendered reference image.
"""
import struct

from FF8GameData.world.worldtextures import WorldTextureSet, section_bytes


GROUND_NAMES = {
    0: 'Forest', 1: 'Frosted forest', 2: 'Grandidi forest', 3: 'Forest',
    4: 'Balamb forest', 5: 'Trabia forest', 6: 'Grassland', 7: 'Dirt / badlands',
    8: 'Desert', 9: 'Snow', 10: 'Beach / shallows', 12: 'Esthar streets',
    14: 'Plateau', 15: 'Grassland mountain edge', 16: 'Mountain edge',
    17: 'Snowy mountain edge', 18: 'Tundra', 23: 'Tundra mountain edge',
    24: 'Balamb mountain edge', 25: 'Esthar border terrain', 27: 'Railway',
    28: 'Road / town', 29: 'Inaccessible terrain', 31: 'Lake',
    32: 'Coastal water', 33: 'Offshore water', 34: 'Sea',
}
REGION_NAMES = {
    0: 'Balamb', 1: 'Dollet', 2: 'Timber', 3: 'Galbadia Garden area',
    4: 'Deling City area', 6: 'Winhill', 7: 'Centra', 8: 'Trabia',
    9: 'Shumi Village area', 10: 'Esthar', 11: 'North Esthar',
    12: 'Esthar southern island', 13: 'South Esthar', 14: 'Cactuar Island',
    15: 'Island Closest to Hell', 17: 'Winter Island',
    18: 'Island Closest to Heaven', 19: 'Central / NW Galbadia', 255: 'Sea',
}


class WorldLandscape:
    def __init__(self, data, game_data):
        self.names = {item['id']: item['name'] for item in game_data.field_data_json['field']}
        self.regions, self.locations = b'', b''
        for index, attribute in ((1, 'regions'), (18, 'locations')):
            try:
                grid = section_bytes(data, index)
                if len(grid) >= 768:
                    setattr(self, attribute, grid[:768])
            except ValueError:
                pass
        self.textures, self.texture_error = None, ''
        try:
            self.textures = WorldTextures(data)
        except (ValueError, IndexError, struct.error) as error:
            self.texture_error = str(error)

    def location_at(self, x, y):
        if not (0 <= x < 128 and 0 <= y < 96):
            return {}
        index = int(y) // 4 * 32 + int(x) // 4
        region = self.regions[index] if self.regions else None
        location = self.locations[index] if self.locations else None
        return dict(region=region, region_name=REGION_NAMES.get(region, 'Unknown region'),
                    location=location, location_name=self.names.get(location, '') if location else '')


class WorldTextures(WorldTextureSet):
    """The wmset textures as Qt images, for the map preview."""

    def images(self):
        """QImages are safe to create/render in the background worker; no QPixmaps."""
        import numpy as np
        from PyQt6.QtGui import QImage

        def image(rgba):
            rgba = np.ascontiguousarray(rgba)
            return QImage(rgba.data, rgba.shape[1], rgba.shape[0], rgba.strides[0], QImage.Format.Format_RGBA8888).copy()

        return {key: image(rgba) for key, rgba in self.land().items()}, image(self.sea()), image(self.road())
