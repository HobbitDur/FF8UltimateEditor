import os
import re
from math import floor

import xlsxwriter
from openpyxl.reader.excel import load_workbook

from FF8GameData.GenericSection.ff8text import FF8Text
from FF8GameData.dat.monsteranalyser import MonsterAnalyser
from FF8GameData.dat.monsterstatcurve import hp_terms, str_mag_terms, to_stat_byte
from FF8GameData.gamedata import GameData
from FF8GameData.monsterdata import AIData
from Ifrit.IfritAI.AICompiler.AIDecompiler import AIDecompiler

COL_MONSTER_INFO = 0
COL_STAT = 3
COL_DEF = 14
COL_ITEM = 17
COL_MISC = 25
COL_ABILITIES = 28
ROW_IA = 20
ROW_FILE_DATA = 43
COL_FILE_DATA = 0
ROW_MAG = 1
ROW_MUG = 5
ROW_DROP = 9
ROW_MONSTER_NAME = 1
ROW_MONSTER_LVL = 2
ROW_ELEM_DEF = 1
ROW_MONSTER_NB_ANIMATION = 3
ROW_MONSTER_COMBAT_TEXT = 4

ROW_BYTE_FLAG = 8
ROW_CAMERA_CATEGORY = ROW_BYTE_FLAG + 8 * 2   # Under the two real flag bytes, 8 rows each
ROW_RENZOKUKEN = 41
NB_RENZOKUKEN = 8
ROW_ORIGINAl_FILE_NAME = 44
ROW_LEGEND = 39
COL_LEGEND = 0

COL_SHEET_LOW_LVL = 1
COL_SHEET_MED_LVL = 3
COL_SHEET_HIGH_LVL = 5
DEFAULT_MONSTER_LVL = 10
COL_GRAPH_PER_LVL = 4
ROW_GRAPH_PER_LVL = 33
NB_MAX_ABILITIES = 16

STAT_GRAPH_CELL_PLACEMENT = 'N34'
STAT_GRAPH_WIDTH = 800
STAT_GRAPH_HEIGHT = 500

ROW_DROP_CARD = 15
COL_DROP_CARD = 17
ROW_DEVOUR = 19
COL_DEVOUR = 17
NB_CARD = 3
NB_DEVOUR = 3

REF_DATA_COL_ABILITIES_TYPE = 0
REF_DATA_COL_ABILITIES = 1
REF_DATA_COL_MAGIC = 2
REF_DATA_COL_ITEM = 3
REF_DATA_COL_CARD = 4
REF_DATA_COL_DEVOUR = 5
REF_DATA_COL_ATTACK_ANIMATION = 6
REF_DATA_COL_CAMERA_CATEGORY = 7
REF_DATA_COL_DEVOUR_CATEGORY = 8
REF_DATA_COL_LIST = [REF_DATA_COL_ABILITIES_TYPE, REF_DATA_COL_ABILITIES, REF_DATA_COL_MAGIC, REF_DATA_COL_ITEM, REF_DATA_COL_CARD, REF_DATA_COL_DEVOUR,
                     REF_DATA_COL_ATTACK_ANIMATION, REF_DATA_COL_CAMERA_CATEGORY, REF_DATA_COL_DEVOUR_CATEGORY]
REF_DATA_SHEET_TITLE = 'ref_data'

MAX_COMBAT_TXT = 34
MAX_SHEET_TITLE_SIZE = 31
INVALID_CHAR_TITLE_EXCEL_LIST = ['[', ']', ':', '*', '?', '/', '\\']

# The defense column holds two different things: the elements come first, then the statuses
DEF_TITLE = "Elem % taken / Status % resist"
ELEM_DEF_HELP = ("Damage taken from this element: 100 = normal, 200 = double (weak), 50 = half, 0 = immune, "
                 "below 0 = absorbs. In steps of 10, the game stores nothing finer. Between {} and {}."
                 .format(AIData.ELEM_DEF_MIN_VAL, AIData.ELEM_DEF_MAX_VAL))
STATUS_DEF_HELP = ("Resistance to this status: 0 = none, each point removes 1% of the chance it lands, "
                   "100 or more = immune. Between {} and {}.".format(AIData.STATUS_DEF_MIN_VAL, AIData.STATUS_DEF_MAX_VAL))

GRAVITY_DEF_HELP = ("Damage taken from Gravity (Gravidiv, Gravija, Diablos...): 100 = normal, 200 = double (weak), "
                    "50 = half, 0 = immune, below 0 = absorbs. Between {} and {}. Leave the Gravity Immunity flag at 0: "
                    "it blocks the same attacks whatever is written here.".format(AIData.GRAVITY_DEF_MIN_VAL, AIData.GRAVITY_DEF_MAX_VAL))

# What a spreadsheet shows for a formula dividing by 0 - a stat byte of 0 does that
EXCEL_DIV_ZERO = '#DIV/0!'


def stat_impacts(stat_name: str, stat_bytes: list, level: int) -> list:
    """The four impacts of a stat's curve bytes at a level, computed like the xlsx formulas do.

    An impact whose formula divides by a 0 byte is None: the spreadsheet shows #DIV/0! there."""
    b0, b1, b2, b3 = stat_bytes
    if stat_name == 'hp':
        return hp_terms(stat_bytes, level)
    if stat_name in ('str', 'mag'):
        # The game's four terms, each divided by the one final /4 so the impacts still add up to
        # the stat (Stat_ComputeMonsterStatCurve: (C + L*A/10 + L/B - (L*L/D)/2) / 4).
        terms = str_mag_terms(stat_bytes, level)
        return [terms[0] / 4,
                terms[1] / 4 if b1 else None,
                terms[2] / 4,
                terms[3] / 4 if b3 else None]
    # vit / spr / spd / eva
    return [level * b0,
            floor(level / b1) if b1 else None,
            b2,
            -floor(level / b3) if b3 else None]


def stat_total(impacts: list, stat_name: str = 'hp'):
    """The stat the impacts add up to, None when one of them is a division by 0. Every stat but
    HP is capped at 255 and stored in a byte, so a negative total wraps (-3 is 253); STR and MAG
    also truncate their final /4 toward zero."""
    if None in impacts:
        return None
    total = sum(impacts)
    if stat_name == 'hp':
        return total
    return to_stat_byte(int(total))


def cell_result(value):
    """What a formula cell holds as its result: the value, or the error it computes to."""
    return EXCEL_DIV_ZERO if value is None else value


def ref_data_list_source(ref_column: int, entry_count: int) -> str:
    """A drop-down source picking from a ref_data column, row 2 to its last entry.

    Both rows are absolute: a relative first row moves down with every cell of a multi-cell
    drop-down, and the lower cells then lose the first entries of the list."""
    letter = xlsxwriter.utility.xl_col_to_name(ref_column)
    return '=' + REF_DATA_SHEET_TITLE + '!$' + letter + '$2:$' + letter + '$' + str(entry_count + 1)


def list_text(entries: list, id_: int) -> str:
    """How a cell shows an id of a list: "<id>:<name>", or "<id>:Unknown" for an id the list does
    not name - an item a mod added (FFNx's AddMoreItems, ids 199-255) when its kernel.bin names
    were not loaded. The id is all that is read back, so it is kept either way."""
    return next((f"{entry['id']}:{entry['name']}" for entry in entries if entry['id'] == id_), f"{id_}:Unknown")


