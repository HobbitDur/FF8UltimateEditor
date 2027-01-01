# AITypeResolver.py - Complete implementation with error handling
import copy

from FF8GameData.dat.daterrors import ParamMagicIdError, ParamMagicTypeError, ParamStatusAIError, ParamItemError, ParamGfError, ParamCardError, \
    ParamAttackAnimationError, \
    ParamTargetBasicError, ParamTargetSpecificError, ParamTargetSlotError, ParamAptitudeError, ParamSceneOutSlotIdError, \
    ParamSlotIdEnableError, \
    ParamAssignSlotIdError, ParamLocalVarParamError, ComparatorError, AICodeError, SubjectIdError, ParamIntShiftError, ParamBattleTextError, \
    ParamIntError, \
    ParamPercentError, ParamPercentElemError, ParamBoolError, ParamMonsterAbilityError, ParamLocalVarError, ParamBattleVarError, ParamGlobalVarError, \
    ParamInt16Error, ParamActivateError, ParamSlotIdError, ParamHpPercentError, SubjectIdTenError, ParamScanTextError, ParamInt32Error, \
    ParamTargetAdvanceGenericError, ParamLocalVarAddParamError, SubjectComparatorError, SubjectTeamError
from FF8GameData.dat import ainotes
from FF8GameData.gamedata import GameData
from Ifrit.IfritAI.AICompiler.AIAST import *


