"""Render a mmag.bin / mmag2.bin page the way the menu draws it, into a PIL image.

The magazine viewers fill a PSX ordering table, so the primitives added last are
drawn first. Back to front a magazine page is:

    footer -> paper background -> menu window -> paper mat -> picture overlays
    -> unlock block -> text

Which magazine viewer draws it depends on the entry: the tutorial books (43-67)
go through Menu_Magazine_Draw (0x4C9330), the item-menu magazines (0-42) through
Menu_ItemMagazine_DrawPage (0x4FD6E0). They agree on everything above except the
unlock block, which only the item reader draws (and drawing it is what unlocks
the weapon/move in the savemap, every frame the page is up).

The Chocobo World screen (mmag2.bin, Menu_ChocoboWorld_Draw at 0x4D1D30) reuses
the same 68-byte entry but draws **only the two overlay layers** — no window,
paper, mat, unlock block or footer; those belong to the screen's own chrome,
which is not reconstructible from mmag2.bin. The manager says which layers apply
through its DRAWS_* flags, and render() uses them as the per-layer default.

What is exact and what is not:

* **Picture overlays** are exact. Their SP2 quads (mngrp Pos 4) carry texpage
  0x00AE = VRAM (896, 0) in 8bpp, which is exactly where the page picture TIM
  declares itself, and CLUT 0x36A0 = VRAM (512, 218), the TIM's own CLUT row.
  So a quad is a straight crop of the decoded TIM.
* **The paper mat rect** is exact: a semi-transparent flat rectangle whose
  colour is the entry's tint bytes (see FF8GameData.menu.magpage).
* **Text** uses the real sysfnt.TEX glyphs at the engine's own pen positions.
  Inline {Icon} codes are the real icon.sp1 sprites when the manager has it
  loaded (the pad buttons in the default PlayStation set, like the Duel
  buttons below); an icon it cannot know is a box of about an icon's size.
* **The footer** (the scroll hint of the multi-page books) is drawn the way both
  readers draw it: in its own window at (24, 196), 336x20, on the parchment,
  with the hint string of the reader that opens the page.
* **The unlock block** is laid out exactly (positions and counts come from
  kernel.bin / mwepon.bin), the weapon remodel item names and quantities are
  real text, and both icon kinds are the real icon.sp1 sprites when it is loaded
  (the item's type icon also needs mitem.bin, which says which type it is).
  Anything not loaded falls back to a box of the right size in the right place.

  The Duel button glyphs come with a caveat the engine forces on us: it looks up
  icon.sp1 ids 128-139 through the player's **key config**, so what a player sees
  depends on their bindings. icon.sp1 holds the PlayStation pad set, which is the
  default and what this draws - `button_icon_style` lets the caller ask for plain
  boxes instead rather than imply a certainty that is not there.
* **The paper background is the real parchment.** The 32x32 tile the paper draw
  samples at VRAM (896, 192) is mngrp raw file 12 - a standalone TIM whose
  header declares exactly that placement - so it is decoded from the loaded
  mngrp.bin and tiled across the window just like
  Menu_Magazine_DrawPaperBackground does. On top of it the game draws the menu
  window fill (BattleUI_DrawWindowBackground), whose colour is the *player's*
  Config > Window Colour: there is no single correct value, so a translucent
  stand-in tint approximating the default is blended over the parchment
  (WINDOW_TINT). Without mngrp.bin the whole background falls back to a flat
  colour.
"""
from PIL import Image, ImageDraw

from FF8GameData.font.atlas import FontAtlas
from FF8GameData.font.textlayout import FontMetrics, MENU_TEXT_LINE_HEIGHT, layout_text
from FF8GameData.menu.magpage import UNUSED_ID, MagPageEntry
from FF8GameData.menu.magpagemanager import PAPER_TILE_RAW_FILE
from FF8GameData.tim.timfile import decode_tim

# The menu draws in a 384x240-ish space; the window sits at (24, 8) in every retail entry.
CANVAS_WIDTH = 384
CANVAS_HEIGHT = 240

BACKDROP_COLOR = (16, 16, 24, 255)
# Flat fallback for the whole background when mngrp.bin (the parchment) is absent.
BACKGROUND_COLOR = (24, 36, 88, 255)
# The menu window fill drawn over the parchment. In game its colour is the
# player's Config > Window Colour (a four-corner gradient), so any fixed value is
# a stand-in: this approximates the default dark blue-grey at the window's
# translucency, darkening the parchment the way the real fill does.
WINDOW_TINT = (24, 36, 88, 110)

