import re
from typing import List

from FF8GameData.dat import ainotes
from FF8GameData.dat.commandanalyser import CommandAnalyser, CurrentIfType
from FF8GameData.gamedata import GameData
from FF8GameData.monsterdata import AIData
from Ifrit.IfritAI.AICompiler.AIComments import with_comments
from Ifrit.IfritAI.AICompiler.AIDecompilerTypeResolver import AIDecompilerTypeResolver


class AIDecompiler:
    def __init__(self, game_data: GameData, battle_text=(), info_stat={}):
        self.game_data = game_data
        self._battle_text = battle_text
        self._info_stat = info_stat
        self.type_resolver = AIDecompilerTypeResolver(game_data, battle_text, info_stat)

    def reset_ai_data(self):
        self.type_resolver.reset_type_mapping()

    def set_battle_text_info_stat(self, battle_text=None, info_stat=None):
        if battle_text is not None:
            self._battle_text = battle_text
        if info_stat is not None:
            self._info_stat = info_stat
        self._battle_text = battle_text
        self.type_resolver.set_battle_text_info_stat(battle_text, info_stat)

    def get_battle_text(self):
        return self._battle_text
    def get_info_stat(self):
        return self._info_stat

    def decompile(self, bytecode: List[int]):
        command_list = self.decompile_bytecode_to_command_list(bytecode)
        code = self.decompile_from_command_list(command_list)
        return code

    def decompile_bytecode_to_command_list(self, code: List[int]):
        current_if_type = CurrentIfType.NONE
        index_read = 0
        list_result = []
        while index_read < len(code):
            all_op_code_info = self.game_data.ai_data_json["op_code_info"]
            op_code_ref = [x for x in all_op_code_info if x["op_code"] == code[index_read]]
            if not op_code_ref and code[index_read] >= 0x40:
                index_read += 1
                continue
            elif op_code_ref:  # >0x40 not used
                op_code_ref = op_code_ref[0]
                start_param = index_read + 1
                end_param = index_read + 1 + op_code_ref['size']
                param_list = code[start_param:end_param]
                command = CommandAnalyser(code[index_read], param_list, game_data=self.game_data,
                                          battle_text=self._battle_text,
                                          info_stat_data=self._info_stat, color=AIData.COLOR, current_if_type=current_if_type, line_index=len(list_result))
                current_if_type = command.get_current_if_type()
                list_result.append(command)
                index_read += 1 + op_code_ref['size']
        self.type_resolver.resolve(list_result)
        return list_result

    def decompile_from_command_list(self, command_list: List[CommandAnalyser], notes: ainotes.AINotes = None):
        """notes: the monster's AI notes, to write the code with the names of its variables and the
        comments of its lines (None: the bare code)."""
        # The hex editor and the user-friendly combos edit a command's raw bytes (set_op_code /
        # set_op_id), which leaves param_typed holding those bytes: an IF would then come out as
        # if(9, 0, 0, 3, 0, 4, 0) and compile to another target. Type them again from the bytes.
        self.type_resolver.resolve(command_list)
        func_list = []
        if_list_count = []
        else_list_count = []
        elseif_list_count = []
        pending_elseif = False  # Track if we're expecting an elseif
        command_by_line = {}  # The command each line of func_list is, for its comments
        hidden_by_line = {}  # Commented commands without a line, by the line they come before

        for command_index, command in enumerate(command_list):
            last_else = False

            # Update block counters
            for i in range(len(if_list_count)):
                if_list_count[i] -= command.get_size()
                if if_list_count[i] == 0:
                    func_list.append('}')

            for i in range(len(else_list_count)):
                if else_list_count[i] == 0:
                    func_list.append('}')

            for i in range(len(elseif_list_count)):
                elseif_list_count[i] -= command.get_size()
                if elseif_list_count[i] == 0:
                    func_list.append('}')
            # Remove completed blocks
            while 0 in else_list_count:
                else_list_count.remove(0)
            while 0 in if_list_count:
                if_list_count.remove(0)
            while 0 in elseif_list_count:
                elseif_list_count.remove(0)

            op_info = [x for x in self.game_data.ai_data_json['op_code_info'] if x["op_code"] == command.get_id()][0]
            line_index = len(func_list)

            if command.get_id() == 2:  # IF
                op_list = command.get_op_code()
                jump_value = int.from_bytes(bytearray([op_list[5], op_list[6]]), byteorder='little')

                # Check if this is an elseif (IF after a JUMP that created an else)
                if pending_elseif:
                    # This IF is actually an elseif
                    elseif_list_count.append(jump_value)
                    del else_list_count[-1]
                    func_line_text = 'elseif'
                    func_line_text += self._param_text(command, notes)
                    func_list.append(func_line_text)
                    func_list.append('{')
                    pending_elseif = False
                else:
                    # Regular IF
                    if_list_count.append(jump_value)
                    func_line_text = "if"
                    func_line_text += self._param_text(command, notes)
                    func_list.append(func_line_text)
                    func_list.append('{')

            elif command.get_id() == 35:  # JUMP
                op_list = command.get_op_code()
                jump_value = int.from_bytes(bytearray([op_list[0], op_list[1]]), byteorder='little')

                if jump_value & 0x8000 != 0:  # Jump backward (loop)
                    func_line_text = op_info['func_name']
                    func_line_text += self._param_text(command, notes)
                    func_list.append(func_line_text)

                elif jump_value > 0:
                    # JUMP + next IF = elseif, but only when that IF (with its own else) is the
                    # WHOLE else body: else { if {..} if {..} } must stay an else block
                    if AIDecompiler._if_chain_size(command_list, command_index + 1) == jump_value:
                        # This JUMP + next IF = elseif
                        # Don't output "else" now, just mark that we expect an elseif
                        pending_elseif = True
                        # Still need to track the else block size for the jump
                        else_list_count.append(jump_value)  # Don't count JUMP itself
                    else:
                        # Regular else
                        last_else = True
                        else_list_count.append(jump_value)  # Don't count JUMP itself
                        func_list.append("else")
                        func_list.append('{')

                else:  # jump_value == 0
                    # Empty jump (no else)
                    pass

            else:
                func_line_text = op_info['func_name']
                func_line_text += self._param_text(command, notes)
                func_line_text += command.get_text(with_size=False, for_code=True)
                func_list.append(func_line_text)

            if len(func_list) > line_index:
                command_by_line[line_index] = command
            elif command.notes:
                hidden_by_line.setdefault(line_index, []).append(command)

            # Update else counters (skip the newly added else)
            for i in range(len(else_list_count)):
                if i == len(else_list_count) - 1 and last_else:
                    continue
                else_list_count[i] -= command.get_size()

        # Close any remaining blocks
        for _ in range(len(if_list_count)):
            func_list.append('}')
        for _ in range(len(else_list_count)):
            func_list.append('}')

        if notes is not None:
            func_list = with_comments(func_list, command_by_line, hidden_by_line)
        func_list = AIDecompiler.compute_indent_bracket(func_list)
        code_text = ""
        for func_name in func_list:
            code_text += func_name
            code_text += '\n'
        return code_text

    @staticmethod
    def _param_text(command: CommandAnalyser, notes: ainotes.AINotes = None) -> str:
        if notes is None or not notes.variables:
            return command.get_param_text()
        unnamed = command.param_typed
        command.param_typed = ainotes.named_parameters(command, notes)
        try:
            return command.get_param_text()
        finally:
            command.param_typed = unnamed

    @staticmethod
    def _if_chain_size(command_list: List[CommandAnalyser], if_index: int) -> int:
        """Bytes covered by the IF at if_index and its else (if any), or -1 when it is not an IF.
        The IF jump counts from the end of the IF; an else is a forward JUMP closing its body."""
        if if_index >= len(command_list) or command_list[if_index].get_id() != 2:
            return -1
        if_command = command_list[if_index]
        op_list = if_command.get_op_code()
        body_size = int.from_bytes(bytearray([op_list[5], op_list[6]]), byteorder='little')
        covered = 0
        last_command = None
        index = if_index + 1
        while covered < body_size and index < len(command_list):
            last_command = command_list[index]
            covered += last_command.get_size()
            index += 1
        else_size = 0
        if last_command is not None and last_command.get_id() == 35:
            jump_list = last_command.get_op_code()
            jump_value = int.from_bytes(bytearray([jump_list[0], jump_list[1]]), byteorder='little')
            if jump_value & 0x8000 == 0:
                else_size = jump_value
        return if_command.get_size() + body_size + else_size

    @staticmethod
    def compute_indent_bracket(func_list: List, html=False):
        indent = 0
        new_text = ""
        if html:
            indent_text = "&nbsp;" * 4
        else:
            indent_text = " " * 4
        for i in range(len(func_list)):
            command_without_space = func_list[i].replace(' ', '')
            if command_without_space == '}':
                indent -= 1
            func_list[i] = indent_text * indent + func_list[i]
            if command_without_space == '{':
                indent += 1
            if html:
                new_text += func_list[i] + "<br/>"
            else:
                new_text += func_list[i] + "\n"
        return func_list

    @staticmethod
    def format_c_style_indentation(html_text):
        """
        Comprehensive C-style formatting that properly handles elseif: statements.
        """
        # Step 1: Completely remove all existing indentation
        cleaned_text = re.sub(r'(&nbsp;)+', '', html_text)  # Remove all &nbsp;
        cleaned_text = re.sub(r'[ \t]+', ' ', cleaned_text)  # Normalize spaces
        cleaned_text = re.sub(r'\s+<br/>\s+', '<br/>', cleaned_text)  # Clean around <br/>

        lines = cleaned_text.split('<br/>')
        formatted_lines = []
        indent_level = 0

        i = 0
        while i < len(lines):
            original_line = lines[i].strip()

            if not original_line:
                formatted_lines.append('')
                i += 1
                continue

            # Remove any remaining whitespace
            line = original_line.strip()

            # Check line type
            is_elseif = line.startswith('elseif:')
            is_control = line.startswith(('if:', 'elseif:', 'jump:'))

            # Count braces in this exact line
            open_braces = line.count('{')
            close_braces = line.count('}')

            # Calculate current indentation level
            current_indent = max(0, indent_level - close_braces)
            indent = "&nbsp;" * (4 * current_indent)

            # Format the line with proper indentation
            formatted_line = indent + line
            formatted_lines.append(formatted_line)

            # Update indent level for next lines
            indent_level = current_indent + open_braces

            i += 1

        transformed_text = '<br/>'.join(formatted_lines)
        return transformed_text
