"""The textures of the world map, as numpy RGBA images (no Qt): the low-resolution ones, the sea and
the roads from wmsetxx.obj, the detailed ground and towns from texl.obj.

Low-resolution page placement verified against FFNx's ff8_wm_texl_palette_upload_vram.
"""
import struct

from FF8GameData.tim.timfile import PalettedTim

TEXL_PAGE_STRIDE = 0x12800


def section_bytes(data, index):
    if len(data) < 192 or not 0 <= index < 47:
        raise ValueError('Truncated wmset header')
    start, end = struct.unpack_from('<II', data, index * 4)
    if not 192 <= start < end <= len(data):
        raise ValueError(f'Invalid wmset section {index}')
    return bytes(data[start:end])


def _tim_entries(data):
    if len(data) < 8:
        raise ValueError('Missing texture archive')
    first = struct.unpack_from('<I', data)[0]
    if not 8 <= first <= len(data) or first % 4 or first > 1024:
        raise ValueError('Invalid texture offset table')
    offsets = []
    for pos in range(0, first, 4):
        offset = struct.unpack_from('<I', data, pos)[0]
        if not offset:
            break
        if not first <= offset < len(data) or (offsets and offset <= offsets[-1]):
            raise ValueError('Invalid texture offset')
        offsets.append(offset)
    offsets.append(len(data))
    result = []
    for start, end in zip(offsets, offsets[1:]):
        raw = data[start:end]
        if len(raw) < 32 or struct.unpack_from('<I', raw)[0] != 0x10:
            raise ValueError('Invalid TIM texture')
        flags, clut_size = struct.unpack_from('<II', raw, 4)
        if (flags & 3) not in (0, 1) or not (flags & 8):
            raise ValueError('Expected a paletted world texture')
        _, _, cw, ch = struct.unpack_from('<HHHH', raw, 12)
        if not cw or not ch or cw * ch > 65536 or clut_size != 12 + cw * ch * 2:
            raise ValueError('Invalid texture palette')
        pixel_pos = 8 + clut_size
        if pixel_pos + 12 > len(raw):
            raise ValueError('Truncated TIM palette')
        size, _, _, width, height = struct.unpack_from('<IHHHH', raw, pixel_pos)
        if not 0 < width <= 1024 or not 0 < height <= 512 or size != 12 + width * height * 2 or pixel_pos + size > len(raw):
            raise ValueError('Truncated TIM pixels')
        tim = PalettedTim.parse(raw)
        if tim is None:
            raise ValueError('Could not decode world texture')
        result.append(tim)
    return result


class WorldTextureSet:
    """The textures of a wmsetxx.obj."""

    def __init__(self, data):
        self.world = _tim_entries(section_bytes(data, 37))
        self.roads = _tim_entries(section_bytes(data, 38))
        if len(self.world) < 24 or len(self.roads) < 1:
            raise ValueError('Missing terrain, sea or road textures')
        for tim in self.world[:8]:
            if tim.bpp != 0 or (tim.width, tim.height) != (256, 128) or sum(map(len, tim.clut_rows)) < 512:
                raise ValueError('Unsupported low-resolution terrain page')

    @staticmethod
    def _rgba(tim, palette=0, count=None):
        import numpy as np
        words = np.asarray([word for row in tim.clut_rows for word in row], dtype=np.uint16)
        count = count or (16 if tim.bpp == 0 else 256)
        words = words[palette * count:(palette + 1) * count]
        indices = np.frombuffer(tim.indices, dtype=np.uint8).reshape(tim.height, tim.width)
        if len(words) != count or int(indices.max()) >= count:
            raise ValueError('Invalid texture palette indices')
        rgba = np.empty((count, 4), dtype=np.uint8)
        for channel in range(3):
            rgba[:, channel] = np.rint(((words >> (channel * 5)) & 31) * (255. / 31))
        # STP is not transparency for these opaque terrain faces. Only zero is clear.
        rgba[:, 3] = np.where(words == 0, 0, 255)
        return rgba[indices]

    def land(self):
        """{(texl page, palette): low-resolution 128x128 image}"""
        pages = {}
        for page in range(16):
            # Two 128x128 pages per TIM: the right half uses CLUTs 16..31.
            # wmx UVs address 256x256 texl pages, so the low-res UV scale is 1/2.
            tim = self.world[(page // 4) * 2 + ((page // 2) & 1)]
            half = page & 1
            for palette in range(16):
                rgba = self._rgba(tim, half * 16 + palette, 16)
                pages[page, palette] = rgba[:, half * 128:(half + 1) * 128]
        return pages

    def sea(self):
        """The eight 64x64 sea and coast textures, side by side as the sea UVs address them."""
        return self._composite(self.world[16:24])

    def road(self):
        """The road, railway and bridge textures, side by side as the road UVs address them."""
        return self._composite(self.roads)

    def _composite(self, tims):
        import numpy as np
        points = [(tim.image_x * (4 if tim.bpp == 0 else 2), tim.image_y) for tim in tims]
        left, top = min(x for x, y in points), min(y for x, y in points)
        width = max(x + tim.width for (x, y), tim in zip(points, tims)) - left
        height = max(y + tim.height for (x, y), tim in zip(points, tims)) - top
        if width > 2048 or height > 1024:
            raise ValueError('Invalid composite texture bounds')
        result = np.zeros((height, width, 4), dtype=np.uint8)
        for (x, y), tim in zip(points, tims):
            result[y - top:y - top + tim.height, x - left:x - left + tim.width] = self._rgba(tim)
        return result


def texl_page(data, page, palette):
    """One 256x256 page of texl.obj with one of its 16 palettes."""
    tim = PalettedTim.parse(data[page * TEXL_PAGE_STRIDE:(page + 1) * TEXL_PAGE_STRIDE])
    if tim is None or tim.bpp != 1 or (tim.width, tim.height) != (256, 256):
        raise ValueError(f'texl.obj has no valid texture page {page}')
    return WorldTextureSet._rgba(tim, palette)
