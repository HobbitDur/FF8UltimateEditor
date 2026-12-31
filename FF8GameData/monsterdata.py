
import copy
import math
import os
from enum import Enum
from typing import List, Optional, Tuple
from urllib.parse import to_bytes

from FF8GameData.dat import interpolation, rotation3d


class EntityType(Enum):
    MONSTER = 1
    WEAPON = 2
    CHARACTER = 3
    WEAPON_NO_ANIM = 4
    # A character having no weapon file (Edea, d7c016): the sections a weapon usually
    # carries for the pair (animation sequences, sounds) are inside the body file.
    CHARACTER_NO_WEAPON = 5
    # A "monster" with no visual model at all - just info_stat + AI, 3 header sections
    # (header + 2 real sections). Only known instance: c0m127.dat, com_id 127 =
    # "Ultimecia (No Model, has Apocalypse)" - an invisible, untargetable trigger entity
    # used purely to cast the Apocalypse attack in the final battle. Confirmed by decoding
    # section 1 as a normal info_stat block (monster_name = "Ultimecia", same 380-byte size
    # as every other monster's section 7) and section 2 as a normal AI/battle_script block
    # (decompiles to coherent code: untargetable() on init, untargetable();vanish() on
    # death) - both via the existing, unmodified info_stat/AI parsers. The exact EXE loader
    # for this specific case hasn't been pinned down in IDA (battle_monster_dat_loader
    # handles the standard 11-section layout only); the section contents themselves are
    # unambiguous regardless of which loader function reads them.
    MONSTER_NO_MODEL = 6
# Section 1
class BoneSection:
    SECTION_BONE_HEADER_NB = {'offset': 0x00, 'size': 1, 'byteorder': 'little', 'name': 'nb_bone', 'pretty_name': 'Number bones', 'default_value': 0}
    SECTION_BONE_HEADER_EXTRA_DATA = {'offset': 0x01, 'size': 1, 'byteorder': 'little', 'name': 'bone_extra_data', 'pretty_name': 'Bone extra data', 'default_value': 0}
    SECTION_BONE_HEADER_UNKNOWN00 = {'offset': 0x02, 'size': 2, 'byteorder': 'little', 'name': 'unknown00', 'pretty_name': 'Unknown00', 'default_value': 0}
    SECTION_BONE_HEADER_UNKNOWN01 = {'offset': 0x04, 'size': 2, 'byteorder': 'little', 'name': 'unknown01', 'pretty_name': 'Unknown01', 'default_value': 0}
    SECTION_BONE_HEADER_UNKNOWN02 = {'offset': 0x06, 'size': 2, 'byteorder': 'little', 'name': 'unknown02', 'pretty_name': 'Unknown01', 'default_value': 0}
    SECTION_BONE_HEADER_SCALE_X = {'offset': 0x08, 'size': 2, 'byteorder': 'little', 'name': 'scaleX', 'pretty_name': 'Scale X', 'default_value': 0, 'signed':True}
    SECTION_BONE_HEADER_SCALE_Y = {'offset': 0x0A, 'size': 2, 'byteorder': 'little', 'name': 'scaleY', 'pretty_name': 'Scale Z', 'default_value': 0, 'signed':True}
    SECTION_BONE_HEADER_SCALE_Z = {'offset': 0x0C, 'size': 2, 'byteorder': 'little', 'name': 'scaleZ', 'pretty_name': 'Scale Y', 'default_value': 0, 'signed':True}
    SECTION_BONE_HEADER_UNKNOWN2 = {'offset': 0x0E, 'size': 2, 'byteorder': 'little', 'name': 'unknown2', 'pretty_name': 'Unknown2', 'default_value': 0}
    def __init__(self):
        self.nb_bone = 0
        self.extra_data:bool = False
        self.unknown00 = 0
        self.unknown01 = 0
        self.unknown02 = 0
        self._scale_x = 0
        self._scale_y = 0
        self._scale_z = 0
        self.unknown2 = 0
        self.bones:List[Bone]= []
    def __str__(self):
        return f"Bones(count:{self.nb_bone}, unknown00:{self.unknown00}, unknown01:{self.unknown01}, unknown02:{self.unknown02}, scaleX:{self._scale_x}, scaleY:{self._scale_y}, scaleZ:{self._scale_z}, unknown2:{self.unknown2}, {self.bones})"
    def __repr__(self):
        return self.__str__()
    def analyze(self, data:bytes):
        self.nb_bone = int.from_bytes(data[self.SECTION_BONE_HEADER_NB['offset']:self.SECTION_BONE_HEADER_NB['offset'] + self.SECTION_BONE_HEADER_NB['size']],
                                        byteorder=self.SECTION_BONE_HEADER_NB['byteorder'])
        self.extra_data = bool(int.from_bytes(data[self.SECTION_BONE_HEADER_EXTRA_DATA['offset']:self.SECTION_BONE_HEADER_EXTRA_DATA['offset'] + self.SECTION_BONE_HEADER_EXTRA_DATA['size']],
                                        byteorder=self.SECTION_BONE_HEADER_EXTRA_DATA['byteorder']))
        self.unknown00 = int.from_bytes(data[self.SECTION_BONE_HEADER_UNKNOWN00['offset']:self.SECTION_BONE_HEADER_UNKNOWN00['offset'] + self.SECTION_BONE_HEADER_UNKNOWN00['size']],
                                        byteorder=self.SECTION_BONE_HEADER_UNKNOWN00['byteorder'])
        self.unknown01 = int.from_bytes(data[self.SECTION_BONE_HEADER_UNKNOWN01['offset']:self.SECTION_BONE_HEADER_UNKNOWN01['offset'] + self.SECTION_BONE_HEADER_UNKNOWN01['size']],
                                        byteorder=self.SECTION_BONE_HEADER_UNKNOWN01['byteorder'])
        self.unknown02 = int.from_bytes(data[self.SECTION_BONE_HEADER_UNKNOWN02['offset']:self.SECTION_BONE_HEADER_UNKNOWN02['offset'] + self.SECTION_BONE_HEADER_UNKNOWN02['size']],
                                        byteorder=self.SECTION_BONE_HEADER_UNKNOWN02['byteorder'])
        self._scale_x = int.from_bytes(data[self.SECTION_BONE_HEADER_SCALE_X['offset']:self.SECTION_BONE_HEADER_SCALE_X['offset'] + self.SECTION_BONE_HEADER_SCALE_X['size']],
                                        byteorder=self.SECTION_BONE_HEADER_SCALE_X['byteorder'], signed=True)
        self._scale_y = int.from_bytes(data[self.SECTION_BONE_HEADER_SCALE_Y['offset']:self.SECTION_BONE_HEADER_SCALE_Y['offset'] + self.SECTION_BONE_HEADER_SCALE_Y['size']],
                                        byteorder=self.SECTION_BONE_HEADER_SCALE_Y['byteorder'], signed=True)
        self._scale_z = int.from_bytes(data[self.SECTION_BONE_HEADER_SCALE_Z['offset']:self.SECTION_BONE_HEADER_SCALE_Z['offset'] + self.SECTION_BONE_HEADER_SCALE_Z['size']],
                                        byteorder=self.SECTION_BONE_HEADER_SCALE_Z['byteorder'], signed=True)
        self.unknown2 = int.from_bytes(
            data[self.SECTION_BONE_HEADER_UNKNOWN2['offset']:self.SECTION_BONE_HEADER_UNKNOWN2['offset'] + self.SECTION_BONE_HEADER_UNKNOWN2['size']],
            byteorder=self.SECTION_BONE_HEADER_UNKNOWN2['byteorder'])
        current_index = self.SECTION_BONE_HEADER_UNKNOWN2['offset'] + self.SECTION_BONE_HEADER_UNKNOWN2['size']
        next_index = current_index + 48
        # Analysing REPLACES the skeleton, it does not add to it: undo/redo re-analyses this
        # section on the same object to put an older state back, and without this the restored
        # bones would simply be appended after the edited ones (the undo doing nothing visible,
        # then saving a skeleton of twice the size).
        self.bones = []
        for i in range(self.nb_bone):
            self.bones.append(Bone())
            self.bones[-1].analyze(data[current_index:next_index])
            current_index = next_index
            next_index = next_index + 48
    def get_scale_list(self):
        return -self._scale_x/2048, -self._scale_y/2048, -self._scale_z/2048


    def to_binary(self) -> bytearray:
        """Convert entire bone section back to binary"""
        data = bytearray()
        # Write header
        data.extend(self.nb_bone.to_bytes(2, byteorder='little'))
        data.extend(self.unknown00.to_bytes(2, byteorder='little'))
        data.extend(self.unknown01.to_bytes(2, byteorder='little'))
        data.extend(self.unknown02.to_bytes(2, byteorder='little'))
        data.extend(self._scale_x.to_bytes(2, byteorder='little', signed=True))
        data.extend(self._scale_y.to_bytes(2, byteorder='little', signed=True))
        data.extend(self._scale_z.to_bytes(2, byteorder='little', signed=True))
        data.extend(self.unknown2.to_bytes(2, byteorder='little'))

        # Write all bones
        for bone in self.bones:
            data.extend(bone.get_byte())

        return data
