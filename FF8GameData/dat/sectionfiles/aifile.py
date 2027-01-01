"""Monster AI as markdown: one title + one ``` code block per AI sub-section, in this order:

    # Init code
    # Enemy turn
    # Counter-attack
    # Death
    # Pre-counter

The code is the IfritAI language (the one the IfritAI tab edits). Only the code blocks are read
back, by position: the titles and any text outside the blocks are free.

With the monster's notes (ainotes.py), the code has the names of its variables and the comments of
its lines.
"""
import pathlib
import re

from lark.exceptions import UnexpectedInput

from FF8GameData.dat import ainotes
from FF8GameData.dat.daterrors import AICodeError
from Ifrit.IfritAI.AICompiler.AIComments import put_comments
from .common import SectionFileError

AI_SECTION_TITLES = ["# Init code", "# Enemy turn", "# Counter-attack", "# Death", "# Pre-counter"]


def ai_data_to_md(ai_data, decompiler, notes: ainotes.AINotes = None) -> str:
    """notes: the monster's, to write them too (None: the bare code)."""
    code_text = ""
    for index_section, section in enumerate(ai_data):
        if index_section == len(ai_data) - 1:  # The last section is just an empty end marker
            break
        code_text += AI_SECTION_TITLES[index_section] + "\n```\n"
        code_text += decompiler.decompile_from_command_list(section['command'], notes)
        code_text += "```\n\n"
    # Some generated comments have html line breaks (they also feed the rich text of the AI rows)
    return re.sub(r"<br\s*/?>", "\n", code_text).replace("\xa0", " ")


def md_to_code_blocks(md_text: str) -> list:
    return re.findall(r'```.*?\n(.*?)\n```', md_text, re.DOTALL)


def _same_code(old_commands, new_commands, decompiler) -> bool:
    """Whether two versions of a sub-section are written the same, their final stops aside."""
    def content(commands):
        op_ids = [command.get_id() for command in commands]
        while op_ids and (op_ids[-1] == 0 or op_ids[-1] == ainotes.OP_JUMP and not any(commands[len(op_ids) - 1].get_op_code())):
            op_ids.pop()                   # a stop, or a jump to the next command
        return op_ids, re.sub(r"(stop\(\);\s*)+\Z", "", decompiler.decompile_from_command_list(commands))
    return content(old_commands) == content(new_commands)


def compile_code(code: str, compiler, decompiler, old_section: dict = None) -> dict:
    """One AI sub-section's source code -> the ai_data entry the .dat writer uses. Its comments are on
    the commands.
    old_section: the ai_data entry it replaces. The compiler has its own way to write the bytes the game
    does not read (number of final stops, unused parameter of an IF): when the code says the same as
    before (only comments or names changed), the old bytes are kept as they are."""
    bytecode, notes_by_command = compiler.compile_with_comments(code)
    old_commands = old_section["command"] if old_section else []
    old_bytecode = [byte for command in old_commands for byte in (command.get_id(), *command.get_op_code())]
    command_list = decompiler.decompile_bytecode_to_command_list(bytecode)
    # Rows added or removed by hand can leave a size that is not a multiple of 4, which compiling corrects
    size_is_right = old_bytecode and (len(old_bytecode) % 4 == 0 or old_bytecode == list(old_section["bytecode"]))
    if (size_is_right and old_commands[-1].get_id() == 0
            and _same_code(old_commands, command_list, decompiler)):
        bytecode = old_bytecode
        command_list = decompiler.decompile_bytecode_to_command_list(bytecode)
    put_comments(notes_by_command, command_list)
    return {"bytecode": bytecode, "code": code, "command": command_list}


def replace_ai(enemy, md_text: str, new_ai_data: list):
    """Give the enemy the AI compiled from md_text (one entry per sub-section). A sub-section written
    without any comment keeps the ones the enemy has on the commands that are still there."""
    ainotes.adopt_names(enemy.ai_notes, md_text)
    for index, ai_section in enumerate(new_ai_data):
        old_section = enemy.battle_script_data['ai_data'][index]
        if old_section and not any(command.notes for command in ai_section["command"]):
            ainotes.carry_over(enemy.ai_notes, index, old_section["command"], ai_section["command"])
        enemy.battle_script_data['ai_data'][index] = ai_section


def export_section(enemy, file_path: pathlib.Path, tools):
    tools.decompiler.set_battle_text_info_stat(enemy.battle_script_data['battle_text'], enemy.info_stat_data)
    md_text = ai_data_to_md(enemy.battle_script_data['ai_data'], tools.decompiler, enemy.ai_notes)
    file_path.write_text(md_text, encoding="utf-8")


def apply_section(enemy, file_path: pathlib.Path, tools):
    md_text = file_path.read_text(encoding="utf-8")
    code_blocks = md_to_code_blocks(md_text)
    if len(code_blocks) != len(AI_SECTION_TITLES):
        raise SectionFileError(f"{file_path}: expected {len(AI_SECTION_TITLES)} ``` code blocks "
                               f"({', '.join(title[2:] for title in AI_SECTION_TITLES)}), found {len(code_blocks)}")
    # The AI refers to the battle texts and to the abilities by index, so compile against this
    # enemy's (possibly just applied) texts and stats.
    tools.compiler.set_battle_text_info_stat(enemy.battle_script_data['battle_text'], enemy.info_stat_data)
    tools.decompiler.set_battle_text_info_stat(enemy.battle_script_data['battle_text'], enemy.info_stat_data)
    AICodeError.clear_errors()
    new_ai_data = []
    try:
        for index, code in enumerate(code_blocks):
            new_ai_data.append(compile_code(code, tools.compiler, tools.decompiler))
    except AICodeError:
        pass  # Collected below with every other error
    except UnexpectedInput as error:  # A syntax error, reported by the parser
        raise SectionFileError(f"{file_path}: the AI code does not compile, syntax error in "
                               f"\"{AI_SECTION_TITLES[index][2:]}\":\n{error}")
    if AICodeError.has_errors():
        messages = [f"{error['title']} - {error['message']}" for error in AICodeError.get_errors()]
        AICodeError.clear_errors()
        raise SectionFileError(f"{file_path}: the AI code does not compile:\n" + "\n".join(messages))
    replace_ai(enemy, md_text, new_ai_data)
