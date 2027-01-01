"""The comments of the IfritAI code: taken out of it before it is compiled, written back in it when it
is decompiled. In between they are on the commands (FF8GameData/dat/ainotes.py).

Some comments are not the user's: the decompiler writes the attack or the text a command uses at the
end of its line, e.g. use(2); // (Low - Wind Blast | ...). They are made again every time, so they are
dropped when the code is compiled; what the user adds after one is kept:
    use(2); // (Low - Wind Blast | ...) // Only once per fight
"""
import re
from dataclasses import dataclass, field

from FF8GameData.dat.ainotes import LineNotes, clean_comment
from Ifrit.IfritAI.AICompiler.AIAST import Block, Command, IfStatement

_TOKEN = re.compile(r'(?P<string>"(?:[^"\\]|\\.)*")|(?P<comment>//[^\n]*|/\*.*?\*/)|(?P<sign>[{};])|(?P<word>[^\s{};"/]+|\S)',
                    re.DOTALL)
_ATTACKS = re.compile(r"(?:\(Low - [^|]* \| Med - [^|]* \| High - .*?\)(?=\s|$)\s*|\(None\)\s*)+")


@dataclass
class _Statement:
    """One line of code that is a command in the bytecode: a command, an if, an elseif or an else."""
    last_line: int
    notes: LineNotes = field(default_factory=LineNotes)


def take_comments(source: str):
    """(the code with blanks instead of its comments, the LineNotes of each of its statements).
    Lines keep their number, so a syntax error still names the right one."""
    statements = []
    waiting = []           # (closed, text) not placed yet: over the next statement, if one comes
    closed = 0             # } seen since the last statement
    is_open = False        # inside a statement: before its ; or its {
    last_line, last_sign = -1, ""

    def add(text):
        if (statements and not closed and last_sign != "}" and last_line == line
                and statements[-1].last_line == line):
            notes = statements[-1].notes
            notes.end = f"{notes.end} {text}".strip()
        else:
            waiting.append((closed, text))

    line, position = 1, 0
    for token in _TOKEN.finditer(source):
        line += source.count("\n", position, token.start())
        position = token.start()
        end_line = line + token[0].count("\n")
        if token["comment"]:
            text = token[0][2:] if token[0].startswith("//") else token[0][2:-2]
            texts = [clean_comment(part) for part in text.split("\n")]
            for part in filter(None, texts):
                add(part)
            continue
        if token["sign"] == "}":
            if statements:                                  # the last comments of a block
                statements[-1].notes.below.extend(waiting)
                waiting.clear()
            closed += 1
            is_open = False
        elif token["sign"]:
            is_open = False
        else:
            if not is_open:
                statements.append(_Statement(end_line))
                statements[-1].notes.above.extend(text for _, text in waiting)
                waiting.clear()
                closed = 0
                is_open = True
            statements[-1].last_line = end_line
        last_line, last_sign = end_line, token["sign"] or ""
    if statements:
        statements[-1].notes.below.extend(waiting)
    elif waiting:                                           # only comments: over the stop it compiles to
        statements.append(_Statement(0, LineNotes(above=[text for _, text in waiting])))

    def blank(token):
        return re.sub(r"[^\n]", " ", token[0]) if token["comment"] else token[0]
    return _TOKEN.sub(blank, source), [statement.notes for statement in statements]


def statement_commands(ast, known_names) -> list:
    """For each statement of the code, in its order, the index of its command in the bytecode
    (an else is the jump that ends the block before it)."""
    indexes = []
    count = 0

    def walk(node):
        nonlocal count
        if isinstance(node, Block):
            for statement in node.statements:
                walk(statement)
        elif isinstance(node, Command):
            indexes.append(count)
            count += node.name in known_names
        elif isinstance(node, IfStatement):
            indexes.append(count)
            count += 1
            walk(node.then_block)
            for branch in node.elif_branches:
                count += 1                                  # the jump that ends the block before it
                indexes.append(count)
                count += 1
                walk(branch.block)
            if node.else_block:
                indexes.append(count)
            count += 1                                      # the jump to the else, or to the end
            if node.else_block:
                walk(node.else_block)
    walk(ast)
    return indexes


def put_comments(notes_by_command: list, command_list: list):
    """Give the comments of a compiled code ([(command index, LineNotes)]) to its commands."""
    for index, notes in notes_by_command:
        if index >= len(command_list):
            index = len(command_list) - 1
        command = command_list[index]
        notes.end = _without_generated(notes.end, command.get_text(with_size=False, for_code=True))
        if notes.is_empty():
            continue
        if command.notes is None:
            command.notes = notes
        else:                                               # several final stops are written as one
            command.notes.below.extend((0, text) for text in notes.texts())


def _without_generated(text: str, generated: str) -> str:
    """The user's part of a comment at the end of a line."""
    generated = clean_comment(generated.strip().removeprefix("//"))
    if not text:
        return ""
    if generated and text.startswith(generated):
        text = text[len(generated):]
    else:
        # The line was edited: what it says is about the command it was before
        attacks = _ATTACKS.match(text)
        if attacks:
            text = text[attacks.end():]
        elif generated and text.startswith("(") and text.endswith(")") and " // " not in text:
            text = ""
        elif generated and text.startswith("(") and ") // " in text:
            text = text[text.index(") // ") + 1:]
    return text.strip().removeprefix("//").strip()


def with_comments(lines: list, commands_by_line: dict, hidden_by_line: dict) -> list:
    """The decompiled lines with their comments. commands_by_line: {line index: its command};
    hidden_by_line: {line index: [commands without a line that come before it]}."""
    result = []
    waiting, closed = [], 0                                 # comments under the last command

    def flush(up_to=None):
        for depth, text in waiting[:]:
            if up_to is None or depth <= up_to:
                result.append("// " + text)
                waiting.remove((depth, text))

    def write_hidden(index):
        # A command with a comment can lose its line (an else without block, edited in the rows)
        for command in hidden_by_line.get(index, []):
            result.extend("// " + text for text in command.notes.texts())

    for index, line in enumerate(lines):
        command = commands_by_line.get(index)
        if command is not None:
            flush()
            write_hidden(index)
            closed = 0
            if command.notes:
                result.extend("// " + text for text in command.notes.above)
                if command.notes.end:
                    line = f"{line} // {command.notes.end}"
                waiting = list(command.notes.below)
        elif line == "}":
            flush(up_to=closed)
            write_hidden(index)
            closed += 1
        else:
            write_hidden(index)
        result.append(line)
    flush()
    write_hidden(len(lines))
    return result