class DatToXlsx:
    def __init__(self):
        self.__file_name_list = []
        self.workbook = None
        # The data validations of the sheet being written, grouped by rule: {rule key: (options, [ranges])}
        self.__validations = {}
        self.__with_stat_graph = True

    def create_file(self, ifrit_xlsx, with_stat_graph=True):
        """with_stat_graph=False leaves out the stat chart and the level table under it: a
        workbook edited by hand opens much faster without 200 of them."""
        self.workbook = xlsxwriter.Workbook(ifrit_xlsx)  # {'strings_to_numbers':True}
        self.__with_stat_graph = with_stat_graph
        self.__init_style()

    def close_file(self):
        if self.workbook:
            self.workbook.close()
            self.workbook = None
        self.__file_name_list = []

    def __init_style(self):
        self.column_title_style = self.workbook.add_format({'bold': True, 'border': 1, 'bg_color': '#b2b2b2', 'align': 'center'})
        self.border_style = self.workbook.add_format({'border': 1})
        self.border_center_style = self.workbook.add_format({'border': 1, 'align': 'center'})
        self.not_modified_style = self.workbook.add_format({'border': 1, 'bg_color': '#DA9694'})
        self.danger_style = self.workbook.add_format({'border': 1, 'bg_color': 'red'})
        self.border_center_bold_style = self.workbook.add_format({'border': 1, 'align': 'center', 'bold': True, })
        self.border_center_yellow_style = self.workbook.add_format({'border': 1, 'align': 'center', 'bg_color': 'yellow'})
        self.border_center_green_style = self.workbook.add_format({'border': 1, 'align': 'center', 'bg_color': 'green'})
        self.border_center_orange_style = self.workbook.add_format({'border': 1, 'align': 'center', 'bg_color': 'orange'})
        self.border_center_pink_style = self.workbook.add_format({'border': 1, 'align': 'center', 'bg_color': 'pink'})
        self.border_center_lime_style = self.workbook.add_format({'border': 1, 'align': 'center', 'bg_color': 'lime'})
        self.border_center_blue_style = self.workbook.add_format({'border': 1, 'align': 'center', 'bg_color': 'blue'})
        self.border_center_magenta_style = self.workbook.add_format({'border': 1, 'align': 'center', 'bg_color': 'magenta'})
        self.border_center_silver_style = self.workbook.add_format({'border': 1, 'align': 'center', 'bg_color': 'yellow'})
        self.border_center_cyan_style = self.workbook.add_format({'border': 1, 'align': 'center', 'bg_color': 'cyan'})
        self.row_title_style = self.workbook.add_format({'border': 1, 'bold': True})
        self.magic_style = self.workbook.add_format({'border': 1, 'bg_color': '#b8cce4'})
        self.status_style = self.workbook.add_format({'border': 1, 'bg_color': '#b9b085'})
        self.drop_style = self.workbook.add_format({'border': 1, 'bg_color': '#ccc0da'})
        self.mug_style = self.workbook.add_format({'border': 1, 'bg_color': '#7aeca0'})
        self.magic_style = self.workbook.add_format({'bold': True, 'border': 1, 'bg_color': '#b8cce4'})
        self.status_style = self.workbook.add_format({'bold': True, 'border': 1, 'bg_color': '#b9b085'})
        self.drop_style = self.workbook.add_format({'bold': True, 'border': 1, 'bg_color': '#ccc0da'})
        self.mug_style = self.workbook.add_format({'bold': True, 'border': 1, 'bg_color': '#7aeca0'})
        self.percent_style = self.workbook.add_format({'num_format': '#,##0.00%', 'border': 1})

    def __hp_excel_formula(self, stat_cell: list, monster_lvl: int):
        # The division comes last: A*(L*L/20+L) is a hair under the whole number at some levels, 1 HP too low once floored
        return ('=(FLOOR({0}*{1}*{1}/20,1)+{0}*{1} + 10*{2} + {3}*100*{1} + 1000*{4})/100'
                .format(stat_cell[0], monster_lvl, stat_cell[1], stat_cell[2], stat_cell[3]))

    def __str_excel_formula(self, stat_cell: list, monster_lvl: int):
        # (C + L*A/10 + L/B - (L*L/D)/2) / 4, truncated, capped at 255, wrapped into a byte
        return ('=MOD(MIN(255,TRUNC(({2}+TRUNC({0}*{1}/10)+TRUNC({0}/{3})-TRUNC(TRUNC({0}*{0}/{4})/2))/4)),256)'
                .format(monster_lvl, stat_cell[0], stat_cell[2], stat_cell[1], stat_cell[3]))

    @staticmethod
    def __byte_total_formula(first_cell: str, last_cell: str, truncate: bool):
        """A stat's total cell: the sum of its impacts, capped at 255 and wrapped into a byte."""
        total = 'SUM({}:{})'.format(first_cell, last_cell)
        return '=MOD(MIN(255,{}),256)'.format('TRUNC({})'.format(total) if truncate else total)

    def __create_title(self, game_data: GameData, worksheet):
        worksheet.write_row(0, COL_MONSTER_INFO, ["Monster info"], cell_format=self.column_title_style)
        worksheet.write_row(0, COL_STAT + 1,
                            ["Value 1", "Value 2", "Value 3", "Value 4", "Impact 1", "Impact 2", "Impact 3", "Impact 4", "Total"],
                            cell_format=self.column_title_style)
        worksheet.write_row(0, COL_DEF, ["Defense name", DEF_TITLE], cell_format=self.column_title_style)
        worksheet.write_row(0, COL_ITEM + 1, ["Low Level", "Number", "Medium Level", "Number", "High Level", "Number"],
                            cell_format=self.column_title_style)
        worksheet.write_row(0, COL_MISC, ["Property name", "Value"], cell_format=self.column_title_style)
        worksheet.merge_range(xlsxwriter.utility.xl_col_to_name(COL_ABILITIES) + "1:" + xlsxwriter.utility.xl_col_to_name(COL_ABILITIES + 2) + "1",
                              "Low Level",
                              cell_format=self.column_title_style)
        worksheet.merge_range(xlsxwriter.utility.xl_col_to_name(COL_ABILITIES + 3) + "1:" + xlsxwriter.utility.xl_col_to_name(COL_ABILITIES + 5) + "1",
                              "Medium Level", cell_format=self.column_title_style)
        worksheet.merge_range(xlsxwriter.utility.xl_col_to_name(COL_ABILITIES + 6) + "1:" + xlsxwriter.utility.xl_col_to_name(COL_ABILITIES + 8) + "1",
                              "High Level", cell_format=self.column_title_style)
        worksheet.write_row(1, COL_ABILITIES, ["Type", "Ability", "Animation", "Type", "Ability", "Animation", "Type", "Ability", "Animation"],
                            cell_format=self.column_title_style)
        worksheet.write(ROW_DROP_CARD, COL_DROP_CARD, AIData.CARD_DATA['pretty_name'], self.column_title_style)
        worksheet.write(ROW_DEVOUR, COL_DEVOUR, AIData.DEVOUR_DATA['pretty_name'], self.column_title_style)
        worksheet.write(ROW_RENZOKUKEN, COL_MISC, AIData.SECTION_INFO_STAT_RENZOKUKEN['pretty_name'], self.column_title_style)

    def __get_file_index(self, ennemy):
        return int(re.search(r'\d{3}', ennemy.origin_file_name).group())

    def __get_tab_name(self, ennemy):
        file_name = str(self.__get_file_index(ennemy)) + " - " + ennemy.info_stat_data['monster_name'].get_str()
        if file_name == '':
            file_name = "Empty"
        while file_name in self.__file_name_list:
            file_name += " dub"

        if len(file_name) > MAX_SHEET_TITLE_SIZE:
            file_name = file_name[:MAX_SHEET_TITLE_SIZE]
        for char in INVALID_CHAR_TITLE_EXCEL_LIST:
            file_name = file_name.replace(char, ';')
        self.__file_name_list.append(file_name)
        return file_name

    def __add_validation(self, first_row, first_col, last_row, last_col, options):
        """Give a range a data validation. Every range with the same rule shares a single one,
        written for the whole sheet by __write_validations - one rule per cell is thousands of them
        in a workbook of 200 monsters, and a spreadsheet opens that much slower."""
        key = repr(sorted(options.items()))
        cell_range = xlsxwriter.utility.xl_range(first_row, first_col, last_row, last_col)
        self.__validations.setdefault(key, (options, []))[1].append(cell_range)

    def __write_validations(self, worksheet):
        for options, cell_ranges in self.__validations.values():
            # multi_range holds every range of the rule; the first cell is only where xlsxwriter anchors it
            first_row, first_col = xlsxwriter.utility.xl_cell_to_rowcol(cell_ranges[0].split(':')[0])
            worksheet.data_validation(first_row, first_col, first_row, first_col,
                                      dict(options, multi_range=' '.join(cell_ranges)))
        self.__validations = {}

    def __validate_elem_def(self, worksheet, game_data: GameData, row_index, column_index):
        # Written for the first element's cell; a spreadsheet moves it along with the cells below that share the rule
        first_cell = xlsxwriter.utility.xl_rowcol_to_cell(ROW_ELEM_DEF, column_index)
        self.__add_validation(row_index, column_index, row_index, column_index,
                              {'validate': 'custom',
                               'value': '=AND(MOD({0},10)=0,{0}>={1},{0}<={2})'.format(
                                   first_cell, AIData.ELEM_DEF_MIN_VAL, AIData.ELEM_DEF_MAX_VAL),
                               'input_title': 'Elem def', 'input_message': ELEM_DEF_HELP,
                               'error_title': 'Elem def', 'error_message': 'A multiple of 10 between {} and {}'.format(
                                   AIData.ELEM_DEF_MIN_VAL, AIData.ELEM_DEF_MAX_VAL)})

    def __validate_status_def(self, worksheet, game_data: GameData, row_index, column_index):
        self.__add_validation(row_index, column_index, row_index, column_index,
                              {'validate': 'integer', 'criteria': 'between',
                               'minimum': AIData.STATUS_DEF_MIN_VAL, 'maximum': AIData.STATUS_DEF_MAX_VAL,
                               'input_title': 'Status def',
                               'input_message': STATUS_DEF_HELP})

    def __validate_gravity_def(self, worksheet, row_index, column_index):
        self.__add_validation(row_index, column_index, row_index, column_index,
                              {'validate': 'integer', 'criteria': 'between',
                               'minimum': AIData.GRAVITY_DEF_MIN_VAL, 'maximum': AIData.GRAVITY_DEF_MAX_VAL,
                               'input_title': 'Gravity def',
                               'input_message': GRAVITY_DEF_HELP})

    def __validation_post_process_all(self, worksheet, game_data: GameData):
        self.__validate_stat(worksheet, game_data)
        self.__validate_card(worksheet, game_data)
        self.__validate_devour(worksheet, game_data)
        self.__validate_draw_drop_mug(worksheet, game_data)
        self.__validate_renzokuken(worksheet, game_data)
        self.__write_validations(worksheet)

    def __validate_stat(self, worksheet, game_data: GameData):
        self.__add_validation(1, COL_STAT + 1, 1 + 6, COL_STAT + 1 + 4,
                              {'validate': 'integer', 'criteria': 'between',
                               'minimum': AIData.STAT_MIN_VAL, 'maximum': AIData.STAT_MAX_VAL,
                               'input_title': 'Stat',
                               'input_message': 'Between ' + str(AIData.STAT_MIN_VAL) + ' and ' + str(AIData.STAT_MAX_VAL)})

    def __validate_card(self, worksheet, game_data: GameData):
        source_str = ref_data_list_source(REF_DATA_COL_CARD, len(game_data.card_data_json['card_info']))
        self.__add_validation(ROW_DROP_CARD + 1, COL_DROP_CARD + 1, ROW_DROP_CARD + 1 + 2, COL_DROP_CARD + 1,
                              {'validate': 'list', 'source': source_str})

    @staticmethod
    def __card_text(game_data: GameData, card_id):
        """ "<id>:<name>" of a card - "<id>:New card" for one Cronos adds (110-254), which read_card parses back."""
        names = [x['name'] for x in game_data.card_data_json['card_info'] if x['id'] == card_id]
        return f"{card_id}:{names[0] if names else 'New card'}"

    @staticmethod
    def __devour_text(game_data: GameData, devour_id):
        """ "<id>:<name>" of a devour effect - just "<id>:" when no kernel.bin named it (the
        devour effects have no built-in names), which read_devour still parses back."""
        names = [x['name'] for x in game_data.devour_data_json['devour'] if x['id'] == devour_id]
        return f"{devour_id}:{names[0]}" if names else f"{devour_id}:"

    def __validate_devour(self, worksheet, game_data: GameData):
        if not game_data.devour_data_json['devour']:
            return  # no names without a kernel.bin: nothing to pick from, the id stays as written
        source_str = ref_data_list_source(REF_DATA_COL_DEVOUR, len(game_data.devour_data_json['devour']))
        self.__add_validation(ROW_DEVOUR + 1, COL_DEVOUR + 1, ROW_DEVOUR + 1 + 2, COL_DEVOUR + 1,
                              {'validate': 'list', 'source': source_str})

    # The camera and devour categories (bytes 246 and 255) are numbers with a list of names each,
    # so they are written like a drop, a card or a devour: "<id>:<name>", chosen from ref_data.
    # Each one sits where it belongs: the devour category under the Devour block it classifies, the
    # camera category under the flags. (json field, json key, ref_data column, row, column)
    CATEGORY_REF = {'camera_category': ('camera_category_data_json', 'camera_category', REF_DATA_COL_CAMERA_CATEGORY,
                                        ROW_CAMERA_CATEGORY, COL_MISC),
                    'devour_category': ('devour_category_data_json', 'devour_category', REF_DATA_COL_DEVOUR_CATEGORY,
                                        ROW_DEVOUR + 4, COL_DEVOUR)}

    def __category_entries(self, game_data: GameData, category_name: str) -> list:
        field, key = self.CATEGORY_REF[category_name][:2]
        return getattr(game_data, field)[key]

    def __write_category(self, worksheet, game_data: GameData, category_name: str, value):
        entries = self.__category_entries(game_data, category_name)
        _field, _key, ref_column, row, column = self.CATEGORY_REF[category_name]
        pretty = [x['pretty_name'] for x in AIData.SECTION_INFO_STAT_LIST_DATA if x['name'] == category_name][0]
        chosen = [f"{x['id']}:{x['name']}" for x in entries if x['id'] == value]
        worksheet.write(row, column, pretty, self.row_title_style)
        worksheet.write(row, column + 1, chosen[0] if chosen else f"{value}:Unknown", self.border_style)
        self.__add_validation(row, column + 1, row, column + 1,
                              {'validate': 'list', 'source': ref_data_list_source(ref_column, len(entries))})

    def __validate_renzokuken(self, worksheet, game_data: GameData):
        source_str = ref_data_list_source(REF_DATA_COL_ATTACK_ANIMATION, len(game_data.attack_animation_data_json['attack_animation']))
        self.__add_validation(ROW_RENZOKUKEN + 1, COL_MISC + 1, ROW_RENZOKUKEN + 1 + 2, COL_MISC + 1,
                              {'validate': 'list', 'source': source_str})

    def __validate_draw_drop_mug(self, worksheet, game_data: GameData):
        col_values = [COL_SHEET_LOW_LVL, COL_SHEET_MED_LVL, COL_SHEET_HIGH_LVL]
        source_str = ref_data_list_source(REF_DATA_COL_MAGIC, len(game_data.magic_data_json['magic']))
        for col_value in col_values:
            self.__add_validation(ROW_MAG, COL_ITEM + col_value, ROW_MAG + 3, COL_ITEM + col_value, {'validate': 'list', 'source': source_str})
        source_str = ref_data_list_source(REF_DATA_COL_ITEM, len(game_data.item_data_json['items']))
        row_values = [ROW_MUG, ROW_DROP]
        for col_value in col_values:
            for row_value in row_values:
                self.__add_validation(row_value, COL_ITEM + col_value, row_value + 3, COL_ITEM + col_value,
                                      {'validate': 'list', 'source': source_str})

    # Which list an ability id belongs to, by the type in front of it. The type IS a command type
    # (computeCommandAction switches on it): 2 reads the magic table, 4 the items, 8 the enemy
    # attacks - and 236, Seifer's, shares that same enemy-attack table.
    ABILITY_LIST_BY_TYPE = {2: ('magic_data_json', 'magic', REF_DATA_COL_MAGIC),
                            4: ('item_data_json', 'items', REF_DATA_COL_ITEM),
                            8: ('enemy_abilities_data_json', 'abilities', REF_DATA_COL_ABILITIES),
                            236: ('enemy_abilities_data_json', 'abilities', REF_DATA_COL_ABILITIES)}

    def __validate_abilities(self, worksheet, game_data: GameData, ability_type, id, row_index, column_index):
        """Write an ability's id next to its type, each with the drop-down of its own list."""
        field, key, column = self.ABILITY_LIST_BY_TYPE.get(
            ability_type['id'], ('enemy_abilities_data_json', 'abilities', REF_DATA_COL_ABILITIES))
        entries = getattr(game_data, field)[key]
        named = [f"{x['id']}:{x['name']}" for x in entries if x['id'] == id]
        ability_name = named[0] if named else f"{id}:Unknown name"

        self.__validate_from_ref_data(worksheet, row_index, column_index, REF_DATA_COL_ABILITIES_TYPE,
                                      len(game_data.enemy_abilities_data_json['abilities_type']))
        worksheet.write(row_index, column_index + 1, ability_name, self.border_style)
        self.__validate_from_ref_data(worksheet, row_index, column_index + 1, column, len(entries))

    def __validate_from_ref_data(self, worksheet, row, column, ref_column, entry_count):
        """Let one cell choose from a whole ref_data column - all of it, not the first few rows."""
        self.__add_validation(row, column, row, column,
                              {'validate': 'list', 'source': ref_data_list_source(ref_column, entry_count)})

    def __write_stat_level_column(self, worksheet, tab_name, stat_chart, param_name, pretty_name, stat_bytes, stat_cell, column):
        """One stat of the level table (its value at level 1 to 100, read from the curve cells of
        the sheet) and its line on the stat chart."""
        column_letter = xlsxwriter.utility.xl_col_to_name(column)
        worksheet.write(ROW_GRAPH_PER_LVL, column, pretty_name, self.column_title_style)
        for level in range(1, 101):
            level_cell = xlsxwriter.utility.xl_col_to_name(COL_GRAPH_PER_LVL) + str(ROW_GRAPH_PER_LVL + level + 1)
            result = stat_total(stat_impacts(param_name, stat_bytes, level), param_name)
            if param_name == 'hp':
                # The HP is far higher than the other stats: shown /100 to fit on the same chart
                formula = self.__hp_excel_formula(stat_cell, level_cell)
                result = result / 100   # no division by a byte in it: never an error
            elif param_name in ('str', 'mag'):
                formula = self.__str_excel_formula(stat_cell, level_cell)
            else:
                formula = '=MOD(MIN(255,{}*{}+FLOOR({}/{},1)+{}-FLOOR({}/{},1)),256)'.format(
                    level_cell, stat_cell[0], level_cell, stat_cell[1], stat_cell[2], level_cell, stat_cell[3])
            worksheet.write_formula(ROW_GRAPH_PER_LVL + level, column, formula, self.not_modified_style, cell_result(result))

        series_name = pretty_name + '/100' if param_name == 'hp' else pretty_name
        stat_chart.add_series({'name': series_name,
                               'categories': '=\'' + tab_name + '\'!$E$35:$E$134',
                               'values': '=\'' + tab_name + '\'!${}$35:${}$134'.format(column_letter, column_letter),
                               'smooth': True})

    def export_to_xlsx(self, monster_analyser: MonsterAnalyser, file_name: str, game_data: GameData, analyse_ai=True):
        # The stat chart, and the level table it draws - only in a workbook written with them
        stat_chart = self.workbook.add_chart({'type': 'line'}) if self.__with_stat_graph else None
        tab_name = self.__get_tab_name(monster_analyser)
        worksheet = self.workbook.add_worksheet(tab_name)
        print("Write to XLSX sheet: {}".format(tab_name))
        self.__validations = {}

        # Column position of different "menu"
        column_index = {}
        column_index['stat'] = COL_STAT
        column_index['def'] = COL_DEF
        column_index['item'] = COL_ITEM
        column_index['misc'] = COL_MISC
        column_index['graph_stat'] = COL_GRAPH_PER_LVL + 1
        column_index['abilities'] = COL_ABILITIES

        # Titles
        self.__create_title(game_data, worksheet)

        # File info not link to the monster data
        worksheet.write(ROW_FILE_DATA, COL_FILE_DATA, "File data", self.column_title_style)
        worksheet.write(ROW_FILE_DATA + 1, COL_FILE_DATA, "Original file name", self.row_title_style)
        worksheet.write(ROW_FILE_DATA + 1, COL_FILE_DATA + 1, file_name, self.not_modified_style)

        # Graph level
        if stat_chart:
            worksheet.write(ROW_GRAPH_PER_LVL, COL_GRAPH_PER_LVL, "Level", self.column_title_style)
            for i in range(1, 101):
                worksheet.write(ROW_GRAPH_PER_LVL + i, COL_GRAPH_PER_LVL, i, self.not_modified_style)

        # Index setting
        row_index = {}
        row_index['stat'] = 1
        row_index['stat'] = 1
        row_index['def'] = ROW_ELEM_DEF
        row_index['item'] = 1
        row_index['misc'] = 1
        row_index['abilities'] = 2
        row_index['byte_flag'] = 0
        row_index['ai_data'] = 0
        index = {}
        index['elem_def'] = 0
        index['status_def'] = 0
        # General Monster info
        worksheet.write(ROW_MONSTER_LVL, COL_MONSTER_INFO, "Monster LVL", self.row_title_style)
        worksheet.write(ROW_MONSTER_LVL, COL_MONSTER_INFO + 1, DEFAULT_MONSTER_LVL, self.not_modified_style)
        worksheet.write(ROW_MONSTER_NAME, COL_MONSTER_INFO, "Name", self.row_title_style)
        worksheet.write(ROW_MONSTER_NAME, COL_MONSTER_INFO + 1, monster_analyser.info_stat_data['monster_name'].get_str(), self.border_style)
        worksheet.write(ROW_MONSTER_NB_ANIMATION, COL_MONSTER_INFO, "Nb animation", self.row_title_style)
        worksheet.write(ROW_MONSTER_NB_ANIMATION, COL_MONSTER_INFO + 1, monster_analyser.model_animation_data['nb_animation'], self.danger_style)

        for i in range(len(monster_analyser.battle_script_data['battle_text'])):
            worksheet.write(ROW_MONSTER_COMBAT_TEXT + i, COL_MONSTER_INFO, "Combat text {}".format(i), self.row_title_style)
            worksheet.write(ROW_MONSTER_COMBAT_TEXT + i, COL_MONSTER_INFO + 1, "{}".format(monster_analyser.battle_script_data['battle_text'][i].get_str()),
                            self.border_style)

        # Filling the Excel
        for param_name, value in monster_analyser.info_stat_data.items():
            # Search the pretty_name
            pretty_name = ""
            for data_el in AIData.SECTION_INFO_STAT_LIST_DATA:
                if data_el['name'] == param_name:
                    pretty_name = data_el['pretty_name']
                    break
            try:

                # Stat menu
                column_index['stat'] = COL_STAT
                impact = []
                if param_name in [x['name'] for x in game_data.stat_data_json['stat']]:
                    # Writing title of row
                    worksheet.write(row_index['stat'], COL_STAT, pretty_name, self.row_title_style)
                    column_index['stat'] += 1
                    # Writing the 4 values of stats
                    for el2 in value:
                        worksheet.write(row_index['stat'], column_index['stat'], el2, self.border_style)
                        column_index['stat'] += 1

                    # Writing the Impact and total stat
                    monster_lvl_cell = xlsxwriter.utility.xl_col_to_name(COL_MONSTER_INFO + 1) + str(ROW_MONSTER_LVL + 1)
                    stat_cell = [None] * 4
                    # Every formula is written with the result it computes: a spreadsheet that does not
                    # recalculate on opening shows it as it is, and one that did would take ages.
                    impacts = stat_impacts(param_name, value, DEFAULT_MONSTER_LVL)
                    impacts_total = cell_result(stat_total(impacts, param_name))
                    first_impact = xlsxwriter.utility.xl_col_to_name(COL_STAT + 5) + str(row_index['stat'] + 1)
                    last_impact = xlsxwriter.utility.xl_col_to_name(COL_STAT + 8) + str(row_index['stat'] + 1)
                    if param_name == 'hp':
                        # Impact 1
                        stat_cell[0] = xlsxwriter.utility.xl_col_to_name(COL_STAT + 1) + str(row_index['stat'] + 1)
                        worksheet.write_formula(row_index['stat'], column_index['stat'],
                                                '=FLOOR({0}*{1}*{1}/20,1)+{0}*{1}'.format(stat_cell[0], monster_lvl_cell),
                                                self.not_modified_style, cell_result(impacts[0]))
                        # Impact 2
                        stat_cell[1] = xlsxwriter.utility.xl_col_to_name(COL_STAT + 2) + str(row_index['stat'] + 1)
                        worksheet.write_formula(row_index['stat'], column_index['stat'] + 1, '=10*{}'.format(stat_cell[1]), self.not_modified_style,
                                                cell_result(impacts[1]))
                        # Impact 3
                        stat_cell[2] = xlsxwriter.utility.xl_col_to_name(COL_STAT + 3) + str(row_index['stat'] + 1)
                        worksheet.write_formula(row_index['stat'], column_index['stat'] + 2, '={}*100*{}'.format(stat_cell[2], monster_lvl_cell),
                                                self.not_modified_style, cell_result(impacts[2]))
                        # Impact 4
                        stat_cell[3] = xlsxwriter.utility.xl_col_to_name(COL_STAT + 4) + str(row_index['stat'] + 1)
                        worksheet.write_formula(row_index['stat'], column_index['stat'] + 3, '=1000*{}'.format(stat_cell[3]), self.not_modified_style,
                                                cell_result(impacts[3]))
                        # Total Sum
                        worksheet.write_formula(row_index['stat'], column_index['stat'] + 4,
                                                '=SUM({}:{})'.format(xlsxwriter.utility.xl_col_to_name(COL_STAT + 5) + str(row_index['stat'] + 1),
                                                                     xlsxwriter.utility.xl_col_to_name(COL_STAT + 8) + str(row_index['stat'] + 1)),
                                                self.not_modified_style, impacts_total)

                    elif param_name == 'str' or param_name == 'mag':
                        # (C + L*A/10 + L/B - (L*L/D)/2) / 4: each impact is one term / 4
                        # Impact 1
                        stat_cell[0] = xlsxwriter.utility.xl_col_to_name(COL_STAT + 1) + str(row_index['stat'] + 1)
                        worksheet.write_formula(row_index['stat'], column_index['stat'], '=TRUNC({}*{}/10)/4'.format(monster_lvl_cell, stat_cell[0]),
                                                self.not_modified_style, cell_result(impacts[0]))
                        # Impact 2
                        stat_cell[1] = xlsxwriter.utility.xl_col_to_name(COL_STAT + 2) + str(row_index['stat'] + 1)
                        worksheet.write_formula(row_index['stat'], column_index['stat'] + 1, '=TRUNC({}/{})/4'.format(monster_lvl_cell, stat_cell[1]),
                                                self.not_modified_style, cell_result(impacts[1]))
                        # Impact 3
                        stat_cell[2] = xlsxwriter.utility.xl_col_to_name(COL_STAT + 3) + str(row_index['stat'] + 1)
                        worksheet.write_formula(row_index['stat'], column_index['stat'] + 2, '={}/4'.format(stat_cell[2]), self.not_modified_style,
                                                cell_result(impacts[2]))
                        # Impact 4
                        stat_cell[3] = xlsxwriter.utility.xl_col_to_name(COL_STAT + 4) + str(row_index['stat'] + 1)
                        worksheet.write_formula(row_index['stat'], column_index['stat'] + 3,
                                                '=-TRUNC(TRUNC({0}*{0}/{1})/2)/4'.format(monster_lvl_cell, stat_cell[3]), self.not_modified_style,
                                                cell_result(impacts[3]))
                        # Total
                        worksheet.write_formula(row_index['stat'], column_index['stat'] + 4,
                                                self.__byte_total_formula(first_impact, last_impact, truncate=True),
                                                self.not_modified_style, impacts_total)
                    elif param_name == 'vit' or param_name == 'spr' or param_name == 'spd' or param_name == 'eva':
                        # Impact 1
                        stat_cell[0] = xlsxwriter.utility.xl_col_to_name(COL_STAT + 1) + str(row_index['stat'] + 1)
                        worksheet.write_formula(row_index['stat'], column_index['stat'], '={}*{}'.format(monster_lvl_cell, stat_cell[0]),
                                                self.not_modified_style, cell_result(impacts[0]))
                        # Impact 2
                        stat_cell[1] = xlsxwriter.utility.xl_col_to_name(COL_STAT + 2) + str(row_index['stat'] + 1)
                        worksheet.write_formula(row_index['stat'], column_index['stat'] + 1, '=FLOOR({}/{},1)'.format(monster_lvl_cell, stat_cell[1]),
                                                self.not_modified_style, cell_result(impacts[1]))
                        # Impact 3
                        stat_cell[2] = xlsxwriter.utility.xl_col_to_name(COL_STAT + 3) + str(row_index['stat'] + 1)
                        worksheet.write_formula(row_index['stat'], column_index['stat'] + 2, '={}'.format(stat_cell[2]), self.not_modified_style,
                                                cell_result(impacts[2]))
                        # Impact 4
                        stat_cell[3] = xlsxwriter.utility.xl_col_to_name(COL_STAT + 4) + str(row_index['stat'] + 1)
                        worksheet.write_formula(row_index['stat'], column_index['stat'] + 3, '=-FLOOR({}/{},1)'.format(monster_lvl_cell, stat_cell[3]),
                                                self.not_modified_style, cell_result(impacts[3]))
                        # Total
                        worksheet.write_formula(row_index['stat'], column_index['stat'] + 4,
                                                self.__byte_total_formula(first_impact, last_impact, truncate=False),
                                                self.not_modified_style, impacts_total)

                    if stat_chart:
                        self.__write_stat_level_column(worksheet, tab_name, stat_chart, param_name, pretty_name, value, stat_cell,
                                                       column_index['graph_stat'])
                    row_index['stat'] += 1
                    column_index['graph_stat'] += 1
                # Def menu
                elif param_name in ['elem_def', 'status_def']:
                    for el2 in value:
                        if param_name == 'elem_def':
                            worksheet.write(row_index['def'], column_index['def'],
                                            [x['name'] for x in game_data.magic_data_json['magic_type'] if x['id'] == index[param_name]][0], self.magic_style)
                            worksheet.write(row_index['def'], column_index['def'] + 1, el2, self.magic_style)
                            self.__validate_elem_def(worksheet, game_data, row_index['def'], column_index['def'] + 1)
                        elif index[param_name] == AIData.GRAVITY_DEF_INDEX and game_data.is_cronos:
                            worksheet.write(row_index['def'], column_index['def'], AIData.GRAVITY_NAME, self.magic_style)
                            worksheet.write(row_index['def'], column_index['def'] + 1, AIData.gravity_status_def(el2), self.magic_style)
                            self.__validate_gravity_def(worksheet, row_index['def'], column_index['def'] + 1)
                        elif param_name == 'status_def':
                            worksheet.write(row_index['def'], column_index['def'],
                                            [x['name'] for x in game_data.status_data_json['status'] if x['id'] == index[param_name]][0], self.status_style)
                            worksheet.write(row_index['def'], column_index['def'] + 1, el2, self.status_style)
                            self.__validate_status_def(worksheet, game_data, row_index['def'], column_index['def'] + 1)
                        index[param_name] += 1
                        row_index['def'] += 1
                # Item menu (containing draw too)
                elif param_name in ['low_lvl_mag', 'med_lvl_mag', 'high_lvl_mag', 'low_lvl_mug', 'med_lvl_mug', 'high_lvl_mug', 'low_lvl_drop',
                                    'med_lvl_drop',
                                    'high_lvl_drop']:  # Items
                    if 'mag' in param_name:
                        row_index['item'] = ROW_MAG
                    elif 'mug' in param_name:
                        row_index['item'] = ROW_MUG
                    elif 'drop' in param_name:
                        row_index['item'] = ROW_DROP
                    # Index as we fill the data first per 'type' (draw, mug, drop) then per column. And there is 3 column.
                    index['draw'] = 1
                    index['mug'] = 1
                    index['drop'] = 1
                    # Going through value
                    for el2 in value:
                        if 'low' in param_name:
                            col_index = column_index['item'] + COL_SHEET_LOW_LVL
                        elif 'med' in param_name:
                            col_index = column_index['item'] + COL_SHEET_MED_LVL
                        elif 'high' in param_name:
                            col_index = column_index['item'] + COL_SHEET_HIGH_LVL
                        else:  # Should not happen
                            print("Problem on column index")
                            col_index = column_index['item'] + COL_SHEET_HIGH_LVL + 2
                        if 'mag' in param_name:
                            worksheet.write(row_index['item'], column_index['item'], "Draw {}".format(index['draw']), self.magic_style)
                            index['draw'] += 1
                            worksheet.write(row_index['item'], col_index,
                                            list_text(game_data.magic_data_json['magic'], el2['ID']), self.magic_style)
                            worksheet.write(row_index['item'], col_index + 1, el2['value'], self.magic_style)
                        elif 'mug' in param_name:
                            worksheet.write(row_index['item'], column_index['item'], "Mug {}".format(index['mug']), self.mug_style)
                            index['mug'] += 1
                            worksheet.write(row_index['item'], col_index,
                                            list_text(game_data.item_data_json['items'], el2['ID']), self.mug_style)
                            worksheet.write(row_index['item'], col_index + 1, el2['value'], self.mug_style)
                        elif 'drop' in param_name:
                            worksheet.write(row_index['item'], column_index['item'], "Drop {}".format(index['drop']), self.drop_style)
                            index['drop'] += 1
                            worksheet.write(row_index['item'], col_index,
                                            list_text(game_data.item_data_json['items'], el2['ID']), self.drop_style)
                            worksheet.write(row_index['item'], col_index + 1, el2['value'], self.drop_style)
                        row_index['item'] += 1
                # Misc menu
                elif param_name in AIData.MISC_ORDER:
                    worksheet.write(row_index['misc'], column_index['misc'], pretty_name, self.row_title_style)
                    if param_name == "mug_rate" or param_name == "drop_rate":  # Percent style need to divide by 100
                        worksheet.write(row_index['misc'], column_index['misc'] + 1, value / 100, self.percent_style)
                    else:
                        worksheet.write(row_index['misc'], column_index['misc'] + 1, floor(value), self.border_style)
                    row_index['misc'] += 1
                # Abilities menu
                elif param_name in AIData.ABILITIES_HIGHNESS_ORDER:
                    for el2 in value:
                        # A file can hold a type the game never uses; say so rather than stopping
                        known = [x for x in game_data.enemy_abilities_data_json['abilities_type'] if x['id'] == el2['type']]
                        ability_type = known[0] if known else {'id': el2['type'], 'name': 'Unknown type'}
                        ability_type_ref = f"{ability_type['id']}:{ability_type['name']}"
                        worksheet.write(row_index['abilities'], column_index['abilities'], ability_type_ref, self.border_style)
                        # Excel data validation
                        self.__validate_abilities(worksheet, game_data, ability_type, el2['id'], row_index['abilities'], column_index['abilities'])

                        worksheet.write(row_index['abilities'], column_index['abilities'] + 2, el2['animation'], self.border_style)
                        row_index['abilities'] += 1
                    row_index['abilities'] = 2
                    column_index['abilities'] += 3
                elif param_name in ['card']:
                    worksheet.write(ROW_DROP_CARD + 1, COL_DROP_CARD, 'Drop', self.row_title_style)
                    worksheet.write(ROW_DROP_CARD + 1, COL_DROP_CARD + 1,
                                    self.__card_text(game_data, value[0]), self.border_style)
                    worksheet.write(ROW_DROP_CARD + 2, COL_DROP_CARD, 'Mod', self.row_title_style)
                    worksheet.write(ROW_DROP_CARD + 2, COL_DROP_CARD + 1,
                                    self.__card_text(game_data, value[1]), self.border_style)
                    worksheet.write(ROW_DROP_CARD + 3, COL_DROP_CARD, 'Rare mod', self.row_title_style)
                    worksheet.write(ROW_DROP_CARD + 3, COL_DROP_CARD + 1,
                                    self.__card_text(game_data, value[2]), self.border_style)
                elif param_name in ['devour']:
                    worksheet.write(ROW_DEVOUR + 1, COL_DEVOUR, 'Low', self.row_title_style)
                    worksheet.write(ROW_DEVOUR + 1, COL_DEVOUR + 1,
                                    self.__devour_text(game_data, value[0]), self.border_style)
                    worksheet.write(ROW_DEVOUR + 2, COL_DEVOUR, 'Medium', self.row_title_style)
                    worksheet.write(ROW_DEVOUR + 2, COL_DEVOUR + 1,
                                    self.__devour_text(game_data, value[1]), self.border_style)
                    worksheet.write(ROW_DEVOUR + 3, COL_DEVOUR, 'High', self.row_title_style)
                    worksheet.write(ROW_DEVOUR + 3, COL_DEVOUR + 1,
                                    self.__devour_text(game_data, value[2]), self.border_style)
                elif param_name in AIData.BYTE_FLAG_LIST:
                    for bit_name, bit_value in monster_analyser.info_stat_data[param_name].items():
                        worksheet.write(ROW_BYTE_FLAG + row_index['byte_flag'], COL_MISC, bit_name, self.row_title_style)
                        worksheet.write(ROW_BYTE_FLAG + row_index['byte_flag'], COL_MISC + 1, bit_value, self.border_style)
                        row_index['byte_flag'] += 1
                elif param_name in AIData.CATEGORY_ORDER:
                    self.__write_category(worksheet, game_data, param_name, value)
                elif param_name in ['renzokuken']:
                    row_index['renzokuken'] = 0
                    for el in value:
                        worksheet.write(ROW_RENZOKUKEN + row_index['renzokuken'] + 1, COL_MISC, 'Renzo value {}'.format(row_index['renzokuken'] + 1),
                                        self.row_title_style)
                        worksheet.write(ROW_RENZOKUKEN + row_index['renzokuken'] + 1, COL_MISC + 1,
                                        [f"{x['id']}:{x['name']}" for x in game_data.attack_animation_data_json['attack_animation'] if x['id'] == el][0],
                                        self.border_style)
                        row_index['renzokuken'] += 1

            except IndexError as e:
                raise IndexError(
                    "Unknown error on file {} for monster name {}: {}".format(file_name, monster_analyser.info_stat_data['monster_name'].get_str(), e))
            # Looping on byte flag

        # Legend
        worksheet.write(ROW_LEGEND, COL_LEGEND, 'Legends', self.column_title_style)
        worksheet.write(ROW_LEGEND + 1, COL_LEGEND, '', self.not_modified_style)
        worksheet.write(ROW_LEGEND + 1, COL_LEGEND + 1, 'Not written back to .dat file, just for info vizualisation', self.border_style)
        worksheet.write(ROW_LEGEND + 2, COL_LEGEND, '', self.danger_style)
        worksheet.write(ROW_LEGEND + 2, COL_LEGEND + 1, 'Modified, but risky ! Modified at your own risk', self.border_style)

        # AI
        if analyse_ai:
            list_title_text = AIData.AI_CODE_NAME_LIST
            list_format_color = [self.border_center_yellow_style, self.border_center_green_style, self.border_center_orange_style,
                                 self.border_center_pink_style, self.border_center_lime_style, self.border_center_blue_style, self.border_center_magenta_style,
                                 self.border_center_silver_style, self.border_center_cyan_style]
            index_title = 0
            last_was_end = False
            last_was_else0 = False
            row_index['ai_data'] = ROW_IA
            for code_index, code_section in enumerate(monster_analyser.battle_script_data['ai_data']):
                worksheet.merge_range(xlsxwriter.utility.xl_col_to_name(COL_ABILITIES) + str(row_index['ai_data']) +
                                      ":" + xlsxwriter.utility.xl_col_to_name(COL_ABILITIES + 20) + str(row_index['ai_data']),
                                      list_title_text[code_index], cell_format=self.column_title_style)
                col_ai_index_ref = COL_ABILITIES
                for command in code_section:
                    format_color = list_format_color[(col_ai_index_ref - COL_ABILITIES) % len(list_format_color)]
                    col_ai_index = col_ai_index_ref
                    if command.get_id() == 2:  # IF
                        if last_was_else0:
                            col_ai_index_ref -= 1
                            col_ai_index -= 1
                            format_color = list_format_color[(col_ai_index_ref - COL_ABILITIES) % len(list_format_color)]
                        worksheet.write(row_index['ai_data'], col_ai_index, 'IF condition', self.column_title_style)
                        worksheet.write(row_index['ai_data'] + 1, col_ai_index, 'IF', format_color)
                        worksheet.write(row_index['ai_data'], col_ai_index + 1, 'Subject ID', self.column_title_style)
                        worksheet.write(row_index['ai_data'] + 1, col_ai_index + 1, command.get_text_param()[3], self.border_center_style)
                        worksheet.write(row_index['ai_data'], col_ai_index + 2, 'Left condition', self.column_title_style)
                        worksheet.write(row_index['ai_data'] + 1, col_ai_index + 2, command.get_text_param()[0], self.border_center_style)
                        worksheet.write(row_index['ai_data'], col_ai_index + 3, 'Comparator', self.column_title_style)
                        worksheet.write_string(row_index['ai_data'] + 1, col_ai_index + 3, command.get_text_param()[1], self.border_center_style)
                        worksheet.write(row_index['ai_data'], col_ai_index + 4, 'Right condition', self.column_title_style)
                        worksheet.write(row_index['ai_data'] + 1, col_ai_index + 4, command.get_text_param()[2], self.border_center_style)
                        worksheet.write(row_index['ai_data'], col_ai_index + 5, 'THEN condition', self.column_title_style)
                        worksheet.write(row_index['ai_data'] + 1, col_ai_index + 5, 'THEN', self.border_center_style)
                        worksheet.write(row_index['ai_data'], col_ai_index + 6, 'Left condition param', self.column_title_style)
                        worksheet.write(row_index['ai_data'] + 1, col_ai_index + 6, command.get_op_code()[1], self.border_center_style)
                        worksheet.write(row_index['ai_data'], col_ai_index + 7, 'Right condition param', self.column_title_style)
                        worksheet.write(row_index['ai_data'] + 1, col_ai_index + 7, command.get_op_code()[3], self.border_center_style)
                        worksheet.write(row_index['ai_data'], col_ai_index + 8, 'Jump param', self.column_title_style)
                        worksheet.write(row_index['ai_data'] + 1, col_ai_index + 8, command.get_text_param()[4], self.border_center_style)
                        worksheet.write(row_index['ai_data'], col_ai_index + 9, 'Debug param', self.column_title_style)
                        worksheet.write(row_index['ai_data'] + 1, col_ai_index + 9, command.get_op_code()[4], self.border_center_style)
                        col_ai_index_ref += 1  # One cell moving to indent
                        last_was_end = False
                        last_was_else0 = False
                    elif command.get_id() == 0:  # STOP
                        worksheet.write(row_index['ai_data'], col_ai_index, 'STOP condition', self.column_title_style)
                        worksheet.write(row_index['ai_data'] + 1, col_ai_index, 'STOP', format_color)
                        last_was_end = False
                        last_was_else0 = False
                    elif command.get_id() == 35:  # ENDIF/ELSE
                        col_ai_index_ref -= 1
                        if command.get_op_code() != [0, 0] and last_was_end and command.get_op_code()[0] == 0:
                            col_ai_index_ref += 1
                        col_ai_index = col_ai_index_ref
                        format_color = list_format_color[(col_ai_index_ref - COL_ABILITIES) % len(list_format_color)]
                        worksheet.write(row_index['ai_data'], col_ai_index, 'NEXT condition', self.column_title_style)
                        worksheet.write(row_index['ai_data'] + 1, col_ai_index, command.get_text(with_size=False), format_color)
                        col_ai_index += 1
                        for index, param in enumerate(command.get_op_code()):
                            worksheet.write(row_index['ai_data'], col_ai_index, 'Command param{}'.format(index), self.column_title_style)
                            worksheet.write(row_index['ai_data'] + 1, col_ai_index, param, self.border_center_style)
                            col_ai_index += 1
                        if command.get_op_code() != [0, 0]:
                            col_ai_index_ref += 1
                            if command.get_op_code()[0] == 0:
                                last_was_else0 = True
                            else:
                                last_was_else0 = False
                        else:
                            last_was_else0 = False
                        if command.get_op_code()[0] == 0:
                            last_was_end = True
                        else:
                            last_was_end = False
                        # if ai_data['text'] == 'ENDIF':
                        #    col_ai_index_ref -= 1
                    else:
                        worksheet.write(row_index['ai_data'], col_ai_index, 'Command ID', self.column_title_style)
                        worksheet.write(row_index['ai_data'] + 1, col_ai_index, command.get_id(), self.border_center_style)
                        worksheet.write(row_index['ai_data'], col_ai_index + 1, 'Command text', self.column_title_style)
                        worksheet.write(row_index['ai_data'] + 1, col_ai_index + 1, command.get_text(with_size=False), self.border_center_bold_style)
                        col_ai_index += 2
                        for index, param in enumerate(command.get_op_code()):
                            worksheet.write(row_index['ai_data'], col_ai_index, 'Command param{}'.format(index), self.column_title_style)
                            worksheet.write(row_index['ai_data'] + 1, col_ai_index, param, self.border_center_style)
                            col_ai_index += 1
                        last_was_end = False
                        last_was_else0 = False
                    row_index['ai_data'] += 2
                row_index['ai_data'] += 2  # Adding space between IA zone
        # Post validation
        self.__validation_post_process_all(worksheet, game_data)

        # Chart management
        if stat_chart:
            stat_chart.set_title({'name': 'Stat graph'})
            stat_chart.set_x_axis({'name': 'Level'})
            stat_chart.set_y_axis({'name': 'Stat'})
            stat_chart.set_size({'width': STAT_GRAPH_WIDTH, 'height': STAT_GRAPH_HEIGHT})
            worksheet.insert_chart(STAT_GRAPH_CELL_PLACEMENT, stat_chart)
        worksheet.autofit()

    def create_ref_data(self, game_data: GameData):
        # Creating reference data on last tab
        worksheet = self.workbook.add_worksheet(REF_DATA_SHEET_TITLE)
        worksheet.write_row(0, REF_DATA_COL_ABILITIES_TYPE,
                            ['Monster type abilities', 'Monster abilities', 'Magic', 'Items', 'Card', 'Devour', 'Attack animation',
                             'Camera category', 'Devour category'],
                            cell_format=self.column_title_style)
        for index, el in enumerate(game_data.enemy_abilities_data_json['abilities_type']):
            worksheet.write(index + 1, REF_DATA_COL_ABILITIES_TYPE, f"{el['id']}:{el['name']}", self.border_style)
        for index, el in enumerate(game_data.enemy_abilities_data_json['abilities']):
            worksheet.write(index + 1, REF_DATA_COL_ABILITIES, f"{el['id']}:{el['name']}", self.border_style)
        for index, el in enumerate(game_data.magic_data_json['magic']):
            worksheet.write(index + 1, REF_DATA_COL_MAGIC, f"{el['id']}:{el['name']}", self.border_style)
        for index, el in enumerate(game_data.item_data_json['items']):
            worksheet.write(index + 1, REF_DATA_COL_ITEM, f"{el['id']}:{el['name']}", self.border_style)
        for index, el in enumerate(game_data.devour_data_json['devour']):
            worksheet.write(index + 1, REF_DATA_COL_DEVOUR, f"{el['id']}:{el['name']}", self.border_style)
        for index, el in enumerate(game_data.card_data_json['card_info']):
            worksheet.write(index + 1, REF_DATA_COL_CARD, f"{el['id']}:{el['name']}", self.border_style)
        for index, el in enumerate(game_data.attack_animation_data_json['attack_animation']):
            worksheet.write(index + 1, REF_DATA_COL_ATTACK_ANIMATION, f"{el['id']}:{el['name']}", self.border_style)
        for category_name in AIData.CATEGORY_ORDER:
            for index, el in enumerate(self.__category_entries(game_data, category_name)):
                worksheet.write(index + 1, self.CATEGORY_REF[category_name][2], f"{el['id']}:{el['name']}", self.border_style)

        worksheet.autofit()