FOOTER_Y = 200  # Menu_Magazine_Draw draws the footer line at y=200
# ... inside its own window (BattleUI_DrawWindowBackground + the paper background), x, y, width, height
FOOTER_WINDOW = (24, 196, 336, 20)
# The text overlays go through sub_4A1200 (both magazine viewers and Chocobo World), which adds 16 per
# line break; menu_draw_text, used for the unlock block's item names, adds 13.
BOOK_TEXT_LINE_HEIGHT = 16
ZOOM_NEUTRAL = 128  # PSX colour blending is texel * colour / 128, so 128 = unchanged

# Unlock block metrics, from Menu_ItemMagazine_DrawPage (0x4FD6E0).
DUEL_BUTTON_STEP = 40  # The pen advances 40 px per button of the combo
DUEL_SEPARATOR_DX = -16  # The separator icon sits 16 px left of its button
DUEL_SEPARATOR_ICON = 55  # The icon.sp1 id the exe draws between two buttons
# Fallback sizes, used when the icon they stand for is unavailable (no icon.sp1,
# no mitem.bin) or when the caller asked for boxes.
BUTTON_BOX = (22, 16)
SEPARATOR_BOX = (8, 8)
ITEM_ICON_BOX = (12, 12)
ITEM_NAME_DX = 14  # The exe draws the item name at icon x + 14
ITEM_ICON_DY = -2  # ... and the icon 2 px above the text

PLACEHOLDER_FILL = (210, 210, 225, 70)
PLACEHOLDER_EDGE = (225, 225, 240, 190)

# How to draw a Duel button. The engine's own choice depends on the player's key
# config, so this is the caller's to make (see the module docstring).
BUTTON_STYLE_ICONS = "icons"  # icon.sp1's PlayStation pad set, the game's default
BUTTON_STYLE_BOXES = "boxes"  # A plain box, claiming nothing
BUTTON_STYLES = (BUTTON_STYLE_ICONS, BUTTON_STYLE_BOXES)


