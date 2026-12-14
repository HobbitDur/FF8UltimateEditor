"""Battle model textures (.dat texture section) as PIL images, without Qt.

One image per 4/8bpp TIM, the way the game shows it: real per-texel alpha from the CLUT word
(0x0000 transparent, any other word opaque: monster faces do not enable ABE, so STP texels are
opaque). A character / weapon TIM is drawn on a 128 x 128 canvas at its place in the texture
page, the layout its geometry's UVs address.

Shared by Ifrit's viewer (IfritManager._analyze_native wraps these images in QPixmaps) and the
glTF export (GUI and CLI alike), so both show the same pixels.
"""
from typing import List, Optional, Sequence, Tuple

from PIL import Image

from FF8GameData.monsterdata import EntityType
from FF8GameData.tim.timfile import PalettedTim, decode_tim, force_opaque

# character / weapon textures: drawn at their place on a 128 x 128 canvas
PLACED_TEXTURE_TYPES = (EntityType.CHARACTER, EntityType.CHARACTER_NO_WEAPON, EntityType.WEAPON,
                        EntityType.WEAPON_NO_ANIM)
PLACED_TEXTURE_SIZE = 128


def texture_place(image_x: int, image_y: int) -> Tuple[int, int]:
    """Top-left corner of a placed (character / weapon) TIM on its 128 x 128 canvas."""
    return image_x % PLACED_TEXTURE_SIZE, image_y % PLACED_TEXTURE_SIZE


def decode_texture_images(tims: Sequence[Tuple[bytes, PalettedTim]], placed: bool) -> Optional[List[Image.Image]]:
    """The RGBA image of each (raw bytes, PalettedTim) pair, None when one does not decode."""
    images = []
    for raw, tim in tims:
        decoded = decode_tim(raw, 0, palette_index=0)
        if decoded is None:
            return None
        image = force_opaque(decoded.image)
        if placed:
            canvas = Image.new('RGBA', (PLACED_TEXTURE_SIZE, PLACED_TEXTURE_SIZE), (0, 0, 0, 0))
            canvas.paste(image, texture_place(tim.image_x, tim.image_y))
            image = canvas
        images.append(image)
    return images


def section_tims(enemy) -> Optional[List[Tuple[bytes, PalettedTim]]]:
    """The (raw bytes, PalettedTim) TIMs of the enemy's parsed (in-memory) texture section,
    None when it has none or one is not a plain 4/8bpp TIM."""
    entries = (getattr(enemy, 'texture_data', None) or {}).get('texture_data') or []
    tims = [(bytes(entry['data']), PalettedTim.parse(bytes(entry['data']))) for entry in entries]
    if not tims or any(tim is None for _raw, tim in tims):
        return None
    return tims


def battle_texture_images(enemy) -> List[Image.Image]:
    """The textures of a parsed battle model (MonsterAnalyser), from its in-memory texture
    section: what the glTF export embeds. Empty when the model has no readable 4/8bpp TIM."""
    tims = section_tims(enemy)
    if tims is None:
        return []
    placed = getattr(enemy, 'entity_type', None) in PLACED_TEXTURE_TYPES
    return decode_texture_images(tims, placed) or []
