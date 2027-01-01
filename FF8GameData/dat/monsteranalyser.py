import copy
import os
import re
from math import floor

from Ifrit.IfritAI.AICompiler.AIDecompiler import AIDecompiler
from ..GenericSection.ff8text import FF8Text
from ..gamedata import GameData
from . import ainotes
from .commandanalyser import CommandAnalyser
from ..monsterdata import BoneSection, GeometrySection, AnimationSection, AIData, BitWriter, EntityType, DynamicTextureSection

test = []


class GarbageFileError(IndexError):
    pass


class MonsterAnalyser:
    DAT_FILE_SECTION_LIST = ['header', 'skeleton', 'model_geometry', 'model_animation', 'unknown_section4', 'unknown_section5', 'unknown_section6', 'info_stat',
                             'battle_script', 'sound', 'unknown_section10', 'texture']
    MAX_MONSTER_TXT_IN_BATTLE = 10
    MAX_MONSTER_SIZE_TXT_IN_BATTLE = 100
    NUMBER_SECTION = len(DAT_FILE_SECTION_LIST)

    # Section count (including the header as section 0) that __analyze_header_section maps each
    # entity type onto - the inverse of that mapping, used to synthesize a blank file's header.
    NB_SECTION_BY_ENTITY = {
        EntityType.CHARACTER: 8,
        EntityType.WEAPON: 9,
        EntityType.MONSTER: 12,
        EntityType.WEAPON_NO_ANIM: 6,
        EntityType.CHARACTER_NO_WEAPON: 11,
        EntityType.MONSTER_NO_MODEL: 3,
    }

    # Which section index holds each building block, per entity type (the header, section 0, is
    # never listed: it is always recomputed on save). The names are the wiki's building-block
    # names, so the same name means the same byte format whatever the file type - only the index
    # moves (the camera is monster section 6 but character section 5). Mirrors the numbering used by
    # analyse_loaded_data / get_bytes; keep in sync.
    SECTION_INDEX_BY_ENTITY = {
        EntityType.MONSTER: {'skeleton': 1, 'geometry': 2, 'animation': 3, 'dynamic_texture': 4,
                             'anim_seq': 5, 'camera': 6, 'info_stat': 7, 'battle_script': 8,
                             'sound': 9, 'sound_bank': 10, 'texture': 11},
        EntityType.MONSTER_NO_MODEL: {'info_stat': 1, 'battle_script': 2},
        EntityType.CHARACTER: {'skeleton': 1, 'geometry': 2, 'animation': 3, 'dynamic_texture': 4,
                               'camera': 5, 'texture': 6, 'extra_animation': 7},
        EntityType.CHARACTER_NO_WEAPON: {'skeleton': 1, 'geometry': 2, 'animation': 3, 'dynamic_texture': 4,
                                         'camera': 5, 'anim_seq': 6, 'sound': 7, 'sound_bank': 8,
                                         'texture': 9, 'extra_animation': 10},
        EntityType.WEAPON: {'skeleton': 1, 'geometry': 2, 'animation': 3, 'anim_seq': 4, 'sound': 5,
                            'sound_bank': 6, 'texture': 7, 'extra_animation': 8},
        EntityType.WEAPON_NO_ANIM: {'geometry': 1, 'anim_seq': 2, 'sound': 3, 'sound_bank': 4, 'texture': 5},
    }

    def __init__(self, game_data):
        self.file_raw_data = bytearray()
        self.origin_file_name = ""
        self.origin_path = ""
        self.origin_file_checksum = ""
        self.subsection_ai_offset = {'init_code': 0, 'ennemy_turn': 0, 'counter_attack': 0, 'death': 0, 'unknown': 0}
        self.section_raw_data = [bytearray()]
        self.header_data = copy.deepcopy(AIData.SECTION_HEADER_DICT)
        self.bone_data = BoneSection()
        self.geometry_data = GeometrySection()
        self.animation_data = AnimationSection()
        self.dynamic_texture_data = DynamicTextureSection()
        self.model_animation_data = copy.deepcopy(AIData.SECTION_MODEL_ANIM_DICT)
        self.seq_animation_data = copy.deepcopy(AIData.SECTION_MODEL_SEQ_ANIM_DICT)
        self.info_stat_data = copy.deepcopy(AIData.SECTION_INFO_STAT_DICT)
        self.battle_script_data = copy.deepcopy(AIData.SECTION_BATTLE_SCRIPT_DICT)
        self.sound_data = bytes()  # Section 9
        self.sound_unknown_data = bytes()  # Section 10
        self.texture_data = copy.deepcopy(AIData.SECTION_TEXTURE_DICT)
        self._ai_command_list = []
        self.id:int = 0
        self.entity_type = EntityType.MONSTER
        # Animation memory management: the expanded animation (rotations + matrices) is ~90% of a
        # parsed file's RAM. A file loaded but not shown in 3D can drop it (free_animation) and
        # re-expand from its raw section bytes on demand (ensure_animation_expanded). Only valid
        # before any edit - edits live in the expanded objects, the raw bytes are the original.
        self._animation_section_index = None   # which section the animation came from (set on parse)
        self._animation_expanded = True
        # The battle-entrance block (character section 7, weapon 8, Edea 10), parsed on first use
        # (ensure_entrance_animation) and from then on saved from this object, like section 3.
        self.entrance_animation_data = None
        # The names of its AI variables and the comments of its AI lines (kept next to the .dat)
        self.ai_notes = ainotes.AINotes()

    def __str__(self):
        return "Name: {} \nData:{}".format(self.info_stat_data['monster_name'],
                                           [self.header_data, self.model_animation_data, self.info_stat_data, self.battle_script_data])

    @classmethod
    def create_blank(cls, game_data, file_path, entity_type):
        """Build an openable, editable analyser for an empty placeholder .dat (e.g. Squall's
        unused weapon slot d0w007.dat, 0 bytes) that has no real data to parse.

        Every model section is left at its __init__ default (empty skeleton/geometry/animation/
        sequence...), so the editor opens with all the tabs its entity type normally shows but
        nothing to display - an empty 3D view, an empty sequence list, etc. A valid header is
        synthesized (correct nb_section field + a zeroed section-position table) so the file
        round-trips: write_data_to_file fills the position/size slots from the actual section
        byte lengths, and re-loading the saved file classifies it back to `entity_type`."""
        self = cls(game_data)
        self.entity_type = entity_type
        self.origin_file_name = os.path.basename(file_path)
        self.origin_path = file_path
        id_match = re.search(r'\d{3}', self.origin_file_name)
        self.id = int(id_match.group()) if id_match else 0
        nb_section = cls.NB_SECTION_BY_ENTITY[entity_type]
        self.header_data['nb_section'] = nb_section
        # Header layout: nb_section field (4) + one 4-byte position slot per section + file_size
        # field (4). Only the nb_section field must be correct now (it drives classification on
        # reload); write_data_to_file rewrites the rest from the real section sizes.
        header_size = 4 + nb_section * 4 + 4
        header = bytearray(header_size)
        header[0:4] = (nb_section - 1).to_bytes(4, 'little')
        self.section_raw_data = [header] + [bytearray() for _ in range(nb_section - 1)]
        self.header_data['section_pos'] = [0] * (nb_section + 1)
        # Nothing was ever freed - the (empty) animation is already fully expanded.
        self._animation_section_index = None
        self._animation_expanded = True
        return self

    def load_file_data(self, file:str, game_data:GameData):
        self.subsection_ai_offset = {'init_code': 0, 'ennemy_turn': 0, 'counter_attack': 0, 'death': 0, 'unknown': 0}
        self.bone_data = BoneSection()
        self.geometry_data = GeometrySection()
        self.animation_data = AnimationSection()
        self.header_data = copy.deepcopy(AIData.SECTION_HEADER_DICT)
        self.model_animation_data = copy.deepcopy(AIData.SECTION_MODEL_ANIM_DICT)
        self.info_stat_data = copy.deepcopy(AIData.SECTION_INFO_STAT_DICT)
        self.battle_script_data = copy.deepcopy(AIData.SECTION_BATTLE_SCRIPT_DICT)
        self.texture_data = copy.deepcopy(AIData.SECTION_TEXTURE_DICT)
        self.entrance_animation_data = None
        self.file_raw_data = bytearray()
        with open(file, "rb") as f:
            self.file_raw_data.extend(f.read())  # one read: byte by byte took seconds on the exe
        self.__analyze_header_section()
        self.section_raw_data = [bytearray()] * self.header_data['nb_section']
        self.origin_file_name = os.path.basename(file)
        self.origin_path = file
        id_match = re.search(r'\d{3}', self.origin_file_name)
        self.id = int(id_match.group()) if id_match else 0
        # self.origin_file_checksum = get_checksum(file, algorithm='SHA256')

    def analyse_loaded_data(self, game_data: GameData, decompiler: AIDecompiler=None):
        try:
            for i in range(0, self.header_data['nb_section'] - 1):
                self.section_raw_data[i] = self.file_raw_data[self.header_data['section_pos'][i]: self.header_data['section_pos'][i + 1]]

            # The last section always runs to the physical end of the file. header_data['file_size']
            # is NOT a reliable end boundary here: it's read from a fixed offset right after the
            # section-position table on the assumption that a real trailing size field lives there,
            # but for at least WEAPON_NO_ANIM (reduced weapon, 5 real sections) that offset actually
            # falls inside section 1's own payload, so the "size" is just whatever those bytes
            # happen to decode to as a little-endian uint32 - e.g. 1 for d1w008.dat, which slices
            # to an empty last section instead of its real 4652 bytes. For other entity types this
            # garbage value happened to exceed the real file size, so Python's slice clamping masked
            # the same bug (seq[start:huge_number] silently clamps to len(seq)) - it was never a
            # real size field, just coincidentally harmless there. len(self.file_raw_data) is the
            # one boundary that is always correct, for every entity type.
            self.section_raw_data[self.header_data['nb_section'] - 1] = self.file_raw_data[
                                                             self.header_data['section_pos'][self.header_data['nb_section'] - 1]:len(self.file_raw_data)]
            if self.entity_type == EntityType.WEAPON_NO_ANIM:
                self.__analyze_geometry_section(1)
                self.__analyze_sequence_animation(2)
            elif self.entity_type == EntityType.WEAPON:
                self.__analyze_bone_section(1)
                self.__analyze_geometry_section(2)
                self.__analyze_animation_section(3)
                self.__analyze_sequence_animation(4)
            elif self.entity_type == EntityType.CHARACTER:
                self.__analyze_bone_section(1)
                self.__analyze_geometry_section(2)
                self.__analyze_animation_section(3)
            elif self.entity_type == EntityType.CHARACTER_NO_WEAPON:
                self.__analyze_bone_section(1)
                self.__analyze_geometry_section(2)
                self.__analyze_animation_section(3)
                # Section 4: dynamic texture, section 5: camera sequence (both kept raw,
                # as for a character), section 6: the animation sequences a weapon would
                # normally carry.
                self.__analyze_sequence_animation(6)
            elif self.entity_type == EntityType.MONSTER:
                self.__analyze_bone_section(1)
                self.__analyze_geometry_section(2)
                self.__analyze_animation_section(3)
                self.__analyze_section_texture_anim(4)
                self.__analyze_sequence_animation(5)
                self.__analyze_info_stat(game_data, 7)
                self.analyze_battle_script_section(game_data, decompiler, 8)
                self._analyze_texture_section(11)
            elif self.entity_type == EntityType.MONSTER_NO_MODEL:
                # No skeleton/geometry/animation/dynamic-texture/camera/seq_anim/sound/texture
                # sections at all - just info_stat then AI, the same formats and byte sizes as
                # a normal monster's sections 7 and 8.
                self.__analyze_info_stat(game_data, 1)
                self.analyze_battle_script_section(game_data, decompiler, 2)
            else:
                print(f"Unexpected entity type: {self.entity_type}")
            for section_number in self._character_texture_sections():
                self.reanalyze_section(section_number, game_data, decompiler)
        except IndexError as e:
            print(f"Garbage file {self.origin_file_name}")
            raise GarbageFileError

    def restore_sections_from_snapshot(self, snapshot: bytes, section_numbers, game_data: GameData,
                                       decompiler: AIDecompiler = None):
        """Restore the given .dat sections to the state encoded in `snapshot` (a whole .dat byte
        stream), re-deriving ONLY those sections' parsed form. Used by undo/redo instead of a full
        re-parse: the animation section alone costs ~0.5 s to parse, so we skip it (and the AI
        decompile, geometry...) unless that section is actually one of the ones that changed.

        The header (file_raw_data + section_pos) is refreshed from the snapshot and EVERY section's
        raw bytes are re-sliced (both cheap) - this is required because the per-section analysers
        read counts/offsets from file_raw_data via the header table, not from section_raw_data. Only
        the listed sections are then re-analysed (the expensive step). Sections kept raw (camera,
        sound) and the header need no analysis - refreshing their raw bytes is enough."""
        self.file_raw_data = bytearray(snapshot)
        self.__analyze_header_section()          # refresh nb_section / section_pos / entity_type
        nb = self.header_data['nb_section']
        pos = self.header_data['section_pos']
        self.section_raw_data = [bytearray() for _ in range(nb)]
        for i in range(nb - 1):
            self.section_raw_data[i] = self.file_raw_data[pos[i]:pos[i + 1]]
        self.section_raw_data[nb - 1] = self.file_raw_data[pos[nb - 1]:len(self.file_raw_data)]
        for i in sorted(section_numbers):
            if 0 <= i < nb:
                self.reanalyze_section(i, game_data, decompiler)

    def reanalyze_section(self, section_number: int, game_data: GameData, decompiler: AIDecompiler = None):
        """Re-derive the parsed data of ONE section from its (already-updated) raw bytes in
        section_raw_data - the whole-file analyse_loaded_data dispatch, restricted to a single
        section. Used by undo/redo to rebuild only the section a step changed instead of re-parsing
        the entire file (the animation section alone costs ~0.5 s). Sections kept raw (camera, sound)
        and the header need no parsed form, so they are a no-op here - updating section_raw_data is
        enough and their widgets read it directly. Mirrors analyse_loaded_data exactly; keep in sync."""
        et = self.entity_type
        n = section_number
        if self.entrance_animation_data is not None and n == self.entrance_section_index():
            # Re-parsed IN PLACE: the Entrance tab's view holds this very object.
            self.entrance_animation_data.analyze(bytes(self.section_raw_data[n]), self.bone_data)
            self.entrance_animation_data.matrices_built = True
            return
        layout = self.SECTION_INDEX_BY_ENTITY.get(et, {})
        if n in self._character_texture_sections():
            if n == layout.get('texture'):
                self._analyze_texture_section(n)
            else:
                self.__analyze_section_texture_anim(n)
            return
        if et == EntityType.MONSTER:
            if   n == 1:  self.__analyze_bone_section(1)
            elif n == 2:  self.__analyze_geometry_section(2)
            elif n == 3:  self.__analyze_animation_section(3)
            elif n == 4:  self.__analyze_section_texture_anim(4)
            elif n == 5:  self.__analyze_sequence_animation(5)
            elif n == 7:  self.__analyze_info_stat(game_data, 7)
            elif n == 8:  self.analyze_battle_script_section(game_data, decompiler, 8)
            elif n == 11: self._analyze_texture_section(11)
        elif et == EntityType.WEAPON:
            if   n == 1:  self.__analyze_bone_section(1)
            elif n == 2:  self.__analyze_geometry_section(2)
            elif n == 3:  self.__analyze_animation_section(3)
            elif n == 4:  self.__analyze_sequence_animation(4)
        elif et == EntityType.CHARACTER:
            if   n == 1:  self.__analyze_bone_section(1)
            elif n == 2:  self.__analyze_geometry_section(2)
            elif n == 3:  self.__analyze_animation_section(3)
        elif et == EntityType.CHARACTER_NO_WEAPON:
            if   n == 1:  self.__analyze_bone_section(1)
            elif n == 2:  self.__analyze_geometry_section(2)
            elif n == 3:  self.__analyze_animation_section(3)
            elif n == 6:  self.__analyze_sequence_animation(6)
        elif et == EntityType.WEAPON_NO_ANIM:
            if   n == 1:  self.__analyze_geometry_section(1)
            elif n == 2:  self.__analyze_sequence_animation(2)
        elif et == EntityType.MONSTER_NO_MODEL:
            if   n == 1:  self.__analyze_info_stat(game_data, 1)
            elif n == 2:  self.analyze_battle_script_section(game_data, decompiler, 2)

    def prepare_seq_animation(self, raw_data_to_write:bytearray, section_position:int=5):
        # raw_data_to_write.extend(self.section_raw_data[section_position])
        self.section_raw_data[section_position] = bytearray()
        nb_seq = len(self.seq_animation_data['seq_animation_data'])
        ## Now compute offset
        offset_list = []
        current_offset = AIData.SECTION_MODEL_SEQ_ANIM_NB_SEQ['size'] + nb_seq * AIData.SECTION_MODEL_SEQ_ANIM_OFFSET['size']
        for index, seq in enumerate(self.seq_animation_data['seq_animation_data']):
            if len(seq['data']) == 0:
                self.seq_animation_data['seq_animation_data'][index]['offset'] = 0
            else:
                self.seq_animation_data['seq_animation_data'][index]['offset'] = current_offset
            current_offset += len(seq['data'])

        current_id = 0
        while current_id < nb_seq:
            for index, seq in enumerate(self.seq_animation_data['seq_animation_data']):
                if seq["id"]!= current_id + 1:
                    continue
                offset_list.append(seq['offset'])
                current_id += 1
        ## Now construction the raw data:
        self.section_raw_data[section_position].extend(
            int.to_bytes(nb_seq, byteorder=AIData.SECTION_MODEL_SEQ_ANIM_NB_SEQ['byteorder'], length=AIData.SECTION_MODEL_SEQ_ANIM_NB_SEQ['size']))
        for offset in offset_list:
            self.section_raw_data[section_position].extend(
                int.to_bytes(offset, byteorder=AIData.SECTION_MODEL_SEQ_ANIM_OFFSET['byteorder'], length=AIData.SECTION_MODEL_SEQ_ANIM_OFFSET['size']))
        for seq in self.seq_animation_data['seq_animation_data']:
            self.section_raw_data[section_position].extend(seq['data'])
        # Every vanilla .dat keeps all section positions 4-byte aligned; an unpadded
        # sequence section shifts every following section and crashes the game in battle.
        while len(self.section_raw_data[section_position]) % 4 != 0:
            self.section_raw_data[section_position].extend([0x00])
        raw_data_to_write.extend(self.section_raw_data[section_position])

    def prepare_info(self, raw_data_to_write: bytearray, section_position:int, game_data:GameData):
        self.section_raw_data[section_position] = bytearray()
        for param_name, value in self.info_stat_data.items():
            property_elem = [x for ind, x in enumerate(AIData.SECTION_INFO_STAT_LIST_DATA) if x['name'] == param_name][0]
            if param_name in ([x['name'] for x in game_data.stat_data_json['stat']] + ['card', 'devour']):  # List of 1 byte value
                value_to_set = bytes(value)
            elif param_name in ['med_lvl', 'high_lvl', 'extra_xp', 'xp', 'ap', 'nb_animation', 'padding'] + AIData.CATEGORY_ORDER:
                value_to_set = value.to_bytes(length=property_elem['size'], byteorder=property_elem['byteorder'])
            elif param_name in ['low_lvl_mag', 'med_lvl_mag', 'high_lvl_mag', 'low_lvl_mug', 'med_lvl_mug', 'high_lvl_mug', 'low_lvl_drop',
                                'med_lvl_drop',
                                'high_lvl_drop']:  # Case with 4 values linked to 4 IDs
                value_to_set = []
                for el2 in value:
                    value_to_set.append(el2['ID'])
                    value_to_set.append(el2['value'])
                value_to_set = bytes(value_to_set)
            elif param_name in ['mug_rate', 'drop_rate']:  # Case with %
                value_to_set = round((value * 255 / 100)).to_bytes()
            elif param_name in ['elem_def']:  # Case with elem
                value_to_set = []
                for i in range(len(value)):
                    value_to_set.append(floor((900 - value[i]) / 10))
                value_to_set = bytes(value_to_set)
            elif param_name in ['status_def']:  # Case with elem
                value_to_set = []
                for i in range(len(value)):
                    value_to_set.append(value[i] + 100)
                value_to_set = bytes(value_to_set)
            elif param_name in AIData.ABILITIES_HIGHNESS_ORDER:
                value_to_set = bytearray()
                for el2 in value:
                    value_to_set.extend(el2['type'].to_bytes())
                    value_to_set.extend(el2['animation'].to_bytes())
                    value_to_set.extend(el2['id'].to_bytes(2, property_elem['byteorder']))
                value_to_set = bytes(value_to_set)
            elif param_name in AIData.BYTE_FLAG_LIST:
                byte = 0
                for i, bit in enumerate(value.values()):
                    byte |= (bit << i)
                value_to_set = bytes([byte])
            elif param_name in ['monster_name']:
                value.fill(24)
                value_to_set = value.get_data_hex()
            elif param_name in ['renzokuken']:
                value_to_set = bytearray()
                for i in range(len(value)):
                    value_to_set.extend(value[i].to_bytes(2, AIData.SECTION_INFO_STAT_RENZOKUKEN['byteorder']))
            else:  # Data that we don't modify in the excel
                print("Data not taken into account !")
                continue
            if value_to_set:
                self.section_raw_data[section_position].extend(value_to_set)
                # self.file_raw_data[self.header_data['section_pos'][section_position] + property_elem['offset']:
                #                    self.header_data['section_pos'][section_position] + property_elem['offset'] + property_elem['size']] = value_to_set

        raw_data_to_write.extend(self.section_raw_data[section_position])

    def prepare_ai(self, raw_data_to_write: bytearray, section_position : int=8):
        # Now creating the section 8
        # 3 subsection in section 8: The offset subsection (header), the AI and the texts
        self.section_raw_data[section_position] = bytearray()
        # First computing raw section (offset will be computed after)
        raw_ai_section = bytearray()
        raw_ai_offset = bytearray()
        raw_ai_subsection = []

        # first computing ai subsection
        for index, section in enumerate(self.battle_script_data['ai_data']):
            if section:  # Ignoring the last section that is empty
                raw_ai_subsection.append(bytearray())
                for command in section['command']:
                    raw_ai_subsection[-1].append(command.get_id())
                    raw_ai_subsection[-1].extend(command.get_op_code())

        # The offset need to take into account the different offset themselves !
        offset_value_current_ai_section = 0
        for offset in AIData.SECTION_BATTLE_SCRIPT_AI_OFFSET_LIST_DATA:
            offset_value_current_ai_section += offset['size']

        # Now computing AI offset and ai section
        for index, subsection in enumerate(raw_ai_subsection):
            raw_ai_offset.extend(
                self.__get_byte_from_int_from_game_data(offset_value_current_ai_section, AIData.SECTION_BATTLE_SCRIPT_AI_OFFSET_LIST_DATA[index]))
            offset_value_current_ai_section += len(subsection)
            raw_ai_section.extend(subsection)

        # Now analysing the text part. offset_value_current_ai_section point then to the end of AI sub-section, so the start of text offset
        raw_text_section = bytearray()
        raw_text_offset = bytearray()
        current_offset = 0
        for battle_text in self.battle_script_data['battle_text']:
            raw_text_offset.extend(current_offset.to_bytes(length=2, byteorder="little"))
            current_offset += len(battle_text)
        while len(raw_text_offset) % 4 != 0:  # For rainbow bug
            raw_text_offset.extend([0x00])
        for battle_text in self.battle_script_data['battle_text']:
            raw_text_section.extend(battle_text.get_data_hex())
        while len(raw_text_section) % 4 != 0:
            raw_text_section.extend([0x00])

        # Now computing offset
        # Number of subsection doesn't change, neither the offset to AI-sub-section
        self.section_raw_data[section_position].extend(int(3).to_bytes(AIData.SECTION_BATTLE_SCRIPT_HEADER_NB_SUB['size'], AIData.SECTION_BATTLE_SCRIPT_HEADER_NB_SUB['byteorder']))
        self.section_raw_data[section_position].extend(int(16).to_bytes(AIData.SECTION_BATTLE_SCRIPT_HEADER_NB_SUB['size'], AIData.SECTION_BATTLE_SCRIPT_HEADER_NB_SUB['byteorder']))

        # self.__add_section_raw_data_from_game_data(8, AIData.SECTION_BATTLE_SCRIPT_HEADER_NB_SUB)
        # self.__add_section_raw_data_from_game_data(8, AIData.SECTION_BATTLE_SCRIPT_HEADER_OFFSET_AI_SUB)

        # Now adding others offset
        current_offset_section_compute = 0
        for offset_sect in AIData.SECTION_BATTLE_SCRIPT_BATTLE_SCRIPT_HEADER_LIST_DATA:
            current_offset_section_compute += offset_sect['size']
        current_offset_section_compute += len(raw_ai_offset)
        current_offset_section_compute += len(raw_ai_section)
        self.section_raw_data[section_position].extend(
            current_offset_section_compute.to_bytes(AIData.SECTION_BATTLE_SCRIPT_HEADER_OFFSET_TEXT_OFFSET_SUB['size'],
                                                    AIData.SECTION_BATTLE_SCRIPT_HEADER_OFFSET_TEXT_OFFSET_SUB['byteorder']))
        current_offset_section_compute += len(raw_text_offset)
        self.section_raw_data[section_position].extend(
            current_offset_section_compute.to_bytes(AIData.SECTION_BATTLE_SCRIPT_HEADER_OFFSET_TEXT_SUB['size'],
                                                    AIData.SECTION_BATTLE_SCRIPT_HEADER_OFFSET_TEXT_SUB['byteorder']))

        current_offset_section_compute += len(raw_text_section)
        # Now adding the data
        self.section_raw_data[section_position].extend(raw_ai_offset)
        self.section_raw_data[section_position].extend(raw_ai_section)
        self.section_raw_data[section_position].extend(raw_text_offset)
        self.section_raw_data[section_position].extend(raw_text_section)

        # And now we can add section 8 !
        raw_data_to_write.extend(self.section_raw_data[section_position])

    def prepare_texture(self, raw_data_to_write: bytearray, section_position: int = 11):
        self.section_raw_data[section_position] = bytearray()
        nb_texture = len(self.texture_data['texture_data'])
        ## Now compute offset
        tim_offset = []
        current_offset = AIData.SECTION_TEXTURE_NB['size'] + nb_texture * AIData.SECTION_TEXTURE_OFFSET['size'] + AIData.SECTION_TEXTURE_END_OF_FILE['size']
        for index in range(len(self.texture_data['texture_data'])):
            tim_offset.append(current_offset)
            current_offset += len(self.texture_data['texture_data'][index]['data'])
        eof_texture = current_offset
        ## Now construction the raw data:
        self.section_raw_data[section_position].extend(
            int.to_bytes(nb_texture, byteorder=AIData.SECTION_TEXTURE_NB['byteorder'], length=AIData.SECTION_TEXTURE_NB['size']))
        for offset in tim_offset:
            self.section_raw_data[section_position].extend(
                int.to_bytes(offset, byteorder=AIData.SECTION_TEXTURE_OFFSET['byteorder'], length=AIData.SECTION_TEXTURE_OFFSET['size']))
        self.section_raw_data[section_position].extend(
            int.to_bytes(eof_texture, byteorder=AIData.SECTION_TEXTURE_END_OF_FILE['byteorder'], length=AIData.SECTION_TEXTURE_END_OF_FILE['size']))
        for tex in self.texture_data['texture_data']:
            self.section_raw_data[section_position].extend(tex['data'])

        raw_data_to_write.extend(self.section_raw_data[section_position])

    def _character_texture_sections(self):
        """The texture section and the eye-blink dynamic texture of a character / weapon file
        (same formats as monster sections 11 and 4), parsed and saved like a monster's: character
        6 + 4, Edea 9 + 4, weapon 7, reduced weapon 5. A monster's own code paths handle its own."""
        if self.entity_type in (EntityType.MONSTER, EntityType.MONSTER_NO_MODEL):
            return []
        layout = self.SECTION_INDEX_BY_ENTITY.get(self.entity_type, {})
        return [layout[name] for name in ('dynamic_texture', 'texture')
                if name in layout and layout[name] < len(self.section_raw_data)]

    def _store_character_texture_sections(self):
        """Re-encode a character / weapon file's texture and eye-blink sections from the parsed
        data into their raw sections, which the per-type writer copies. Byte-exact unedited (both
        round-trip every vanilla file); an empty section is left as it is."""
        layout = self.SECTION_INDEX_BY_ENTITY.get(self.entity_type, {})
        for n in self._character_texture_sections():
            if n == layout.get('texture'):
                if self.texture_data.get('texture_data'):
                    self.prepare_texture(bytearray(), n)
            elif self.section_raw_data[n] or self.dynamic_texture_data.dynamic_texture_data:
                self.section_raw_data[n] = bytearray(self.dynamic_texture_data.to_binary())

    def entrance_section_index(self):
        """Section of the battle-entrance block (character 7, weapon 8, Edea 10), or None."""
        from .entranceanimation import get_entrance_section_index
        return get_entrance_section_index(self)

    def ensure_entrance_animation(self):
        """The battle-entrance block as an AnimationSection (parsed once, then edited in place and
        saved from it), or None when the file has none."""
        if self.entrance_animation_data is None:
            from .entranceanimation import parse_entrance_animation
            self.entrance_animation_data = parse_entrance_animation(self)
        return self.entrance_animation_data

    def _store_entrance_animation(self):
        """Re-encode the entrance block into its raw section once it has been parsed (the
        re-encoding of an unedited block is byte-exact, so a file only viewed saves unchanged)."""
        if self.entrance_animation_data is None:
            return
        index = self.entrance_section_index()
        if index is not None:
            self.section_raw_data[index] = bytearray(self.entrance_animation_data.to_binary())

    def get_bytes(self, game_data: GameData) -> bytearray:
        """Serialize the whole enemy to its .dat byte stream - exactly what gets written to disk.

        Split out of write_data_to_file so callers that need the bytes WITHOUT touching disk (undo
        snapshots) reuse the one true save encoding. Has the same side effects a save does: it
        re-expands the animation if it was freed and refreshes some section_raw_data entries from
        the live model, leaving the enemy self-consistent."""
        # Saving re-encodes the animation from the expanded objects (animation_data.to_binary),
        # so a file whose animation was freed to save RAM must be re-expanded first. No-op unless
        # it was freed.
        self.ensure_animation_expanded()
        self._store_entrance_animation()
        self._store_character_texture_sections()
        raw_data_to_write = bytearray()

        # Section 0: Header (fix size, will be modified later) - the only part truly common
        # to every entity type.
        section_position = 0
        raw_data_to_write.extend(self.section_raw_data[section_position])

        if self.entity_type == EntityType.WEAPON_NO_ANIM:
            # Reduced weapon (Zell/Kiros unarmed, 5 real sections): section 1 is geometry, not
            # skeleton, and there is no separate animation section at all - the shared
            # skeleton/geometry/animation preamble below (and its section 1/2/3 numbering)
            # does not apply to this layout, so it gets its own complete branch instead of
            # falling into the shared preamble + per-type elif chain.
            # Section 1: Geometry (untouched for the moment, like every other entity type)
            section_position = 1
            raw_data_to_write.extend(self.section_raw_data[section_position])
            # Section 2: Seq anim
            section_position = 2
            self.prepare_seq_animation(raw_data_to_write, section_position)
            # Section 3: Sounds, 4: Sound sample bank, 5: Textures (unchanged atm)
            for section_position in (3, 4, 5):
                raw_data_to_write.extend(self.section_raw_data[section_position])
        elif self.entity_type == EntityType.MONSTER_NO_MODEL:
            # No-model monster (c0m127.dat / Ultimecia-Apocalypse): no skeleton/geometry/
            # animation at all - the shared preamble below does not apply. Just info_stat
            # then AI, same layout monster section 7/8 use.
            section_position = 1
            self.prepare_info(raw_data_to_write, section_position, game_data)
            section_position = 2
            self.prepare_ai(raw_data_to_write, section_position)
        else:
            # Section 1: Skeleton/Bones
            section_position = 1
            bone_data = self.bone_data.to_binary()
            raw_data_to_write.extend(bone_data)
            self.section_raw_data[section_position] = bone_data
            # Section 2: Geometry (untouched for the moment)
            section_position = 2
            raw_data_to_write.extend(self.section_raw_data[section_position])
            # Section 3: Animation
            section_position = 3
            animation_data = self.animation_data.to_binary()
            raw_data_to_write.extend(animation_data)
            self.section_raw_data[section_position] = animation_data
            #raw_data_to_write.extend(self.section_raw_data[section_position])

            # Now changing depending on which file is loaded
            if self.entity_type == EntityType.CHARACTER:
                ## Section 4 unknown
                section_position = 4
                raw_data_to_write.extend(self.section_raw_data[section_position])
                ## Section 5 unknown
                section_position = 5
                raw_data_to_write.extend(self.section_raw_data[section_position])
                ## Section 6 unknown
                section_position = 6
                raw_data_to_write.extend(self.section_raw_data[section_position])
                ## Section 7 unknown
                section_position = 7
                raw_data_to_write.extend(self.section_raw_data[section_position])
            elif self.entity_type == EntityType.CHARACTER_NO_WEAPON:
                ## Section 4: Dynamic texture, Section 5: Camera sequence (unchanged atm)
                for section_position in (4, 5):
                    raw_data_to_write.extend(self.section_raw_data[section_position])
                ## Section 6: Seq anim
                section_position = 6
                self.prepare_seq_animation(raw_data_to_write, section_position)
                ## Section 7: Sounds, 8: Sound bank, 9: Textures, 10: Extra animation
                ## (unchanged atm)
                for section_position in (7, 8, 9, 10):
                    raw_data_to_write.extend(self.section_raw_data[section_position])
            elif self.entity_type == EntityType.WEAPON:
                ## Section 4 : Seq anim
                section_position = 4
                self.prepare_seq_animation(raw_data_to_write, section_position)
                ## Section 5 unknown
                section_position = 5
                raw_data_to_write.extend(self.section_raw_data[section_position])
                ## Section 6 unknown
                section_position = 6
                raw_data_to_write.extend(self.section_raw_data[section_position])
                ## Section 7 unknown
                section_position = 7
                raw_data_to_write.extend(self.section_raw_data[section_position])
                ## Section 8 unknown
                section_position = 8
                raw_data_to_write.extend(self.section_raw_data[section_position])
            elif self.entity_type == EntityType.MONSTER:
                # Section 4:Texture animation (unchanged atm)
                section_position = 4
                #raw_data_to_write.extend(self.section_raw_data[section_position])
                dynamic_texture = self.dynamic_texture_data.to_binary()
                raw_data_to_write.extend(dynamic_texture)
                self.section_raw_data[section_position] = dynamic_texture
                # Section 5: Seq anim
                section_position = 5
                self.prepare_seq_animation(raw_data_to_write, section_position)
                # Section 6: Camera sequence (unchanged atm)
                section_position = 6
                raw_data_to_write.extend(self.section_raw_data[section_position])
                # Section 7: Monster info
                section_position = 7
                self.prepare_info(raw_data_to_write, section_position, game_data)
                # Section 8: AI
                section_position = 8
                self.prepare_ai(raw_data_to_write, section_position)
                # Section 9: Sound (unchanged atm)
                section_position = 9
                raw_data_to_write.extend(self.section_raw_data[section_position])
                # Section 10: Sound/Unk (unchanged atm)
                section_position = 10
                raw_data_to_write.extend(self.section_raw_data[section_position])
                # Section 11: Texture
                section_position = 11
                self.prepare_texture(raw_data_to_write, section_position)

        self.__update_header_section_positions()
        raw_data_to_write[0:len(self.section_raw_data[0])] = self.section_raw_data[0]
        return raw_data_to_write

    def __update_header_section_positions(self):
        """Rewrite the header (section 0) position table and file size from the current byte
        length of every section in section_raw_data."""
        header_pos_data = AIData.SECTION_HEADER_SECTION_POSITION
        file_size = 0
        for i in range(0, self.header_data['nb_section']):
            start = header_pos_data['offset'] + i * header_pos_data['size']
            end = start + header_pos_data['size']
            file_size += len(self.section_raw_data[i])
            self.section_raw_data[0][start:end] = self.__get_byte_from_int_from_game_data(file_size, header_pos_data)

        header_file_data = AIData.SECTION_HEADER_FILE_SIZE
        self.section_raw_data[0][self.header_data['nb_section']*header_file_data['size'] :self.header_data['nb_section']*header_file_data['size']+ header_file_data['size']] = file_size.to_bytes(
            header_pos_data['size'], header_file_data['byteorder'])

    def replace_sections_bytes(self, new_section_bytes: dict, game_data: GameData, decompiler: AIDecompiler = None):
        """Replace whole sections by new byte streams, e.g. {6: camera_bytes, 11: texture_bytes},
        and re-derive only those sections' parsed form.

        Every other section keeps its current state, edits included: the file is first serialised
        (get_bytes, so each section_raw_data entry reflects the live model), the given sections are
        swapped in, the header is rebuilt from the new sizes, and the result goes through the same
        partial reload undo/redo uses (restore_sections_from_snapshot)."""
        self.get_bytes(game_data)
        for section_index, section_bytes in new_section_bytes.items():
            self.section_raw_data[section_index] = bytearray(section_bytes)
        self.__update_header_section_positions()
        file_bytes = bytearray()
        for section_bytes in self.section_raw_data:
            file_bytes.extend(section_bytes)
        self.restore_sections_from_snapshot(bytes(file_bytes), list(new_section_bytes.keys()), game_data, decompiler)

    def write_data_to_file(self, game_data: GameData, dat_path):
        """Serialize (get_bytes) and write the enemy to `dat_path`. The bytes are built before the
        file is opened: a model that fails to serialize leaves the file as it was."""
        data = self.get_bytes(game_data)
        with open(dat_path, "wb") as f:
            f.write(data)

    def __get_raw_data_from_game_data(self, sect_nb: int, sect_data: dict):
        sect_offset = self.header_data['section_pos'][sect_nb]
        sub_start = sect_offset + sect_data['offset']
        sub_end = sub_start + sect_data['size']
        return self.file_raw_data[sub_start:sub_end]

    def __get_byte_from_int_from_game_data(self, int_value, sect_data):
        return int_value.to_bytes(sect_data['size'], sect_data['byteorder'])

    def __add_section_raw_data_from_game_data(self, sect_nb: int, sect_data: dict, data=bytearray()):
        """If no data given, it uses the file_raw_data"""
        if len(data) == 0:
            data = self.__get_raw_data_from_game_data(sect_nb, sect_data)
        self.section_raw_data[sect_nb].extend(data)

    def __get_int_value_from_info(self, data_info, section_number=0, offset=0, signed=False):
        return int.from_bytes(self.__get_raw_value_from_info(data_info, section_number, offset), byteorder=data_info['byteorder'], signed=signed)

    def __get_raw_value_from_info(self, data_info, section_number=0, offset=0):
        if section_number == 0:
            section_offset = 0
        else:
            if section_number >= len(self.header_data['section_pos']):
                return bytearray(b'')
            section_offset = self.header_data['section_pos'][section_number]
        return self.file_raw_data[section_offset + data_info['offset'] + offset:section_offset + data_info['offset'] + data_info['size']+ offset]

    def __analyze_header_section(self):
        self.header_data['nb_section'] = self.__get_int_value_from_info(AIData.SECTION_HEADER_NB_SECTION) + 1
        sect_position = [0]  # Adding to the list the header as a section 0
        if self.header_data['nb_section'] == 8:
            self.entity_type = EntityType.CHARACTER
        elif self.header_data['nb_section'] == 9:
            self.entity_type = EntityType.WEAPON
        elif self.header_data['nb_section'] == 12:
            self.entity_type = EntityType.MONSTER
        elif self.header_data['nb_section'] == 6:
            self.entity_type = EntityType.WEAPON_NO_ANIM
        elif self.header_data['nb_section'] == 11:
            # Edea (d7c016) has no weapon file, so her body carries what a weapon usually
            # holds for the pair. Same sections as a character, plus the animation
            # sequences, the sounds and the sound bank inserted before the textures.
            self.entity_type = EntityType.CHARACTER_NO_WEAPON
        elif self.header_data['nb_section'] == 3:
            # No-model monster (only known case: c0m127.dat, Ultimecia/Apocalypse trigger).
            # See EntityType.MONSTER_NO_MODEL for how this was identified.
            self.entity_type = EntityType.MONSTER_NO_MODEL
        else:
            print(f"Unexpected nb section: {self.header_data['nb_section']}")
            self.entity_type = EntityType.MONSTER

        for i in range(self.header_data['nb_section']):
            sect_position.append(
                int.from_bytes(self.file_raw_data[
                               AIData.SECTION_HEADER_SECTION_POSITION['offset'] + i * AIData.SECTION_HEADER_SECTION_POSITION['size']:
                               AIData.SECTION_HEADER_SECTION_POSITION['offset'] +
                               AIData.SECTION_HEADER_SECTION_POSITION['size'] * (i + 1)],
                               AIData.SECTION_HEADER_SECTION_POSITION['byteorder']))
        self.header_data['section_pos'] = sect_position
        file_size_section_offset = 4 + self.header_data['nb_section'] * 4
        self.header_data['file_size'] = int.from_bytes(
            self.file_raw_data[file_size_section_offset:file_size_section_offset + AIData.SECTION_HEADER_FILE_SIZE['size']],
            AIData.SECTION_HEADER_FILE_SIZE['byteorder'])

    def __analyze_bone_section(self, section_number:int=1):
        if self.section_raw_data[section_number]:
            self.bone_data.analyze(self.section_raw_data[section_number])
            #print(self.bone_data)



    def __analyze_geometry_section(self, section_number:int=2):
        #print("__analyze_geometry_section")
        if self.section_raw_data[section_number]:
            self.geometry_data.analyze(self.section_raw_data[section_number])

    def __analyze_animation_section(self, section_number = 3):
        #print("__analyze_animation_section")
        self._animation_section_index = section_number   # remembered for re-expansion after a free
        if self.section_raw_data[section_number]:
            self.animation_data.analyze(self.section_raw_data[section_number], self.bone_data)
            #print(self.animation_data)

    def free_animation(self):
        """Drop the expanded animation to keep a loaded-but-not-viewed file lean (~0.5 MB vs
        ~30 MB). Re-expanded on demand from the raw section bytes. MUST NOT be called on a file
        whose animation has unsaved edits (edits live in the expanded objects; the raw bytes are
        the original) - only right after parsing, before any editing."""
        if self._animation_section_index is None:
            return
        if self.animation_data and self.animation_data.animations:
            self.animation_data.free_animations()
            self._animation_expanded = False

    def ensure_animation_expanded(self):
        """Re-expand the animation from its raw section bytes if it was freed. No-op otherwise.
        Re-expansion is byte-identical to the original parse (analyze -> to_binary round-trips),
        and rebuilds the derived matrices too, so it also satisfies the matrices."""
        if self._animation_expanded:
            return
        idx = self._animation_section_index
        if idx is not None and idx < len(self.section_raw_data) and self.section_raw_data[idx]:
            self.animation_data.analyze(self.section_raw_data[idx], self.bone_data)
            self.animation_data.matrices_built = True   # analyze()'s add_frame builds them
        self._animation_expanded = True

        #self.test_full_animation_section_roundtrip(game_data)

    def test_full_animation_section_roundtrip(self, game_data: GameData):
        """Test with detailed BitWriter operation logging"""

        print("\n=== Full Animation Section Round-Trip Test ===")

        SECTION_NUMBER = 3
        original_section = self.section_raw_data[SECTION_NUMBER]
        rebuilt_section = self.animation_data.to_binary()

        print(f"Original section size: {len(original_section)} bytes")
        print(f"Rebuilt section size:  {len(rebuilt_section)} bytes\n")

        nb_animations = int.from_bytes(original_section[0:4], 'little')
        header_size = 4 + nb_animations * 4
        offsets = [int.from_bytes(original_section[4 + i * 4:8 + i * 4], 'little')
                   for i in range(nb_animations)]

        print(f"Header: {nb_animations} animations, header size {header_size} bytes\n")

        all_matched = True

        for anim_idx in range(nb_animations):
            # Original animation data bounds
            start_orig = offsets[anim_idx] if anim_idx < len(offsets) else header_size
            end_orig = (offsets[anim_idx + 1] if anim_idx + 1 < len(offsets)
                        else len(original_section) - 4)
            orig_anim_data = original_section[start_orig:end_orig]

            if anim_idx >= len(self.animation_data.animations):
                print(f"Animation {anim_idx}: Missing in parsed data")
                all_matched = False
                continue

            # Create debug writer that logs operations
            class DebugBitWriter(BitWriter):
                def __init__(self):
                    super().__init__()
                    self.operations = []
                    self.op_count = 0

                def write_bits(self, value, count):
                    self.op_count += 1
                    self.operations.append({
                        'op': self.op_count,
                        'value': value,
                        'count': count,
                        'buffer_before': self._buffer,
                        'bits_before': self._bits_in_buffer,
                        'buffer_after': (self._buffer | (value << self._bits_in_buffer)) & 0xFFFF,
                        'bits_after': self._bits_in_buffer + count
                    })
                    super().write_bits(value, count)

                def write_bit(self, value):
                    self.write_bits(1 if value else 0, 1)

                def get_last_operations(self, n=20):
                    return self.operations[-n:] if self.operations else []

            writer = DebugBitWriter()
            anim = self.animation_data.animations[anim_idx]

            # Write animation
            writer.write_bits(len(anim.frames), 8)

            prev_frame = None
            for frame_idx, frame in enumerate(anim.frames):
                frame.write_to_writer(writer, prev_frame)
                prev_frame = frame

            # Get state before flush
            pre_flush_state = {
                'buffer': writer._buffer,
                'bits': writer._bits_in_buffer,
                'data_len': len(writer._data)
            }

            # Get last 10 operations before flush
            last_ops = writer.get_last_operations(10)

            # Flush
            writer.flush()
            rebuilt_anim_data = writer.get_data()

            print(f"Animation {anim_idx}:")
            print(f"  Size: {len(orig_anim_data)} bytes original, {len(rebuilt_anim_data)} bytes rebuilt")

            # Show last operations
            if last_ops:
                print(f"  Last {len(last_ops)} write operations before flush:")
                for op in last_ops:
                    bits_str = f"{op['value']:0{op['count']}b}" if op['count'] <= 8 else f"0x{op['value']:x}"
                    print(f"    Op{op['op']:3d}: write {bits_str} ({op['count']} bits) "
                          f"[buffer:0x{op['buffer_before']:04x}({op['bits_before']} bits) -> 0x{op['buffer_after']:04x}({op['bits_after']} bits)]")

            print(f"  Pre-flush state: buffer=0x{pre_flush_state['buffer']:04x} ({pre_flush_state['bits']} bits), "
                  f"data_len={pre_flush_state['data_len']}")

            # Last bytes comparison
            last_n = 16
            orig_last = orig_anim_data[-last_n:] if len(orig_anim_data) >= last_n else orig_anim_data
            rebuilt_last = rebuilt_anim_data[-last_n:] if len(rebuilt_anim_data) >= last_n else rebuilt_anim_data

            print(f"  Original last {len(orig_last)} bytes: {orig_last.hex()}")
            print(f"  Rebuilt last  {len(rebuilt_last)} bytes: {rebuilt_last.hex()}")

            if len(orig_anim_data) != len(rebuilt_anim_data):
                print(f"  ❌ Size mismatch (diff: {len(rebuilt_anim_data) - len(orig_anim_data)} bytes)")
                all_matched = False
            elif orig_anim_data != rebuilt_anim_data:
                # Find first diff
                for i in range(min(len(orig_anim_data), len(rebuilt_anim_data))):
                    if orig_anim_data[i] != rebuilt_anim_data[i]:
                        # Show context around diff
                        start = max(0, i - 8)
                        end = min(len(orig_anim_data), i + 8)
                        print(f"  ❌ First diff at offset {i}:")
                        print(f"     Original: {orig_anim_data[start:end].hex()}")
                        print(f"     Rebuilt:  {rebuilt_anim_data[start:end].hex()}")
                        break
                all_matched = False
            else:
                print(f"  ✅ Perfect match")

            print()

        # Check end marker
        orig_end = original_section[-4:]
        rebuilt_end = rebuilt_section[-4:] if len(rebuilt_section) >= 4 else b''
        print(f"End marker: original={orig_end.hex()}, rebuilt={rebuilt_end.hex()}")

        return all_matched

    def __analyze_section_texture_anim(self, section_number:int = 4):
        if self.section_raw_data[section_number]:
            self.dynamic_texture_data.analyze(self.section_raw_data[section_number])
        else:
            # An empty section must also clear what a previous analysis left (re-analysis after
            # undo, or a section replaced by an empty one).
            self.dynamic_texture_data = DynamicTextureSection()
            #print(self.dynamic_texture_data)

    def __analyze_section_6(self, game_data: GameData):
        SECTION_NUMBER = 6
        if self.section_raw_data[SECTION_NUMBER]:
            print("__analyze_section_6")
            print(self.section_raw_data[SECTION_NUMBER].hex(sep=" "))
            print(game_data.translate_hex_to_str(self.section_raw_data[SECTION_NUMBER]))
        test.append(self.section_raw_data[SECTION_NUMBER].hex(sep=" "))

    def __analyze_model_animation(self, game_data: GameData):
        #print("__analyze_model_animation")
        SECTION_NUMBER = 3
        print(self.section_raw_data[SECTION_NUMBER].hex(sep=" "))

        self.model_animation_data['nb_animation'] = self.__get_int_value_from_info(AIData.SECTION_MODEL_ANIM_NB_MODEL, SECTION_NUMBER)
        list_anim_offset = []
        offset_size = AIData.SECTION_MODEL_ANIM_OFFSET['size']
        start_offset = AIData.SECTION_MODEL_ANIM_NB_MODEL['size']
        for index_offset in range(self.model_animation_data['nb_animation']):
            list_anim_offset.append(
                int.from_bytes(self.section_raw_data[SECTION_NUMBER][start_offset + index_offset * offset_size:start_offset + (index_offset + 1) * offset_size],
                               byteorder="little"))
        # print(list_anim_offset)

        animation_list = []
        start_anim = start_offset + len(list_anim_offset) * offset_size

        for index, anim_offset in enumerate(list_anim_offset):
            # print(f"Start anim: {start_anim}")
            # print(f"index: {index}, anim_offset: {anim_offset}")
            if index == len(list_anim_offset) - 1:
                end_anim = len(self.section_raw_data[SECTION_NUMBER])
            else:
                end_anim = list_anim_offset[index + 1]
            # print(f"end_anim: {end_anim}")
            animation_list.append({'nb_frame': int(self.section_raw_data[SECTION_NUMBER][start_anim]),
                                   'unk': self.section_raw_data[SECTION_NUMBER][start_anim + 1: end_anim].hex(sep=" ")})
            start_anim = end_anim
        # print(animation_list)
        # for i, el in enumerate(animation_list):
        #    print(f"Index animation: {i}, Nb frame: {el['nb_frame']}, len_animation: {len(el['unk'])}")

    def __analyze_sequence_animation(self, section_number:int=5):
        if not section_number:
            return
        # An empty/missing section still has a position in the header, but it points at the
        # start of the following section. Reading the count from there would fabricate phantom
        # sequences (from the neighbouring section's data), so keep the default empty state.
        if not self.section_raw_data[section_number]:
            self.seq_animation_data = copy.deepcopy(AIData.SECTION_MODEL_SEQ_ANIM_DICT)
            return
        self.seq_animation_data['nb_anim_seq'] = self.__get_int_value_from_info(AIData.SECTION_MODEL_SEQ_ANIM_NB_SEQ, section_number)
        list_seq_anim_offset = []
        offset_size = AIData.SECTION_MODEL_SEQ_ANIM_OFFSET['size']
        start_offset = AIData.SECTION_MODEL_SEQ_ANIM_NB_SEQ['size']
        for index_offset in range(self.seq_animation_data['nb_anim_seq']):
            list_seq_anim_offset.append(
                int.from_bytes(self.section_raw_data[section_number][start_offset + index_offset * offset_size:start_offset + (index_offset + 1) * offset_size],
                               byteorder="little"))
        self.seq_animation_data['seq_anim_offset'] = list_seq_anim_offset
        animation_seq_list = []
        offset_list_done = []
        for index, anim_offset in enumerate(list_seq_anim_offset):
            start_anim = list_seq_anim_offset[index]
            if anim_offset == 0:
                end_anim = start_anim
            else:
                next_offset = [x for x in list_seq_anim_offset if x > anim_offset]
                if next_offset:
                    end_anim = min(next_offset)
                else:
                    end_anim = len(self.section_raw_data[section_number])
            # Insert the data to have a continuous byte structure

            self.insert_sorted_with_zeros(offset_list_done, anim_offset)
            if anim_offset == 0:
                animation_seq_list.append({"id": index+1, "data":self.section_raw_data[section_number][start_anim: end_anim]})
            else:
                animation_seq_list.insert(offset_list_done.index(anim_offset), {"id": index+1, "data":self.section_raw_data[section_number][start_anim: end_anim]})

        self.seq_animation_data['seq_animation_data'] = animation_seq_list


    @staticmethod
    def insert_sorted_with_zeros(lst, value):
        if value == 0:
            lst.append(0)
            return lst

        # Get all non-zero values
        non_zeros = [x for x in lst if x != 0]

        # Find where to insert the value
        insert_pos = 0
        while insert_pos < len(non_zeros) and non_zeros[insert_pos] < value:
            insert_pos += 1

        # Insert in the list, skipping zeros
        count = 0
        for i in range(len(lst)):
            if lst[i] != 0:
                if count == insert_pos:
                    lst.insert(i, value)
                    return lst
                count += 1

        # If we got here, insert at the end before the zeros
        lst.append(value)
        return lst
    def __analyze_info_stat(self, game_data: GameData, section_number:int=7):
        section_offset = self.header_data['section_pos'][section_number]
        if section_offset == self.header_data['section_pos'][section_number + 1]:
            print("Empty info stat, create a default one")
            default_name = FF8Text(game_data, 0, bytearray(), 0)
            default_name.set_str("DefaultMonsterName")
            self.info_stat_data = \
            {'monster_name': default_name, 'hp': [13, 1, 0, 0], 'str': [1, 1, 1, 255], 'vit': [2, 13, 1, 2], 'mag': [1, 5, 1, 250], 'spr': [2, 14, 2, 2],
             'spd': [0, 7, 17, 14], 'eva': [0, 6, 0, 12],
             'abilities_low': [{'type': 8, 'animation': 12, 'id': 2}, {'type': 2, 'animation': 11, 'id': 1}, {'type': 4, 'animation': 11, 'id': 1},
                               {'type': 4, 'animation': 11, 'id': 18}, {'type': 2, 'animation': 11, 'id': 4}, {'type': 2, 'animation': 11, 'id': 7},
                               {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0},
                               {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0},
                               {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0},
                               {'type': 0, 'animation': 0, 'id': 0}],
             'abilities_med': [{'type': 8, 'animation': 12, 'id': 2}, {'type': 2, 'animation': 11, 'id': 2}, {'type': 4, 'animation': 11, 'id': 2},
                               {'type': 4, 'animation': 11, 'id': 18}, {'type': 2, 'animation': 11, 'id': 5}, {'type': 2, 'animation': 11, 'id': 8},
                               {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0},
                               {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0},
                               {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0},
                               {'type': 0, 'animation': 0, 'id': 0}],
             'abilities_high': [{'type': 8, 'animation': 12, 'id': 2}, {'type': 2, 'animation': 11, 'id': 3}, {'type': 4, 'animation': 11, 'id': 3},
                                {'type': 4, 'animation': 11, 'id': 18}, {'type': 2, 'animation': 11, 'id': 6}, {'type': 2, 'animation': 11, 'id': 9},
                                {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0},
                                {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0},
                                {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0}, {'type': 0, 'animation': 0, 'id': 0},
                                {'type': 0, 'animation': 0, 'id': 0}], 'med_lvl': 25, 'high_lvl': 45,
             'camera_category': 3,
             'byte_flag_1': {'Zombie': 0, 'Fly': 0, 'byte1_unused_3': 0, 'LvUp-Down Immunity': 0, 'Hidden HP': 0, 'Auto-Reflect': 0, 'Auto-Shell': 0, 'Auto-Protect': 0},
             'card': [255, 255, 255], 'devour': [255, 255, 255],
             'byte_flag_2': {'IncreaseSurpriseRNG': 0, 'DecreaseSurpriseRNG': 0, 'SurpriseAttackImmunity': 0, 'IncreaseChanceEscape': 1, 'DecreaseChanceEscape': 0,
                             'byte2_unused_6': 0, 'Gravity Immunity': 0, 'Always obtains card': 0},
             'devour_category': 8,
             'extra_xp': 3, 'xp': 20, 'low_lvl_mag': [{'ID': 1, 'value': 0}, {'ID': 7, 'value': 0}, {'ID': 4, 'value': 0}, {'ID': 21, 'value': 0}],
             'med_lvl_mag': [{'ID': 2, 'value': 0}, {'ID': 8, 'value': 0}, {'ID': 5, 'value': 0}, {'ID': 22, 'value': 0}],
             'high_lvl_mag': [{'ID': 3, 'value': 0}, {'ID': 9, 'value': 0}, {'ID': 6, 'value': 0}, {'ID': 23, 'value': 0}],
             'low_lvl_mug': [{'ID': 1, 'value': 1}, {'ID': 1, 'value': 1}, {'ID': 7, 'value': 1}, {'ID': 7, 'value': 1}],
             'med_lvl_mug': [{'ID': 1, 'value': 1}, {'ID': 7, 'value': 1}, {'ID': 3, 'value': 1}, {'ID': 3, 'value': 1}],
             'high_lvl_mug': [{'ID': 3, 'value': 1}, {'ID': 7, 'value': 2}, {'ID': 7, 'value': 2}, {'ID': 7, 'value': 2}],
             'low_lvl_drop': [{'ID': 1, 'value': 1}, {'ID': 1, 'value': 1}, {'ID': 101, 'value': 8}, {'ID': 7, 'value': 1}],
             'med_lvl_drop': [{'ID': 1, 'value': 1}, {'ID': 1, 'value': 1}, {'ID': 7, 'value': 1}, {'ID': 7, 'value': 1}],
             'high_lvl_drop': [{'ID': 1, 'value': 2}, {'ID': 1, 'value': 2}, {'ID': 7, 'value': 2}, {'ID': 7, 'value': 2}], 'mug_rate': 50.19607843137255,
             'drop_rate': 50.19607843137255, 'padding': 0, 'ap': 1, 'renzokuken': [160, 160, 160, 141, 259, 332, 333, 259], 'elem_def': [100, 100, 100, 100, 200, 100, 100, 100],
             'status_def': [30, 20, 30, 20, 20, 40, 30, 20, 0, 10, 50, 0, 0, 20, 30, 0, 40, 0, 20, 0]}
            return

        for el in AIData.SECTION_INFO_STAT_LIST_DATA:
            raw_data_selected = self.__get_raw_value_from_info(el, section_number)
            data_size = len(raw_data_selected)
            if el['name'] in ['monster_name']:
                value = FF8Text(game_data=game_data, own_offset=0, data_hex=raw_data_selected, id=0)
            elif el['name'] in ([x['name'] for x in game_data.stat_data_json['stat']] + ['card', 'devour']):
                value = list(raw_data_selected)
            elif el['name'] in ['med_lvl', 'high_lvl', 'extra_xp', 'xp', 'ap', 'padding'] + AIData.CATEGORY_ORDER:
                value = int.from_bytes(raw_data_selected, byteorder=el['byteorder'])
            elif el['name'] in ['low_lvl_mag', 'med_lvl_mag', 'high_lvl_mag', 'low_lvl_mug', 'med_lvl_mug', 'high_lvl_mug', 'low_lvl_drop', 'med_lvl_drop',
                                'high_lvl_drop']:  # Case with 4 values linked to 4 IDs
                list_data = list(raw_data_selected)
                value = []
                for i in range(0, data_size - 1, 2):
                    value.append({'ID': list_data[i], 'value': list_data[i + 1]})
            elif el['name'] in ['mug_rate', 'drop_rate']:  # Case with %
                value = int.from_bytes(raw_data_selected) * 100 / 255
            elif el['name'] in ['elem_def']:  # Case with elem
                value = list(raw_data_selected)
                for i in range(data_size):
                    value[i] = 900 - value[i] * 10  # Give percentage
            elif el['name'] in AIData.ABILITIES_HIGHNESS_ORDER:
                list_data = list(raw_data_selected)
                value = []
                for i in range(0, data_size - 1, 4):
                    value.append({'type': list_data[i], 'animation': list_data[i + 1], 'id': int.from_bytes(list_data[i + 2:i + 4], el['byteorder'])})
            elif el['name'] in ['status_def']:  # Case with elem
                value = list(raw_data_selected)
                for i in range(data_size):
                    value[i] = value[i] - 100  # 0 = neutral (byte 100), >= 100 = immune (byte >= 200)
            elif el['name'] in AIData.BYTE_FLAG_LIST:  # Flag in byte management
                byte_value = format((int.from_bytes(raw_data_selected)), '08b')[::-1]  # Reversing
                value = {}
                byte_list = AIData.BYTE_FLAG_VALUES.get(el['name'])
                if byte_list is None:
                    print("Unexpected byte flag {}".format(el['name']))
                    byte_list = AIData.SECTION_INFO_STAT_BYTE_FLAG_1_LIST_VALUE
                for index, bit_name in enumerate(byte_list):
                    value[bit_name] = +bool(int(byte_value[index]))
            elif el['name'] in 'renzokuken':
                value = []
                for i in range(0, el['size'], 2):  # List of 8 value of 2 bytes
                    value.append(int.from_bytes(raw_data_selected[i:i + 2], el['byteorder']))
            else:
                value = "ERROR UNEXPECTED VALUE"
                print("Unexpected name while analyzing info stat: {}".format(el['name']))

            self.info_stat_data[el['name']] = value

    def analyze_battle_script_section(self, game_data: GameData, decompiler:AIDecompiler=None, section_number:int=8):
        if not decompiler:
            decompiler = AIDecompiler(game_data)
        if len(self.header_data['section_pos']) <= section_number:
            return
        section_offset = self.header_data['section_pos'][section_number]

        # If the size is actually 0, we need to construct manually the minimum data
        if section_offset == self.header_data['section_pos'][section_number+1]:
            print("Empty AI data, creating a basic one")
            self.battle_script_data = {'battle_nb_sub': 3, 'offset_ai_sub': 16, 'offset_text_offset': 56, 'offset_text_sub': 56, 'text_offset': [], 'battle_text': [], 'ai_data': [{'bytecode': [0, 0, 0, 0], 'code': 'stop();\nstop();\nstop();\nstop();\n', 'command': [CommandAnalyser(0, [], game_data,  line_index= 0), CommandAnalyser(0, [], game_data,  line_index= 1),CommandAnalyser(0, [], game_data,  line_index= 2), CommandAnalyser(0, [], game_data,  line_index= 3)]}, {'bytecode': [0, 0, 0, 0], 'code': 'stop();\nstop();\nstop();\nstop();\n', 'command': [CommandAnalyser(0, [], game_data,  line_index= 0), CommandAnalyser(0, [], game_data,  line_index= 1), CommandAnalyser(0, [], game_data,  line_index= 2), CommandAnalyser(0, [], game_data,  line_index= 3)]}, {'bytecode': [0, 0, 0, 0], 'code': 'stop();\nstop();\nstop();\nstop();\n', 'command': [CommandAnalyser(0, [], game_data,  line_index= 0), CommandAnalyser(0, [], game_data,  line_index= 1), CommandAnalyser(0, [], game_data,  line_index= 2), CommandAnalyser(0, [], game_data,  line_index= 3)]}, {'bytecode': [0, 0, 0, 0], 'code': 'stop();\nstop();\nstop();\nstop();\n', 'command': [CommandAnalyser(0, [], game_data,  line_index= 0), CommandAnalyser(0, [], game_data,  line_index= 1), CommandAnalyser(0, [], game_data,  line_index= 2), CommandAnalyser(0, [], game_data,  line_index= 3)]}, {'bytecode': [0, 0, 0, 0], 'code': 'stop();\nstop();\nstop();\nstop();\n', 'command': [CommandAnalyser(0, [], game_data,  line_index= 0), CommandAnalyser(0, [], game_data,  line_index= 1), CommandAnalyser(0, [], game_data,  line_index= 2), CommandAnalyser(0, [], game_data,  line_index= 3)]}, {}], 'offset_init_code': 20, 'offset_ennemy_turn': 24, 'offset_counterattack': 28, 'offset_death': 32, 'offset_before_dying_or_hit': 36}
            return
        # Reading header
        self.battle_script_data['battle_nb_sub'] = self.__get_int_value_from_info(AIData.SECTION_BATTLE_SCRIPT_HEADER_NB_SUB, section_number)
        self.battle_script_data['offset_ai_sub'] = self.__get_int_value_from_info(AIData.SECTION_BATTLE_SCRIPT_HEADER_OFFSET_AI_SUB, section_number)
        self.battle_script_data['offset_text_offset'] = self.__get_int_value_from_info(AIData.SECTION_BATTLE_SCRIPT_HEADER_OFFSET_TEXT_OFFSET_SUB,
                                                                                       section_number)
        self.battle_script_data['offset_text_sub'] = self.__get_int_value_from_info(AIData.SECTION_BATTLE_SCRIPT_HEADER_OFFSET_TEXT_SUB,
                                                                                    section_number)

        # Reading text offset subsection
        nb_text = self.battle_script_data['offset_text_sub'] - self.battle_script_data['offset_text_offset']
        for i in range(0, nb_text, AIData.SECTION_BATTLE_SCRIPT_TEXT_OFFSET['size']):
            start_data = section_offset + self.battle_script_data['offset_text_offset'] + i
            end_data = start_data + AIData.SECTION_BATTLE_SCRIPT_TEXT_OFFSET['size']
            text_list_raw_data = self.file_raw_data[start_data:end_data]
            if i > 0 and text_list_raw_data == b'\x00\x00':  # Padding added to have %4 size
                break
            self.battle_script_data['text_offset'].append(
                int.from_bytes(text_list_raw_data, byteorder=AIData.SECTION_BATTLE_SCRIPT_HEADER_OFFSET_TEXT_OFFSET_SUB['byteorder']))
        # Reading text sub-section
        for text_pointer in self.battle_script_data['text_offset']:  # Reading each text from the text offset
            combat_text_raw_data = bytearray()
            for i in range(self.MAX_MONSTER_SIZE_TXT_IN_BATTLE):  # Reading char by char to search for the 0
                char_index = section_offset + self.battle_script_data['offset_text_sub'] + text_pointer + i
                if char_index >= len(self.file_raw_data):  # Shouldn't happen, only on garbage data / self.header_data['file_size'] can be used
                    pass
                else:
                    raw_value = self.file_raw_data[char_index]
                    if raw_value != 0:
                        combat_text_raw_data.extend(int.to_bytes(raw_value))
                    else:
                        break
            if combat_text_raw_data:
                self.battle_script_data['battle_text'].append(FF8Text(game_data=game_data, own_offset=0, data_hex=combat_text_raw_data, id=0))
            else:
                self.battle_script_data['battle_text'] = []

        decompiler.set_battle_text_info_stat(self.battle_script_data['battle_text'])

        # Reading AI subsection

        ## Reading offset
        ai_offset = section_offset + self.battle_script_data['offset_ai_sub']
        for offset_param in AIData.SECTION_BATTLE_SCRIPT_AI_OFFSET_LIST_DATA:
            start_data = ai_offset + offset_param['offset']
            end_data = ai_offset + offset_param['offset'] + offset_param['size']
            self.battle_script_data[offset_param['name']] = int.from_bytes(self.file_raw_data[start_data:end_data], offset_param['byteorder'])

        start_data = ai_offset + self.battle_script_data['offset_init_code']
        end_data = ai_offset + self.battle_script_data['offset_ennemy_turn']
        init_code = list(self.file_raw_data[start_data:end_data])
        start_data = ai_offset + self.battle_script_data['offset_ennemy_turn']
        end_data = ai_offset + self.battle_script_data['offset_counterattack']
        ennemy_turn_code = list(self.file_raw_data[start_data:end_data])
        start_data = ai_offset + self.battle_script_data['offset_counterattack']
        end_data = ai_offset + self.battle_script_data['offset_death']
        counterattack_code = list(self.file_raw_data[start_data:end_data])
        start_data = ai_offset + self.battle_script_data['offset_death']
        end_data = ai_offset + self.battle_script_data['offset_before_dying_or_hit']
        death_code = list(self.file_raw_data[start_data:end_data])
        start_data = ai_offset + self.battle_script_data['offset_before_dying_or_hit']
        end_data = section_offset + self.battle_script_data['offset_text_offset']
        before_dying_or_hit_code = list(self.file_raw_data[start_data:end_data])
        list_code = [init_code, ennemy_turn_code, counterattack_code, death_code, before_dying_or_hit_code]
        old_ai_data = self.battle_script_data['ai_data']
        self.battle_script_data['ai_data'] = []
        for index, code in enumerate(list_code):
            decompiler.set_battle_text_info_stat(self.battle_script_data['battle_text'], self.info_stat_data)
            command_list_decompiled = decompiler.decompile_bytecode_to_command_list(code)
            code_decompiled = decompiler.decompile(code)
            self.battle_script_data['ai_data'].append({"bytecode": code, "code": code_decompiled, "command": command_list_decompiled})
            if index < len(old_ai_data) and old_ai_data[index]:
                ainotes.carry_over(self.ai_notes, index, old_ai_data[index]["command"], command_list_decompiled)
        self.battle_script_data['ai_data'].append({})  # Adding a end section that is empty to mark the end of the all IA section
    def insert_command(self, code_section_id: int, command: CommandAnalyser, index_insertion: int = 0):
        self.battle_script_data['ai_data'][code_section_id]["command"].insert(index_insertion, command)

    def append_command(self, code_section_id: int, command: CommandAnalyser):
        self.battle_script_data['ai_data'][code_section_id]["command"].append(command)

    def remove_command(self, code_section_id: int, index_removal: int = 0):
        #if self.battle_script_data['ai_data'][code_section_id]["command"]:
        del self.battle_script_data['ai_data'][code_section_id]["command"][index_removal]

    def _analyze_texture_section(self, section_number:int=11):
        if not self.section_raw_data[section_number]:
            self.texture_data = copy.deepcopy(AIData.SECTION_TEXTURE_DICT)
            return
        self.texture_data['nb_texture'] = self.__get_int_value_from_info(AIData.SECTION_TEXTURE_NB, section_number)
        list_texture_offset = []
        offset_size = AIData.SECTION_TEXTURE_OFFSET['size']
        start_offset = AIData.SECTION_TEXTURE_NB['size']
        for index_offset in range(self.texture_data['nb_texture']):
            list_texture_offset.append(
                int.from_bytes(self.section_raw_data[section_number][start_offset + index_offset * offset_size:start_offset + (index_offset + 1) * offset_size],
                               byteorder="little"))
        self.texture_data['tim_offset'] = list_texture_offset


        self.texture_data['eof_texture'] = int.from_bytes(self.section_raw_data[section_number][start_offset + len(list_texture_offset) * offset_size:start_offset + len(list_texture_offset) * offset_size+AIData.SECTION_TEXTURE_END_OF_FILE['size']], AIData.SECTION_TEXTURE_END_OF_FILE['byteorder'])
        tim_data_list = []
        offset_list_done = []
        for index, texture_offset in enumerate(list_texture_offset):
            start_tim = list_texture_offset[index]
            if texture_offset == 0:
                end_tim = start_tim
            else:
                next_offset = [x for x in list_texture_offset if x > texture_offset]
                if next_offset:
                    end_tim = min(next_offset)
                else:
                    end_tim = len(self.section_raw_data[section_number])
            # Insert the data to have a continuous byte structure

            self.insert_sorted_with_zeros(offset_list_done, texture_offset)
            if texture_offset == 0:
                tim_data_list.append({"id": index, "data": self.section_raw_data[section_number][start_tim: end_tim]})
            else:
                tim_data_list.insert(offset_list_done.index(texture_offset),
                                          {"id": index, "data": self.section_raw_data[section_number][start_tim: end_tim]})

        self.texture_data['texture_data'] = tim_data_list

