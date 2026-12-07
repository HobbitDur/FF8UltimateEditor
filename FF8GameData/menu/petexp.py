"""menu/pet_exp.msg and pet_exp.bin: Angelo's moves as the Status menu shows them.

pet_exp.bin has one 8-byte record per move: uint16 offset of its name and uint16 offset of its
description in pet_exp.msg, uint8 points to learn it, 3 unused bytes. pet_exp.msg holds the 0-terminated
FF8 texts. The 9 moves, in every language: Rush, Recover, Reverse, Search, Cannon, Strike, Invincible
Moon, Wishing Star, and Angel Wing.

Only Rinoa's Status menu reads them (2013 English exe): the list and its gauges (BuildAngeloCommandMenu
0x4CD540) and the help text (0x4CECB0). In battle the names come from kernel.bin ("Non-junctionable GF
attack name" 11 to 14, then "Rinoa limit break (part 2)"), so a name is written in both files.

The texts are numbered 2 x move for the name and 2 x move + 1 for the description. Saving writes
them in that order and moves the offsets (bytes 0-3 of each record); the points stay.
"""
import pathlib
import struct

from FF8GameData.GenericSection.listff8text import ListFF8Text
from FF8GameData.gamedata import GameData

RECORD_SIZE = 8
SECTION_NAME = "Angelo moves (Status menu)"


def bin_path_of(msg_path):
    """The pet_exp.bin that goes with a pet_exp.msg: the same name beside it."""
    return str(pathlib.Path(msg_path).with_suffix(".bin"))


def read_offsets(bin_data):
    """Where each text starts in pet_exp.msg: name, description, name, description..."""
    return [offset for start in range(0, len(bin_data) // RECORD_SIZE * RECORD_SIZE, RECORD_SIZE)
            for offset in struct.unpack_from("<HH", bin_data, start)]


class PetExp:
    def __init__(self, game_data: GameData, msg_data, bin_data):
        self._bin_data = bytes(bin_data)
        self._offsets = read_offsets(bin_data)
        if not self._offsets or max(self._offsets) >= len(msg_data):
            raise ValueError(f"pet_exp.bin has no move, or points past the end of pet_exp.msg ({len(msg_data)} bytes): "
                             f"not the two files of the same game")
        self.text_section = ListFF8Text(game_data=game_data, data_hex=bytearray(msg_data), id=0, own_offset=0,
                                        name=SECTION_NAME, terminate_empty=True)
        for offset in self._offsets:
            end = msg_data.find(b"\x00", offset)
            self.text_section.add_text(bytearray(msg_data[offset:end if end >= 0 else len(msg_data)]))

    @classmethod
    def from_files(cls, game_data: GameData, msg_path, bin_path=None):
        return cls(game_data, pathlib.Path(msg_path).read_bytes(),
                   pathlib.Path(bin_path or bin_path_of(msg_path)).read_bytes())

    def get_text_section(self):
        return self.text_section

    def get_text_list(self):
        return self.text_section.get_text_list()

    def build(self):
        """(pet_exp.msg bytes, pet_exp.bin bytes). Two texts read at the same place stay one text while
        they are equal."""
        msg_data, bin_data, written = bytearray(), bytearray(self._bin_data), {}
        for index, (text, old_offset) in enumerate(zip(self.get_text_list(), self._offsets)):
            data = bytes(text.get_data_hex())
            if (old_offset, data) not in written:
                written[old_offset, data] = len(msg_data)
                msg_data += data
            offset = written[old_offset, data]
            if offset > 0xFFFF:
                raise ValueError("pet_exp.msg is too long: the offsets in pet_exp.bin are 16 bits")
            struct.pack_into("<H", bin_data, index // 2 * RECORD_SIZE + index % 2 * 2, offset)
        return bytes(msg_data), bytes(bin_data)

    def save_file(self, msg_path, bin_path=None):
        msg_data, bin_data = self.build()
        pathlib.Path(msg_path).write_bytes(msg_data)
        pathlib.Path(bin_path or bin_path_of(msg_path)).write_bytes(bin_data)