class AICompilerTypeResolver:
    def __init__(self, game_data: GameData, battle_text=(), info_stat_data={}):
        self.game_data = game_data
        self._battle_text = battle_text
        self._info_stat_data = info_stat_data

        # Define which types are lookup types vs formula types
        self.lookup_types = self._get_lookup_type_categories()
        self.formula_types = self._get_formula_type_handlers()
        self.type_mappings = None
        self.if_subject_map = {}
        self.reset_type_mapping()



    def set_battle_text_info_stat(self, battle_text, info_stat):
        if self._battle_text is not None:
            self._battle_text = battle_text
        if self._info_stat_data is not None:
            self._info_stat_data = info_stat
        self.reset_type_mapping()

    def reset_type_mapping(self):
        self.type_mappings = self._build_type_mappings()

        # Build if_subject lookup
        if hasattr(self.game_data, 'ai_data_json'):
            ai_data = self.game_data.ai_data_json
            for subject in ai_data.get('if_subject', []):
                self.if_subject_map[subject['subject_id']] = subject

    def _get_lookup_type_categories(self):
        """Define which types require dictionary lookup"""
        return [
            "battle_text", "magic", "target_basic",
            "monster_ability", "local_var",
            "local_var_param", "local_var_add_param", "battle_var", "global_var",
            "target_slot", "attack_animation", "target_advanced_generic",
            "target_advanced_specific", "comparator", "status_ai",
            "activate", "aptitude", "magic_type", "gforce",
            "scene_out_slot_id", "slot_id_enable", "assign_slot_id", "slot_id",
            "card", "item", "gender", "special_byte_check", "subject_id", "hp_percent",
            "subject10", "attack_type", "command_type", "action_result", "subject10_right", "scan_text"
        ]

    def _get_formula_type_handlers(self):
        """Define handlers for formula-based type conversions"""
        return {
            'int': lambda x: self._parse_int(x),
            'unused': lambda x: 0,
            'int16': lambda x: self._parse_int16(x),
            'int32': lambda x: self._parse_int32(x),
            'monster_line_ability': lambda x: self._parse_int(x),
            'percent': lambda x: self._parse_percent(x),
            'percent_elem': lambda x: self._parse_percent_elem(x),
            'int_shift': lambda x, y: self._parse_int_shift(x, y),
            'bool': lambda x: self._parse_bool(x),
            'alive': lambda x: self._parse_int_shift(x, [3]),
            'const': lambda x: self._parse_int(x),
            '': lambda x: 0  # Empty type
        }

    def _parse_int(self, value_str):
        """Parse integer value (formula type)"""
        try:
            if '-' in value_str:
                raise ParamIntError(value_str)
            # Handle hex, binary, decimal
            if value_str.startswith('0x'):
                value_return = int(value_str, 16)
            elif value_str.startswith('0b'):
                value_return = int(value_str, 2)
            else:
                value_return = int(value_str)
            if value_return > 255 or value_return < 0:
                raise ParamIntError(value_str)
            else:
                return value_return
        except ValueError:
            raise ParamIntError(value_str)

    def _parse_int16(self, value_str):
        """Parse integer value (formula type)"""
        try:
            # Handle hex, binary, decimal
            if value_str.startswith('0x'):
                value_return = int(value_str, 16)
            elif value_str.startswith('0b'):
                value_return = int(value_str, 2)
            else:
                value_return = int(value_str)
            if value_return > 32767 or value_return < -32767:
                raise ParamInt16Error(value_str)
            else:
                return value_return
        except ValueError:
            raise ParamInt16Error(value_str)

    def _parse_int32(self, value_str):
        """Parse integer value (formula type)"""
        try:
            # Handle hex, binary, decimal
            if value_str.startswith('0x'):
                value_return = int(value_str, 16)
            elif value_str.startswith('0b'):
                value_return = int(value_str, 2)
            else:
                value_return = int(value_str)
            if value_return > 0x7FFFFFFF:
                raise ParamInt32Error(value_str)
            else:
                return value_return
        except ValueError:
            raise ParamInt32Error(value_str)

    def _parse_percent(self, value_str):
        """Parse percentage value (formula type)"""
        if '%' in value_str:
            value_str = value_str.replace('%', '')
            value_str = value_str.replace(' ', '')
            try:
                return int(int(value_str) / 10)
            except ValueError:
                raise ParamPercentError(value_str)
        else:
            return int(value_str)

    def _parse_percent_elem(self, value_str):
        """Parse elemental percentage value (formula type)"""
        if '%' in value_str:
            value_str = value_str.replace('%', '')
            value_str = value_str.replace(' ', '')
            try:
                return 900 - int(value_str)
            except ValueError:
                raise ParamPercentElemError(value_str)
        else:
            return int(value_str)
    def _parse_int_shift(self, value_str, param):
        """Parse int_shift value (formula type) - shift by -1"""
        try:
            value = int(value_str)
            if value - param[0] < 0:
                raise ValueError
            return value + param[0]
        except ValueError:
            raise ParamIntShiftError(value_str, param[0])

    def _parse_subject_id(self, value_str):
        """Parse subject_id value (formula type)"""
        try:
            # First try direct integer conversion
            return int(value_str)
        except ValueError:
            # Check if it's a named subject
            normalized_val = self._normalize_string(value_str)
            for subject in self.game_data.ai_data_json.get('if_subject', []):
                if normalized_val in [self._normalize_string(name) for name in [subject['short_text'], *subject.get('old_names', [])]]:
                    return subject['subject_id']

            # Not found as integer or named subject
            raise SubjectIdError(value_str)

    def _parse_bool(self, value_str):
        """Parse boolean value (formula type)"""
        try:
            lower_val = str(value_str).lower()
            if lower_val in ['true', '1', 'yes', 'on']:
                return 1
            elif lower_val in ['false', '0', 'no', 'off']:
                return 0
            return int(value_str)
        except ValueError:
            raise ParamBoolError(f"Invalid boolean value: '{value_str}'")

    def _build_type_mappings(self):
        """Build lookup dictionaries from the JSON data"""
        mappings = {}

        # Build mappings for each type from the JSON
        if hasattr(self.game_data, 'ai_data_json'):
            ai_data = self.game_data.ai_data_json

            # Map command names to their parameter types
            mappings['command_signatures'] = {}
            for op_info in ai_data.get('op_code_info', []):
                func_name = op_info.get('func_name')
                param_types = op_info.get('param_type', [])
                if func_name:
                    mappings['command_signatures'][func_name.upper()] = param_types

            # Build type value mappings for lookup types
            mappings['type_values'] = {}

            # Initialize all lookup type categories
            for category in self._get_lookup_type_categories():
                mappings['type_values'][category] = {}

            # Populate known mappings

            # battle_text
            for i, battle_text in enumerate(self._battle_text):
                normalized = self._normalize_string(battle_text)
                mappings['type_values']['battle_text'][normalized] = i
            # scan_text
            for i, scan_text in enumerate(self._battle_text):
                normalized = self._normalize_string(scan_text)
                mappings['type_values']['scan_text'][normalized] = i
                mappings['type_values']['scan_text']["255"] = 255
            # magic
            for magic in self.game_data.magic_data_json.get('magic', []):
                normalized = self._normalize_string(magic['name'])
                mappings['type_values']['magic'][normalized] = magic['id']
            # target_basic
            for target_dict in self.__get_target_list(advanced=False, specific=False):
                mappings['type_values']['target_basic'][self._normalize_string(target_dict['data'])] = target_dict['id']
            # monster_ability
            for monster_ability in self.game_data.enemy_abilities_data_json.get('abilities', []):
                normalized = self._normalize_string(monster_ability['name'])
                mappings['type_values']['monster_ability'][normalized] = monster_ability['id']
            # local_var
            for local_var in ai_data.get('list_var', []):
                if local_var.get('var_type') == "local":
                    normalized = self._normalize_string(local_var['var_name'])
                    mappings['type_values']['local_var'][normalized] = local_var['op_code']
            # local_var_param
            for local_var_param in self.__get_possible_local_var_param():
                mappings['type_values']['local_var_param'][self._normalize_string(local_var_param['data'])] = local_var_param['id']
            # local_var_param
            for local_var_add_param in self.__get_possible_local_var_add_param():
                mappings['type_values']['local_var_add_param'][self._normalize_string(local_var_add_param['data'])] = local_var_add_param['id']
            # battle_var
            for battle_var in ai_data.get('list_var', []):
                if battle_var.get('var_type') == "battle":
                    normalized = self._normalize_string(battle_var['var_name'])
                    mappings['type_values']['battle_var'][normalized] = battle_var['op_code']
            # global_var
            for global_var in ai_data.get('list_var', []):
                if global_var.get('var_type') == "global":
                    normalized = self._normalize_string(global_var['var_name'])
                    mappings['type_values']['global_var'][normalized] = global_var['op_code']
            # target_slot
            for target_slot in self.game_data.ai_data_json.get('target_slot', []):
                normalized = self._normalize_string(target_slot['text'])
                mappings['type_values']['target_slot'][normalized] = target_slot['param_id']
            # attack_animation
            for attack_animation in self.game_data.attack_animation_data_json.get('attack_animation', []):
                normalized = self._normalize_string(attack_animation['name'])
                mappings['type_values']['attack_animation'][normalized] = attack_animation['id']
            # target_advanced_generic
            for target_dict in self.__get_target_list(advanced=True, specific=False):
                mappings['type_values']['target_advanced_generic'][self._normalize_string(target_dict['data'])] = target_dict['id']
            # target_advanced_specific
            for target_dict in self.__get_target_list(advanced=True, specific=True):
                mappings['type_values']['target_advanced_specific'][self._normalize_string(target_dict['data'])] = target_dict['id']
            # comparator
            for i, comp in enumerate(self.game_data.ai_data_json.get('list_comparator_ifritAI', [])):
                mappings['type_values']['comparator'][comp] = i
            # subject_id
            for subject in ai_data.get('if_subject', []):
                normalized = self._normalize_string(subject['short_text'])
                mappings['type_values']['subject_id'][normalized] = subject['subject_id']
            # status_ai
            for status_ai in self.game_data.status_data_json.get('status_ai', []):
                normalized = self._normalize_string(status_ai['name'])
                mappings['type_values']['status_ai'][normalized] = status_ai['id']
            # activate
            for activate in self.game_data.ai_data_json.get('activate_type', []):
                normalized = self._normalize_string(activate['name'])
                mappings['type_values']['activate'][normalized] = activate['id']
            # aptitude
            for aptitude in self.game_data.ai_data_json.get('aptitude_list', []):
                normalized = self._normalize_string(aptitude['text'])
                mappings['type_values']['aptitude'][normalized] = aptitude['aptitude_id']
            # magic_type
            for magic_type in self.game_data.magic_data_json.get('magic_type', []):
                normalized = self._normalize_string(magic_type['name'])
                mappings['type_values']['magic_type'][normalized] = magic_type['id']
            # gforce
            for gforce in self.game_data.gforce_data_json.get('gforce', []):
                normalized = self._normalize_string(gforce['name'])
                mappings['type_values']['gforce'][normalized] = gforce['id']
            # scene_out_slot_id
            for scene_out_slot_id in self.game_data.ai_data_json.get('scene_out_slot_id', []):
                normalized = self._normalize_string(scene_out_slot_id['text'])
                mappings['type_values']['scene_out_slot_id'][normalized] = scene_out_slot_id['param_id']
            # slot_id_enable
            for slot_id_enable in self.game_data.ai_data_json.get('slot_id_enable', []):
                normalized = self._normalize_string(slot_id_enable['text'])
                mappings['type_values']['slot_id_enable'][normalized] = slot_id_enable['param_id']
            # assign_slot_id
            for assign_slot_id in self.game_data.ai_data_json.get('assign_slot_id', []):
                normalized = self._normalize_string(assign_slot_id['text'])
                mappings['type_values']['assign_slot_id'][normalized] = assign_slot_id['param_id']
            # slot_id
            for slot_id in self.game_data.ai_data_json.get('slot_id', []):
                normalized = self._normalize_string(slot_id['text'])
                mappings['type_values']['slot_id'][normalized] = slot_id['param_id']
            # card
            for card in self.game_data.card_data_json.get('card_info', []):
                normalized = self._normalize_string(card['name'])
                mappings['type_values']['card'][normalized] = card['id']
            # item
            for item in self.game_data.item_data_json.get('items', []):
                normalized = self._normalize_string(item['name'])
                mappings['type_values']['item'][normalized] = item['id']
            # gender
            for gender in self.game_data.ai_data_json.get('gender_type', []):
                normalized = self._normalize_string(gender['type'])
                mappings['type_values']['gender'][normalized] = gender['id']
            # special_byte_check
            for special_byte_check in self.game_data.ai_data_json.get('special_byte_check', []):
                normalized = self._normalize_string(special_byte_check['data'])
                mappings['type_values']['special_byte_check'][normalized] = special_byte_check['id']
            # hp_percent
            for hp_percent in self.game_data.ai_data_json.get('hp_percent', []):
                normalized = self._normalize_string(hp_percent['data'])
                mappings['type_values']['hp_percent'][normalized] = hp_percent['id']
            # subject10
            for subject10 in self.game_data.ai_data_json.get('subject_left_10', []):
                normalized = self._normalize_string(subject10['text'])
                mappings['type_values']['subject10'][normalized] = subject10['param_id']
            # subject10_right
            for subject10_right in self.game_data.ai_data_json.get('subject_left_10', []):
                mappings['type_values']['subject10'][subject10_right["param_id"]] = subject10_right['right_type']
            # Names used by the scripts written before a rename ("old_names" in the json)
            for list_name, category, id_name in (('if_subject', 'subject_id', 'subject_id'), ('target_basic', 'target_basic', 'param_id'),
                                                 ('subject_left_10', 'subject10', 'param_id'), ('special_byte_check', 'special_byte_check', 'id')):
                for element in ai_data.get(list_name, []):
                    for old_name in element.get('old_names', []):
                        mappings['type_values'][category].setdefault(self._normalize_string(old_name), element[id_name])
            # attack_type
            for attack_type in self.game_data.ai_data_json.get('attack_type', []):
                normalized = self._normalize_string(attack_type['type'])
                mappings['type_values']['attack_type'][normalized] = attack_type['id']
            # command_type
            for command_type in self.game_data.ai_data_json.get('command_type', []):
                normalized = self._normalize_string(command_type['data'])
                mappings['type_values']['command_type'][normalized] = command_type['id']
            # action_result (Cronos)
            for action_result in self.game_data.ai_data_json.get('action_result', []):
                normalized = self._normalize_string(action_result['data'])
                mappings['type_values']['action_result'][normalized] = action_result['id']
        return mappings

    def _normalize_string(self, text):
        """Normalize string for case-insensitive lookup"""
        if text is None:
            return ""
        return str(text).upper().replace(' ', '_')

    def resolve(self, ast):
        """Resolve all symbolic names to their numeric values"""
        return self.visit(ast)

    def visit_Command(self, node):
        """Resolve command parameters based on command signature"""
        cmd_name = node.name.upper()
        # Handle IF command specially
        if cmd_name == 'IF':
            return self._resolve_if_command(node)

        # Handle other commands
        if cmd_name in self.type_mappings['command_signatures']:
            expected_types = self.type_mappings['command_signatures'][cmd_name]
            if node.params:
                resolved_params = self._resolve_param_list(node.params.params, expected_types)
                node.params = ParamList(params=resolved_params)
        return node

    def _get_subject10(self, name):
        """The kind of attacker condition (subject 10) that has this name, or None"""
        for item in self.game_data.ai_data_json['subject_left_10']:
            if self._normalize_string(name) in [self._normalize_string(text) for text in [item['text'], *item.get('old_names', [])]]:
                return item
        return None

    def _resolve_if_command(self, node):
        """Special handling for IF command based on if_subject structure"""

        # Parameters: [subject_id, left_condition, comparator, right_condition]
        params = node.params.params
        # 1. Resolve subject_id (first parameter)
        ## Managing the subject 10 case not mandatory
        subject_id = -1
        if not params[0].value.isdigit() and len(params) == 3:
            if self._get_subject10(params[0].value) is not None:
                subject_id = 10
                params.insert(0, Value(str(subject_id)))
        if subject_id == -1:
            subject_id = int(self._resolve_value(params[0], "subject_id").value)
        # 2. Get subject info
        subject_info = self.if_subject_map.get(subject_id)
        if not subject_info:
            raise SubjectIdError(str(subject_id))

        # 3. Get parameter types for this subject
        left_type = subject_info['param_left_type']
        right_type = subject_info['param_right_type']

        # 4. Handle special cases with param_list
        if 'param_left_list' in subject_info and subject_info['param_left_list']:
            param_left_list = subject_info['param_left_list']
        else:
            param_left_list = None
        if 'param_right_list' in subject_info and subject_info['param_right_list']:
            param_right_list = subject_info['param_right_list']
        else:
            param_right_list = None

        # A condition with only one comparator is written without it
        only_comparator = subject_info.get('comparators', [])
        if len(only_comparator) == 1 and len(params) == 2:
            params.insert(1, Value(only_comparator[0]))

        # 5. Resolve each parameter
        resolved_params = []

        # Subject ID - always resolved as int
        resolved_params.append(Value(str(subject_id)))

        # Left condition
        if left_type in ("const", "unused") and len(params) == 4 and not params[1].value.isdigit():
            # A team written by hand where the game always checks the same one
            team = self._resolve_value(params[1], "target_advanced_generic").value
            if int(team) != 200:
                raise SubjectTeamError(subject_info['short_text'], params[1].value)
            params[1] = Value(str(param_left_list[0] if param_left_list else 0))
            resolved_params.append(params[1])
        elif left_type and len(params) == 4:
            resolved_left = self._resolve_value(params[1], left_type, param_left_list).value
            resolved_params.append(Value(str(resolved_left)))
        elif not left_type and len(params) == 3:  # Left param is not used
            params.insert(1, Value(str(0)))
            resolved_params.append(params[1])
        elif left_type == "const" :  # Left param is not used
            params.insert(1, Value(str(param_left_list[0])))
            resolved_params.append(params[1])
        elif left_type == "unused" :  # Left param is not used
            params.insert(1, Value(str(0)))
            resolved_params.append(params[1])
        elif not left_type:
            resolved_left = self._resolve_value(params[1], "int").value
            resolved_params.append(Value(str(resolved_left)))


        # Comparator
        resolved_comparator = self._resolve_value(params[2], 'comparator').value
        comparator_text = self.game_data.ai_data_json['list_comparator_ifritAI'][int(resolved_comparator)]
        allowed = subject_info.get('comparators')
        if allowed and comparator_text not in allowed:
            raise SubjectComparatorError(subject_info['short_text'], comparator_text, allowed)
        resolved_params.append(Value(str(resolved_comparator)))

        # Right condition
        if left_type == "subject10":
            try:
                if params[1].value.isdigit():
                    right_type = [x['right_type'] for x in self.game_data.ai_data_json['subject_left_10'] if int(params[1].value) == x['param_id']][0]
                else:
                    right_type = self._get_subject10(params[1].value)['right_type']
            except (IndexError, TypeError):
                raise SubjectIdTenError(str(params[1]))
        if right_type == "const" :  # Right param is not used
            params.insert(3, Value(str(param_right_list[0]), size=2))
            resolved_params.append(params[3])
        elif right_type == "unused" :  # Right param is not used
            params.insert(3, Value(str(0), size=2))
            resolved_params.append(params[3])
        elif right_type:
            resolved_right = self._resolve_value(params[3], right_type, param_right_list, value_forced_size=2)
            resolved_params.append(resolved_right)
        elif not right_type:
            resolved_left = self._resolve_value(params[1], "int", value_forced_size=2)
            resolved_params.append(resolved_left)



        # Update node parameters
        node.params = ParamList(params=resolved_params)
        return node

    def _raise_specific_error(self, param_type, value: str):
        """Raise specific error based on parameter type"""
        error_classes = {
            'battle_text': ParamBattleTextError,
            'scan_text': ParamScanTextError,
            'magic': ParamMagicIdError,
            'magic_type': ParamMagicTypeError,
            'status_ai': ParamStatusAIError,
            'item': ParamItemError,
            'gforce': ParamGfError,
            'card': ParamCardError,
            'attack_animation': ParamAttackAnimationError,
            'target_basic': ParamTargetBasicError,
            'target_advanced_generic': ParamTargetAdvanceGenericError,
            'target_advanced_specific': ParamTargetSpecificError,
            'target_slot': ParamTargetSlotError,
            'aptitude': ParamAptitudeError,
            'scene_out_slot_id': ParamSceneOutSlotIdError,
            'slot_id_enable': ParamSlotIdEnableError,
            'assign_slot_id': ParamAssignSlotIdError,
            'slot_id': ParamSlotIdError,
            'local_var': ParamLocalVarError,
            'battle_var': ParamBattleVarError,
            'global_var': ParamGlobalVarError,
            'local_var_param': ParamLocalVarParamError,
            'local_var_add_param': ParamLocalVarAddParamError,
            'comparator': ComparatorError,
            'subject_id': SubjectIdError,
            'monster_ability': ParamMonsterAbilityError,
            'activate': ParamActivateError,
            'hp_percent': ParamHpPercentError,
        }

        error_class = error_classes.get(param_type, AICodeError)
        raise error_class(value)

    def _resolve_param_list(self, params: list[Value], expected_types: str):
        """Resolve a list of parameters based on expected types"""
        resolved = []
        for i, (param, expected_type) in enumerate(zip(params, expected_types)):
            resolved_val = self._resolve_value(param, expected_type)
            resolved.append(resolved_val)
        return resolved

    def _resolve_value(self, value_node: Value, expected_type: str, param=None, value_forced_size:int = 1):
        """Resolve a single value based on type. Returns int if resolved, raises error otherwise."""
        value_resolved = copy.deepcopy(value_node)
        # Removing the "" for string
        if value_node.value[0] == "\"" and value_node.value[-1] == "\"":
            value_resolved.value = value_node.value[1:-1]
        # Managing hex value
        if "0x" in value_node.value:
            value_resolved.value = str(int(value_node.value, 16))
        # Check if it's a formula type first

        if expected_type in ("int16", "percent_elem", "hp_percent"):
            value_resolved.size = 2
        elif expected_type in ("int32",):
            value_resolved.size = 4
        elif value_forced_size > 0:
            value_resolved.size = value_forced_size
        else:
            value_resolved.size = 1
        if expected_type in self.formula_types:
            if param and expected_type in ("int_shift",):
                value_resolved.value = self.formula_types[expected_type](value_resolved.value, param)
                return value_resolved
            else:
                value_resolved.value = self.formula_types[expected_type](value_resolved.value)
                return value_resolved

        # Check if it's a lookup type
        elif expected_type in self.lookup_types and expected_type in self.type_mappings['type_values']:
            # Look up in type mappings
            normalized = self._normalize_string(value_resolved.value)
            mapping = self.type_mappings['type_values'][expected_type]
            # If it's already an integer, check that the ID is a possible value
            if value_resolved.value.isdigit():
                if int(value_resolved.value) in mapping.values():
                    return value_resolved
                # A text id typed as a number is kept as it is: the texts can come from elsewhere
                # (Cronos keeps them in its xlsx, a new c0m file has none yet), and two identical
                # texts share one mapping entry so the lower id is missing from mapping.values()
                if expected_type in ("battle_text", "scan_text") and int(value_resolved.value) <= 255:
                    return value_resolved
            if normalized in mapping:
                value_resolved.value = str(mapping[normalized])  # Returns int
                return value_resolved
            # A variable written with the name the monster's notes give it: varA_DamageType
            unnamed = ainotes.unnamed_parameter(normalized)
            if unnamed in mapping:
                value_resolved.value = str(mapping[unnamed])
                return value_resolved
            # NOT FOUND - raise error with valid values
            self._raise_specific_error(expected_type, value_node.value)
        # Unknown/unexpected type
        else:
            raise AICodeError(f"Cannot resolve value: '{value_node.value}"
                              f"Unknown type: {expected_type}")

    def visit_IfStatement(self, node):
        # Resolve the main condition
        if node.condition and node.condition.params:
            # The condition in an IfStatement uses the same structure as Command('IF')
            # So we need to handle it similarly
            self._resolve_if_condition(node.condition)

        # Resolve then block
        self.visit(node.then_block)

        # Resolve elseif branches
        for elif_branch in node.elif_branches:
            if elif_branch.condition and elif_branch.condition.params:
                self._resolve_if_condition(elif_branch.condition)
            self.visit(elif_branch.block)

        # Resolve else block
        if node.else_block:
            self.visit(node.else_block)

        return node

    def _resolve_if_condition(self, condition_node):
        """Resolve an IF condition in an IfStatement"""
        # Create a temporary Command node to reuse the IF resolution logic
        temp_cmd = Command(name='IF', params=condition_node.params)
        resolved_cmd = self._resolve_if_command(temp_cmd)
        condition_node.params = resolved_cmd.params
        return condition_node

    def visit_Block(self, node):
        for i, stmt in enumerate(node.statements):
            node.statements[i] = self.visit(stmt)
        return node

    def visit_ParamList(self, node):
        # ParamList itself doesn't need resolution, its params are resolved elsewhere
        return node

    def visit_Value(self, node):
        # Value nodes are terminal, no resolution needed here
        return node

    def visit(self, node):
        method_name = f'visit_{type(node).__name__}'
        visitor = getattr(self, method_name, self.generic_visit)
        return visitor(node)

    def generic_visit(self, node):
        return node

    def __get_target_list(self, advanced=False, specific=False, slot=False):
        list_target = []
        # The target list has 4 different type of target:
        # 1. The characters
        # 2. All monsters of the game
        # 3. Special target
        # 4. Target stored in variable

        if slot:
            list_target_key = 'target_slot'
        elif advanced:
            list_target_key = 'target_advanced_specific' if specific else 'target_advanced_generic'
        else:
            list_target_key = 'target_basic'
        list_target_data = self.game_data.ai_data_json[list_target_key]

        if not slot:
            for i in range(len(self.game_data.ai_data_json['list_target_char'])):
                list_target.append({"id": i, "data": self.game_data.ai_data_json['list_target_char'][i]})
            list_target.extend(self.game_data.get_ai_monster_targets(list_target_key))

        for el in list_target_data:
            if el['param_type'] == "monster_name":
                data = "self"
            elif el['param_type'] == "":
                data = None
            else:
                print("Unexpected param type for target: {}".format(el['param_type']))
                data = None
            if data:
                text = el['text'].format(data)
            else:
                text = el['text']
            list_target.append({"id": el['param_id'], "data": text})
        return list_target

    def __get_target(self, id, advanced=False, specific=False, slot=False):
        target = [x['data'] for x in self.__get_target_list(advanced, specific, slot) if x['id'] == id]
        if target:
            return target[0]
        else:
            print("Unexpected target with id: {}".format(id))
            return "UNKNOWN TARGET"

    def __get_possible_local_var_param(self):
        param_possible = []
        special_param_id = [val_dict["param_id"] for val_dict in self.game_data.ai_data_json["local_var_param"]]
        for i in range(0, 256):
            if i in special_param_id:
                param_possible.append([{'id': val_dict['param_id'], 'data': val_dict['text']}
                                       for val_dict in self.game_data.ai_data_json["local_var_param"] if val_dict['param_id'] == i][0])
            else:
                param_possible.append({'id': i, 'data': str(i)})
        return param_possible

    def __get_possible_local_var_add_param(self):
        param_possible = []
        special_param_id = [val_dict["param_id"] for val_dict in self.game_data.ai_data_json["local_var_add_param"]]
        for i in range(0, 256):
            if i in special_param_id:
                param_possible.append([{'id': val_dict['param_id'], 'data': val_dict['text']}
                                       for val_dict in self.game_data.ai_data_json["local_var_add_param"] if val_dict['param_id'] == i][0])
            else:
                param_possible.append({'id': i, 'data': str(i)})
        return param_possible
