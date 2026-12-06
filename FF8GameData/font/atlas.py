"""FF8 menu font atlas: turn FF8 code bytes into glyph images, for the tools' text previews.

menu_draw_text (0x4BDE30) emits one 12x12 textured quad per printable code:

    cell = code - 0x20
    U    = 12 * (cell % 21)
    V    = 12 * (cell / 21)

(the exe packs both into one u16 as ``12 * ((cell % 21) | (cell / 21) << 8)``,
which is the same thing). The atlas is therefore 21 columns of 12x12 glyphs. A code
after a lead byte 0x19-0x1B is glyph ``224 * table + cell`` (table = lead - 0x18), the
extended tables of the Japanese font.

The pictures are the ones the PC game draws (see FF8GameData.font.lowresfont / hiresfont):

- low resolution, ``menu/sysfnt.TEX`` (Japanese: or sysfnt_even/_odd.TEX), 12 px;
- high resolution, ``menu/hires/sysfld00+01.TEX`` (Japanese: sysevn00-03 + sysodd00-03),
  24 px, what FF8 Steam shows by default (FFNx's ``ff8_high_res_font``).

The game still places the glyphs on its 12 px grid in high resolution, only the textures
are finer: a preview drawn at scale 2 takes the 24 px glyphs at twice the pen positions.
Each texture has a palette per text colour ({White} = 7 is the engine default); the blink
colours reuse their base palette.
"""
import os

from PIL import Image

from FF8GameData.font.hiresfont import CELL as HIRES_GLYPH_SIZE, HiresFont
from FF8GameData.font.lowresfont import LowresFont

GLYPH_SIZE = 12  # Each atlas cell is 12x12 pixels
ATLAS_COLUMNS = 21  # menu_draw_text divides/modulos the cell index by 21
FIRST_CODE = 0x20  # Cell 0 is FF8 code 0x20
TABLE_SIZE = 224  # glyphs per table: a lead byte 0x19-0x1B adds 224 per table
NB_PALETTE = 8  # the 8 sysfnt base colours

_LOWRES_NAMES = ("sysfnt.TEX", "sysfnt_even.TEX", "sysfnt_odd.TEX")
_HIRES_NAMES = ("sysfld00.TEX", "sysevn00.TEX")


def _find(folder, name):
    """The file of that name in folder whatever its case, or None."""
    if not folder or not os.path.isdir(folder):
        return None
    for entry in os.listdir(folder):
        if entry.lower() == name.lower():
            return os.path.join(folder, entry)
    return None


def glyph_id(code, table=0):
    """The glyph of an FF8 code byte (after lead byte 0x18 + table for table > 0)."""
    return TABLE_SIZE * table + code - FIRST_CODE


class FontAtlas:
    """Glyph images of the game font, low and/or high resolution, cached per (glyph, colour, scale)."""

    def __init__(self, lowres=None, hires=None):
        self.lowres = lowres  # LowresFont with a texture attached, or None
        self.hires = hires    # HiresFont, or None
        self._cache = {}

    @property
    def has_hires(self):
        return self.hires is not None

    @property
    def japanese(self):
        return (self.lowres or self.hires).japanese

    @classmethod
    def from_file(cls, tex_path, japanese=False):
        """A low-resolution font texture (sysfnt.TEX...)."""
        lowres = LowresFont(japanese)
        lowres.attach(tex_path)
        return cls(lowres)

    @classmethod
    def from_folder(cls, folder, japanese=False, hires=True):
        """The font of a menu folder: sysfnt.TEX (Japanese: or sysfnt_even/_odd.TEX) and, when
        ``hires``, its hires/ folder's textures. None when neither is there (or they are not a font
        of that kind). ``japanese`` is the caller's choice (its character table), never guessed."""
        lowres = None
        for name in _LOWRES_NAMES if japanese else _LOWRES_NAMES[:1]:
            path = _find(folder, name)
            if path is None:
                continue
            try:
                lowres = lowres or LowresFont(japanese)
                lowres.attach(path)
            except (OSError, ValueError):
                continue
        if lowres is not None and not lowres.textures:
            lowres = None
        hires_font = None
        if hires:
            for name in _HIRES_NAMES:
                path = _find(_find(folder, "hires"), name)
                if path is None:
                    continue
                try:
                    font = HiresFont.from_path(path)
                except (OSError, ValueError):
                    continue
                if font.japanese == japanese:
                    hires_font = font
                    break
        if lowres is None and hires_font is None:
            return None
        return cls(lowres, hires_font)

    def glyph(self, code, color=7, table=0, scale=1):
        """The RGBA image of an FF8 code byte, ``12 * scale`` px square, or None if no texture holds
        it. At scale 2 it is the 24 px high-resolution glyph when that font is loaded."""
        key = (code, color, table, scale)
        if key not in self._cache:
            self._cache[key] = self._make(glyph_id(code, table), color, scale)
        return self._cache[key]

    def _make(self, glyph, color, scale):
        if glyph < 0:
            return None
        size = GLYPH_SIZE * scale
        if self.hires is not None and scale > 1 and self.hires.has_letter(glyph):
            image = self.hires.letter_image(glyph, color)
            return image if image.width == size else image.resize((size, size), Image.Resampling.LANCZOS)
        if self.lowres is not None and self.lowres.has_letter(glyph):
            image = self.lowres.letter_image(glyph, color)
            # the font's alpha is a 1-bit mask (0 / 254): opaque wherever drawn
            alpha = image.getchannel("A").point(lambda a: 255 if a else 0)
            image.putalpha(alpha)
            return image if scale == 1 else image.resize((size, size), Image.Resampling.NEAREST)
        if self.hires is not None and self.hires.has_letter(glyph):
            return self.hires.letter_image(glyph, color).resize((size, size), Image.Resampling.BOX)
        return None

    def draw_layout(self, target: Image.Image, layout, origin_x=0, origin_y=0, scale=1):
        """Blit every glyph of a TextLayout onto target. The layout is in the game's 12 px units:
        pen positions and the origin are multiplied by ``scale`` (2 = the high-resolution glyphs).

        Returns the number of glyphs that had no atlas cell (drawn by the caller
        as a fallback if it wants one)."""
        missing = 0
        for glyph in layout.glyphs:
            image = self.glyph(glyph.code, glyph.color, getattr(glyph, "table", 0), scale)
            if image is None:
                missing += 1
                continue
            target.alpha_composite(image, ((origin_x + glyph.x) * scale, (origin_y + glyph.y) * scale))
        return missing


__all__ = ["ATLAS_COLUMNS", "FIRST_CODE", "FontAtlas", "GLYPH_SIZE", "HIRES_GLYPH_SIZE", "TABLE_SIZE",
           "glyph_id"]