class XlsxToDat:
    def __init__(self):
        self.workbook = None

    def load_file(self, xlsx_file):
        self.workbook = load_workbook(xlsx_file, read_only=True, data_only=True, keep_links=False)

    def close_file(self):
        if self.workbook:
            self.workbook.close()
            self.workbook = None

    def import_from_xlsx(self, sheet, game_data: GameData, output_path, decompiler:AIDecompiler):
        """
        As the module to write is different from the reading one, the one writing start at 0 for column and row, when this one, the reading, start at 1
        """

        enemy_origin_file = sheet.cell(ROW_FILE_DATA + 1 + 1, COL_FILE_DATA + 1 + 1).value


        print(f"Reading dat file: {enemy_origin_file}")
        current_enemy = MonsterAnalyser(game_data)
        current_enemy.load_file_data(os.path.join(output_path, enemy_origin_file), game_data)  # Loading the file to have all offset correct
        current_enemy.analyse_loaded_data(game_data, decompiler)
        self.read_monster_name(game_data, sheet, current_enemy)
        current_enemy.origin_file_name = enemy_origin_file

        # Animation info on monster for the time beeing
        #current_enemy.model_animation_data['nb_animation'] = sheet.cell(ROW_MONSTER_NB_ANIMATION + 1, COL_MONSTER_INFO + 1 + 1).value
        print(f"Reading sheet data : {sheet.title}")
        self.read_stat(game_data, sheet, current_enemy)
        self.read_def(game_data, sheet, current_enemy)
        self.read_item(game_data, sheet, current_enemy)
        self.read_misc(game_data, sheet, current_enemy)
        self.read_ability(game_data, sheet, current_enemy)
        self.read_text(game_data, sheet, current_enemy)
        self.read_card(game_data, sheet, current_enemy)
        self.read_devour(game_data, sheet, current_enemy)
        self.read_byte_flag(game_data, sheet, current_enemy)
        self.read_category(game_data, sheet, current_enemy)
        self.read_renzokuken(game_data, sheet, current_enemy)

        return current_enemy

    def get_stat_info(self, sheet, game_data:GameData):
        current_enemy = MonsterAnalyser(game_data)
        self.read_monster_name(game_data, sheet, current_enemy)
        self.read_stat(game_data, sheet, current_enemy)
        self.read_def(game_data, sheet, current_enemy)
        self.read_item(game_data, sheet, current_enemy)
        self.read_misc(game_data, sheet, current_enemy)
        self.read_ability(game_data, sheet, current_enemy)
        self.read_card(game_data, sheet, current_enemy)
        self.read_devour(game_data, sheet, current_enemy)
        self.read_byte_flag(game_data, sheet, current_enemy)
        self.read_category(game_data, sheet, current_enemy)
        self.read_renzokuken(game_data, sheet, current_enemy)
        return current_enemy.info_stat_data

    def get_battle_text(self, sheet, game_data:GameData):
        current_enemy = MonsterAnalyser(game_data)
        self.read_text(game_data, sheet, current_enemy)
        return current_enemy.battle_script_data['battle_text']

    @staticmethod
    def read_misc(game_data: GameData, sheet, enemy: MonsterAnalyser):
        misc_col = COL_MISC + 2
        misc_range = sheet.iter_rows(min_row=2,
                                     max_row=2 + len(AIData.MISC_ORDER) - 1,
                                     min_col=misc_col, max_col=misc_col,
                                     values_only=True)

        for misc, row in zip(AIData.MISC_ORDER, misc_range):
            value = row[0]
            if misc in ["mug_rate", "drop_rate"]:
                value = value * 100 if value is not None else 0
            enemy.info_stat_data[misc] = value

    @staticmethod
    def read_text(game_data: GameData, sheet, enemy: MonsterAnalyser):
        combat_text_list = []
        text_col = COL_MONSTER_INFO + 2

        text_range = sheet.iter_rows(min_row=ROW_MONSTER_COMBAT_TEXT + 1,
                                     max_row=ROW_MONSTER_COMBAT_TEXT + MAX_COMBAT_TXT,
                                     min_col=text_col, max_col=text_col,
                                     values_only=True)

        for row in text_range:
            txt_value = row[0]
            if txt_value:
                added_value = FF8Text(game_data=game_data, own_offset=0, data_hex=bytearray(), id=0)
                added_value.set_str(txt_value)
                combat_text_list.append(added_value)
            else:
                break

        enemy.battle_script_data['battle_text'] = combat_text_list

    @staticmethod
    def read_card(game_data: GameData, sheet, enemy: MonsterAnalyser):
        col = COL_DROP_CARD + 2
        start_row = ROW_DROP_CARD + 2
        card_count = NB_CARD

        card_range = sheet.iter_rows(min_row=start_row,
                                     max_row=start_row + card_count - 1,
                                     min_col=col, max_col=col,
                                     values_only=True)

        card_list = []
        for row in card_range:
            cell_value = row[0]
            if cell_value and isinstance(cell_value, str) and ':' in cell_value:
                card_list.append(int(cell_value.split(':')[0]))
            else:
                card_list.append(0)

        enemy.info_stat_data['card'] = card_list

    @staticmethod
    def read_devour(game_data: GameData, sheet, enemy: MonsterAnalyser):
        col = COL_DEVOUR + 2
        start_row = ROW_DEVOUR + 2
        devour_count = NB_DEVOUR

        devour_range = sheet.iter_rows(min_row=start_row,
                                       max_row=start_row + devour_count - 1,
                                       min_col=col, max_col=col,
                                       values_only=True)

        devour_list = []
        for row in devour_range:
            cell_value = row[0]
            if cell_value and isinstance(cell_value, str) and ':' in cell_value:
                devour_list.append(int(cell_value.split(':')[0]))
            else:
                devour_list.append(0)

        enemy.info_stat_data['devour'] = devour_list

    @staticmethod
    def read_category(game_data: GameData, sheet, enemy: MonsterAnalyser):
        """The camera and devour categories, each written "<id>:<name>" like every other list the
        sheet offers - the id in front is the value, the name is what a modder reads. Each one is
        read where DatToXlsx puts it (DatToXlsx.CATEGORY_REF)."""
        for category_name in AIData.CATEGORY_ORDER:
            _field, _key, _ref_column, row, column = DatToXlsx.CATEGORY_REF[category_name]
            cell_value = sheet.cell(row + 1, column + 2).value
            if cell_value and isinstance(cell_value, str) and ':' in cell_value:
                enemy.info_stat_data[category_name] = int(cell_value.split(':')[0])
            elif isinstance(cell_value, (int, float)):
                enemy.info_stat_data[category_name] = int(cell_value)
            else:
                enemy.info_stat_data[category_name] = 0

    @staticmethod
    def read_byte_flag(game_data: GameData, sheet, enemy: MonsterAnalyser):
        total_flags = len(AIData.BYTE_FLAG_LIST) * 8
        flag_range = sheet.iter_rows(min_row=ROW_BYTE_FLAG + 1,
                                     max_row=ROW_BYTE_FLAG + total_flags,
                                     min_col=COL_MISC + 1, max_col=COL_MISC + 2,
                                     values_only=True)

        flag_data = list(flag_range)
        row_flag_index = 0

        for byte_flag_name in AIData.BYTE_FLAG_LIST:
            bit_list = {}
            for i in range(8):
                if row_flag_index < len(flag_data):
                    bit_name = flag_data[row_flag_index][0]
                    bit_value = flag_data[row_flag_index][1]
                    bit_list[bit_name] = bit_value
                    row_flag_index += 1
            enemy.info_stat_data[byte_flag_name] = bit_list

    @staticmethod
    def read_renzokuken(game_data: GameData, sheet, enemy: MonsterAnalyser):
        col = COL_MISC + 2
        start_row = ROW_RENZOKUKEN + 2
        renzo_count = NB_RENZOKUKEN

        renzo_range = sheet.iter_rows(min_row=start_row,
                                      max_row=start_row + renzo_count - 1,
                                      min_col=col, max_col=col,
                                      values_only=True)

        renzokuken_list = []
        for row in renzo_range:
            cell_value = row[0]
            if cell_value and isinstance(cell_value, str) and ':' in cell_value:
                renzokuken_list.append(int(cell_value.split(':')[0]))
            else:
                renzokuken_list.append(0)

        enemy.info_stat_data['renzokuken'] = renzokuken_list

    @staticmethod
    def read_ability(game_data: GameData, sheet, enemy: MonsterAnalyser):
        col_index = COL_ABILITIES + 1
        for abilities in AIData.ABILITIES_HIGHNESS_ORDER:
            ability_set = []

            # Read this ability block's 3 columns at once
            block_range = sheet.iter_rows(min_row=3, max_row=NB_MAX_ABILITIES + 2,
                                          min_col=col_index, max_col=col_index + 2,
                                          values_only=True)

            for row in block_range:
                type_str, id_str, animation = row
                ability_type = int(type_str.split(':')[0]) if type_str and ':' in type_str else 0
                ability_id = int(id_str.split(':')[0]) if id_str and ':' in id_str else 0
                animation_value = int(animation) if animation is not None else 0
                ability_set.append({'type': ability_type, 'animation': animation_value, 'id': ability_id})

            enemy.info_stat_data[abilities] = ability_set
            col_index += 3

    @staticmethod
    def read_stat(game_data: GameData, sheet, enemy: MonsterAnalyser):
        # Read entire 8x4 block in one operation
        stat_range = sheet.iter_rows(min_row=2, max_row=9,
                                     min_col=COL_STAT + 2, max_col=COL_STAT + 5,
                                     values_only=True)

        stat_names = [x['name'] for x in game_data.stat_data_json['stat']]
        for row_idx, row in enumerate(stat_range):
            if row_idx < len(stat_names):
                enemy.info_stat_data[stat_names[row_idx]] = list(row)

    @staticmethod
    def read_def(game_data: GameData, sheet, enemy: MonsterAnalyser):
        elem_count = len(game_data.magic_data_json['magic_type'])
        status_count = len(game_data.status_data_json['status'])

        # Read all defense values in one batch
        def_range = sheet.iter_rows(min_row=2,
                                    max_row=2 + elem_count + status_count - 1,
                                    min_col=COL_DEF + 1, max_col=COL_DEF + 2,
                                    values_only=True)

        # A Cronos workbook has Gravity in the unused status's row, written like an element. The name tells: a workbook
        # from before it (or not from Cronos) has "Unused" there, with the value as it is.
        all_values = [AIData.gravity_status_def(value) if name == AIData.GRAVITY_NAME else value for name, value in def_range]
        enemy.info_stat_data['elem_def'] = all_values[:elem_count]
        enemy.info_stat_data['status_def'] = all_values[elem_count:elem_count + status_count]

    @staticmethod
    def read_item(game_data: GameData, sheet, enemy: MonsterAnalyser):
        # Read entire item block at once (rows 2-13, columns COL_ITEM+2 to COL_ITEM+7)
        item_range = sheet.iter_rows(min_row=2, max_row=13,
                                     min_col=COL_ITEM + 2, max_col=COL_ITEM + 7,
                                     values_only=True)

        item_data = [list(row) for row in item_range]

        item_types = ['mag', 'mug', 'drop']
        level_types = ['low_lvl', 'med_lvl', 'high_lvl']

        row_offset = 0
        for item_idx, item_type in enumerate(item_types):
            for level_idx, level_type in enumerate(level_types):
                name = f"{level_type}_{item_type}"
                list_value = []

                # Each item has 4 rows
                for i in range(4):
                    row = row_offset + i
                    col = level_idx * 2

                    if row < len(item_data) and col + 1 < len(item_data[row]):
                        id_value = item_data[row][col]
                        value = item_data[row][col + 1]

                        # Extract ID from "ID:Name" format
                        if id_value and isinstance(id_value, str) and ':' in id_value:
                            id_value = int(id_value.split(':')[0])
                        else:
                            id_value = 0

                        list_value.append({'ID': id_value, 'value': value})

                enemy.info_stat_data[name] = list_value

            row_offset += 4

    @staticmethod
    def read_monster_name(game_data: GameData, sheet, enemy: MonsterAnalyser):
        name_col = COL_MONSTER_INFO + 2
        name_cell = sheet.cell(ROW_MONSTER_NAME + 1, name_col).value

        enemy.info_stat_data['monster_name'] = FF8Text(game_data=game_data, own_offset=0, data_hex=bytearray(), id=0)
        enemy.info_stat_data['monster_name'].set_str(name_cell)

    @staticmethod
    def read_original_file(sheet):
        name_col = COL_MONSTER_INFO + 2
        return sheet.cell(ROW_ORIGINAl_FILE_NAME, name_col).value