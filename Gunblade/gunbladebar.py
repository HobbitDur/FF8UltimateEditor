"""The Renzokuken trigger bar drawn as the game draws it (Renzokuken_DrawTriggerWindow @0x4BAB00; the
state comes from FF8GameData.dat.gunbladesim.bar_state): a 320x240 RGBA screen, transparent but for
the bar. The game's sprites (icon.sp1 with the icon.TEX beside it: the bracket, "Trigger!", "N Hit!",
"Perfect!!") and its window box when they were opened, else plain shapes and text."""
import os

from PIL import Image, ImageChops, ImageDraw

from FF8GameData.dat.gunbladesim import (BLOCK_BOTTOM, BLOCK_EDGE, BLOCK_TAIL, BLOCK_TOP, BRACKET_ICON, BRACKET_XS,
                                         BRACKET_Y, CLIP, FLASH_BOX, FRAME_LINES, GREY, PERFECT_ICON, RESULT_Y,
                                         SCREEN_HEIGHT, SCREEN_WIDTH, STRIP, TRIGGER_ICON, TRIGGER_POS, WINDOW_BOX,
                                         YELLOW, YELLOW_PALETTE, HITS_ICON)

ICON_SP1 = "icon.sp1"


class BarSprites:
    """icon.sp1 and its icon.TEX: the sprites the bar draws, each one at a palette offset."""

    def __init__(self, sp1_path):
        from FF8GameData.tex.texfile import TexFile
        from Minimog.minimogmanager import MinimogManager
        tex_path = os.path.join(os.path.dirname(sp1_path), "icon.TEX")
        if not os.path.exists(tex_path):
            raise FileNotFoundError(f"icon.TEX (the pixels icon.sp1 points at) is not beside it: {tex_path}")
        self.sprites = MinimogManager()
        self.sprites.load_file(sp1_path)
        self.texture = TexFile.read(tex_path)
        self._palettes = {}
        self._icons = {}
        try:
            from Shiva.ShivaSeedTest.seedscreen import MenuIcons
            self.window = MenuIcons(sp1_path)        # the window box's fill and bevel
        except Exception:   # noqa: BLE001 - a plain box then
            self.window = None

    def _palette(self, index):
        index = max(0, min(index, self.texture.num_palettes - 1))
        if index not in self._palettes:
            self._palettes[index] = self.texture.to_image(index).convert("RGBA")
        return self._palettes[index]

    def icon(self, icon_id, palette_offset=0):
        """(image, dx, dy) of an icon drawn as BattleUI_DrawIconSpriteById draws it (its quads' own
        palettes + palette_offset), or None."""
        key = (icon_id, palette_offset)
        if key not in self._icons:
            self._icons[key] = None
            if icon_id < len(self.sprites.icons):
                icon = self.sprites.icons[icon_id]
                min_x, min_y, max_x, max_y = icon.bounding_box()
                if max_x > min_x and max_y > min_y:
                    image = Image.new("RGBA", (max_x - min_x, max_y - min_y))
                    for quad in icon.quads:
                        # the game keeps the quad's CLUT bits 0x7CF and adds the palette offset
                        palette = (quad.clut & 0x7CF) // 64 + palette_offset
                        crop = self._palette(palette).crop((quad.u, quad.v, quad.u + quad.width,
                                                            quad.v + quad.height))
                        image.alpha_composite(crop, (quad.dx - min_x, quad.dy - min_y))
                    self._icons[key] = (image, min_x, min_y)
        return self._icons[key]


def _fallback_text(icon_id):
    if icon_id == TRIGGER_ICON:
        return "Trigger!"
    if icon_id == PERFECT_ICON:
        return "Perfect!!"
    if icon_id is not None and icon_id >= HITS_ICON:
        return f"{icon_id - HITS_ICON} Hit!"
    return ""


def _draw_icon(screen, sprites, icon_id, x, y, palette_offset=0, colour=(255, 255, 255, 255)):
    icon = sprites.icon(icon_id, palette_offset) if sprites is not None else None
    if icon is not None:
        image, dx, dy = icon
        screen.alpha_composite(image, (x + dx, y + dy))
        return
    draw = ImageDraw.Draw(screen)
    if icon_id == BRACKET_ICON:
        draw.rectangle((x - 1, y, x, y + 23), fill=colour)
        draw.line((x - 3, y, x + 2, y), fill=colour)
        draw.line((x - 3, y + 23, x + 2, y + 23), fill=colour)
        return
    text = _fallback_text(icon_id)
    width = draw.textlength(text)
    draw.text((x - width / 2, y + 6), text, fill=colour)