class PageRenderer:
    """Draws mmag / mmag2 page entries. Needs a MagPageManager with mngrp loaded
    for the page textures, sprites and text, and the menu folder for sysfnt.*

    Each layer defaults to the manager's DRAWS_* flag (the magazine draws them
    all; the Chocobo World screen only the overlays); pass an explicit True/False
    to a render() argument to override one."""

    def __init__(self, manager, menu_folder="", button_icon_style=BUTTON_STYLE_ICONS):
        self.manager = manager
        self.metrics = FontMetrics.from_folder(menu_folder)
        # The page is drawn at the game's 320 px: the 12 px glyphs (hi-res ones only when sysfnt.TEX is missing)
        japanese = getattr(getattr(manager, "game_data", None), "jp_encoding", False)
        self.atlas = FontAtlas.from_folder(menu_folder, japanese=japanese) if menu_folder else None
        self.button_icon_style = button_icon_style
        # Cronos's BookLineSpacing.dll: the page's byte 0x19 (the remodel list's line spacing) also spaces
        # its text lines, 0 = 16. Off: the game's fixed 16.
        self.line_spacing_from_page = False
        self._tim_cache = {}

    @property
    def has_font(self):
        """True when real glyphs are available (else text falls back to boxes)."""
        return self.atlas is not None

    def page_texture(self, entry: MagPageEntry):
        """The decoded page picture TIM for an entry, or None."""
        raw_file = self.manager.texture_raw_file(entry)
        if raw_file not in self._tim_cache:
            data = self.manager.get_raw_file(raw_file)
            self._tim_cache[raw_file] = decode_tim(data) if data else None
        return self._tim_cache[raw_file]

    def paper_tile(self):
        """The 32x32 parchment tile (mngrp raw file 12), or None without mngrp.bin."""
        if PAPER_TILE_RAW_FILE not in self._tim_cache:
            data = self.manager.get_raw_file(PAPER_TILE_RAW_FILE)
            self._tim_cache[PAPER_TILE_RAW_FILE] = decode_tim(data) if data else None
        tim = self._tim_cache[PAPER_TILE_RAW_FILE]
        return tim.image if tim is not None else None

    def _flag(self, override, name):
        return getattr(self.manager, name) if override is None else override

    def render(self, entry: MagPageEntry, draw_background=None, draw_mat=None,
               draw_pictures=None, draw_unlock=None, draw_text=None, draw_footer=None):
        canvas = Image.new("RGBA", (CANVAS_WIDTH, CANVAS_HEIGHT), BACKDROP_COLOR)
        # The readers queue the footer after the page, so the game draws it first: under the page
        if self._flag(draw_footer, "DRAWS_FOOTER") and entry.footer_flag:
            self._draw_footer(canvas, entry)
        if self._flag(draw_background, "DRAWS_BACKGROUND"):
            self._draw_background(canvas, entry)
        if self._flag(draw_mat, "DRAWS_MAT"):
            self._draw_mat(canvas, entry)
        if self._flag(draw_pictures, "DRAWS_PICTURES"):
            self._draw_picture_overlays(canvas, entry)
        if self._flag(draw_unlock, "DRAWS_UNLOCK"):
            self._draw_unlock(canvas, entry)
        if self._flag(draw_text, "DRAWS_TEXT"):
            self._draw_text_overlays(canvas, entry)
        return canvas

    @staticmethod
    def _blend(canvas, box, color):
        """Alpha-composite a flat rectangle, clipped to the canvas."""
        x, y, width, height = box
        if width <= 0 or height <= 0:
            return
        canvas.alpha_composite(Image.new("RGBA", (width, height), color), (x, y))

    def _draw_background(self, canvas, entry, box=None):
        """The window rect (or ``box``): real parchment (mngrp raw 12) tiled like the paper draw,
        darkened by the menu window fill; flat colour when mngrp.bin is absent."""
        if box is None:
            box = (entry.window_x, entry.window_y, entry.window_width, entry.window_height)
        tile = self.paper_tile()
        if tile is None:
            self._blend(canvas, box, BACKGROUND_COLOR)
            return
        x, y, width, height = box
        if width <= 0 or height <= 0:
            return
        # Rounded up to whole tiles so the compositing never overflows, then cropped
        columns = -(-width // tile.width)
        rows = -(-height // tile.height)
        paper = Image.new("RGBA", (columns * tile.width, rows * tile.height))
        for tile_y in range(rows):
            for tile_x in range(columns):
                paper.alpha_composite(tile, (tile_x * tile.width, tile_y * tile.height))
        canvas.alpha_composite(paper.crop((0, 0, width, height)), (x, y))
        # The translucent menu window fill sits on top of the paper in game
        self._blend(canvas, box, WINDOW_TINT)

    def _draw_mat(self, canvas, entry):
        """The GP0(0x62) semi-transparent flat rect behind the page art."""
        if not entry.picture_width or not entry.picture_height:
            return
        color = (min(entry.picture_tint_r * 255 // ZOOM_NEUTRAL, 255),
                 min(entry.picture_tint_g * 255 // ZOOM_NEUTRAL, 255),
                 min(entry.picture_tint_b * 255 // ZOOM_NEUTRAL, 255),
                 ZOOM_NEUTRAL)  # PSX blend mode 0 = half back + half front
        self._blend(canvas, (entry.window_x + entry.picture_x,
                             entry.window_y + entry.picture_y,
                             entry.picture_width, entry.picture_height), color)

    def _draw_picture_overlays(self, canvas, entry):
        tim = self.page_texture(entry)
        if tim is None:
            return
        sprites = self.manager.get_sp2_sprites()
        for slot in entry.picture_overlays:
            if slot.unused:
                continue
            if sprites is None or slot.id >= len(sprites):
                continue
            for quad in sprites[slot.id].quads:
                source = tim.image.crop((quad.u, quad.v,
                                         quad.u + quad.width, quad.v + quad.height))
                canvas.alpha_composite(source, (entry.window_x + slot.x + quad.dx,
                                                entry.window_y + slot.y + quad.dy))

    def _placeholder(self, canvas, box):
        """An outlined box standing in for an icon this renderer cannot know."""
        x, y, width, height = box
        overlay = Image.new("RGBA", (width, height), PLACEHOLDER_FILL)
        ImageDraw.Draw(overlay).rectangle((0, 0, width - 1, height - 1), outline=PLACEHOLDER_EDGE)
        canvas.alpha_composite(overlay, (x, y))

    def _draw_unlock(self, canvas, entry):
        """The unlock block (entry 0x18-0x22), which only the item-menu reader draws.

        The tutorial books leave these at 0xFF, so this is a no-op for them."""
        self._draw_duel_combo(canvas, entry)
        self._draw_weapon_items(canvas, entry)

    def _draw_icon(self, canvas, icon_id, x, y, fallback_box):
        """A real icon.sp1 sprite at the engine's draw position, or a box."""
        icon = self.manager.icon_image(icon_id) if icon_id is not None else None
        if icon is None:
            self._placeholder(canvas, (x, y, *fallback_box))
            return
        image, offset_x, offset_y = icon
        canvas.alpha_composite(image, (x + offset_x, y + offset_y))

    def _draw_duel_combo(self, canvas, entry):
        """Zell's Duel button combo, drawn in the banner on the Combat King pages."""
        if entry.duel_move_id == UNUSED_ID:
            return
        x = entry.window_x + entry.duel_combo_x
        y = entry.window_y + entry.duel_combo_y
        for index, code in enumerate(self.manager.duel_sequence(entry.duel_move_id)):
            if index:  # A separator icon sits between consecutive buttons
                self._draw_icon(canvas, self._exe("duel_separator_icon", DUEL_SEPARATOR_ICON),
                                x + self._exe("duel_separator_dx", DUEL_SEPARATOR_DX), y + 4, SEPARATOR_BOX)
            if self.button_icon_style == BUTTON_STYLE_ICONS:
                self._draw_icon(canvas, self.manager.button_icon_id(code), x, y, BUTTON_BOX)
            else:
                self._placeholder(canvas, (x, y, *BUTTON_BOX))
            x += self._exe("duel_button_step", DUEL_BUTTON_STEP)

    def _draw_weapon_items(self, canvas, entry):
        """The mwepon.bin remodel line: one row of icon + item name + quantity."""
        if entry.weapon_index == UNUSED_ID:
            return
        x = entry.window_x + entry.weapon_list_x
        y = entry.window_y + entry.weapon_list_y
        for item_id, quantity in self.manager.weapon_items(entry.weapon_index):
            self._draw_icon(canvas, self.manager.item_icon_id(item_id),
                            x, y + self._exe("remodel_icon_dy", ITEM_ICON_DY), ITEM_ICON_BOX)
            self._draw_string(canvas, self.manager.get_item_name(item_id),
                              x + self._exe("remodel_name_dx", ITEM_NAME_DX), y)
            # The engine ends the quantity on the column x (menu_draw_number_rightaligned)
            self._draw_string(canvas, str(quantity), x + entry.weapon_quantity_column_x, y,
                              right_align=True)
            y += entry.weapon_line_spacing

    def text_line_height(self, entry):
        """Pixels between two lines of the page's text overlays."""
        if self.line_spacing_from_page and entry.weapon_line_spacing:
            return entry.weapon_line_spacing
        return self._exe("book_line_height", BOOK_TEXT_LINE_HEIGHT)

    def _draw_text_overlays(self, canvas, entry):
        line_height = self.text_line_height(entry)
        for slot in entry.text_overlays:
            if slot.unused:
                continue
            text = self.manager.get_overlay_text(entry, slot)
            if not text:
                continue
            self._draw_string(canvas, text, entry.window_x + slot.x, entry.window_y + slot.y,
                              line_height=line_height)

    def _draw_footer(self, canvas, entry):
        # The footer's own window, under the text (both readers, e.g. 0x4C9544)
        window = tuple(self._exe(key, default) for key, default in
                       zip(("footer_x", "footer_y", "footer_width", "footer_height"), FOOTER_WINDOW))
        self._draw_background(canvas, entry, window)
        text = self.manager.footer_text(entry)
        if not text:
            return
        # Both readers centre it in the window: x = (336 - width) / 2 + 24
        layout = self._layout(text, MENU_TEXT_LINE_HEIGHT)
        self._draw_string(canvas, text, (window[2] - layout.max_width) // 2 + window[0],
                          self._exe("footer_text_y", FOOTER_Y))

    def _exe(self, key, default):
        """A value the exe hardcodes: the manager's (edited) one when it has them, else vanilla."""
        values = getattr(self.manager, "exe_values", None)
        return values[key] if values is not None else default

    def _text_icon_id(self, code):
        """The icon.sp1 id of an inline {Icon} code, None when unknown (or boxes asked for buttons)."""
        resolve = getattr(self.manager, "text_icon_id", None)
        return resolve(code, self.button_icon_style == BUTTON_STYLE_ICONS) if resolve else None

    def _icon_advance(self, code):
        advance = getattr(self.manager, "icon_advance", None)
        return advance(self._text_icon_id(code)) if advance else None

    def _layout(self, text, line_height):
        return layout_text(text, self.manager.game_data, self.metrics, line_height=line_height,
                           icon_advance=self._icon_advance)

    def _draw_string(self, canvas, text, x, y, right_align=False, line_height=MENU_TEXT_LINE_HEIGHT):
        layout = self._layout(text, line_height)
        if right_align:
            x -= layout.max_width
        for icon in layout.icons:
            icon_id = self._text_icon_id(icon.code)
            box = (max(icon.width - 1, 1), 12)
            if hasattr(self.manager, "icon_image"):
                self._draw_icon(canvas, icon_id, x + icon.x, y + icon.y, box)
            else:
                self._placeholder(canvas, (x + icon.x, y + icon.y, *box))
        if self.atlas is not None:
            self.atlas.draw_layout(canvas, layout, x, y)
            return
        # No sysfnt.TEX: show each glyph as a box of its true width so the text
        # blocks are still placed and sized correctly.
        for glyph in layout.glyphs:
            self._blend(canvas, (x + glyph.x, y + glyph.y,
                                 max(glyph.width - 1, 1), 10),
                        (210, 210, 210, 160))
