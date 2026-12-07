"""menu/areames.dc1: the location names (251 in every language).

A uint16 count, that many uint16 offsets (from the start of the file), then the 0-terminated FF8
texts: the layout of namedic.bin, so a SectionString reads and writes it. The place in the list is the
location id. The game (2013 English exe) reads it in three places:
- the main menu's location window (sub_4C0690, called at 0x4C1CCB);
- each save of the Save/Load screens (SaveMenu_DrawSlotInfo 0x4E6020): the save only holds the id;
- the Card menu, for where a rare card is (Card_GetInfo 0x534AD0).
An id past the count shows the name 0 ("???").

areames.dc2 is the same list in full-width Shift-JIS: the exe loads it and never reads it.
"""
from FF8GameData.gamedata import GameData
from FF8GameData.menu.mngrp.string.sectionstring import SectionString

SECTION_NAME = "Location names"


def load_areames(game_data: GameData, file_name) -> SectionString:
    section = SectionString(game_data=game_data, name=SECTION_NAME)
    section.load_file(file_name)
    return section
