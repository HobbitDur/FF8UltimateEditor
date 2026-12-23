"""The trigger bar drawn as Renzokuken_DrawTriggerWindow draws it (here without icon.sp1: plain shapes)."""
import pathlib

import pytest

from FF8GameData.dat.gunbladesim import bar_state, simulate
from FF8GameData.dat.gunbladetrigger import Hit
from Gunblade.gunbladebar import render_bar

HITS = [Hit(index, close=opening + 27) for index, opening in enumerate((57, 89, 121, 153))]
ICONS = pathlib.Path(__file__).resolve().parents[2] / "extracted_files" / "menu" / "icon.sp1"


def test_blocks_frame_and_flash_are_where_the_game_draws_them():
    simulation = simulate(HITS, [57 + 20])
    screen = render_bar(bar_state(HITS, simulation, 57 + 20))
    assert screen.size == (320, 240)
    assert screen.getpixel((5, 5))[3] == 0                        # transparent outside the bar
    assert screen.getpixel((14, 190))[:3] == (217, 235, 0)        # the frame, yellow while "Trigger!" shows
    assert screen.getpixel((60, 190))[:3] == (217, 217, 217)      # the box lit by the critical press
    hit1 = 4 * (89 - 77 + 16) + 88                                 # hit 2's block: blue, its edge brighter
    edge, tail = screen.getpixel((hit1, 190))[:3], screen.getpixel((hit1 + 10, 190))[:3]
    assert tail[2] > tail[0] and sum(edge) > sum(tail)
    quiet = render_bar(bar_state(HITS, simulate(HITS, []), 20))
    assert quiet.getpixel((14, 190))[:3] == (144, 144, 144)


@pytest.mark.skipif(not ICONS.exists(), reason="extracted_files/menu/icon.sp1 is missing")
def test_the_game_sprites_are_drawn():
    from Gunblade.gunbladebar import BarSprites
    sprites = BarSprites(str(ICONS))
    trigger = sprites.icon(165)
    assert trigger is not None and trigger[0].size == (80, 24)
    screen = render_bar(bar_state(HITS, simulate(HITS, [77]), 77), sprites)
    assert any(screen.getpixel((x, 194))[3] for x in range(130, 190))