class Bone:
    SECTION_BONE_DATA_PARENT = {'offset': 0x00, 'size': 2, 'byteorder': 'little', 'name': 'parent', 'pretty_name': 'Parent ID', 'default_value':0}
    SECTION_BONE_DATA_SIZE = {'offset': 0x02, 'size': 2, 'byteorder': 'little', 'name': 'size', 'pretty_name': 'Size', 'default_value':0}
    SECTION_BONE_DATA_ROTX = {'offset': 0x04, 'size': 2, 'byteorder': 'little', 'name': 'rotX', 'pretty_name': 'Rotation X', 'default_value':0}
    SECTION_BONE_DATA_ROTY = {'offset': 0x06, 'size': 2, 'byteorder': 'little', 'name': 'rotY', 'pretty_name': 'Rotation Z', 'default_value':0}
    SECTION_BONE_DATA_ROTZ = {'offset': 0x08, 'size': 2, 'byteorder': 'little', 'name': 'rotZ', 'pretty_name': 'Rotation Y', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN3 = {'offset': 0x0A, 'size': 2, 'byteorder': 'little', 'name': 'unknown3', 'pretty_name': 'Unknown 3', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN4 = {'offset': 0x0C, 'size': 2, 'byteorder': 'little', 'name': 'unknown4', 'pretty_name': 'Unknown 4', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN5 = {'offset': 0x0E, 'size': 2, 'byteorder': 'little', 'name': 'unknown5', 'pretty_name': 'Unknown 5', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN6 = {'offset': 0x10, 'size': 2, 'byteorder': 'little', 'name': 'unknown6', 'pretty_name': 'Unknown 6', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN7 = {'offset': 0x12, 'size': 2, 'byteorder': 'little', 'name': 'unknown7', 'pretty_name': 'Unknown 7', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN8 = {'offset': 0x14, 'size': 2, 'byteorder': 'little', 'name': 'unknown8', 'pretty_name': 'Unknown 8', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN9 = {'offset': 0x16, 'size': 2, 'byteorder': 'little', 'name': 'unknown9', 'pretty_name': 'Unknown 9', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN10 = {'offset': 0x18, 'size': 2, 'byteorder': 'little', 'name': 'unknown10', 'pretty_name': 'Unknown 10', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN11 = {'offset': 0x1A, 'size': 2, 'byteorder': 'little', 'name': 'unknown11', 'pretty_name': 'Unknown 11', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN12 = {'offset': 0x1C, 'size': 2, 'byteorder': 'little', 'name': 'unknown12', 'pretty_name': 'Unknown 12', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN13 = {'offset': 0x1E, 'size': 2, 'byteorder': 'little', 'name': 'unknown13', 'pretty_name': 'Unknown 13', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN14 = {'offset': 0x20, 'size': 2, 'byteorder': 'little', 'name': 'unknown14', 'pretty_name': 'Unknown 14', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN15 = {'offset': 0x22, 'size': 2, 'byteorder': 'little', 'name': 'unknown15', 'pretty_name': 'Unknown 15', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN16 = {'offset': 0x24, 'size': 2, 'byteorder': 'little', 'name': 'unknown16', 'pretty_name': 'Unknown 16', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN17 = {'offset': 0x26, 'size': 2, 'byteorder': 'little', 'name': 'unknown17', 'pretty_name': 'Unknown 17', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN18 = {'offset': 0x28, 'size': 2, 'byteorder': 'little', 'name': 'unknown18', 'pretty_name': 'Unknown 18', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN19 = {'offset': 0x2A, 'size': 2, 'byteorder': 'little', 'name': 'unknown19', 'pretty_name': 'Unknown 19', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN20 = {'offset': 0x2C, 'size': 2, 'byteorder': 'little', 'name': 'unknown20', 'pretty_name': 'Unknown 20', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN21 = {'offset': 0x2E, 'size': 2, 'byteorder': 'little', 'name': 'unknown21', 'pretty_name': 'Unknown 21', 'default_value':0}
    def __init__(self):
        self.parent_id: int = 0
        self._size: int = 0
        self._rotX = 0
        self._rotY = 0
        self._rotZ = 0
        self._local_rotation = (0, 0, 0)  # Will be filled from animation
        self._world_matrix = None
        self._world_position = (0, 0, 0)
        self._world_end = (0, 0, 0)
        # Bytes 0x0A-0x2F of the 48-byte bone entry: not yet reverse-engineered
        # (a guessed scaleX/scaleY/scaleZ/matrix/unk7 layout exists in the IDA
        # database but has zero confirmed xrefs from real bone-parsing code),
        # and real game files do have non-zero data here for some monsters. Kept
        # verbatim and re-emitted on save instead of zero-filling, since there is
        # no editor for these fields and no reason to believe the game ignores
        # them (that guess previously silently corrupted monster skeletons with
        # non-zero data in this range on any load->save round trip).
        self._original_unknown_tail: bytes = bytes(38)
    def __str__(self):
        return f"Bone(Parent:{self.parent_id}, length:{self.get_size()}, rot:{self._rotX},{self._rotY},{self._rotZ})"
    def __repr__(self):
        return self.__str__()
    def analyze(self, data:bytes):
        self.parent_id = int.from_bytes(data[self.SECTION_BONE_DATA_PARENT['offset']:self.SECTION_BONE_DATA_PARENT['offset']+self.SECTION_BONE_DATA_PARENT['size']], byteorder=self.SECTION_BONE_DATA_PARENT['byteorder'])
        self._size = int.from_bytes(data[self.SECTION_BONE_DATA_SIZE['offset']:self.SECTION_BONE_DATA_SIZE['offset']+self.SECTION_BONE_DATA_SIZE['size']], byteorder=self.SECTION_BONE_DATA_SIZE['byteorder'], signed=True)
        self._rotX = int.from_bytes(data[self.SECTION_BONE_DATA_ROTX['offset']:self.SECTION_BONE_DATA_ROTX['offset']+self.SECTION_BONE_DATA_ROTX['size']], byteorder=self.SECTION_BONE_DATA_ROTX['byteorder'], signed=True)
        self._rotY = int.from_bytes(data[self.SECTION_BONE_DATA_ROTY['offset']:self.SECTION_BONE_DATA_ROTY['offset']+self.SECTION_BONE_DATA_ROTY['size']], byteorder=self.SECTION_BONE_DATA_ROTY['byteorder'], signed=True)
        self._rotZ = int.from_bytes(data[self.SECTION_BONE_DATA_ROTZ['offset']:self.SECTION_BONE_DATA_ROTZ['offset']+self.SECTION_BONE_DATA_ROTZ['size']], byteorder=self.SECTION_BONE_DATA_ROTZ['byteorder'], signed=True)
        self._original_unknown_tail = bytes(data[0x0A:0x30])

    def get_size_raw(self) -> int:
        return self._size
    def get_size(self) -> float:
        return self._size / 2048
    def set_size(self, size: float):
        self._size = round(size * 2048)
    def set_size_raw(self, size: int):
        self._size = size

    def get_rotation_deg(self):
        """Get rotation in degrees for animation (matches C# order)"""
        return (
            self._rotX * 360.0 / 4096.0,
            self._rotY * 360.0 / 4096.0,
            self._rotZ * 360.0 / 4096.0
        )
    def set_rotation_deg(self, rx: float, ry: float, rz: float):
        """Set rotation in degrees and update raw values.

        round() (not int() truncation) so a degree value maps to the NEAREST raw unit and the
        raw<->deg round-trip is lossless - matches the frame-rotation path (RotationType.rotate_deg)
        and the position/scale setters. int() truncation drifted values down by up to one raw unit
        (1 raw = 360/4096 = 0.088 deg)."""
        self._rotX = round(rx * 4096.0 / 360.0)
        self._rotY = round(ry * 4096.0 / 360.0)
        self._rotZ = round(rz * 4096.0 / 360.0)
    def get_byte(self) -> bytearray:
        """Convert bone back to binary format"""
        data = bytearray()
        data.extend(self.parent_id.to_bytes(2, byteorder='little', signed=False))
        data.extend(self._size.to_bytes(2, byteorder='little', signed=True))
        data.extend(self._rotX.to_bytes(2, byteorder='little', signed=True))
        data.extend(self._rotY.to_bytes(2, byteorder='little', signed=True))
        data.extend(self._rotZ.to_bytes(2, byteorder='little', signed=True))

        # Bytes 0x0A-0x2F: unparsed, preserved verbatim (see __init__).
        data.extend(self._original_unknown_tail)
        return data

# Section 2 data
SEE_THROUGH_BITS = 0xFE00  # of a face's TPage word; the vanilla files only use 0x200


class GeometryTriangle:
    SECTION_GEOMETRY_TRIANGLE_VERTEX_INDEXES = {'offset': 0x00, 'size': 6, 'byteorder': 'little', 'name': 'nb_vertices_data', 'pretty_name': 'Mesh position'}
    SECTION_GEOMETRY_TRIANGLE_TEX_COORD_1 = {'offset': 0x06, 'size': 2, 'byteorder': 'little', 'name': 'nb_vertices_data', 'pretty_name': 'Mesh position'}
    SECTION_GEOMETRY_TRIANGLE_TEX_COORD_2 = {'offset': 0x8, 'size': 2, 'byteorder': 'little', 'name': 'nb_vertices_data', 'pretty_name': 'Mesh position'}
    SECTION_GEOMETRY_TRIANGLE_TEX_ID_1 = {'offset': 0x0A, 'size': 2, 'byteorder': 'little', 'name': 'nb_vertices_data', 'pretty_name': 'Mesh position'}
    SECTION_GEOMETRY_TRIANGLE_TEX_COORD_3 = {'offset': 0x0C, 'size': 2, 'byteorder': 'little', 'name': 'nb_vertices_data', 'pretty_name': 'Mesh position'}
    SECTION_GEOMETRY_TRIANGLE_TEX_ID_2 = {'offset': 0x0E, 'size': 2, 'byteorder': 'little', 'name': 'nb_vertices_data', 'pretty_name': 'Mesh position'}

    def __init__(self):
        self.vertex_indexes = [0]*3
        self.vta: UV = UV()
        self.vtb: UV = UV()
        self.tex_id_1 = 0
        self.vtc: UV = UV()
        self.tex_id_2 = 0
        self.depth_bias = 0  # top nibble of first index: (nibble - 8), 0 = neutral

    def analyze(self, data:bytes):
        first_index = int.from_bytes(data[0:2], byteorder=self.SECTION_GEOMETRY_TRIANGLE_VERTEX_INDEXES['byteorder'])
        self.depth_bias = (first_index >> 12) - 8
        self.vertex_indexes[0] = first_index & 0xFFF
        self.vertex_indexes[1] = int.from_bytes(data[2:4], byteorder=self.SECTION_GEOMETRY_TRIANGLE_VERTEX_INDEXES['byteorder'])& 0xFFF
        self.vertex_indexes[2] = int.from_bytes(data[4:6], byteorder=self.SECTION_GEOMETRY_TRIANGLE_VERTEX_INDEXES['byteorder'])& 0xFFF
        self.vta.analyze(data[6:8])
        self.vtb.analyze(data[8:10])
        self.tex_id_1 = int.from_bytes(data[10:12], byteorder=self.SECTION_GEOMETRY_TRIANGLE_TEX_ID_1['byteorder'])
        self.vtc.analyze(data[12:14])
        self.tex_id_2 = int.from_bytes(data[14:16], byteorder=self.SECTION_GEOMETRY_TRIANGLE_TEX_ID_2['byteorder'])
    def get_uv_str(self):
        return f"{self.vta}{self.vtb}{self.vtc}"

    def is_see_through(self):
        """Any 0xFE00 bit of the TPage word: ParsePolygons (0x50FDF0) turns on the semi-transparency
        of the face (command 0x24/0x2C becomes 0x26/0x2E). The blend mode is TPage bits 5-6: additive
        in every vanilla battle model (wings, lantern, Lion Heart's blade)."""
        return (self.tex_id_2 & SEE_THROUGH_BITS) != 0

    def get_byte(self) -> bytearray:
        data = bytearray()
        first_index = (((self.depth_bias + 8) & 0xF) << 12) | (self.vertex_indexes[0] & 0xFFF)
        data.extend(first_index.to_bytes(2, 'little'))
        data.extend(self.vertex_indexes[1].to_bytes(2, 'little'))
        data.extend(self.vertex_indexes[2].to_bytes(2, 'little'))
        data.extend(self.vta.to_binary())
        data.extend(self.vtb.to_binary())
        data.extend(self.tex_id_1.to_bytes(2, 'little'))
        data.extend(self.vtc.to_binary())
        data.extend(self.tex_id_2.to_bytes(2, 'little'))
        return data  # 16 bytes
    def __str__(self):
        return f"Triangle(VertexIndex{self.vertex_indexes}, DepthBias:{self.depth_bias}, UVData:{self.vta}{self.vtb}{self.vtc}, TexId({self.tex_id_1, self.tex_id_2}))"
    def __repr__(self):
        return self.__str__()

class GeometryQuad:
    SECTION_GEOMETRY_QUAD_VERTEX_INDEXES = {'offset': 0x00, 'size': 8, 'byteorder': 'little', 'name': 'nb_vertices_data', 'pretty_name': 'Mesh position'}
    SECTION_GEOMETRY_QUAD_TEX_COORD_1 = {'offset': 0x08, 'size': 2, 'byteorder': 'little', 'name': 'nb_vertices_data', 'pretty_name': 'Mesh position'}
    SECTION_GEOMETRY_QUAD_TEX_ID_1 = {'offset': 0x0A, 'size': 2, 'byteorder': 'little', 'name': 'nb_vertices_data', 'pretty_name': 'Mesh position'}
    SECTION_GEOMETRY_QUAD_TEX_COORD_2 = {'offset': 0xC, 'size': 2, 'byteorder': 'little', 'name': 'nb_vertices_data', 'pretty_name': 'Mesh position'}
    SECTION_GEOMETRY_QUAD_TEX_ID_2 = {'offset': 0x0E, 'size': 2, 'byteorder': 'little', 'name': 'nb_vertices_data', 'pretty_name': 'Mesh position'}
    SECTION_GEOMETRY_QUAD_TEX_COORD_3 = {'offset': 0x10, 'size': 2, 'byteorder': 'little', 'name': 'nb_vertices_data', 'pretty_name': 'Mesh position'}
    SECTION_GEOMETRY_QUAD_TEX_COORD_4 = {'offset': 0x12, 'size': 2, 'byteorder': 'little', 'name': 'nb_vertices_data', 'pretty_name': 'Mesh position'}
    def __init__(self):
        self.vertex_indexes = [0]*4
        self.vta: UV = UV()
        self.tex_id_1 = 0
        self.vtb: UV = UV()
        self.tex_id_2 = 0
        self.vtc: UV = UV()
        self.vtd: UV = UV()
        self.depth_bias = 0  # top nibble of first index: (nibble - 8), 0 = neutral

    def analyze(self, data:bytes):
        first_index = int.from_bytes(data[0:2], byteorder=self.SECTION_GEOMETRY_QUAD_VERTEX_INDEXES['byteorder'])
        self.depth_bias = (first_index >> 12) - 8
        self.vertex_indexes[0] = first_index & 0xFFF
        self.vertex_indexes[1] = int.from_bytes(data[2:4], byteorder=self.SECTION_GEOMETRY_QUAD_VERTEX_INDEXES['byteorder'])& 0xFFF
        self.vertex_indexes[2] = int.from_bytes(data[4:6], byteorder=self.SECTION_GEOMETRY_QUAD_VERTEX_INDEXES['byteorder'])& 0xFFF
        self.vertex_indexes[3] = int.from_bytes(data[6:8], byteorder=self.SECTION_GEOMETRY_QUAD_VERTEX_INDEXES['byteorder'])& 0xFFF
        self.vta.analyze(data[8:10])
        self.tex_id_1 = int.from_bytes(data[10:12], byteorder=self.SECTION_GEOMETRY_QUAD_TEX_ID_1['byteorder'])
        self.vtb.analyze(data[12:14])
        self.tex_id_2 = int.from_bytes(data[14:16], byteorder=self.SECTION_GEOMETRY_QUAD_TEX_ID_2['byteorder'])
        self.vtc.analyze(data[16:18])
        self.vtd.analyze(data[18:20])

    def get_uv_str(self):
        return f"{self.vta}{self.vtb}{self.vtc}{self.vtd}"

    def is_see_through(self):
        """Any 0xFE00 bit of the TPage word: ParsePolygons (0x50FDF0) turns on the semi-transparency
        of the face (command 0x24/0x2C becomes 0x26/0x2E). The blend mode is TPage bits 5-6: additive
        in every vanilla battle model (wings, lantern, Lion Heart's blade)."""
        return (self.tex_id_2 & SEE_THROUGH_BITS) != 0

    def get_byte(self) -> bytearray:
        data = bytearray()
        first_index = (((self.depth_bias + 8) & 0xF) << 12) | (self.vertex_indexes[0] & 0xFFF)
        data.extend(first_index.to_bytes(2, 'little'))
        data.extend(self.vertex_indexes[1].to_bytes(2, 'little'))
        data.extend(self.vertex_indexes[2].to_bytes(2, 'little'))
        data.extend(self.vertex_indexes[3].to_bytes(2, 'little'))
        data.extend(self.vta.to_binary())
        data.extend(self.tex_id_1.to_bytes(2, 'little'))
        data.extend(self.vtb.to_binary())
        data.extend(self.tex_id_2.to_bytes(2, 'little'))
        data.extend(self.vtc.to_binary())
        data.extend(self.vtd.to_binary())
        return data  # 20 bytes
    def __str__(self):
        return f"Quad(VertexIndex{self.vertex_indexes}, DepthBias:{self.depth_bias}, UVData{self.vta}{self.vtb}{self.vtc}{self.vtd}, TexId({self.tex_id_1, self.tex_id_2}))"
    def __repr__(self):
        return self.__str__()


class GeometryColoredTriangle(GeometryTriangle):
    """Colored triangle (20 bytes): textured triangle + raw GPU color command dword
    {red, green, blue, code}. Unused by vanilla monsters; used by battle stages and
    magic-effect models."""
    def __init__(self):
        super().__init__()
        self.color_command = 0

    def analyze(self, data:bytes):
        super().analyze(data[0:16])
        self.color_command = int.from_bytes(data[16:20], byteorder='little')

    def get_rgb_norm(self):
        return ((self.color_command & 0xFF) / 255.0,
                ((self.color_command >> 8) & 0xFF) / 255.0,
                ((self.color_command >> 16) & 0xFF) / 255.0)

    def get_byte(self) -> bytearray:
        data = super().get_byte()
        data.extend(self.color_command.to_bytes(4, 'little'))
        return data  # 20 bytes
    def __str__(self):
        return f"Colored{super().__str__()[:-1]}, Color:{self.color_command:08X})"


class GeometryColoredQuad(GeometryQuad):
    """Colored quad (24 bytes): textured quad + raw GPU color command dword
    {red, green, blue, code}. Unused by vanilla monsters; used by battle stages and
    magic-effect models."""
    def __init__(self):
        super().__init__()
        self.color_command = 0

    def analyze(self, data:bytes):
        super().analyze(data[0:20])
        self.color_command = int.from_bytes(data[20:24], byteorder='little')

    def get_rgb_norm(self):
        return ((self.color_command & 0xFF) / 255.0,
                ((self.color_command >> 8) & 0xFF) / 255.0,
                ((self.color_command >> 16) & 0xFF) / 255.0)

    def get_byte(self) -> bytearray:
        data = super().get_byte()
        data.extend(self.color_command.to_bytes(4, 'little'))
        return data  # 24 bytes
    def __str__(self):
        return f"Colored{super().__str__()[:-1]}, Color:{self.color_command:08X})"


class UV:
    def __init__(self, member_size:int=1, vram_size:bool=False):
        self._u: int=0
        self._v: int=0
        self.member_size = member_size
        self.vram_size:bool = vram_size
    def analyze(self, data:bytes):
        self._u = int.from_bytes(data[0:self.member_size], byteorder='little')
        self._v = int.from_bytes(data[self.member_size:self.member_size*2], byteorder='little')

    def get_u_norm(self):
        return (self._u & 0xFF) / 128.0
    def get_v_norm(self):
        return (self._v & 0xFF) / 128.0
    def get_u_raw(self):
        return self._u
    def get_v_raw(self):
        return self._v
    def get_u_pixel(self):
        if self.vram_size:
            return self._u * 2
        else:
            return self._u
    def get_v_pixel(self):
        return self._v

    def set_u_pixel(self, value:int):
        if self.vram_size:
            self._u = math.floor(value / 2)
        else:  # In VRAM, you have for X 2 bytes data per texel
            self._u = value
    def set_v_pixel(self, value:int):
        self._v = value
    def to_binary(self):
        data = bytearray()
        data.extend(self._u.to_bytes(length=self.member_size, byteorder="little"))
        data.extend(self._v.to_bytes(length=self.member_size, byteorder="little"))
        return data
    def __str__(self):
        return f"UV({self.get_u_raw()},{self.get_v_raw()})"
    def __repr__(self):
        return self.__str__()

class ObjectData:
    SECTION_GEOMETRY_OBJECT_DATA_NB_VERTICES_DATA = {'offset': 0x00, 'size': 2, 'byteorder': 'little', 'name': 'nb_vertices_data', 'pretty_name': 'Mesh position', 'default_value':0}
    SECTION_GEOMETRY_OBJECT_DATA_PADDING = {'offset': 0x00, 'size': 0, 'byteorder': 'little', 'name': 'object_data_padding', 'pretty_name': 'Mesh position', 'default_value':0}
    SECTION_GEOMETRY_OBJECT_DATA_NB_TRIANGLE = {'offset': 0x00, 'size': 2, 'byteorder': 'little', 'name': 'nb_triangle', 'pretty_name': 'Mesh position', 'default_value':0}
    SECTION_GEOMETRY_OBJECT_DATA_NB_QUAD = {'offset': 0x02, 'size': 2, 'byteorder': 'little', 'name': 'nb_quad', 'pretty_name': 'Mesh position', 'default_value':0}
    SECTION_GEOMETRY_OBJECT_DATA_NB_COLORED_TRIANGLE = {'offset': 0x04, 'size': 2, 'byteorder': 'little', 'name': 'nb_colored_triangle', 'pretty_name': 'Nb colored triangles', 'default_value':0}
    SECTION_GEOMETRY_OBJECT_DATA_NB_COLORED_QUAD = {'offset': 0x06, 'size': 2, 'byteorder': 'little', 'name': 'nb_colored_quad', 'pretty_name': 'Nb colored quads', 'default_value':0}
    SECTION_GEOMETRY_OBJECT_DATA_UNUSED = {'offset': 0x08, 'size': 4, 'byteorder': 'little', 'name': 'object_unused', 'pretty_name': 'Unused (skipped by the renderer)', 'default_value':0}
    SECTION_GEOMETRY_OBJECT_DATA_TRIANGLE = {'offset': 0x0, 'size': 16, 'byteorder': 'little', 'name': 'triangle', 'pretty_name': 'Mesh position', 'default_value':[]}
    SECTION_GEOMETRY_OBJECT_DATA_QUAD = {'offset': 0x0, 'size': 20, 'byteorder': 'little', 'name': 'quad', 'pretty_name': 'Mesh position', 'default_value':[]}
    SECTION_GEOMETRY_OBJECT_DATA_COLORED_TRIANGLE = {'offset': 0x0, 'size': 20, 'byteorder': 'little', 'name': 'colored_triangle', 'pretty_name': 'Colored triangle', 'default_value':[]}
    SECTION_GEOMETRY_OBJECT_DATA_COLORED_QUAD = {'offset': 0x0, 'size': 24, 'byteorder': 'little', 'name': 'colored_quad', 'pretty_name': 'Colored quad', 'default_value':[]}

    def __init__(self):
        self.nb_vertices_data = 0
        self.vertices_data:List[VerticesData]= []
        self._nb_padding = 0
        self.nb_triangle = 0
        self.nb_quad = 0
        self.nb_colored_triangle = 0
        self.nb_colored_quad = 0
        self.unused = 0
        self.triangles:List[GeometryTriangle] = []
        self.quads:List[GeometryQuad] = []
        self.colored_triangles:List[GeometryColoredTriangle] = []
        self.colored_quads:List[GeometryColoredQuad] = []

    def get_uv_str(self):
        uv_str = "Triangle:\n"
        for triangle in self.triangles:
            uv_str+= triangle.get_uv_str()
        uv_str += "\nQuad:\n"
        for quad in self.quads:
            uv_str+= quad.get_uv_str()
        return uv_str

    def get_byte(self):
        nb_vertices_data_byte = self.nb_vertices_data.to_bytes(length=self.SECTION_GEOMETRY_OBJECT_DATA_NB_VERTICES_DATA['size'], byteorder=self.SECTION_GEOMETRY_OBJECT_DATA_NB_VERTICES_DATA['byteorder'])
        vertices_data_byte = bytearray()
        for vertices_data in self.vertices_data:
            vertices_data_byte.extend(vertices_data.get_byte())
        size_section_till_now = len(nb_vertices_data_byte) + len(vertices_data_byte)
        self._nb_padding = (4 - (size_section_till_now % 4)) % 4
        nb_padding_byte = bytearray()
        for i in range(self._nb_padding):
            nb_padding_byte.extend([0])
        nb_triangle_byte = self.nb_triangle.to_bytes(length=self.SECTION_GEOMETRY_OBJECT_DATA_NB_TRIANGLE['size'], byteorder=self.SECTION_GEOMETRY_OBJECT_DATA_NB_TRIANGLE['byteorder'])
        nb_quad_byte = self.nb_quad.to_bytes(length=self.SECTION_GEOMETRY_OBJECT_DATA_NB_QUAD['size'], byteorder=self.SECTION_GEOMETRY_OBJECT_DATA_NB_QUAD['byteorder'])
        nb_colored_triangle_byte = self.nb_colored_triangle.to_bytes(length=self.SECTION_GEOMETRY_OBJECT_DATA_NB_COLORED_TRIANGLE['size'], byteorder=self.SECTION_GEOMETRY_OBJECT_DATA_NB_COLORED_TRIANGLE['byteorder'])
        nb_colored_quad_byte = self.nb_colored_quad.to_bytes(length=self.SECTION_GEOMETRY_OBJECT_DATA_NB_COLORED_QUAD['size'], byteorder=self.SECTION_GEOMETRY_OBJECT_DATA_NB_COLORED_QUAD['byteorder'])
        unused_byte = self.unused.to_bytes(length=self.SECTION_GEOMETRY_OBJECT_DATA_UNUSED['size'], byteorder=self.SECTION_GEOMETRY_OBJECT_DATA_UNUSED['byteorder'])
        triangle_byte = bytearray()
        for triangle in self.triangles:
            triangle_byte.extend(triangle.get_byte())
        quad_byte = bytearray()
        for quad in self.quads:
            quad_byte.extend(quad.get_byte())
        colored_triangle_byte = bytearray()
        for colored_triangle in self.colored_triangles:
            colored_triangle_byte.extend(colored_triangle.get_byte())
        colored_quad_byte = bytearray()
        for colored_quad in self.colored_quads:
            colored_quad_byte.extend(colored_quad.get_byte())

        return bytearray(nb_vertices_data_byte + vertices_data_byte + nb_padding_byte + nb_triangle_byte + nb_quad_byte
                         + nb_colored_triangle_byte + nb_colored_quad_byte + unused_byte
                         + triangle_byte + quad_byte + colored_triangle_byte + colored_quad_byte)
    def analyze(self, data:bytes):
        self.nb_vertices_data = int.from_bytes(data[0:2], byteorder=self.SECTION_GEOMETRY_OBJECT_DATA_NB_VERTICES_DATA['byteorder'])
        current_index = 2
        next_index = current_index + VerticesData.get_size(data[2:6])
        for i in range(self.nb_vertices_data):
            self.vertices_data.append(VerticesData())
            self.vertices_data[-1].analyze(data[current_index:next_index])
            if i < self.nb_vertices_data - 1:
                current_index = next_index
                next_index = next_index + VerticesData.get_size(data[current_index:current_index+4])
        self._nb_padding = (4 - (next_index % 4)) % 4
        next_index +=   self._nb_padding
        self.nb_triangle = int.from_bytes(data[next_index:next_index+2], byteorder=self.SECTION_GEOMETRY_OBJECT_DATA_NB_TRIANGLE['byteorder'])
        self.nb_quad = int.from_bytes(data[next_index+2:next_index+4], byteorder=self.SECTION_GEOMETRY_OBJECT_DATA_NB_QUAD['byteorder'])
        self.nb_colored_triangle = int.from_bytes(data[next_index+4:next_index+6], byteorder=self.SECTION_GEOMETRY_OBJECT_DATA_NB_COLORED_TRIANGLE['byteorder'])
        self.nb_colored_quad = int.from_bytes(data[next_index+6:next_index+8], byteorder=self.SECTION_GEOMETRY_OBJECT_DATA_NB_COLORED_QUAD['byteorder'])
        self.unused = int.from_bytes(data[next_index+8:next_index+12], byteorder=self.SECTION_GEOMETRY_OBJECT_DATA_UNUSED['byteorder'])
        current_index = next_index+12
        for i in range(self.nb_triangle):
            self.triangles.append(GeometryTriangle())
            self.triangles[-1].analyze(data[current_index: current_index + 16])
            current_index += 16
        for i in range(self.nb_quad):
            self.quads.append(GeometryQuad())
            self.quads[-1].analyze(data[current_index: current_index + 20])
            current_index += 20
        for i in range(self.nb_colored_triangle):
            self.colored_triangles.append(GeometryColoredTriangle())
            self.colored_triangles[-1].analyze(data[current_index: current_index + 20])
            current_index += 20
        for i in range(self.nb_colored_quad):
            self.colored_quads.append(GeometryColoredQuad())
            self.colored_quads[-1].analyze(data[current_index: current_index + 24])
            current_index += 24

    def __str__(self):
        return (f"ObjectData(NbVerticesData:{self.nb_vertices_data}, padding:{self._nb_padding}, NbTriangle:{self.nb_triangle}, NbQuad:{self.nb_quad}, "
                f"NbColoredTriangle:{self.nb_colored_triangle}, NbColoredQuad:{self.nb_colored_quad}, "
                f"{self.vertices_data}, {self.triangles}, {self.quads}, {self.colored_triangles}, {self.colored_quads})")
    def __repr__(self):
        return self.__str__()

    def get_triangles(self):
        triangle_list = []
        for triangle in self.triangles + self.colored_triangles:
            triangle_list.append(triangle.vertex_indexes)
        return triangle_list
    def get_quads(self):
        quad_list = []
        for quad in self.quads + self.colored_quads:
            quad_list.append(quad.vertex_indexes)
        return quad_list
    def get_vertices(self):
        vertices =  []
        for verticesData in self.vertices_data:
            for vertex in verticesData.vertices:
                vertices.append(vertex.get_list())
        return vertices

class VerticesData:
    SECTION_GEOMETRY_VERTICES_DATA_BONE_ID = {'offset': 0x00, 'size': 2, 'byteorder': 'little', 'name': 'vertices_bone_id', 'pretty_name': 'Vertices bone ID', 'default_value': 0}
    SECTION_GEOMETRY_VERTICES_DATA_NUMBER_VERTEX = {'offset': 0x02, 'size': 2, 'byteorder': 'little', 'name': 'nb_vertex', 'pretty_name': 'Number vertex', 'default_value': []}

    def __init__(self):
        self.bone_id = 0
        self.nb_vertices = 0
        self.vertices:List[Vertex]= []
    def get_byte(self):
        bone_id_byte = self.bone_id.to_bytes(2, byteorder='little')
        nb_vertices_byte = self.nb_vertices.to_bytes(2, byteorder='little')
        value_return = bytearray(bone_id_byte+nb_vertices_byte)
        for vertex in self.vertices:
            value_return.extend(vertex.get_byte())
        return value_return
    def analyze(self, data:bytes):
        self.bone_id = int.from_bytes(data[0:2], byteorder=self.SECTION_GEOMETRY_VERTICES_DATA_BONE_ID['byteorder'])
        self.nb_vertices = int.from_bytes(data[2:4], byteorder=self.SECTION_GEOMETRY_VERTICES_DATA_NUMBER_VERTEX['byteorder'])
        current_index = 4
        next_index = current_index + 6
        for i in range(self.nb_vertices):
            self.vertices.append(Vertex())
            self.vertices[-1].analyze(data[current_index:next_index])
            current_index = next_index
            next_index = next_index + 6
    def __str__(self):
        return f"VerticesData(BoneID:{self.bone_id}, NbVertices:{self.nb_vertices}, {self.vertices})"
    def __repr__(self):
        return self.__str__()
    @staticmethod
    def get_size(data:bytes):
        return int.from_bytes(data[2:4], byteorder=VerticesData.SECTION_GEOMETRY_VERTICES_DATA_NUMBER_VERTEX['byteorder'])*6+4



class Vertex:
    SECTION_GEOMETRY_VERTICES_DATA_VERTEX_X = {'offset': 0x00, 'size': 2, 'byteorder': 'little', 'name': 'vertexX', 'pretty_name': 'Vertex X', 'default_value':0}
    SECTION_GEOMETRY_VERTICES_DATA_VERTEX_Y = {'offset': 0x02, 'size': 2, 'byteorder': 'little', 'name': 'vertexY', 'pretty_name': 'Vertex Z', 'default_value':0}
    SECTION_GEOMETRY_VERTICES_DATA_VERTEX_Z = {'offset': 0x04, 'size': 2, 'byteorder': 'little', 'name': 'vertexZ', 'pretty_name': 'Vertex Y', 'default_value':0}
    SCALE = 1.0 / 2048.0
    def __init__(self):
        self._x = 0
        self._y = 0
        self._z = 0
    def get_byte(self):
        x_byte = self._x.to_bytes(length=self.SECTION_GEOMETRY_VERTICES_DATA_VERTEX_X['size'], byteorder=self.SECTION_GEOMETRY_VERTICES_DATA_VERTEX_X['byteorder'], signed=True)
        y_byte = self._y.to_bytes(length=self.SECTION_GEOMETRY_VERTICES_DATA_VERTEX_Y['size'], byteorder=self.SECTION_GEOMETRY_VERTICES_DATA_VERTEX_Y['byteorder'], signed=True)
        z_byte = self._z.to_bytes(length=self.SECTION_GEOMETRY_VERTICES_DATA_VERTEX_Z['size'], byteorder=self.SECTION_GEOMETRY_VERTICES_DATA_VERTEX_Z['byteorder'], signed=True)
        return bytearray(x_byte + z_byte + y_byte)
    def analyze(self, data:bytes):
        self._x = int.from_bytes(data[0:2], byteorder=self.SECTION_GEOMETRY_VERTICES_DATA_VERTEX_X['byteorder'], signed=True)
        self._y  = int.from_bytes(data[4:6], byteorder=self.SECTION_GEOMETRY_VERTICES_DATA_VERTEX_Y['byteorder'], signed=True)
        self._z  = int.from_bytes(data[2:4], byteorder=self.SECTION_GEOMETRY_VERTICES_DATA_VERTEX_Z['byteorder'], signed=True)

    def get_list(self):
        return -self._x*self.SCALE, self._z*self.SCALE, -self._y*self.SCALE
    def __str__(self):
        return f"Vertex{self.get_list()}"
    def __repr__(self):
        return self.__str__()


class GeometrySection:
    SECTION_GEOMETRY_HEADER_NB_OBJECT = {'offset': 0x00, 'size': 4, 'byteorder': 'little', 'name': 'nb_object', 'pretty_name': 'Nb object', 'default_value':0}
    SECTION_GEOMETRY_HEADER_OBJECT_OFFSET = {'offset': 0x02, 'size': 4, 'byteorder': 'little', 'name': 'offset', 'pretty_name': 'Mesh position', 'default_value':[]}
    SECTION_GEOMETRY_END = {'offset': 0x00, 'size': 4, 'byteorder': 'little', 'name': 'vertices_count', 'pretty_name': 'Vertex count of the biggest object', 'default_value':0}
    def __init__(self):
        self.nb_object = 0
        self.offset:List[int] = []
        self.object_data:List[ObjectData] = []
        self.end = 0

    def get_uv_str(self):
        uv_str = "ObjectData:\n"
        for object_data in self.object_data:
            uv_str += object_data.get_uv_str()
        return uv_str

    def get_byte(self):
        nb_object_byte = self.nb_object.to_bytes(length=self.SECTION_GEOMETRY_HEADER_NB_OBJECT['size'], byteorder=self.SECTION_GEOMETRY_HEADER_NB_OBJECT['byteorder'])
        nb_offset_byte = bytearray()
        for offset in self.offset:
            nb_offset_byte.extend(offset.to_bytes(length=self.SECTION_GEOMETRY_HEADER_OBJECT_OFFSET['size'], byteorder=self.SECTION_GEOMETRY_HEADER_OBJECT_OFFSET['byteorder']))
        object_data_byte = bytearray()
        for object_data in self.object_data:
            object_data_byte.extend(object_data.get_byte())
        end_byte = self.end.to_bytes(length=self.SECTION_GEOMETRY_END['size'], byteorder=self.SECTION_GEOMETRY_END['byteorder'])

        return bytearray(nb_object_byte+nb_offset_byte+object_data_byte+end_byte)

    def analyze(self, data:bytes):
        # Analysing REPLACES the geometry, it does not add to it (see BoneSection.analyze):
        # undo/redo re-analyses this section on the same object.
        self.offset = []
        self.object_data = []
        current_index = 0
        next_index = self.SECTION_GEOMETRY_HEADER_NB_OBJECT['size']
        self.nb_object = int.from_bytes(data[current_index:next_index], byteorder=self.SECTION_GEOMETRY_HEADER_NB_OBJECT['byteorder'])
        current_index = next_index
        next_index = current_index + self.SECTION_GEOMETRY_HEADER_OBJECT_OFFSET['size']
        for i in range(self.nb_object):
            self.offset.append(int.from_bytes(data[current_index:next_index], byteorder=self.SECTION_GEOMETRY_HEADER_OBJECT_OFFSET['byteorder']))
            current_index = next_index
            next_index = current_index + self.SECTION_GEOMETRY_HEADER_OBJECT_OFFSET['size']
        for i in range(self.nb_object):
            current_index = self.offset[i]
            if i == self.nb_object - 1:
                next_index = len(data)-4
            else:
                next_index = self.offset[i+1]
            self.object_data.append(ObjectData())
            self.object_data[-1].analyze(data[current_index: next_index])
        self.end = int.from_bytes(data[-4:], byteorder=self.SECTION_GEOMETRY_END['byteorder'])

    def __str__(self):
        return f"Nb object:{self.nb_object}, offset:{self.offset}, {self.object_data}, end: {self.end}"
    def __repr__(self):
        return self.__str__()
    def get_vertices(self):
        vertices_list = []
        for object in self.object_data:
            vertices_list.extend(object.get_vertices())
        return vertices_list

    def get_triangles(self):
        all_tri = []
        offset = 0
        for obj in self.object_data:
            obj_vert_count = sum(vd.nb_vertices for vd in obj.vertices_data)
            for tri in obj.triangles + obj.colored_triangles:
                all_tri.append((
                    tri.vertex_indexes[0] + offset,
                    tri.vertex_indexes[1] + offset,
                    tri.vertex_indexes[2] + offset
                ))
            offset += obj_vert_count
        return all_tri
    def get_quads(self):
        all_quads = []
        offset = 0
        for obj in self.object_data:
            obj_vert_count = sum(vd.nb_vertices for vd in obj.vertices_data)
            for quad in obj.quads + obj.colored_quads:
                all_quads.append((
                    quad.vertex_indexes[0] + offset,
                    quad.vertex_indexes[1] + offset,
                    quad.vertex_indexes[2] + offset,
                    quad.vertex_indexes[3] + offset
                ))
            offset += obj_vert_count
        return all_quads

    def get_triangles_with_uv(self):
        """Returns list of (vertex_indices_tuple, uvs_tuple, tex_id, depth_bias) for every triangle."""
        result = []
        offset = 0
        for obj in self.object_data:
            obj_vert_count = sum(vd.nb_vertices for vd in obj.vertices_data)
            for tri in obj.triangles:
                indices = (
                    tri.vertex_indexes[2] + offset,  # C
                    tri.vertex_indexes[0] + offset,  # A
                    tri.vertex_indexes[1] + offset,  # B
                )
                uvs = (
                    (tri.vta.get_u_norm(), tri.vta.get_v_norm()),  # for C
                    (tri.vtb.get_u_norm(), tri.vtb.get_v_norm()),  # for A
                    (tri.vtc.get_u_norm(), tri.vtc.get_v_norm()),  # for B
                )
                # tex_id_1 is the PSX CLUT word (y << 6 | x / 16), one palette row per texture, so
                # the whole word tells the textures apart. Its low byte alone does not: rows 224
                # and 228 (0x3800 / 0x3900) share 0x00 and c0m121's wings got the body texture.
                tex_id = tri.tex_id_1
                result.append((indices, uvs, tex_id, tri.depth_bias))
            offset += obj_vert_count
        return result

    def get_quads_with_uv(self):
        """Returns list of (vertex_indices_tuple, uvs_tuple, tex_id, depth_bias) for every quad."""
        result = []
        offset = 0
        for obj in self.object_data:
            obj_vert_count = sum(vd.nb_vertices for vd in obj.vertices_data)
            for quad in obj.quads:
                indices = (
                    quad.vertex_indexes[0] + offset,  # A
                    quad.vertex_indexes[1] + offset,  # B
                    quad.vertex_indexes[2] + offset,  # C
                    quad.vertex_indexes[3] + offset,  # D
                )
                uvs = (
                    (quad.vta.get_u_norm(), quad.vta.get_v_norm()),
                    (quad.vtb.get_u_norm(), quad.vtb.get_v_norm()),
                    (quad.vtc.get_u_norm(), quad.vtc.get_v_norm()),
                    (quad.vtd.get_u_norm(), quad.vtd.get_v_norm()),
                )
                tex_id = quad.tex_id_1  # full CLUT word, see get_triangles_with_uv
                result.append((indices, uvs, tex_id, quad.depth_bias))
            offset += obj_vert_count
        return result

    def get_triangles_see_through(self):
        """Bool per entry of get_triangles_with_uv: the face is drawn see-through."""
        return [tri.is_see_through() for obj in self.object_data for tri in obj.triangles]

    def get_quads_see_through(self):
        """Bool per entry of get_quads_with_uv: the face is drawn see-through."""
        return [quad.is_see_through() for obj in self.object_data for quad in obj.quads]

    def get_colored_triangles_with_color(self):
        """Returns list of (vertex_indices_tuple, rgb_norm_tuple, depth_bias) for every colored triangle."""
        result = []
        offset = 0
        for obj in self.object_data:
            obj_vert_count = sum(vd.nb_vertices for vd in obj.vertices_data)
            for tri in obj.colored_triangles:
                indices = (
                    tri.vertex_indexes[0] + offset,
                    tri.vertex_indexes[1] + offset,
                    tri.vertex_indexes[2] + offset,
                )
                result.append((indices, tri.get_rgb_norm(), tri.depth_bias))
            offset += obj_vert_count
        return result

    def get_colored_quads_with_color(self):
        """Returns list of (vertex_indices_tuple, rgb_norm_tuple, depth_bias) for every colored quad."""
        result = []
        offset = 0
        for obj in self.object_data:
            obj_vert_count = sum(vd.nb_vertices for vd in obj.vertices_data)
            for quad in obj.colored_quads:
                indices = (
                    quad.vertex_indexes[0] + offset,
                    quad.vertex_indexes[1] + offset,
                    quad.vertex_indexes[2] + offset,
                    quad.vertex_indexes[3] + offset,
                )
                result.append((indices, quad.get_rgb_norm(), quad.depth_bias))
            offset += obj_vert_count
        return result

# Section 3 data:
class BitWriter:
    """Helper class to write bit-packed data - LSB first order"""

    def __init__(self):
        self._data = bytearray()
        self._buffer = 0
        self._bits_in_buffer = 0

    def write_bits(self, value: int, count: int):
        """Write 'count' bits of value (supports up to 16 bits)"""
        if count <= 0:
            return
        if count > 16:
            raise ValueError("count must be <= 16")

        # Mask to required bits
        value &= (1 << count) - 1

        # Add bits to buffer (LSB first)
        self._buffer |= (value << self._bits_in_buffer)
        self._bits_in_buffer += count

        # Write full bytes
        while self._bits_in_buffer >= 8:
            self._data.append(self._buffer & 0xFF)
            self._buffer >>= 8
            self._bits_in_buffer -= 8

    def write_bit(self, value: bool):
        self.write_bits(1 if value else 0, 1)

    def flush(self):
        if self._bits_in_buffer > 0:
            self._data.append(self._buffer & 0xFF)
            self._buffer = 0
            self._bits_in_buffer = 0

    def get_data(self, flush=True) -> bytearray:
        if flush:
            self.flush()
        return self._data

    def align_to_byte(self):
        """Pad the current bits to reach a byte boundary"""
        if self._bits_in_buffer > 0:
            # Pad with zeros to reach byte boundary
            remaining = 8 - self._bits_in_buffer
            self.write_bits(0, remaining)

    def write_byte(self, value: int):
        """Write a full byte, aligned to byte boundary"""
        self.write_bits(value & 0xFF, 8)
    def get_size_including_buffer(self) -> int:
        """Get the total size in bytes including pending bits in buffer"""
        return len(self._data) + (1 if self._bits_in_buffer > 0 else 0)
class  BitReader:
    """
    Port of ExtapathyExtended.BitReader.
    Reads from a bytes buffer with a sub-byte bit cursor.
    ReadBits(n) reads n bits, sign-extends to short (16-bit signed).
    """
    POSITION_READ_HELPER = [3, 6, 9, 16]
    ROTATION_READ_HELPER = [3, 6, 8, 12]

    def __init__(self, data: bytes, start_byte: int = 0):
        self._data = data
        self._byte_pos = start_byte
        self._bit_pos = 0  # sub-byte bit offset (0–7)

    def read_bit(self) -> bool:
        return (self.read_bits(1) & 1) != 0

    def read_bits(self, count: int) -> int:
        if count > 16:
            raise ValueError("count must be <= 16")

        pos = self._byte_pos
        b0 = self._data[pos] if pos < len(self._data) else 0
        b1 = self._data[pos + 1] if pos + 1 < len(self._data) else 0
        b2 = self._data[pos + 2] if pos + 2 < len(self._data) else 0

        temp = b0 | (b1 << 8) | (b2 << 16)

        # Shift to align the bits
        temp = (temp >> self._bit_pos) & ((1 << count) - 1)

        # Sign-extend for signed values (always treat as signed 16-bit)
        if count <= 16:
            # Check if the highest bit is set
            if temp & (1 << (count - 1)):
                temp -= (1 << count)

        # Advance stream
        self._byte_pos = pos + (count + self._bit_pos) // 8
        self._bit_pos = (count + self._bit_pos) % 8

        return temp

    def read_position_type(self) -> Tuple[int, int]:
        """2-bit index → lookup in [3,6,9,16] → read that many bits signed."""
        count_index = self.read_bits(2) & 3
        return count_index, self.read_bits(self.POSITION_READ_HELPER[count_index])

    def read_rotation_type(self) -> Tuple[bool, int, int]:
        """
        1-bit flag: if 0 → return 0 (no rotation).
        If 1 → 2-bit index → lookup in [3,6,8,12] → read that many bits signed.
        """
        should_read = (self.read_bits(1) & 1) != 0
        count_index = 0
        if not should_read:
            vector_axis = 0
        else:
            count_index = self.read_bits(2) & 3
            vector_axis = self.read_bits(self.ROTATION_READ_HELPER[count_index])
        return should_read, count_index, vector_axis


class Matrix4x4:
    """Direct port of XNA Matrix (4x4 row-major, translation in row 3)"""

    def __init__(self):
        # Identity matrix
        self.M11 = 1.0
        self.M12 = 0.0
        self.M13 = 0.0
        self.M14 = 0.0
        self.M21 = 0.0
        self.M22 = 1.0
        self.M23 = 0.0
        self.M24 = 0.0
        self.M31 = 0.0
        self.M32 = 0.0
        self.M33 = 1.0
        self.M34 = 0.0
        self.M41 = 0.0
        self.M42 = 0.0
        self.M43 = 0.0
        self.M44 = 1.0

    @staticmethod
    def CreateRotationX(angle_deg):
        """Matches MakiExtended.GetRotationMatrixX"""
        r = math.radians(angle_deg)
        c = math.cos(r)
        s = math.sin(r)
        mat = Matrix4x4()
        mat.M22 = c
        mat.M23 = -s
        mat.M32 = s
        mat.M33 = c
        return mat

    @staticmethod
    def CreateRotationY(angle_deg):
        """Matches MakiExtended.GetRotationMatrixY"""
        r = math.radians(angle_deg)
        c = math.cos(r)
        s = math.sin(r)
        mat = Matrix4x4()
        mat.M11 = c
        mat.M13 = s
        mat.M31 = -s
        mat.M33 = c
        return mat

    @staticmethod
    def CreateRotationZ(angle_deg):
        """Matches MakiExtended.GetRotationMatrixZ"""
        r = math.radians(angle_deg)
        c = math.cos(r)
        s = math.sin(r)
        mat = Matrix4x4()
        mat.M11 = c
        mat.M12 = -s
        mat.M21 = s
        mat.M22 = c
        return mat
    @staticmethod
    def MultiplyColumnMajor(a, b):
        """
        Column-major multiplication: result = b * a.
        Mimics MakiExtended.MatrixMultiply in C#.
        """
        result = Matrix4x4()
        result.M11 = b.M11 * a.M11 + b.M21 * a.M12 + b.M31 * a.M13
        result.M12 = b.M11 * a.M21 + b.M21 * a.M22 + b.M31 * a.M23
        result.M13 = b.M11 * a.M31 + b.M21 * a.M32 + b.M31 * a.M33
        result.M14 = 0

        result.M21 = b.M12 * a.M11 + b.M22 * a.M12 + b.M32 * a.M13
        result.M22 = b.M12 * a.M21 + b.M22 * a.M22 + b.M32 * a.M23
        result.M23 = b.M12 * a.M31 + b.M22 * a.M32 + b.M32 * a.M33
        result.M24 = 0

        result.M31 = b.M13 * a.M11 + b.M23 * a.M12 + b.M33 * a.M13
        result.M32 = b.M13 * a.M21 + b.M23 * a.M22 + b.M33 * a.M23
        result.M33 = b.M13 * a.M31 + b.M23 * a.M32 + b.M33 * a.M33
        result.M34 = 0

        result.M41 = 0
        result.M42 = 0
        result.M43 = 0
        result.M44 = 0
        return result

    @staticmethod
    def MultiplyRowMajor(a, b):
        """
        Row-major multiplication: result = a * b.
        Mimics XNA Matrix.Multiply.
        """
        result = Matrix4x4()
        result.M11 = a.M11*b.M11 + a.M12*b.M21 + a.M13*b.M31 + a.M14*b.M41
        result.M12 = a.M11*b.M12 + a.M12*b.M22 + a.M13*b.M32 + a.M14*b.M42
        result.M13 = a.M11*b.M13 + a.M12*b.M23 + a.M13*b.M33 + a.M14*b.M43
        result.M14 = a.M11*b.M14 + a.M12*b.M24 + a.M13*b.M34 + a.M14*b.M44

        result.M21 = a.M21*b.M11 + a.M22*b.M21 + a.M23*b.M31 + a.M24*b.M41
        result.M22 = a.M21*b.M12 + a.M22*b.M22 + a.M23*b.M32 + a.M24*b.M42
        result.M23 = a.M21*b.M13 + a.M22*b.M23 + a.M23*b.M33 + a.M24*b.M43
        result.M24 = a.M21*b.M14 + a.M22*b.M24 + a.M23*b.M34 + a.M24*b.M44

        result.M31 = a.M31*b.M11 + a.M32*b.M21 + a.M33*b.M31 + a.M34*b.M41
        result.M32 = a.M31*b.M12 + a.M32*b.M22 + a.M33*b.M32 + a.M34*b.M42
        result.M33 = a.M31*b.M13 + a.M32*b.M23 + a.M33*b.M33 + a.M34*b.M43
        result.M34 = a.M31*b.M14 + a.M32*b.M24 + a.M33*b.M34 + a.M34*b.M44

        result.M41 = a.M41*b.M11 + a.M42*b.M21 + a.M43*b.M31 + a.M44*b.M41
        result.M42 = a.M41*b.M12 + a.M42*b.M22 + a.M43*b.M32 + a.M44*b.M42
        result.M43 = a.M41*b.M13 + a.M42*b.M23 + a.M43*b.M33 + a.M44*b.M43
        result.M44 = a.M41*b.M14 + a.M42*b.M24 + a.M43*b.M34 + a.M44*b.M44
        return result

class Vector3D:
    def __init__(self, x: float = 0, y: float = 0, z: float = 0):
        self.x = x
        self.y = y
        self.z = z

class RotationType:
    def __init__(self, is_rotation_type_available:bool = False, rotation_type_bits:int = 0, vector_axis: int = 0):
        self.is_rotation_type_available:bool = is_rotation_type_available
        self.rotation_type_bits:int = rotation_type_bits
        self._vector_axis: int = vector_axis
        self._vector_axis_deg: float = 0
        self.rotate_raw(self._vector_axis)
    def rotate_deg(self, deg):
        """Set the rotation from a value in degrees, on the format's own grid.

        A rotation is stored as a whole number of raw units (4096 per turn = 0.088 deg per unit),
        so the degrees are rounded to the nearest unit and then DERIVED back from it: what the 3D
        view draws is exactly what the save writes and a re-open reads. Keeping the typed degrees
        next to the rounded raw value instead made the viewer pose the model on an angle the file
        cannot hold, so the pose silently shifted (by up to half a unit per axis, and more down a
        long bone chain) the first time the file was re-opened.
        """
        self.rotate_raw(round(deg * 4096.0 / 360.0))
    def rotate_raw(self, raw):
        self._vector_axis = raw
        self._vector_axis_deg = raw * 360.0 / 4096.0
    def get_rotate_deg(self):
        return self._vector_axis_deg
    def get_rotate_raw(self):
        return self._vector_axis

    def __str__(self):
        return f"RotType(Available:{self.is_rotation_type_available}, Bits:{self.rotation_type_bits}, Value:{self._vector_axis})"
    def __repr__(self):
        return self.__str__()

class RotationVectorDataSupp:
    """Per-bone scale channels (squash-and-stretch), one per axis (X, Y, Z).

    Engine semantics (FF8_EN.exe Battle__ReadBoneScale): each channel is 1 flag bit;
    when the flag is clear the scale is exactly 1024 raw (= 1.0, neutral), when set a
    16-bit signed payload follows and the raw scale is payload + 1024.
    Scales are ABSOLUTE per frame (not accumulated like rotations) and hierarchical
    at transform time (child effective scale = parent scale * value / 1024).
    Only consumed on frames whose mode bit is 1.
    unk1/unk2/unk3 keep the historical names for the bitstream writer: they store the
    raw 16-bit payloads for the X, Y and Z channels respectively."""
    SCALE_NEUTRAL_RAW = 1024

    def __init__(self):
        self.unk1: int = 0
        self.unk2: int = 0
        self.unk3: int = 0
        self.unk_flag1: bool = False
        self.unk_flag2: bool = False
        self.unk_flag3: bool = False

    def get_scale_raw(self, axis: int) -> int:
        """Raw scale of axis 0/1/2 (X/Y/Z); 1024 = 1.0 neutral."""
        flag = (self.unk_flag1, self.unk_flag2, self.unk_flag3)[axis]
        if not flag:
            return self.SCALE_NEUTRAL_RAW
        payload = (self.unk1, self.unk2, self.unk3)[axis]
        return payload + self.SCALE_NEUTRAL_RAW

    def get_scale_factor(self, axis: int) -> float:
        """Scale of axis 0/1/2 (X/Y/Z) as a float factor, 1.0 = neutral."""
        return self.get_scale_raw(axis) / self.SCALE_NEUTRAL_RAW

    def get_scale_factors(self):
        return (self.get_scale_factor(0), self.get_scale_factor(1), self.get_scale_factor(2))

    def set_scale_raw(self, axis: int, raw: int):
        payload = raw - self.SCALE_NEUTRAL_RAW
        if payload == 0:
            # Neutral scale is stored as "no payload" (single 0 bit), like vanilla data
            payload = 0
            flag = False
        else:
            flag = True
        if axis == 0:
            self.unk1, self.unk_flag1 = payload, flag
        elif axis == 1:
            self.unk2, self.unk_flag2 = payload, flag
        else:
            self.unk3, self.unk_flag3 = payload, flag

    def set_scale_factor(self, axis: int, factor: float):
        self.set_scale_raw(axis, round(factor * self.SCALE_NEUTRAL_RAW))

    def is_neutral(self) -> bool:
        return not (self.unk_flag1 or self.unk_flag2 or self.unk_flag3)


class PositionType:
    """One axis of the skeleton's per-frame root position (where the whole model stands).

    Stored raw, converted to the world units the vertices and bone matrices use so the viewer can
    simply translate the model by it.
    """
    SCALE = -1.0 /204.8  # Negative scale to match vertex coordinate system

    # World units per raw unit, per axis (X, Y, Z). The magnitude is the same on all three; the
    # SIGNS are what puts the root position in the same space as the posed vertices - X and Y are
    # mirrored, Z is NOT.
    #
    # Z used to be mirrored like the other two, which sent the model the wrong way: the axis a
    # player sees as forward/backward ran backwards in game compared to the editor. That Z is the
    # odd one out was already established independently by the weapon overlay, which only lines a
    # grip vertex up with the body's hand bone when the root delta is mapped (x, y, -z) out of the
    # old uniformly-negative scale (calibrated on Squall/Seifer/Irvine over full attack swings,
    # see Ifrit3DWidget._current_weapon_verts). Applying that mirror here instead makes it the one
    # convention everything shares.
    #
    # Nothing about the FILE changes: the raw value is untouched, only how it is shown and typed.
    AXIS_SCALE = (SCALE, SCALE, -SCALE)

    def __init__(self, position_type_bits: int = 0, vector_axis: int = 0, axis: int = 0):
        self.position_type_bits: int = position_type_bits
        self._vector_axis: int = vector_axis
        self.scale:float = self.AXIS_SCALE[axis]

    def get_pos_raw(self):
        return self._vector_axis

    def get_pos_world(self):
        """Return scaled world position to match vertex coordinate system"""
        return self._vector_axis * self.scale

    def move_world(self, move_value: float):
        self._vector_axis += round(move_value / self.scale)

    def move_raw(self, move_value: int):
        self._vector_axis += move_value

    def set_pos_raw(self, pos_raw: int):
        self._vector_axis = pos_raw

    def set_pos_world(self, pos_world: float):
        self._vector_axis = round(pos_world / self.scale)

    def __str__(self):
        return f"typeBit: {self.position_type_bits}, Val:{self.get_pos_world()}"

    def __repr__(self):
        return f"PositionType({self.__str__()})"

class AnimationFrame:
    def __init__(self, nb_bones: int):
        self.position: List[PositionType] = []
        self.rotation_vector_data: List[List[RotationType]] =  [[] for _ in range(nb_bones)]
        #self.bone_rot_raw: List[Vector3D] = [Vector3D() for _ in range(nb_bones)]
        #self.bone_rot_deg: List[Tuple[float, float, float]] = [(0.0, 0.0, 0.0) for _ in range(nb_bones)]
        # bone_matrices / bone_chain_matrices / bone_acc_scale are DERIVED render data
        # (recomputable from the rotations via set_all_bones_matrix). They are ~60% of a
        # monster's animation RAM, so a parsed file that isn't being shown in 3D drops them
        # (AnimationSection.free_bone_matrices) and rebuilds on demand. _reset_matrix_lists
        # re-allocates them; free_matrices() drops them to None.
        self._reset_matrix_lists(nb_bones)
        self.rotation_vector_data_supp: List[RotationVectorDataSupp] = [RotationVectorDataSupp() for _ in range(nb_bones)]
        self.mode_bit:int = 0

    def _reset_matrix_lists(self, nb_bones: int):
        self.bone_matrices: List[Matrix4x4] = [Matrix4x4() for _ in range(nb_bones)]  # identity (scaled, used for skinning)
        # Unscaled rotation chain (parent * local), kept separate so a parent's
        # non-uniform scale doesn't contaminate the children's rotations —
        # mirrors the engine, which chains rotations and applies the
        # accumulated scale only on the stored per-bone matrix.
        self.bone_chain_matrices: List[Matrix4x4] = [Matrix4x4() for _ in range(nb_bones)]
        # Accumulated per-axis scale down the hierarchy (1.0 = neutral)
        self.bone_acc_scale: List[Tuple[float, float, float]] = [(1.0, 1.0, 1.0) for _ in range(nb_bones)]

    def free_matrices(self):
        """Drop this frame's derived render matrices (recomputable from the rotations)."""
        self.bone_matrices = None
        self.bone_chain_matrices = None
        self.bone_acc_scale = None

    def get_bone_scale_factors(self, bone_id: int) -> Tuple[float, float, float]:
        """Per-bone scale of this frame (1.0 neutral). Only meaningful when mode_bit is 1."""
        if self.mode_bit == 1 and bone_id < len(self.rotation_vector_data_supp):
            return self.rotation_vector_data_supp[bone_id].get_scale_factors()
        return (1.0, 1.0, 1.0)


    def __str__(self):
        return f"AnimationFrame(pos:{self.position}, bones_rot:{self.rotation_vector_data}, mode:{self.mode_bit})"

    def __repr__(self):
        return self.__str__()

    def write_to_writer(self, writer: BitWriter, prev_frame: 'AnimationFrame' = None):
        """Write frame data to an existing BitWriter (no flushing)"""
        # Positions
        for axis in range(3):
            if prev_frame is None:
                raw_value = self.position[axis].get_pos_raw()
            else:
                raw_value = self.position[axis].get_pos_raw() - prev_frame.position[axis].get_pos_raw()

            raw_value = raw_value & 0xFFFF
            ti = self.position[axis].position_type_bits
            n = BitReader.POSITION_READ_HELPER[ti]
            writer.write_bits(ti, 2)
            writer.write_bits(raw_value & ((1 << n) - 1), n)

        writer.write_bit(self.mode_bit == 1)

        # Rotations
        for bone_idx in range(len(self.rotation_vector_data)):
            for axis in range(3):
                rot = self.rotation_vector_data[bone_idx][axis]

                if prev_frame and bone_idx < len(prev_frame.rotation_vector_data):
                    prev_raw = int(prev_frame.rotation_vector_data[bone_idx][axis].get_rotate_raw())
                else:
                    prev_raw = 0

                current_raw = int(rot.get_rotate_raw())
                delta = current_raw - prev_raw

                avail = rot.is_rotation_type_available
                writer.write_bit(avail)
                if avail:
                    ti = rot.rotation_type_bits
                    n = BitReader.ROTATION_READ_HELPER[ti]
                    writer.write_bits(ti, 2)
                    v = delta if delta >= 0 else (1 << n) + delta
                    writer.write_bits(v & ((1 << n) - 1), n)

            # Supplementary data
            if self.mode_bit == 1 and bone_idx < len(self.rotation_vector_data_supp):
                supp = self.rotation_vector_data_supp[bone_idx]
                writer.write_bit(supp.unk_flag1)
                if supp.unk_flag1:
                    writer.write_bits(supp.unk1 & 0xFFFF, 16)
                writer.write_bit(supp.unk_flag2)
                if supp.unk_flag2:
                    writer.write_bits(supp.unk2 & 0xFFFF, 16)
                writer.write_bit(supp.unk_flag3)
                if supp.unk_flag3:
                    writer.write_bits(supp.unk3 & 0xFFFF, 16)

    def rotate_bone_deg(self, deg:Vector3D, bone_id:int):
        if bone_id > len(self.rotation_vector_data):
            print(f"Bone id for rotation too high. BoneID:{bone_id}, max:{len(self.rotation_vector_data)}")
        self.rotation_vector_data[bone_id][0].rotate_deg(deg.x)
        self.rotation_vector_data[bone_id][1].rotate_deg(deg.y)
        self.rotation_vector_data[bone_id][2].rotate_deg(deg.z)

    def rotate_bone_raw(self, raw:Vector3D, bone_id:int):
        if bone_id > len(self.rotation_vector_data):
            print(f"Bone id for rotation too high. BoneID:{bone_id}, max:{len(self.rotation_vector_data)}")
        self.rotation_vector_data[bone_id][0].rotate_raw(raw.x)
        self.rotation_vector_data[bone_id][1].rotate_raw(raw.y)
        self.rotation_vector_data[bone_id][2].rotate_raw(raw.z)

    def set_bone_matrix(self, parent_id:int, parent_bone_size: float, bone_id:int):
        xRot = Matrix4x4.CreateRotationX(-self.rotation_vector_data[bone_id][0].get_rotate_deg())
        yRot = Matrix4x4.CreateRotationY(-self.rotation_vector_data[bone_id][1].get_rotate_deg())
        zRot = Matrix4x4.CreateRotationZ(-self.rotation_vector_data[bone_id][2].get_rotate_deg())

        # Combine in the same order as C#: Y*X then Z*(Y*X)
        local = Matrix4x4.MultiplyColumnMajor(yRot, xRot)
        local = Matrix4x4.MultiplyColumnMajor(zRot, local)

        # Per-bone squash-and-stretch scale (mode-bit frames only), hierarchical:
        # accumulated scale = parent accumulated scale * this bone's scale
        bone_scale = self.get_bone_scale_factors(bone_id)

        if parent_id != 0xFFFF:
            # Rotation chain stays unscaled (like the engine's chained matrices)
            chain = Matrix4x4.MultiplyRowMajor(self.bone_chain_matrices[parent_id], local)

            parent_acc = self.bone_acc_scale[parent_id]
            acc = (parent_acc[0] * bone_scale[0],
                   parent_acc[1] * bone_scale[1],
                   parent_acc[2] * bone_scale[2])

            # Translation: parent_pos + parent SCALED matrix * (0,0,parent_length)
            # (using the scaled parent shortens/stretches the limb with the parent's scale,
            #  exactly like the engine)
            parent_mat = self.bone_matrices[parent_id]
            trans_x = parent_mat.M13 * parent_bone_size + parent_mat.M41
            trans_y = parent_mat.M23 * parent_bone_size + parent_mat.M42
            trans_z = parent_mat.M33 * parent_bone_size + parent_mat.M43
        else:
            chain = local
            acc = bone_scale
            trans_x = trans_y = trans_z = 0.0

        self.bone_chain_matrices[bone_id] = chain
        self.bone_acc_scale[bone_id] = acc

        # Stored (skinning) matrix = chain with each local axis column scaled
        world = Matrix4x4()
        world.M11, world.M21, world.M31 = chain.M11 * acc[0], chain.M21 * acc[0], chain.M31 * acc[0]
        world.M12, world.M22, world.M32 = chain.M12 * acc[1], chain.M22 * acc[1], chain.M32 * acc[1]
        world.M13, world.M23, world.M33 = chain.M13 * acc[2], chain.M23 * acc[2], chain.M33 * acc[2]
        world.M41 = trans_x
        world.M42 = trans_y
        world.M43 = trans_z
        self.bone_matrices[bone_id] = world

    def set_all_bones_matrix(self, bones:List[Bone]):
        for bone_index in range(len(self.bone_matrices)):
            parent_id = bones[bone_index].parent_id
            if parent_id != 0xFFFF:
                bone_parent_size = bones[parent_id].get_size()
            else:
                bone_parent_size = None
            self.set_bone_matrix(parent_id, bone_parent_size, bone_index)

    def analyze_pos(self, br: BitReader, prev_frame: 'AnimationFrame', bone_section:BoneSection):
        self.position = []

        # Read position deltas
        px_bits, px_val = br.read_position_type()
        py_bits, py_val = br.read_position_type()
        pz_bits, pz_val = br.read_position_type()

        # Accumulate if there's a previous frame
        if prev_frame and prev_frame.position:
            px_val += prev_frame.position[0].get_pos_raw()
            py_val += prev_frame.position[1].get_pos_raw()
            pz_val += prev_frame.position[2].get_pos_raw()

        self.position = [
            PositionType(px_bits, px_val, axis=0),
            PositionType(py_bits, py_val, axis=1),
            PositionType(pz_bits, pz_val, axis=2)
        ]

    def rotate_all_bones(self, br: BitReader, prev_frame: 'AnimationFrame', bones: List[Bone]):
        self.mode_bit = br.read_bit()

        for bone_index in range(len(bones)):
            # Read rotation deltas
            rx_available, rx_bits, rx_val = br.read_rotation_type()
            ry_available, ry_bits, ry_val = br.read_rotation_type()
            rz_available, rz_bits, rz_val = br.read_rotation_type()

            # Get previous frame values
            if prev_frame and prev_frame.rotation_vector_data:
                prev_rx = prev_frame.rotation_vector_data[bone_index][0].get_rotate_raw()
                prev_ry = prev_frame.rotation_vector_data[bone_index][1].get_rotate_raw()
                prev_rz = prev_frame.rotation_vector_data[bone_index][2].get_rotate_raw()
            else:
                prev_rx = prev_ry = prev_rz = 0

            # Accumulate deltas (only add if rotation data was present)
            final_rx = prev_rx + (rx_val if rx_available else 0)
            final_ry = prev_ry + (ry_val if ry_available else 0)
            final_rz = prev_rz + (rz_val if rz_available else 0)

            # Store rotation data
            self.rotation_vector_data[bone_index] = [
                RotationType(rx_available, rx_bits, final_rx),
                RotationType(ry_available, ry_bits, final_ry),
                RotationType(rz_available, rz_bits, final_rz)
            ]

            if self.mode_bit == 1:
                if bone_index >= len(self.rotation_vector_data_supp):
                    self.rotation_vector_data_supp.extend([RotationVectorDataSupp() for _ in range(bone_index - len(self.rotation_vector_data_supp) + 1)])

                self.rotation_vector_data_supp[bone_index].unk_flag1 = br.read_bit()
                if self.rotation_vector_data_supp[bone_index].unk_flag1:
                    self.rotation_vector_data_supp[bone_index].unk1 = br.read_bits(16)

                self.rotation_vector_data_supp[bone_index].unk_flag2 = br.read_bit()
                if self.rotation_vector_data_supp[bone_index].unk_flag2:
                    self.rotation_vector_data_supp[bone_index].unk2 = br.read_bits(16)

                self.rotation_vector_data_supp[bone_index].unk_flag3 = br.read_bit()
                if self.rotation_vector_data_supp[bone_index].unk_flag3:
                    self.rotation_vector_data_supp[bone_index].unk3 = br.read_bits(16)

class Animation:
    def __init__(self):
        self.frames: List[AnimationFrame] = []
        # Original bytes between the end of the bit-stream and the next
        # animation offset (or the section end for the last animation).
        self.original_tail: bytes = b""

    def __str__(self):
        return f"Animation(nb_frames:{len(self.frames)}, {self.frames})"

    def __repr__(self):
        return self.__str__()

    def write_to_writer(self, writer: BitWriter):
        """Write animation to an existing BitWriter without flushing"""
        # Write frame count as bits (8 bits) at current position
        writer.write_bits(len(self.frames), 8)

        prev_frame = None
        for frame in self.frames:
            frame.write_to_writer(writer, prev_frame)
            prev_frame = frame

    def add_frame(self, br: BitReader, bone_section: BoneSection):
        bones = bone_section.bones
        frame = AnimationFrame(len(bones))

        if len(self.frames) != 0:
            prev_frame = self.frames[-1]
        else:
            prev_frame = None

        frame.analyze_pos(br, prev_frame, bone_section)
        frame.rotate_all_bones(br, prev_frame, bones)
        frame.set_all_bones_matrix(bones)

        self.frames.append(frame)

    def get_nb_frame(self):
        return len(self.frames)

    def create_interpolated_frames(self, bones: List[Bone], factor: int = 4, smooth_loop: bool = False,
                                   wrap_frame: 'AnimationFrame' = None,
                                   mode: str = interpolation.LINEAR,
                                   chain_frame: 'AnimationFrame' = None,
                                   hold_step_set=frozenset()):
        """
        Insert (factor - 1) interpolated frames between each pair of consecutive frames.
        With factor = 4, an animation made for 15 fps becomes a 60 fps animation.
        If smooth_loop is True, frames are also inserted between the last and the first
        frame (nice for looping animations like the idle stance, wrong for one-shot
        animations like a death animation).
        A one-shot animation instead gets its last pose repeated (factor - 1) times, so it
        ends with factor * n frames like a loop: the engine shows each of the n original
        frames for one tick, the last one included (the sequence resumes on the tick AFTER
        it, FF8_EN.exe AnimSeq_UpdateEntityPerFrame @0x504290), so the converted animation
        must last factor * n ticks to keep its duration and the timing of the sequence.
        wrap_frame is the frame the loop goes back to, when it is not this animation's own
        first frame: a looping animation split in several parts wraps back to the first
        frame of its FIRST part (see FF8GameData/dat/animsplitter.py).
        mode is the curve the inserted frames follow (see FF8GameData/dat/interpolation.py);
        the original frames are never touched, whichever one is used.
        chain_frame is the first frame of the animation the sequences always cut to right after
        this one's last frame (FF8GameData/dat/animchain.py): the frames after the last one go
        toward it instead, so the cut is split like every other step (Ward's attack, anim 29 ->
        30). The animation then neither loops nor holds its last pose.
        hold_step_set: the frames (indexes) whose step to the next frame is not blended at all:
        the frame is shown again in its place, then the next one (a character's snaps, decided
        over the body and all its weapons: snap_step_set). The last frame's index in it: the end does
        not go back to the start, even if this file's own poses would allow it.
        """
        if len(self.frames) < 2:
            return

        source_frames = self.frames
        if chain_frame is not None:
            smooth_loop = False
        if smooth_loop and len(source_frames) - 1 in hold_step_set:
            smooth_loop = False     # another file of the character does not loop it (does_not_wrap)
        if smooth_loop and not Animation._wraps_cleanly(
                source_frames, wrap_frame if wrap_frame is not None else source_frames[0]):
            # The sequences loop it, but its end does not meet the pose it wraps to: it is in fact
            # chained into another animation once it ends (Squall d0c000 anim 20 -> 21, A0 14 then
            # A0 15 after exactly its 16 frames). An in-between back to its own start would swing
            # the model half-way there for one frame; holding the last pose is what vanilla shows.
            smooth_loop = False
        new_frames = []
        # {bone: True} for the bones the step before turned the long way (_step_plan)
        last_long_way_dict = {}
        for frame_index, frame in enumerate(source_frames):
            new_frames.append(frame)

            is_last_frame = (frame_index == len(source_frames) - 1)
            if frame_index in hold_step_set and not is_last_frame:
                new_frames.extend(copy.deepcopy(frame) for _ in range(factor - 1))
                last_long_way_dict.clear()
                continue
            if is_last_frame and chain_frame is not None:
                before = self._neighbour_frame(source_frames, frame_index - 1, False)
                plan = self._step_plan(before, frame, chain_frame, None, bones, last_long_way_dict,
                                       self._neighbour_frame(source_frames, frame_index - 2, False))
                for step_index in range(1, factor):
                    new_frames.append(self._create_frame_between(frame, chain_frame, step_index / factor,
                                                                 bones, mode=mode, frame_before=before,
                                                                 frame_after=None, plan=plan, keep_chain=True))
                continue
            if is_last_frame and not smooth_loop:
                # Hold the last pose for the rest of its tick (see the docstring)
                new_frames.extend(copy.deepcopy(frame) for _ in range(factor - 1))
                continue

            if is_last_frame:
                next_frame = wrap_frame if wrap_frame is not None else source_frames[0]
            else:
                next_frame = source_frames[frame_index + 1]
            # The frames around the segment, for the curves that flow through the keyframes.
            # A loop has neighbours everywhere (it wraps); a one-shot animation has none at its
            # two ends, and every mode falls back to the segment alone there.
            before = self._neighbour_frame(source_frames, frame_index - 1, smooth_loop)
            after = self._neighbour_frame(source_frames, frame_index + 2, smooth_loop)
            plan = self._step_plan(before, frame, next_frame, after, bones, last_long_way_dict,
                                   self._neighbour_frame(source_frames, frame_index + (3 if before is None else -2),
                                                         smooth_loop))
            for step_index in range(1, factor):
                step = step_index / factor
                new_frames.append(self._create_frame_between(frame, next_frame, step, bones,
                                                             mode=mode, frame_before=before,
                                                             frame_after=after, plan=plan, keep_chain=True))

        self.frames = new_frames
        self._recompute_frame_storage_types()
        # The bit-stream is fully re-encoded: the original tail no longer
        # applies (zero-fill for byte-alignment is fine, the game never reads it).
        self.original_tail = b""

    # A loop's end "meets" its start when no bone turns more there than this, or than twice the
    # largest turn of the steps on either side of the seam (a fast loop moves a lot every frame;
    # a fast move in the MIDDLE of an animation says nothing about its seam - Squall anim 20 has
    # 56 deg steps mid-way, 8 and 3 at its two ends, and a 109 deg jump back to its start).
    WRAP_MIN_DEGREES = 20.0
    WRAP_SEAM_STEPS = 2
    # The same for the root, in its raw units: Fastitocalon-F's reveal (c0m021 anim 17) ends in nearly
    # the pose it starts in, but 3068 units higher (out of the ground), with steps of 111 at its ends.
    # Blended back to its start, it dropped half-way to the ground for one frame, then snapped back up.
    WRAP_MIN_ROOT = 64

    # A bone that turns at least this far in one step is blended where it really is, in the
    # model's space, with every bone below it: the turn of a bone is often undone by its child.
    # Selphie's nunchaku (d5w028 anim 14): bone 1 turns 176 deg, its child bone 3 turns 178 deg
    # back, and the stick does not move. Blending each bone on its own sent the stick round for
    # 1/30 s (the "teleport in her hand"); in the model's space the in-between stays put.
    WORLD_BLEND_DEGREES = 90.0
    # Below it, each bone is blended on its own, as long as what they add up to stays this near the
    # straight turn of every bone in the model (_plan_with_drifting_bones); not looked at for a chain
    # whose angles change by less than WORLD_DRIFT_MIN_REACH in all.
    WORLD_DRIFT_DEGREES = 2.0
    WORLD_DRIFT_MIN_REACH = 10.0
    # A bone that turns at least this far in one step (in the model's space) could as well have
    # gone the other way round: half a turn either way ends on the same pose. The way kept is the
    # one that changes the bone's spin the least from the step before (on the first step, from
    # the step after, if that one is clear). Selphie's nunchaku spin 170 then 130 deg (a 230
    # going on). That takes a bone already spinning that fast (SPIN_REFERENCE_DEGREES the step
    # before): otherwise the turn is a snap and no in-between of it is right - Selphie's whirl
    # slows to 24 deg a step, then the chain folds back into her hand in one step (d5w028 anim 29
    # frame 15 -> 16: 160, 174, 134 deg), then the free stick flips 158 deg (16 -> 17) after
    # 73: the chain from that bone down keeps its pose, then jumps, as vanilla shows it (filmed:
    # a blend of either way showed the stick folded flat or the chain stretched for 1/30 s).
    SPIN_AMBIGUOUS_DEGREES = 120.0
    SPIN_REFERENCE_DEGREES = 120.0
    # A bone that swings between two poses on every frame flaps at the frame rate: Bite Bug's wings
    # (c0m028 bones 13 and 15) go 90 deg up, 90 deg down, on every frame of every animation. The
    # middle of such a swing is the wing level, so half the 30 fps images showed level wings and
    # they looked fixed. A flapping bone keeps its pose for the in-between (up, up, down, down):
    # the full strokes vanilla shows, each for the same 1/15 s.
    FLAP_MIN_DEGREES = 30.0
    # how near the pose two frames away must come back (fraction of the swing) to be a flap
    FLAP_RETURN_RATIO = 0.25

    @staticmethod
    def _bone_pose_raw(frame: 'AnimationFrame', bone_index: int):
        if frame is None or bone_index >= len(frame.rotation_vector_data):
            return None
        return [int(frame.rotation_vector_data[bone_index][axis].get_rotate_raw()) for axis in range(3)]

    @staticmethod
    def _largest_change_raw(pose_a, pose_b) -> int:
        """The sum of the three angle changes: a turn is never more than that (each angle is a
        turn around one axis), so below it no matrix is worth computing."""
        return sum(abs(rotation3d.unwrap_raw(a, b) - a) for a, b in zip(pose_a, pose_b))

    @staticmethod
    def _model_rotation_list(frame: 'AnimationFrame', parent_list) -> list:
        """Each bone's rotation in the model's space (its parents' turns times its own)."""
        rotation_list = []
        for bone_index, parent in enumerate(parent_list):
            local = rotation3d.euler_raw_to_matrix(Animation._bone_pose_raw(frame, bone_index))
            rotation_list.append(local if parent is None else rotation3d.multiply(rotation_list[parent], local))
        return rotation_list

    @staticmethod
    def _flap_bone_set(frame_before, frame_a, frame_b, frame_after, nb_bone, frame_beyond=None) -> set:
        """The bones swinging from frame_a to frame_b that swing straight back on the steps on
        either side (FLAP_MIN_DEGREES), on every side there is: a bone flapping at the frame rate.
        On the first and the last step of an animation there is one side only, and one swing back is
        no flap yet: Cerberus's neck (c0m065 anim 13) and Squall's knee (d0c000 anim 7) go and come
        back once. Held there while their parents moved, they left their place for one frame.
        frame_beyond, the frame one step further on that side, must show the swing once more."""
        flap_set = set()
        check_raw = round(Animation.FLAP_MIN_DEGREES * 4096 / 360)
        for bone_index in range(nb_bone):
            pose_a = Animation._bone_pose_raw(frame_a, bone_index)
            pose_b = Animation._bone_pose_raw(frame_b, bone_index)
            if Animation._largest_change_raw(pose_a, pose_b) < check_raw:
                continue
            swing = rotation3d.angle_between_raw(pose_a, pose_b)
            if swing < Animation.FLAP_MIN_DEGREES:
                continue
            limit = swing * Animation.FLAP_RETURN_RATIO
            pose_before = Animation._bone_pose_raw(frame_before, bone_index)
            pose_after = Animation._bone_pose_raw(frame_after, bone_index)
            side_list = []
            if pose_before is not None:
                side_list.append(rotation3d.angle_between_raw(pose_before, pose_b) <= limit)
            if pose_after is not None:
                side_list.append(rotation3d.angle_between_raw(pose_after, pose_a) <= limit)
            if len(side_list) == 1:
                pose_beyond = Animation._bone_pose_raw(frame_beyond, bone_index)
                side_list.append(pose_beyond is not None and rotation3d.angle_between_raw(
                    pose_beyond, pose_a if pose_after is None else pose_b) <= limit)
            if side_list and all(side_list):
                flap_set.add(bone_index)
        return flap_set

    @staticmethod
    def _step_plan(frame_before, frame_a, frame_b, frame_after, bones, last_long_way_dict, frame_beyond=None):
        """How the in-betweens of one step blend the bones that turn far, or None when every bone
        is blended on its own: {'held': flapping bones (keep frame_a's pose), 'world': bones
        blended in the model's space, 'long': those turning the long way round, 'frozen': those of
        'world' keeping frame_a's place in the model (a snap), 'rotation_a' / 'rotation_b': every
        bone's rotation in the model's space}. last_long_way_dict carries the
        long-way choices from one step to the next. frame_beyond: on a first or last step, the frame
        one further than the only neighbour (_flap_bone_set)."""
        nb_bone = min(len(frame_a.rotation_vector_data), len(frame_b.rotation_vector_data), len(bones))
        held_set = Animation._flap_bone_set(frame_before, frame_a, frame_b, frame_after, nb_bone, frame_beyond)
        parent_list = []
        for bone_index in range(nb_bone):
            parent = bones[bone_index].parent_id
            if parent == 0xFFFF:
                parent_list.append(None)
            elif 0 <= parent < bone_index:
                parent_list.append(parent)
            else:
                parent_list = None  # not stored parents first: blend every bone on its own
                break
        world_set = set()
        rotation_a = rotation_b = None
        if parent_list is not None:
            check_raw = round(Animation.WORLD_BLEND_DEGREES * 4096 / 360)
            # The turns of a chain add up: no bone of it may turn 90 deg on its own while its end
            # does in the model (Selphie's d5w028 anim 29 frame 16 -> 17: 63 deg at most each, the
            # free stick 168 deg). The sum of the angle changes from the root is the most a bone
            # can turn in the model: past the threshold, its real turn is looked at.
            reach_list = []
            for bone_index in range(nb_bone):
                parent = parent_list[bone_index]
                pose_a = Animation._bone_pose_raw(frame_a, bone_index)
                pose_b = Animation._bone_pose_raw(frame_b, bone_index)
                change = Animation._largest_change_raw(pose_a, pose_b)
                reach_list.append(change + (reach_list[parent] if parent is not None else 0))
                if bone_index in held_set:
                    continue
                if parent is not None and parent in world_set:
                    world_set.add(bone_index)
                    continue
                if change >= check_raw and rotation3d.angle_between_raw(pose_a, pose_b) >= Animation.WORLD_BLEND_DEGREES:
                    world_set.add(bone_index)
                elif reach_list[bone_index] >= check_raw:
                    if rotation_a is None:
                        rotation_a = Animation._model_rotation_list(frame_a, parent_list)
                        rotation_b = Animation._model_rotation_list(frame_b, parent_list)
                    turn = rotation3d.turn_vector(rotation_a[bone_index], rotation_b[bone_index])
                    if math.sqrt(sum(value * value for value in turn)) >= Animation.WORLD_BLEND_DEGREES:
                        world_set.add(bone_index)
        if not world_set:
            last_long_way_dict.clear()
            return {'held': held_set, 'world': set(), 'long': set()} if held_set else None
        if rotation_a is None:
            rotation_a = Animation._model_rotation_list(frame_a, parent_list)
            rotation_b = Animation._model_rotation_list(frame_b, parent_list)
        rotation_before = rotation_after = None
        long_set = set()
        snap_set = set()
        norm = lambda vector: math.sqrt(sum(value * value for value in vector))
        for bone_index in sorted(world_set):
            turn = rotation3d.turn_vector(rotation_a[bone_index], rotation_b[bone_index])
            angle = norm(turn)
            if angle < Animation.SPIN_AMBIGUOUS_DEGREES:
                continue
            reference = None
            if frame_before is not None and len(frame_before.rotation_vector_data) >= nb_bone:
                if rotation_before is None:
                    rotation_before = Animation._model_rotation_list(frame_before, parent_list)
                reference = rotation3d.turn_vector(rotation_before[bone_index], rotation_a[bone_index])
                if last_long_way_dict.get(bone_index):
                    size = norm(reference)
                    if size > 1e-6:
                        reference = tuple(-value * (360.0 - size) / size for value in reference)
            elif frame_after is not None and len(frame_after.rotation_vector_data) >= nb_bone:
                if rotation_after is None:
                    rotation_after = Animation._model_rotation_list(frame_after, parent_list)
                after_turn = rotation3d.turn_vector(rotation_b[bone_index], rotation_after[bone_index])
                if norm(after_turn) < Animation.SPIN_AMBIGUOUS_DEGREES:
                    reference = after_turn
            if reference is None or norm(reference) < Animation.SPIN_REFERENCE_DEGREES:
                snap_set.add(bone_index)
                continue
            other = tuple(-value * (360.0 - angle) / angle for value in turn)
            if math.dist(other, reference) < math.dist(turn, reference):
                long_set.add(bone_index)
        frozen_set = set()
        if snap_set:
            # The snapping bone's chain holds where it is in the model (its parent may move: held
            # in its own angles it would be carried round), from the top of the bones blended
            # with it down
            for bone_index in snap_set:
                while parent_list[bone_index] is not None and parent_list[bone_index] in world_set:
                    bone_index = parent_list[bone_index]
                frozen_set.add(bone_index)
            for bone_index in range(nb_bone):
                parent = parent_list[bone_index]
                if parent is not None and parent in frozen_set and bone_index in world_set:
                    frozen_set.add(bone_index)
            long_set -= frozen_set
        last_long_way_dict.clear()
        last_long_way_dict.update({bone_index: True for bone_index in long_set})
        return {'held': held_set, 'world': world_set, 'long': long_set, 'frozen': frozen_set, 'parent': parent_list,
                'rotation_a': rotation_a, 'rotation_b': rotation_b}

    def snap_step_set(self, bones: List[Bone]) -> set:
        """The frames (indexes) whose step to the next one snaps a bone (_step_plan 'frozen': a
        turn of SPIN_AMBIGUOUS_DEGREES or more that does not carry a spin on). A character's
        weapon hangs from its body's hand, which blends on: held in the weapon alone, the snapped
        bones are still carried round (Selphie d5w028 anim 29 frames 15 -> 17). Every weapon of
        the character then holds these steps whole, and the body its own
        (IfritManager._family_hold_step_dict)."""
        step_set = set()
        last_long_way_dict = {}
        frames = self.frames
        for index in range(len(frames) - 1):
            before = frames[index - 1] if index > 0 else None
            after = frames[index + 2] if index + 2 < len(frames) else None
            plan = Animation._step_plan(before, frames[index], frames[index + 1], after, bones, last_long_way_dict,
                                        Animation._neighbour_frame(frames, index + (3 if before is None else -2), False))
            if plan is not None and plan.get('frozen'):
                step_set.add(index)
        return step_set

    def does_not_wrap(self) -> bool:
        """Whether its end is too far from its start for a loop (_wraps_cleanly)."""
        return len(self.frames) >= 2 and not Animation._wraps_cleanly(self.frames, self.frames[0])

    @staticmethod
    def _wraps_cleanly(frames: List['AnimationFrame'], wrap_frame: 'AnimationFrame') -> bool:
        """Whether going from the last frame back to wrap_frame is one more step of the motion."""
        def largest_turn(frame_a, frame_b):
            turn = 0.0
            for bone_index in range(min(len(frame_a.rotation_vector_data),
                                        len(frame_b.rotation_vector_data))):
                pose_a = [Animation._rotation_raw_of(frame_a, bone_index, axis) for axis in range(3)]
                pose_b = [Animation._rotation_raw_of(frame_b, bone_index, axis) for axis in range(3)]
                turn = max(turn, rotation3d.angle_between_raw(pose_a, pose_b))
            return turn

        def root_move(frame_a, frame_b):
            return max((abs(a.get_pos_raw() - b.get_pos_raw())
                        for a, b in zip(frame_a.position, frame_b.position)), default=0)

        nb_step = len(frames) - 1
        seam = Animation.WRAP_SEAM_STEPS
        seam_index = sorted(set(range(min(seam, nb_step))) | set(range(max(0, nb_step - seam), nb_step)))
        seam_move = max(root_move(frames[index], frames[index + 1]) for index in seam_index)
        if root_move(frames[-1], wrap_frame) > max(Animation.WRAP_MIN_ROOT, 2 * seam_move):
            return False
        seam_step = max(largest_turn(frames[index], frames[index + 1]) for index in seam_index)
        return largest_turn(frames[-1], wrap_frame) <= max(Animation.WRAP_MIN_DEGREES, 2 * seam_step)

    @staticmethod
    def _neighbour_frame(frames: List['AnimationFrame'], index: int, wrap: bool):
        """The frame at `index`, wrapping around for a looping animation and None past the ends
        of a one-shot one (where the curves have nothing to flow from / into)."""
        if not frames:
            return None
        if 0 <= index < len(frames):
            return frames[index]
        return frames[index % len(frames)] if wrap else None

    @staticmethod
    def _rotation_raw_of(frame: 'AnimationFrame', bone_index: int, axis: int):
        """A bone's raw rotation on one axis, or None when the frame does not carry that bone
        (no frame at all at the ends of a one-shot animation, or a shorter neighbour)."""
        if frame is None or bone_index >= len(frame.rotation_vector_data):
            return None
        return int(frame.rotation_vector_data[bone_index][axis].get_rotate_raw())

    @staticmethod
    def _scale_raw_of(frame: 'AnimationFrame', bone_index: int, axis: int) -> int:
        """A bone's raw scale on one axis, or the neutral value when the frame carries none."""
        if frame is None or frame.mode_bit != 1 or bone_index >= len(frame.rotation_vector_data_supp):
            return RotationVectorDataSupp.SCALE_NEUTRAL_RAW
        return frame.rotation_vector_data_supp[bone_index].get_scale_raw(axis)

    @staticmethod
    def _blend_bone_by_angle(frame_a: 'AnimationFrame', frame_b: 'AnimationFrame',
                             frame_before: 'AnimationFrame', frame_after: 'AnimationFrame',
                             bone_index: int, step: float, mode) -> List['RotationType']:
        """One bone's rotation, each of its three angles following the curve on its own.

        A full circle is 4096 raw units, so every value of the segment is first unwrapped onto one
        continuous line (the shortest way round) before the curve is applied.
        """
        new_rotations = []
        for axis in range(3):
            # A bone the frame does not carry (a skeleton that just grew) has no rotation
            raw_a = Animation._rotation_raw_of(frame_a, bone_index, axis) or 0
            raw_b = Animation._rotation_raw_of(frame_b, bone_index, axis)
            raw_b = raw_a if raw_b is None else interpolation.unwrap_rotation_raw(raw_a, raw_b)
            # Each neighbour is unwrapped against the end of the segment it sits next to, so
            # the four values form one continuous line for the curve to follow
            raw_before = Animation._rotation_raw_of(frame_before, bone_index, axis)
            if raw_before is not None:
                raw_before = interpolation.unwrap_rotation_raw(raw_a, raw_before)
            raw_after = Animation._rotation_raw_of(frame_after, bone_index, axis)
            if raw_after is not None:
                raw_after = interpolation.unwrap_rotation_raw(raw_b, raw_after)
            raw_value = interpolation.interpolate_value(raw_before, raw_a, raw_b, raw_after,
                                                        step, mode)
            new_rotations.append(RotationType(True, 0, round(raw_value)))
        return new_rotations

    # Angle by angle stays the blend while it agrees with the real 3D turn; past this many degrees
    # apart the bone is near 90 deg on X, where a small turn rewrites Y and Z by a lot (Squall
    # d0c000 anim 6, last step: a 17 deg turn of the upper body stored as +121 / -115), and the
    # angle blend would twist it off its path for a frame.
    ARC_FALLBACK_DEGREES = 3.0
    # Below this change on every stored angle the two blends cannot disagree that much: not worth
    # the matrices (a few hundred thousand bones per conversion).
    _ARC_CHECK_MIN_RAW = 256

    @staticmethod
    def _arc_where_angle_blend_leaves_it(frame_a, frame_b, bone_index, step, mode):
        """The bone's in-between as its real 3D turn when the straight angle-by-angle line leaves
        that turn, else None (blend angle by angle). The straight line is compared, not the curve:
        a spline may bend away from it on purpose, which is fine while the angles behave.

        The angles come back on the turn nearest that line, so the next original frame, stored
        as a delta from this one, keeps its vanilla numbers (same pose either way)."""
        pose_a = [Animation._rotation_raw_of(frame_a, bone_index, axis) or 0 for axis in range(3)]
        pose_b = [Animation._rotation_raw_of(frame_b, bone_index, axis) for axis in range(3)]
        if any(value is None for value in pose_b):
            return None
        pose_b = [interpolation.unwrap_rotation_raw(a, b) for a, b in zip(pose_a, pose_b)]
        if all(abs(b - a) < Animation._ARC_CHECK_MIN_RAW for a, b in zip(pose_a, pose_b)):
            return None
        ratio = interpolation.shaped_step(step, mode)
        line = [round(a + (b - a) * ratio) for a, b in zip(pose_a, pose_b)]
        matrix = rotation3d.slerp_matrix(rotation3d.euler_raw_to_matrix(pose_a),
                                         rotation3d.euler_raw_to_matrix(pose_b), ratio)
        arc = rotation3d.matrix_to_euler_raw(matrix, line)
        if rotation3d.angle_between_raw(line, arc) <= Animation.ARC_FALLBACK_DEGREES:
            return None
        return arc

    @staticmethod
    def _blend_bone_in_arc(frame_a: 'AnimationFrame', frame_b: 'AnimationFrame', bone_index: int,
                           ratio: float) -> List['RotationType']:
        """One bone's rotation as a single 3D turn, `ratio` of the way from one pose to the other.

        The bone turns around one axis, the short way round, and only then are the three angles
        the file stores worked out again (FF8GameData/dat/rotation3d.py). The curve has already
        been applied - it is what turned the step into `ratio` - so it shapes the SPEED of that
        one turn instead of three separate lines. The frames outside the segment have no say here:
        a rotation has no "value just before it" to flow from, only a pose.
        """
        pose_a = [Animation._rotation_raw_of(frame_a, bone_index, axis) or 0 for axis in range(3)]
        pose_b = [Animation._rotation_raw_of(frame_b, bone_index, axis) for axis in range(3)]
        # A bone the other frame does not carry (a skeleton that just grew) simply holds its pose
        pose_b = [pose_a[axis] if pose_b[axis] is None else pose_b[axis] for axis in range(3)]
        blended = rotation3d.blend_euler_raw(pose_a, pose_b, ratio)
        return [RotationType(True, 0, blended[axis]) for axis in range(3)]

    @staticmethod
    def _create_frame_between(frame_a: 'AnimationFrame', frame_b: 'AnimationFrame', step: float,
                              bones: List[Bone], mode: str = interpolation.LINEAR,
                              frame_before: 'AnimationFrame' = None,
                              frame_after: 'AnimationFrame' = None,
                              plan: dict = None, keep_chain: bool = False) -> 'AnimationFrame':
        """Create a new frame interpolated between frame_a (step=0.0) and frame_b (step=1.0).

        plan (create_interpolated_frames, _step_plan): the bones that flap at the frame rate keep
        frame_a's pose; the bones that turn far, and every bone below them, are blended in the
        model's space (one 3D turn each, the long way round where the plan says so) and written
        back as the angles the file stores.
        keep_chain (create_interpolated_frames): so are the bones whose own blend, added to their
        parents', leaves the straight way between the two frames (_plan_with_drifting_bones).

        `mode` picks the curve (FF8GameData/dat/interpolation.py). frame_before/frame_after are
        the frames just outside the segment, used by the curves that flow through the keyframes;
        None where there is none, which every mode handles by using the segment alone.

        The mode also says HOW the bone rotations are blended: angle by angle (the default, exact
        while the two poses are close - the fps conversion) or as whole 3D rotations when its
        shortest_arc setting is on, which is what two poses far apart need (rotation3d explains
        why an arm morphed angle by angle leaves through a T-pose).
        """
        nb_bones = len(bones)
        new_frame = AnimationFrame(nb_bones)
        new_frame.mode_bit = frame_a.mode_bit
        new_frame.rotation_vector_data_supp = copy.deepcopy(frame_a.rotation_vector_data_supp)

        # Skeleton position: raw units, straight through the chosen curve
        for axis in range(3):
            raw_value = interpolation.interpolate_value(
                None if frame_before is None else frame_before.position[axis].get_pos_raw(),
                frame_a.position[axis].get_pos_raw(),
                frame_b.position[axis].get_pos_raw(),
                None if frame_after is None else frame_after.position[axis].get_pos_raw(),
                step, mode)
            new_frame.position.append(PositionType(0, round(raw_value), axis=axis))

        # Bone rotations, either as whole 3D rotations or angle by angle - the mode says which
        arc_ratio = (interpolation.shaped_step(step, mode)
                     if interpolation.rotates_in_arc(mode) else None)
        for bone_index in range(nb_bones):
            if arc_ratio is None:
                arc = Animation._arc_where_angle_blend_leaves_it(frame_a, frame_b, bone_index, step, mode)
                if arc is None:
                    new_frame.rotation_vector_data[bone_index] = Animation._blend_bone_by_angle(
                        frame_a, frame_b, frame_before, frame_after, bone_index, step, mode)
                else:
                    new_frame.rotation_vector_data[bone_index] = [RotationType(True, 0, raw) for raw in arc]
            else:
                new_frame.rotation_vector_data[bone_index] = Animation._blend_bone_in_arc(
                    frame_a, frame_b, bone_index, arc_ratio)

        if keep_chain:
            plan = Animation._plan_with_drifting_bones(new_frame, frame_a, frame_b, bones, plan,
                                                       interpolation.shaped_step(step, mode))
        if plan is not None:
            Animation._apply_step_plan(new_frame, frame_a, plan, interpolation.shaped_step(step, mode))

        # Bone scales (squash-and-stretch), same curve on the raw values.
        # A frame without the mode bit is entirely neutral (1024 raw).
        if frame_a.mode_bit == 1 or frame_b.mode_bit == 1:
            new_frame.mode_bit = 1
            for bone_index in range(nb_bones):
                if bone_index >= len(new_frame.rotation_vector_data_supp):
                    new_frame.rotation_vector_data_supp.append(RotationVectorDataSupp())
                supp = new_frame.rotation_vector_data_supp[bone_index]
                for axis in range(3):
                    raw_value = interpolation.interpolate_value(
                        None if frame_before is None
                        else Animation._scale_raw_of(frame_before, bone_index, axis),
                        Animation._scale_raw_of(frame_a, bone_index, axis),
                        Animation._scale_raw_of(frame_b, bone_index, axis),
                        None if frame_after is None
                        else Animation._scale_raw_of(frame_after, bone_index, axis),
                        step, mode)
                    supp.set_scale_raw(axis, round(raw_value))

        new_frame.set_all_bones_matrix(bones)
        return new_frame

    @staticmethod
    def _plan_with_drifting_bones(new_frame: 'AnimationFrame', frame_a: 'AnimationFrame',
                                  frame_b: 'AnimationFrame', bones: List[Bone], plan: dict, ratio: float):
        """plan, with the bones added that the in-between, each bone blended on its own, draws more than
        WORLD_DRIFT_DEGREES away from the straight turn between their two places in the model: they are
        blended in the model's space too, with every bone below them. plan itself when there is none.

        A leg is a chain: thigh, shin and foot each blended a little off add up in the foot. Squall's
        escape run (d0c000 anim 31): in every frame of the file his foot stays in the plane he runs in,
        and it swung 621 units aside on the in-between after the last frame, then back."""
        nb_bone = min(len(frame_a.rotation_vector_data), len(frame_b.rotation_vector_data), len(bones))
        parent_list = []
        for bone_index in range(nb_bone):
            parent = bones[bone_index].parent_id
            if parent != 0xFFFF and not 0 <= parent < bone_index:
                return plan
            parent_list.append(None if parent == 0xFFFF else parent)
        held_set = plan['held'] if plan is not None else set()
        world_set = set(plan['world']) if plan is not None else set()
        # A blend is only off by a share of the turns it adds up: nothing to look at below this
        reach_list = []
        for bone_index, parent in enumerate(parent_list):
            change = Animation._largest_change_raw(Animation._bone_pose_raw(frame_a, bone_index),
                                                   Animation._bone_pose_raw(frame_b, bone_index))
            reach_list.append(change + (reach_list[parent] if parent is not None else 0))
        if max(reach_list, default=0) < round(Animation.WORLD_DRIFT_MIN_REACH * 4096 / 360):
            return plan
        rotation_a = Animation._model_rotation_list(frame_a, parent_list)
        rotation_b = Animation._model_rotation_list(frame_b, parent_list)
        rotation_new = Animation._model_rotation_list(new_frame, parent_list)
        nb_before = len(world_set)
        for bone_index, parent in enumerate(parent_list):
            if bone_index in world_set or bone_index in held_set or parent is None:
                continue
            if parent not in world_set:
                straight = rotation3d.slerp_matrix(rotation_a[bone_index], rotation_b[bone_index], ratio)
                drift = rotation3d.turn_vector(rotation_new[bone_index], straight)
                if math.sqrt(sum(value * value for value in drift)) <= Animation.WORLD_DRIFT_DEGREES:
                    continue
            world_set.add(bone_index)
        if len(world_set) == nb_before:
            return plan
        return {'held': held_set, 'world': world_set, 'long': plan.get('long', set()) if plan else set(),
                'frozen': plan.get('frozen', set()) if plan else set(), 'parent': parent_list,
                'rotation_a': rotation_a, 'rotation_b': rotation_b}

    @staticmethod
    def _apply_step_plan(new_frame: 'AnimationFrame', frame_a: 'AnimationFrame', plan: dict, ratio: float):
        """Rewrite the in-between's bones as _step_plan says (see _create_frame_between)."""
        for bone_index in plan['held']:
            if bone_index < len(new_frame.rotation_vector_data):
                new_frame.rotation_vector_data[bone_index] = [
                    RotationType(True, 0, raw) for raw in Animation._bone_pose_raw(frame_a, bone_index)]
        if not plan['world']:
            return
        parent_list = plan['parent']
        model_list = []
        for bone_index, parent in enumerate(parent_list):
            if bone_index in plan['world']:
                if bone_index in plan['frozen']:
                    model = plan['rotation_a'][bone_index]
                else:
                    model = rotation3d.slerp_matrix(plan['rotation_a'][bone_index], plan['rotation_b'][bone_index],
                                                    ratio, bone_index in plan['long'])
                local = model if parent is None else rotation3d.multiply(
                    rotation3d.transpose(model_list[parent]), model)
                pose = rotation3d.matrix_to_euler_raw(local, Animation._bone_pose_raw(frame_a, bone_index))
                new_frame.rotation_vector_data[bone_index] = [RotationType(True, 0, raw) for raw in pose]
            else:
                local = rotation3d.euler_raw_to_matrix(Animation._bone_pose_raw(new_frame, bone_index))
                model = local if parent is None else rotation3d.multiply(model_list[parent], local)
            model_list.append(model)

    def _recompute_frame_storage_types(self):
        """
        The file format stores each frame as a delta from the previous frame, with a
        per-value storage size (the "type bits"). After inserting new frames all the
        deltas changed, so recompute the smallest storage size able to hold each delta.
        """
        prev_frame = None
        for frame in self.frames:
            for axis in range(3):
                prev_raw = prev_frame.position[axis].get_pos_raw() if prev_frame else 0
                delta = frame.position[axis].get_pos_raw() - prev_raw
                frame.position[axis].position_type_bits = self._smallest_type_index(delta, BitReader.POSITION_READ_HELPER)

            for bone_index in range(len(frame.rotation_vector_data)):
                for axis in range(3):
                    rotation = frame.rotation_vector_data[bone_index][axis]
                    if prev_frame:
                        prev_raw = int(prev_frame.rotation_vector_data[bone_index][axis].get_rotate_raw())
                    else:
                        prev_raw = 0
                    delta = int(rotation.get_rotate_raw()) - prev_raw
                    rotation.is_rotation_type_available = (delta != 0)
                    rotation.rotation_type_bits = self._smallest_type_index(delta, BitReader.ROTATION_READ_HELPER)
            prev_frame = frame

    @staticmethod
    def _smallest_type_index(delta: int, bit_sizes: List[int]) -> int:
        """Return the index of the smallest bit size able to hold delta as a signed value."""
        for type_index, nb_bits in enumerate(bit_sizes):
            if -(1 << (nb_bits - 1)) <= delta < (1 << (nb_bits - 1)):
                return type_index
        return len(bit_sizes) - 1

    def to_binary(self) -> bytearray:
        data = bytearray()
        data.extend(len(self.frames).to_bytes(1, byteorder='little'))

        writer = BitWriter()
        prev_frame = None

        for frame in self.frames:
            frame.write_to_writer(writer, prev_frame)
            prev_frame = frame

        # FLUSH at the end of each animation - this makes the buffer bits
        # part of this animation's data
        data.extend(writer.get_data(flush=True))
        data.extend(self.original_tail)

        return data

class AnimationSection:
    def __init__(self):
        self.nb_animations: int = 0
        self.offsets: List[int] = []
        self.animations: List[Animation] = []
        # Whether every frame currently holds its derived render matrices. Parsing builds them;
        # free_bone_matrices() drops them (huge RAM saving for files not shown in 3D) and sets
        # this False; build_bone_matrices() recomputes them.
        self.matrices_built: bool = True

    def free_bone_matrices(self):
        """Drop every frame's derived render matrices (bone_matrices / bone_chain_matrices /
        bone_acc_scale) - ~60% of a monster's animation RAM. They are recomputable from the
        rotations (build_bone_matrices) and are only needed to render the model in 3D, so a
        parsed file that isn't being shown shouldn't carry them. Save/round-trip is unaffected:
        it re-encodes each frame from its rotations, never the matrices."""
        for anim in self.animations:
            for frame in anim.frames:
                frame.free_matrices()
        self.matrices_built = False

    def build_bone_matrices(self, bones):
        """(Re)compute every frame's derived render matrices from its rotations."""
        for anim in self.animations:
            for frame in anim.frames:
                if getattr(frame, 'bone_matrices', None) is None:
                    frame._reset_matrix_lists(len(bones))
                frame.set_all_bones_matrix(bones)
        self.matrices_built = True

    def free_animations(self):
        """Drop the EXPANDED per-frame animation objects entirely (source rotations + derived
        matrices). The section is re-expandable from its tiny raw bytes via analyze(), so a file
        loaded but not shown in 3D doesn't carry the ~30 MB expansion. nb_animations is kept for
        reference."""
        self.animations = []
        self.offsets = []
        self.matrices_built = False

    def analyze(self, data: bytes, bone_section: BoneSection):
        # Analysing REPLACES the animations, it does not add to them (see BoneSection.analyze):
        # undo/redo re-analyses this section on the same object to put an older state back, and
        # re-expansion after free_animations() does the same.
        self.offsets = []
        self.animations = []
        # Read animation section header
        self.nb_animations = int.from_bytes(data[0:4], byteorder='little')
        for i in range(self.nb_animations):
            off = int.from_bytes(data[4 + i * 4: 8 + i * 4], byteorder='little')
            self.offsets.append(off)
        for anim_idx in range(self.nb_animations):
            anim_start = self.offsets[anim_idx]
            anim: Animation = Animation()
            anim.frames = []

            # BitReader starts at byte AFTER the frame count byte
            br = BitReader(data, start_byte=anim_start + 1)

            for frame_index in range(data[anim_start]):
                anim.add_frame(br, bone_section)

            # The bit-stream rarely ends on a byte boundary: the leftover high
            # bits of the final byte are never read by the game
            # (Battle_ReadAnimation reads exactly the frames' bits) and are
            # zero-filled on save instead of preserving Square's original
            # garbage there.
            if br._bit_pos > 0:
                anim_end = br._byte_pos + 1
            else:
                anim_end = br._byte_pos
            next_start = self.offsets[anim_idx + 1] if anim_idx + 1 < self.nb_animations else len(data)
            if anim_end < next_start:
                anim.original_tail = bytes(data[anim_end:next_start])

            self.animations.append(anim)


    def __str__(self):
        return f"AnimationSection(nb:{self.nb_animations}, {self.animations})"

    def __repr__(self):
        return self.__str__()

    def to_binary(self) -> bytearray:
        data = bytearray()
        data.extend(self.nb_animations.to_bytes(4, byteorder='little'))

        # Collect all animation data first to calculate offsets
        animations_data = []
        current_offset = 4 + self.nb_animations * 4

        for anim in self.animations:
            animations_data.append(anim.to_binary())
            current_offset += len(animations_data[-1])

        # Write offsets
        current_offset = 4 + self.nb_animations * 4
        for anim_data in animations_data:
            data.extend(current_offset.to_bytes(4, byteorder='little'))
            current_offset += len(anim_data)

        # Write all animation data
        for anim_data in animations_data:
            data.extend(anim_data)

        # Pad to multiple of 4
        padding_needed = (4 - (len(data) % 4)) % 4
        if padding_needed > 0:
            data.extend(b'\x00' * padding_needed)

        return data


# Section 4: Texture animation

class DynamicTextureData:
    """One section-4 entry: a small texture rectangle the game repaints at runtime (the eye blink).

    The engine never animates UVs: BattleModel_CopyTextureSprite (0x50C780) copies one SPRITE of the entry
    (a rectangle stored elsewhere in the same texture) ONTO the fixed `destination` rectangle in
    VRAM, a VRAM-to-VRAM blit, so every polygon sampling the destination shows that sprite. Sprite 0
    is the resting picture (Squall: the open eye), sprites 1.. the others (the closed eye).

    File layout (all x values in VRAM halfwords = 2 pixels of an 8-bit texture, y in pixels):
      0 texture_num   which of the model's 128x128 texture slots (= its texture, in file order)
      1 destination   u, v of the rectangle the polygons sample
      3 width, height size of the destination and of every sprite
      5 nb_sprite - 1 ("number_destination" on the wiki)
      6 anim_speed    for AnimSeq opcode 80: 8 = one sprite per tick, other = 1/8-sprite steps,
                      0 = scroll the destination instead of swapping sprites
      7 frame_counter runtime accumulator, 0 in the file
      8 sprites       u, v of each sprite (sprite 0, then the others)

    Who copies: the sequences (opcodes 80 step, 9B / BD set a sprite, 9F a sprite timeline, BE
    restore sprite 0 + switch the idle blink on/off) and, while the idle blink is on, the entity
    task 0x502AB0 (sprite 1 then sprite 0 every 15-59 ticks); a character's Sleep / KO too.
    """
    def __init__(self, data:bytes=bytes()):
        self.texture_num:int = 0
        self.destination = UV(member_size=1, vram_size=True)
        self.sprite_width = 0            # pixels (the file holds halfwords)
        self.sprite_height = 0
        self.anim_speed = 0
        self.frame_counter = 0
        self.sprites: List[UV] = []
        self.table_index = 0             # its index in the section's offset table = the engine's id
        if data:
            self.analyze(data)

    def analyze(self, data:bytes):
        self.texture_num = data[0]
        self.destination = UV(member_size=1, vram_size=True)
        self.destination.analyze(data[1:3])
        self.sprite_width = data[3] * 2  # The size is in VRAM-X ref, and a texel is on 2 bytes.
        self.sprite_height = data[4]
        nb_sprite = data[5] + 1
        self.anim_speed = data[6]
        self.frame_counter = data[7]
        self.sprites = []
        for i in range(nb_sprite):
            uv = UV(member_size=1, vram_size=True)
            uv.analyze(data[8 + i * 2: 8 + (i + 1) * 2])
            self.sprites.append(uv)

    def to_binary(self):
        data = bytearray()
        data.append(self.texture_num & 0xFF)
        data.extend(self.destination.to_binary())
        data.append(int(self.sprite_width / 2) & 0xFF)
        data.append(self.sprite_height & 0xFF)
        data.append(max(0, len(self.sprites) - 1) & 0xFF)
        data.append(self.anim_speed & 0xFF)
        data.append(self.frame_counter & 0xFF)
        for sprite in self.sprites:
            data.extend(sprite.to_binary())
        return data

    def __str__(self):
        return (f"TextureAnimData(texture:{self.texture_num}, destination:{self.destination}, "
                f"size:({self.sprite_width},{self.sprite_height}), speed:{self.anim_speed}, sprites:{self.sprites})")
    def __repr__(self):
        return self.__str__()

class DynamicTextureSection:
    def __init__(self):
        self.offset:List[int] = []
        self.dynamic_texture_data: List[DynamicTextureData] = []
        # Exact original section bytes, and a to_binary() snapshot of each
        # parsed entry, captured right after analyze(). The engine indexes the
        # u16 offset table positionally (BattleModel_CopyTextureSprite 0x50C780: entry n
        # = offset[n], 0 = no entry n) and the sequences name entries by that
        # index (opcodes 80 / 9B / BD), so an edited section keeps every entry
        # at its table_index (a 0 slot stays a hole). An unedited section is
        # written back byte-for-byte.
        self._original_bytes: bytes = b""
        self._original_entry_snapshot: List[bytes] = []

    def analyze(self, data:bytes):
        # Analysing REPLACES the entries, it does not add to them (see BoneSection.analyze):
        # undo/redo re-analyses this section on the same object.
        self.offset = []
        self.dynamic_texture_data = []
        # The u16 offset table runs up to the first entry's data (0 = a hole: no entry there)
        first_entry = None
        i = 0
        while 2 * i + 2 <= len(data) and (first_entry is None or 2 * i < first_entry):
            offset = int.from_bytes(data[2*i: 2*(i+1)], byteorder='little')
            if offset >= len(data) - 1:
                break
            self.offset.append(offset)
            if offset and (first_entry is None or offset < first_entry):
                first_entry = offset
            i += 1
        starts = sorted(offset for offset in self.offset if offset)
        for i, offset in enumerate(self.offset):
            if offset == 0:
                continue
            following = [start for start in starts if start > offset]
            entry = DynamicTextureData(data[offset:following[0] if following else len(data)])
            entry.table_index = i      # the id the sequences / the engine use (a 0 slot stays a hole)
            self.dynamic_texture_data.append(entry)
        self._original_bytes = bytes(data)
        self._original_entry_snapshot = [bytes(entry.to_binary()) for entry in self.dynamic_texture_data]

    def to_binary(self):
        current_snapshot = [bytes(entry.to_binary()) for entry in self.dynamic_texture_data]
        if self._original_bytes and current_snapshot == self._original_entry_snapshot:
            return bytearray(self._original_bytes)

        data = bytearray()
        # Write header: one slot per table index, the engine's entry ids (holes stay 0)
        nb_slot = max([entry.table_index for entry in self.dynamic_texture_data], default=-1) + 1
        offset_computed = [0] * nb_slot
        data_computed = []
        current_offset = nb_slot * 2
        for entry in self.dynamic_texture_data:
            current_data = entry.to_binary()
            data_computed.append(current_data)
            offset_computed[entry.table_index] = current_offset
            current_offset += len(current_data)
        for offset in offset_computed:
            data.extend(offset.to_bytes(2, byteorder='little'))
        for data_el in data_computed:
            data.extend(data_el)
        # Rainbow bug
        padding = (4 - len(data) % 4) % 4  # Calculate how many zeros needed
        data.extend([0] * padding)
        return data

    def next_table_index(self) -> int:
        """The id a new entry gets: after every existing one."""
        return max([entry.table_index for entry in self.dynamic_texture_data], default=-1) + 1

    def __str__(self):
        return f"TextureAnimSection(offset:{self.offset}, data:{self.dynamic_texture_data})"
    def __repr__(self):
        return self.__str__()


class AIData:
    SECTION_HEADER_NB_SECTION = {'offset': 0, 'size': 4, 'byteorder': 'little', 'name': 'nb_section', 'pretty_name': 'Number section'}
    SECTION_HEADER_SECTION_POSITION = {'offset': 0x04, 'size': 4, 'byteorder': 'little', 'name': 'section_pos',
                                       'pretty_name': 'Section position'}  # size: nbSections * 4 bytes
    SECTION_HEADER_FILE_SIZE = {'offset': 0x30, 'size': 4, 'byteorder': 'little', 'name': 'file_size', 'pretty_name': 'File size'}  # offset: 4 + nbSections * 4
    SECTION_HEADER_DICT = {'nb_section': 0, 'section_pos': [], 'file_size': 0}

    # Section 1: Bone section
    SECTION_BONE_HEADER_NB = {'offset': 0x00, 'size': 2, 'byteorder': 'little', 'name': 'nb_bone', 'pretty_name': 'Number bones', 'default_value': 0}
    SECTION_BONE_HEADER_UNKNOWN00 = {'offset': 0x02, 'size': 2, 'byteorder': 'little', 'name': 'unknown00', 'pretty_name': 'Unknown00', 'default_value': 0}
    SECTION_BONE_HEADER_UNKNOWN01 = {'offset': 0x04, 'size': 2, 'byteorder': 'little', 'name': 'unknown01', 'pretty_name': 'Unknown01', 'default_value': 0}
    SECTION_BONE_HEADER_UNKNOWN02 = {'offset': 0x06, 'size': 2, 'byteorder': 'little', 'name': 'unknown02', 'pretty_name': 'Unknown01', 'default_value': 0}
    SECTION_BONE_HEADER_SCALE_X = {'offset': 0x08, 'size': 2, 'byteorder': 'little', 'name': 'scaleX', 'pretty_name': 'Scale X', 'default_value': 0, 'signed':True}
    SECTION_BONE_HEADER_SCALE_Z = {'offset': 0x0A, 'size': 2, 'byteorder': 'little', 'name': 'scaleZ', 'pretty_name': 'Scale Z', 'default_value': 0, 'signed':True}
    SECTION_BONE_HEADER_SCALE_Y = {'offset': 0x0C, 'size': 2, 'byteorder': 'little', 'name': 'scaleY', 'pretty_name': 'Scale Y', 'default_value': 0, 'signed':True}
    SECTION_BONE_HEADER_UNKNOWN2 = {'offset': 0x0E, 'size': 2, 'byteorder': 'little', 'name': 'unknown2', 'pretty_name': 'Unknown2', 'default_value': 0}

    SECTION_BONE_HEADER_LIST_DATA = [SECTION_BONE_HEADER_NB, SECTION_BONE_HEADER_UNKNOWN00, SECTION_BONE_HEADER_UNKNOWN01, SECTION_BONE_HEADER_UNKNOWN02, SECTION_BONE_HEADER_SCALE_X, SECTION_BONE_HEADER_SCALE_Z, SECTION_BONE_HEADER_SCALE_Y,
                                     SECTION_BONE_HEADER_UNKNOWN2]
    SECTION_BONE_HEADER_DICT = {item['name']: item['default_value'] for item in SECTION_BONE_HEADER_LIST_DATA}

    SECTION_BONE_DATA_PARENT = {'offset': 0x00, 'size': 2, 'byteorder': 'little', 'name': 'parent', 'pretty_name': 'Parent ID', 'default_value':0}
    SECTION_BONE_DATA_SIZE = {'offset': 0x02, 'size': 2, 'byteorder': 'little', 'name': 'size', 'pretty_name': 'Size', 'default_value':0}
    SECTION_BONE_DATA_ROTX = {'offset': 0x04, 'size': 2, 'byteorder': 'little', 'name': 'rotX', 'pretty_name': 'Rotation X', 'default_value':0}
    SECTION_BONE_DATA_ROTZ = {'offset': 0x06, 'size': 2, 'byteorder': 'little', 'name': 'rotZ', 'pretty_name': 'Rotation Z', 'default_value':0}
    SECTION_BONE_DATA_ROTY = {'offset': 0x08, 'size': 2, 'byteorder': 'little', 'name': 'rotY', 'pretty_name': 'Rotation Y', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN3 = {'offset': 0x0A, 'size': 2, 'byteorder': 'little', 'name': 'unknown3', 'pretty_name': 'Unknown 3', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN4 = {'offset': 0x0C, 'size': 2, 'byteorder': 'little', 'name': 'unknown4', 'pretty_name': 'Unknown 4', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN5 = {'offset': 0x0E, 'size': 2, 'byteorder': 'little', 'name': 'unknown5', 'pretty_name': 'Unknown 5', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN6 = {'offset': 0x10, 'size': 2, 'byteorder': 'little', 'name': 'unknown6', 'pretty_name': 'Unknown 6', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN7 = {'offset': 0x12, 'size': 2, 'byteorder': 'little', 'name': 'unknown7', 'pretty_name': 'Unknown 7', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN8 = {'offset': 0x14, 'size': 2, 'byteorder': 'little', 'name': 'unknown8', 'pretty_name': 'Unknown 8', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN9 = {'offset': 0x16, 'size': 2, 'byteorder': 'little', 'name': 'unknown9', 'pretty_name': 'Unknown 9', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN10 = {'offset': 0x18, 'size': 2, 'byteorder': 'little', 'name': 'unknown10', 'pretty_name': 'Unknown 10', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN11 = {'offset': 0x1A, 'size': 2, 'byteorder': 'little', 'name': 'unknown11', 'pretty_name': 'Unknown 11', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN12 = {'offset': 0x1C, 'size': 2, 'byteorder': 'little', 'name': 'unknown12', 'pretty_name': 'Unknown 12', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN13 = {'offset': 0x1E, 'size': 2, 'byteorder': 'little', 'name': 'unknown13', 'pretty_name': 'Unknown 13', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN14 = {'offset': 0x20, 'size': 2, 'byteorder': 'little', 'name': 'unknown14', 'pretty_name': 'Unknown 14', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN15 = {'offset': 0x22, 'size': 2, 'byteorder': 'little', 'name': 'unknown15', 'pretty_name': 'Unknown 15', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN16 = {'offset': 0x24, 'size': 2, 'byteorder': 'little', 'name': 'unknown16', 'pretty_name': 'Unknown 16', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN17 = {'offset': 0x26, 'size': 2, 'byteorder': 'little', 'name': 'unknown17', 'pretty_name': 'Unknown 17', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN18 = {'offset': 0x28, 'size': 2, 'byteorder': 'little', 'name': 'unknown18', 'pretty_name': 'Unknown 18', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN19 = {'offset': 0x2A, 'size': 2, 'byteorder': 'little', 'name': 'unknown19', 'pretty_name': 'Unknown 19', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN20 = {'offset': 0x2C, 'size': 2, 'byteorder': 'little', 'name': 'unknown20', 'pretty_name': 'Unknown 20', 'default_value':0}
    SECTION_BONE_DATA_UNKNOWN21 = {'offset': 0x2E, 'size': 2, 'byteorder': 'little', 'name': 'unknown21', 'pretty_name': 'Unknown 21', 'default_value':0}

    SECTION_BONE_DATA_LIST_DATA = [SECTION_BONE_DATA_PARENT, SECTION_BONE_DATA_SIZE, SECTION_BONE_DATA_ROTX, SECTION_BONE_DATA_ROTZ, SECTION_BONE_DATA_ROTY,
                                   SECTION_BONE_DATA_UNKNOWN3, SECTION_BONE_DATA_UNKNOWN4, SECTION_BONE_DATA_UNKNOWN5, SECTION_BONE_DATA_UNKNOWN6, SECTION_BONE_DATA_UNKNOWN7,
                                   SECTION_BONE_DATA_UNKNOWN8, SECTION_BONE_DATA_UNKNOWN9, SECTION_BONE_DATA_UNKNOWN10, SECTION_BONE_DATA_UNKNOWN11, SECTION_BONE_DATA_UNKNOWN12,
                                   SECTION_BONE_DATA_UNKNOWN13, SECTION_BONE_DATA_UNKNOWN14, SECTION_BONE_DATA_UNKNOWN15, SECTION_BONE_DATA_UNKNOWN16, SECTION_BONE_DATA_UNKNOWN17,
                                   SECTION_BONE_DATA_UNKNOWN18, SECTION_BONE_DATA_UNKNOWN19, SECTION_BONE_DATA_UNKNOWN20, SECTION_BONE_DATA_UNKNOWN21]

    SECTION_BONE_DATA_DICT = {item['name']: item['default_value'] for item in SECTION_BONE_DATA_LIST_DATA}

    SECTION_BONE_DICT = {'header': SECTION_BONE_HEADER_DICT, 'data': []}

    # Section 2: Geometry section
    SECTION_GEOMETRY_HEADER_NB_OBJECT = {'offset': 0x00, 'size': 4, 'byteorder': 'little', 'name': 'nb_object', 'pretty_name': 'Nb object', 'default_value':0}
    SECTION_GEOMETRY_HEADER_OBJECT_OFFSET = {'offset': 0x02, 'size': 4, 'byteorder': 'little', 'name': 'offset', 'pretty_name': 'Mesh position', 'default_value':[]}

    SECTION_GEOMETRY_OBJECT_DATA_NB_VERTICES = {'offset': 0x00, 'size': 2, 'byteorder': 'little', 'name': 'object_nb_vertices', 'pretty_name': 'Mesh position', 'default_value':0}

    SECTION_GEOMETRY_VERTICES_DATA_BONE_ID = {'offset': 0x00, 'size': 2, 'byteorder': 'little', 'name': 'vertices_bone_id', 'pretty_name': 'Vertices bone ID', 'default_value':0}
    SECTION_GEOMETRY_VERTICES_DATA_NUMBER_VERTEX = {'offset': 0x02, 'size': 2, 'byteorder': 'little', 'name': 'nb_vertex', 'pretty_name': 'Number vertex', 'default_value':[]}
    SECTION_GEOMETRY_VERTICES_DATA_VERTEX = {'offset': 0x04, 'size': 6, 'byteorder': 'little', 'name': 'vertex', 'pretty_name': 'Vertex', 'default_value':0}

    SECTION_GEOMETRY_VERTICES_DATA_VERTEX_X = {'offset': 0x00, 'size': 2, 'byteorder': 'little', 'name': 'vertexX', 'pretty_name': 'Vertex X', 'default_value':0}
    SECTION_GEOMETRY_VERTICES_DATA_VERTEX_Z = {'offset': 0x02, 'size': 2, 'byteorder': 'little', 'name': 'vertexZ', 'pretty_name': 'Vertex Z', 'default_value':0}
    SECTION_GEOMETRY_VERTICES_DATA_VERTEX_Y = {'offset': 0x04, 'size': 2, 'byteorder': 'little', 'name': 'vertexY', 'pretty_name': 'Vertex Y', 'default_value':0}

    SECTION_GEOMETRY_VERTEX_DATA_LIST_DATA = [SECTION_GEOMETRY_VERTICES_DATA_VERTEX_X, SECTION_GEOMETRY_VERTICES_DATA_VERTEX_Z, SECTION_GEOMETRY_VERTICES_DATA_VERTEX_Y]


    SECTION_GEOMETRY_OBJECT_DATA_PADDING = {'offset': 0x00, 'size': 0, 'byteorder': 'little', 'name': 'object_data_padding', 'pretty_name': 'Mesh position', 'default_value':0}
    SECTION_GEOMETRY_OBJECT_DATA_NB_TRIANGLE = {'offset': 0x00, 'size': 2, 'byteorder': 'little', 'name': 'nb_triangle', 'pretty_name': 'Mesh position', 'default_value':0}
    SECTION_GEOMETRY_OBJECT_DATA_NB_QUAD = {'offset': 0x02, 'size': 2, 'byteorder': 'little', 'name': 'nb_quad', 'pretty_name': 'Mesh position', 'default_value':0}
    SECTION_GEOMETRY_OBJECT_DATA_UNKNOWN = {'offset': 0x04, 'size': 8, 'byteorder': 'little', 'name': 'object_unknown', 'pretty_name': 'Mesh position', 'default_value':0}
    SECTION_GEOMETRY_OBJECT_DATA_TRIANGLE = {'offset': 0x0, 'size': 16, 'byteorder': 'little', 'name': 'triangle', 'pretty_name': 'Mesh position', 'default_value':[]}
    SECTION_GEOMETRY_OBJECT_DATA_QUAD = {'offset': 0x0, 'size': 20, 'byteorder': 'little', 'name': 'quad', 'pretty_name': 'Mesh position', 'default_value':[]}

    SECTION_GEOMETRY_END = {'offset': 0x00, 'size': 4, 'byteorder': 'little', 'name': 'vertices_count', 'pretty_name': 'Vertex count of the biggest object', 'default_value':0}

    SECTION_GEOMETRY_LIST_DATA = [SECTION_GEOMETRY_HEADER_NB_OBJECT, SECTION_GEOMETRY_HEADER_OBJECT_OFFSET]

    SECTION_GEOMETRY_VERTEX_DICT = {'vertices_bone_id': 0, 'nb_vertex':0, 'vertex_data':[]}
    SECTION_GEOMETRY_OBJECT_DICT = {'object_nb_vertices':0, 'vertices_section':SECTION_GEOMETRY_VERTEX_DICT, 'padding':[], 'nb_triangle':0, 'nb_quad':0, 'object_unknown':0, 'triangle':[], 'quad':[]}
    SECTION_GEOMETRY_DICT = {'nb_object': 0, 'offset':[], 'object':[]}
    # Section 3: Animation section
    SECTION_MODEL_ANIM_NB_MODEL = {'offset': 0x00, 'size': 4, 'byteorder': 'little', 'name': 'nb_anim', 'pretty_name': 'Number model animation'}
    SECTION_MODEL_ANIM_OFFSET = {'offset': 0x04, 'size': 4, 'byteorder': 'little', 'name': 'anim_offset', 'pretty_name': 'Animation offset'}
    SECTION_MODEL_ANIM_DICT = {'nb_animation': 0, 'animation_offset': []}
    SECTION_MODEL_ANIM_LIST_DATA = [SECTION_MODEL_ANIM_NB_MODEL, SECTION_MODEL_ANIM_OFFSET]
    # Section 5: Sequence Animation section
    SECTION_MODEL_SEQ_ANIM_NB_SEQ = {'offset': 0x00, 'size': 2, 'byteorder': 'little', 'name': 'nb_anim_seq', 'pretty_name': 'Number model animation'}
    SECTION_MODEL_SEQ_ANIM_OFFSET = {'offset': 0x02, 'size': 2, 'byteorder': 'little', 'name': 'seq_anim_offset', 'pretty_name': 'Sequence animation offset'}
    SECTION_MODEL_SEQ_ANIM_DICT = {'nb_anim_seq': 0, 'seq_anim_offset': [], 'seq_animation_data': []}
    SECTION_MODEL_SEQ_ANIM_LIST_DATA = [SECTION_MODEL_SEQ_ANIM_NB_SEQ, SECTION_MODEL_SEQ_ANIM_OFFSET]
    # Section 7: Info & stat section
    SECTION_INFO_STAT_NAME_DATA = {'offset': 0x00, 'size': 24, 'byteorder': 'big', 'name': 'monster_name', 'pretty_name': 'Monster name'}
    NAME_DATA = {'offset': 0x00, 'size': 24, 'byteorder': 'big', 'name': 'name', 'pretty_name': 'Name'}
    HP_DATA = {'offset': 0x18, 'size': 4, 'byteorder': 'big', 'name': 'hp', 'pretty_name': 'HP'}
    STR_DATA = {'offset': 0x1C, 'size': 4, 'byteorder': 'big', 'name': 'str', 'pretty_name': 'STR'}
    VIT_DATA = {'offset': 0x20, 'size': 4, 'byteorder': 'big', 'name': 'vit', 'pretty_name': 'VIT'}
    MAG_DATA = {'offset': 0x24, 'size': 4, 'byteorder': 'big', 'name': 'mag', 'pretty_name': 'MAG'}
    SPR_DATA = {'offset': 0x28, 'size': 4, 'byteorder': 'big', 'name': 'spr', 'pretty_name': 'SPR'}
    SPD_DATA = {'offset': 0x2C, 'size': 4, 'byteorder': 'big', 'name': 'spd', 'pretty_name': 'SPD'}
    EVA_DATA = {'offset': 0x30, 'size': 4, 'byteorder': 'big', 'name': 'eva', 'pretty_name': 'EVA'}
    MED_LVL_DATA = {'offset': 0xF4, 'size': 1, 'byteorder': 'big', 'name': 'med_lvl', 'pretty_name': 'Medium level'}
    HIGH_LVL_DATA = {'offset': 0xF5, 'size': 1, 'byteorder': 'big', 'name': 'high_lvl', 'pretty_name': 'High Level'}
    EXTRA_XP_DATA = {'offset': 0x100, 'size': 2, 'byteorder': 'little', 'name': 'extra_xp',
                     'pretty_name': 'Extra XP'}  # Seems the size was intended for 2 bytes, but in practice no monster has a value > 255
    XP_DATA = {'offset': 0x102, 'size': 2, 'byteorder': 'little', 'name': 'xp',
               'pretty_name': 'XP'}  # Seems the size was intended for 2 bytes, but in practice no monster has a value > 255
    LOW_LVL_MAG_DATA = {'offset': 0x104, 'size': 8, 'byteorder': 'big', 'name': 'low_lvl_mag', 'pretty_name': 'Low level Mag draw'}
    MED_LVL_MAG_DATA = {'offset': 0x10C, 'size': 8, 'byteorder': 'big', 'name': 'med_lvl_mag', 'pretty_name': 'Medium level Mag draw'}
    HIGH_LVL_MAG_DATA = {'offset': 0x114, 'size': 8, 'byteorder': 'big', 'name': 'high_lvl_mag', 'pretty_name': 'High level Mag draw'}
    LOW_LVL_MUG_DATA = {'offset': 0x11C, 'size': 8, 'byteorder': 'big', 'name': 'low_lvl_mug', 'pretty_name': 'Low level Mug draw'}
    MED_LVL_MUG_DATA = {'offset': 0x124, 'size': 8, 'byteorder': 'big', 'name': 'med_lvl_mug', 'pretty_name': 'Medium level Mug draw'}
    HIGH_LVL_MUG_DATA = {'offset': 0x12C, 'size': 8, 'byteorder': 'big', 'name': 'high_lvl_mug', 'pretty_name': 'High level Mug draw'}
    LOW_LVL_DROP_DATA = {'offset': 0x134, 'size': 8, 'byteorder': 'big', 'name': 'low_lvl_drop', 'pretty_name': 'Low level drop draw'}
    MED_LVL_DROP_DATA = {'offset': 0x13C, 'size': 8, 'byteorder': 'big', 'name': 'med_lvl_drop', 'pretty_name': 'Medium level drop draw'}
    HIGH_LVL_DROP_DATA = {'offset': 0x144, 'size': 8, 'byteorder': 'big', 'name': 'high_lvl_drop', 'pretty_name': 'High level drop draw'}
    MUG_RATE_DATA = {'offset': 0x14C, 'size': 1, 'byteorder': 'big', 'name': 'mug_rate', 'pretty_name': 'Mug rate %'}
    DROP_RATE_DATA = {'offset': 0x14D, 'size': 1, 'byteorder': 'big', 'name': 'drop_rate', 'pretty_name': 'Drop rate %'}
    PADDING_DATA = {'offset': 0x14E, 'size': 1, 'byteorder': 'big', 'name': 'padding', 'pretty_name': 'Empty padding'}
    AP_DATA = {'offset': 0x14F, 'size': 1, 'byteorder': 'big', 'name': 'ap', 'pretty_name': 'AP'}
    SECTION_INFO_STAT_RENZOKUKEN = {'offset': 0x150, 'size': 16, 'byteorder': 'little', 'name': 'renzokuken', 'pretty_name': 'Renzokuken'}
    ELEM_DEF_DATA = {'offset': 0x160, 'size': 8, 'byteorder': 'big', 'name': 'elem_def', 'pretty_name': 'Elemental def'}
    STATUS_DEF_DATA = {'offset': 0x168, 'size': 20, 'byteorder': 'big', 'name': 'status_def', 'pretty_name': 'Status def'}
    # Byte 246 is not a bitfield: it is the camera category, a small number (0-4 in vanilla) read
    # once at battle start (getMonsterCameraCategory) and turned into the entity's cameraDataRelated.
    CAMERA_CATEGORY_DATA = {'offset': 0xF6, 'size': 1, 'byteorder': 'little', 'name': 'camera_category', 'pretty_name': 'Camera category'}
    SECTION_INFO_STAT_BYTE_FLAG_1 = {'offset': 0xF7, 'size': 1, 'byteorder': 'little', 'name': 'byte_flag_1', 'pretty_name': 'Byte Flag 1'}
    # Bit 3 has no effect: setMonsterInfoFromDatInfoSection is the only reader of byte 247 and never
    # tests 0x04 (checked in IDA, and the enum there says so too).
    SECTION_INFO_STAT_BYTE_FLAG_1_LIST_VALUE = ['Zombie', 'Fly', 'byte1_unused_3', 'LvUp-Down Immunity', 'Hidden HP', 'Auto-Reflect', 'Auto-Shell',
                                                'Auto-Protect']
    CARD_DATA = {'offset': 0xF8, 'size': 3, 'byteorder': 'big', 'name': 'card', 'pretty_name': 'Card data'}
    DEVOUR_DATA = {'offset': 0xFB, 'size': 3, 'byteorder': 'big', 'name': 'devour', 'pretty_name': 'Devour'}
    SECTION_INFO_STAT_BYTE_FLAG_2 = {'offset': 0xFE, 'size': 1, 'byteorder': 'little', 'name': 'byte_flag_2', 'pretty_name': 'Byte Flag 2'}
    SECTION_INFO_STAT_BYTE_FLAG_2_LIST_VALUE = ['IncreaseSurpriseRNG', 'DecreaseSurpriseRNG', 'SurpriseAttackImmunity', 'IncreaseChanceEscape', 'DecreaseChanceEscape',
                                                'byte2_unused_6',
                                                'Gravity Immunity', 'Always obtains card']
    # Byte 255 is not a bitfield either: it is the devour category, a number 0-8 the Devour system
    # reads (8 = inedible, which is also what the engine writes on a failed devour).
    # Read, but nothing shows it: on a successful devour the engine returns this byte as the hit's
    # damage, against a monster that is being ejected anyway (computeDevour / Battle_DamageGettingRelated).
    DEVOUR_CATEGORY_DATA = {'offset': 0xFF, 'size': 1, 'byteorder': 'little', 'name': 'devour_category',
                            'pretty_name': 'Devour category (no visible effect)'}
    ABILITIES_LOW_DATA = {'offset': 0x34, 'size': 64, 'byteorder': 'little', 'name': 'abilities_low', 'pretty_name': 'Abilities Low Level'}
    ABILITIES_MED_DATA = {'offset': 0x74, 'size': 64, 'byteorder': 'little', 'name': 'abilities_med', 'pretty_name': 'Abilities Medium Level'}
    ABILITIES_HIGH_DATA = {'offset': 0xB4, 'size': 64, 'byteorder': 'little', 'name': 'abilities_high', 'pretty_name': 'Abilities High Level'}
    SECTION_INFO_STAT_DICT = {'monster_name': "", 'hp': [], 'str': [], 'vit': [], 'mag': [], 'spr': [], 'spd': [], 'eva': [],
                              'abilities_low': [], 'abilities_med': [], 'abilities_high': [], 'med_lvl': 0, 'high_lvl': 0,
                              'camera_category': 0, 'byte_flag_1': {}, 'card': [], 'devour': [], 'byte_flag_2': {}, 'devour_category': 0,
                              'extra_xp': 0, 'xp': 0, 'low_lvl_mag': [], 'med_lvl_mag': [], 'high_lvl_mag': [],
                              'low_lvl_mug': [], 'med_lvl_mug': [], 'high_lvl_mug': [],
                              'low_lvl_drop': [], 'med_lvl_drop': [], 'high_lvl_drop': [], 'mug_rate': 0, 'drop_rate': 0,
                              'padding': 0, 'ap': 0, 'renzokuken': [], 'elem_def': [], 'status_def': []}
    SECTION_INFO_STAT_LIST_DATA = [SECTION_INFO_STAT_NAME_DATA, HP_DATA, STR_DATA, VIT_DATA, MAG_DATA, SPR_DATA, SPD_DATA, EVA_DATA,
                                   ABILITIES_LOW_DATA, ABILITIES_MED_DATA, ABILITIES_HIGH_DATA, MED_LVL_DATA, HIGH_LVL_DATA,
                                   CAMERA_CATEGORY_DATA, SECTION_INFO_STAT_BYTE_FLAG_1, CARD_DATA, DEVOUR_DATA,
                                   SECTION_INFO_STAT_BYTE_FLAG_2, DEVOUR_CATEGORY_DATA,
                                   EXTRA_XP_DATA, XP_DATA, LOW_LVL_MAG_DATA, MED_LVL_MAG_DATA, HIGH_LVL_MAG_DATA,
                                   LOW_LVL_MUG_DATA, MED_LVL_MUG_DATA, HIGH_LVL_MUG_DATA, LOW_LVL_DROP_DATA, MED_LVL_DROP_DATA, HIGH_LVL_DROP_DATA,
                                   MUG_RATE_DATA, DROP_RATE_DATA, PADDING_DATA, AP_DATA, SECTION_INFO_STAT_RENZOKUKEN, ELEM_DEF_DATA, STATUS_DEF_DATA]
    # Battle script section
    # Subsection header
    SECTION_BATTLE_SCRIPT_HEADER_NB_SUB = {'offset': 0x00, 'size': 4, 'byteorder': 'little', 'name': 'battle_nb_sub', 'pretty_name': 'Number sub-section'}
    SECTION_BATTLE_SCRIPT_HEADER_OFFSET_AI_SUB = {'offset': 0x04, 'size': 4, 'byteorder': 'little', 'name': 'offset_ai_sub',
                                                  'pretty_name': 'Offset AI sub-section'}
    SECTION_BATTLE_SCRIPT_HEADER_OFFSET_TEXT_OFFSET_SUB = {'offset': 0x08, 'size': 4, 'byteorder': 'little', 'name': 'offset_text_offset',
                                                           'pretty_name': 'Offset to text offset'}
    SECTION_BATTLE_SCRIPT_HEADER_OFFSET_TEXT_SUB = {'offset': 0x0C, 'size': 4, 'byteorder': 'little', 'name': 'offset_text_sub',
                                                    'pretty_name': 'Offset to text sub-section'}

    SECTION_BATTLE_SCRIPT_BATTLE_SCRIPT_HEADER_LIST_DATA = [SECTION_BATTLE_SCRIPT_HEADER_NB_SUB, SECTION_BATTLE_SCRIPT_HEADER_OFFSET_AI_SUB,
                                                            SECTION_BATTLE_SCRIPT_HEADER_OFFSET_TEXT_OFFSET_SUB, SECTION_BATTLE_SCRIPT_HEADER_OFFSET_TEXT_SUB]
    # Subsection AI
    SECTION_BATTLE_SCRIPT_AI_OFFSET_INIT_CODE = {'offset': 0x00, 'size': 4, 'byteorder': 'little', 'name': 'offset_init_code',
                                                 'pretty_name': 'Offset init code'}
    SECTION_BATTLE_SCRIPT_AI_OFFSET_ENNEMY_TURN = {'offset': 0x04, 'size': 4, 'byteorder': 'little', 'name': 'offset_ennemy_turn',
                                                   'pretty_name': 'Offset ennemy turn'}
    SECTION_BATTLE_SCRIPT_AI_OFFSET_COUNTERATTACK = {'offset': 0x08, 'size': 4, 'byteorder': 'little', 'name': 'offset_counterattack',
                                                     'pretty_name': 'Offset counterattack'}
    SECTION_BATTLE_SCRIPT_AI_OFFSET_DEATH = {'offset': 0x0C, 'size': 4, 'byteorder': 'little', 'name': 'offset_death', 'pretty_name': 'Offset death'}
    SECTION_BATTLE_SCRIPT_AI_OFFSET_BEFORE_DYING_OR_HIT = {'offset': 0x10, 'size': 4, 'byteorder': 'little', 'name': 'offset_before_dying_or_hit',
                                                           'pretty_name': 'Offset before dying or getting hit'}
    SECTION_BATTLE_SCRIPT_AI_OFFSET_LIST_DATA = [SECTION_BATTLE_SCRIPT_AI_OFFSET_INIT_CODE, SECTION_BATTLE_SCRIPT_AI_OFFSET_ENNEMY_TURN,
                                                 SECTION_BATTLE_SCRIPT_AI_OFFSET_COUNTERATTACK, SECTION_BATTLE_SCRIPT_AI_OFFSET_DEATH,
                                                 SECTION_BATTLE_SCRIPT_AI_OFFSET_BEFORE_DYING_OR_HIT]
    # Subsection Offset to text offset
    SECTION_BATTLE_SCRIPT_TEXT_OFFSET = {'offset': 0x00, 'size': 2, 'byteorder': 'little', 'name': 'text_offset', 'pretty_name': 'List of text offset'}
    # Subsection battle text
    SECTION_BATTLE_SCRIPT_BATTLE_TEXT = {'offset': 0x00, 'size': 0, 'byteorder': 'little', 'name': 'battle_text', 'pretty_name': 'Battle text'}
    SECTION_BATTLE_SCRIPT_DICT = {'battle_nb_sub': 0, 'offset_ai_sub': 0, 'offset_text_offset': 0, 'offset_text_sub': 0, 'text_offset': [], 'battle_text': [],
                                  'ai_data': []}
    SECTION_BATTLE_SCRIPT_LIST_DATA = [SECTION_BATTLE_SCRIPT_HEADER_NB_SUB, SECTION_BATTLE_SCRIPT_HEADER_OFFSET_AI_SUB,
                                       SECTION_BATTLE_SCRIPT_HEADER_OFFSET_TEXT_OFFSET_SUB, SECTION_BATTLE_SCRIPT_HEADER_OFFSET_TEXT_SUB,
                                       SECTION_BATTLE_SCRIPT_TEXT_OFFSET, SECTION_BATTLE_SCRIPT_BATTLE_TEXT, SECTION_BATTLE_SCRIPT_AI_OFFSET_INIT_CODE,
                                       SECTION_BATTLE_SCRIPT_AI_OFFSET_ENNEMY_TURN, SECTION_BATTLE_SCRIPT_AI_OFFSET_COUNTERATTACK,
                                       SECTION_BATTLE_SCRIPT_AI_OFFSET_DEATH, SECTION_BATTLE_SCRIPT_AI_OFFSET_BEFORE_DYING_OR_HIT]

    SECTION_TEXTURE_NB = {'offset': 0x00, 'size': 4, 'byteorder': 'little', 'name': 'nb_texture', 'pretty_name': 'Number texture'}
    SECTION_TEXTURE_OFFSET = {'offset': 0x04, 'size': 4, 'byteorder': 'little', 'name': 'tim_offset', 'pretty_name': 'TIM offset'}
    SECTION_TEXTURE_END_OF_FILE = {'offset': 0x00, 'size': 4, 'byteorder': 'little', 'name': 'eof_texture', 'pretty_name': 'End  of file texture'}
    SECTION_TEXTURE_DATA = {'offset': 0x00, 'size': 4, 'byteorder': 'little', 'name': 'texture_data', 'pretty_name': 'Texture data'}
    SECTION_TEXTURE_LIST_DATA = [SECTION_TEXTURE_NB, SECTION_TEXTURE_OFFSET, SECTION_TEXTURE_END_OF_FILE, SECTION_TEXTURE_DATA]
    SECTION_TEXTURE_DICT = {'nb_texture': 0, 'tim_offset': [], 'eof_texture': 0, 'texture_data': []}

    # The two bytes that really are bitfields (bytes 247 and 254); 246 and 255 are the camera and
    # devour categories, which are numbers.
    BYTE_FLAG_LIST = ['byte_flag_1', 'byte_flag_2']
    # The bits of each flag byte, in order. A bit IS its position; the name is only what the tools
    # call it, and those are still being found - byte 2's first five were "unused" until they were.
    BYTE_FLAG_VALUES = {'byte_flag_1': SECTION_INFO_STAT_BYTE_FLAG_1_LIST_VALUE,
                        'byte_flag_2': SECTION_INFO_STAT_BYTE_FLAG_2_LIST_VALUE}
    # The per-monster classifications, each a number with its own list of names (camera_category.json,
    # devour_category.json) - chosen from a list, never edited bit by bit.
    CATEGORY_ORDER = ['camera_category', 'devour_category']
    CARD_OBTAIN_ORDER = ['DROP', 'MOD', 'RARE_MOD']
    MISC_ORDER = ['med_lvl', 'high_lvl', 'extra_xp', 'xp', 'mug_rate', 'drop_rate', 'ap']
    ABILITIES_HIGHNESS_ORDER = ['abilities_low', 'abilities_med', 'abilities_high']
    RESOURCE_FOLDER = "Resources"
    CHARACTER_LIST = ["Squall", "Zell", "Irvine", "Quistis", "Rinoa", "Selphie", "Seifer", "Edea", "Laguna", "Kiros", "Ward", "Angelo",
                      "Griever", "Boko"]
    COLOR_LIST = ["Darkgrey", "Grey", "Yellow", "Red", "Green", "Blue", "Purple", "White",
                  "DarkgreyBlink", "GreyBlink", "YellowBlink", "RedBlink", "GreenBlink", "BlueBlink", "PurpleBlink", "WhiteBlink"]
    LOCATION_LIST = ["Galbadia", "Esthar", "Balamb", "Dollet", "Timber", "Trabia", "Centra", "Horizon"]
    AI_CODE_NAME_LIST = ["Initialization fight", "Enemy turn", "Counter-Attack", "Death", "Before dying or taking a hit", "End"]
    # Shown as the damage taken % (900 - stored byte x 10): 100 = normal, 200 = double, 0 = none,
    # negative = absorbs. The whole byte range is offered (byte 255 .. 0), not just what vanilla
    # uses (-100 .. 400), so a modded value is never clamped.
    ELEM_DEF_MIN_VAL = -1650
    ELEM_DEF_MAX_VAL = 900
    # Shown as (stored byte - 100): 0 = neutral (byte 100), >= 100 = immune (byte >= 200, the
    # engine's cmp 0C8h), below 0 = more vulnerable than neutral (byte < 100).
    STATUS_DEF_MIN_VAL = -100
    STATUS_DEF_MAX_VAL = 155
    # The 20th byte of status_def (0x17B) is read by nothing in the game. With Cronos it is the
    # monster's Gravity resistance (GravityElement.dll): damage taken % = 200 - byte, in steps of 1,
    # shown like the elements: 100 = normal (byte 100, every vanilla file but c0m014), 0 = immune.
    GRAVITY_DEF_INDEX = 19
    GRAVITY_NAME = "Gravity"
    GRAVITY_DEF_MIN_VAL = -55
    GRAVITY_DEF_MAX_VAL = 200

    @staticmethod
    def gravity_status_def(value: int) -> int:
        """Gravity's damage taken % <-> its value in status_def (byte - 100): the same both ways."""
        return 100 - value

    STAT_MIN_VAL = 0
    STAT_MAX_VAL = 255
    AI_DATA_PATH = os.path.join("Resources", "ai_vanilla.json")
    AI_SECTION_LIST = ['Init code', 'Enemy turn', 'Counter-attack', 'Death', 'Before dying or taking a hit']
    COLOR = "#0055ff"