def _gradient(width, height, start, end=(0, 0, 0)):
    """A horizontal gouraud strip from start (left) to end (right), as the GPU shades a G4 quad."""
    strip = Image.new("RGB", (width, 1))
    for column in range(width):
        t = column / max(1, width - 1)
        strip.putpixel((column, 0), tuple(round(a + (b - a) * t) for a, b in zip(start, end)))
    return strip.resize((width, height))


def _add(screen, image, x, y):
    """Additive blend (the GPU's B+F) of an RGB image onto the screen at (x, y)."""
    box = (x, y, x + image.width, y + image.height)
    region = screen.crop(box).convert("RGB")
    added = ImageChops.add(region, image.convert("RGB"))
    alpha = screen.crop(box).getchannel("A")
    screen.paste(Image.merge("RGBA", (*added.split(), alpha)), box)


def _draw_window_box(screen, sprites):
    x, y, width, height = WINDOW_BOX
    window = getattr(sprites, "window", None)
    if window is not None:
        from Shiva.ShivaSeedTest.seedscreen import _draw_window
        _draw_window(screen, WINDOW_BOX, window)
        return
    draw = ImageDraw.Draw(screen)
    draw.rectangle((x, y, x + width - 1, y + height - 1), fill=(70, 72, 82, 235), outline=(160, 160, 160, 255))


def render_bar(state, sprites=None) -> Image.Image:
    """The 320x240 screen with the bar at this BarState (gunbladesim.bar_state), transparent elsewhere."""
    screen = Image.new("RGBA", (SCREEN_WIDTH, SCREEN_HEIGHT))
    _draw_window_box(screen, sprites)
    draw = ImageDraw.Draw(screen)
    x, y, width, height = STRIP
    draw.rectangle((x, y, x + width - 1, y + height - 1), fill=(0, 0, 0, 255))
    line = (YELLOW if state.trigger else GREY) + (255,)
    for x, y, width, height in FRAME_LINES:
        draw.rectangle((x, y, x + width - 1, y + height - 1), fill=line)
    # the blocks, clipped to the strip's draw area: the tail (opaque), then its edge added
    bar = Image.new("RGBA", (SCREEN_WIDTH + 2 * 128 + BLOCK_TAIL, SCREEN_HEIGHT), (0, 0, 0, 0))
    bar.paste(screen, (128, 0))
    height = BLOCK_BOTTOM - BLOCK_TOP
    for block in sorted(state.blocks, key=lambda block: -block.x):
        bar.paste(_gradient(BLOCK_TAIL, height, block.tail).convert("RGBA"), (block.x + 128, BLOCK_TOP))
        _add(bar, _gradient(BLOCK_EDGE, height, block.edge), block.x + 128, BLOCK_TOP)
    clip_x, clip_y, clip_w, clip_h = CLIP
    screen.paste(bar.crop((clip_x + 128, clip_y, clip_x + 128 + clip_w, clip_y + clip_h)), (clip_x, clip_y))
    if state.result_icon is not None:
        result = Image.new("RGBA", (SCREEN_WIDTH, SCREEN_HEIGHT))
        _draw_icon(result, sprites, state.result_icon, state.result_x, RESULT_Y)
        clipped = result.crop((clip_x, clip_y, clip_x + clip_w, clip_y + clip_h))
        screen.alpha_composite(clipped, (clip_x, clip_y))
    if state.flash:
        x, y, width, height = FLASH_BOX
        _add(screen, Image.new("RGB", (width, height), (state.flash,) * 3), x, y)
    bracket_palette = YELLOW_PALETTE if state.trigger else 0
    for x in BRACKET_XS:
        _draw_icon(screen, sprites, BRACKET_ICON, x, BRACKET_Y, bracket_palette,
                   (YELLOW if state.trigger else (255, 255, 255)) + (255,))
    if state.trigger:
        _draw_icon(screen, sprites, TRIGGER_ICON, *TRIGGER_POS, colour=YELLOW + (255,))
    return screen
