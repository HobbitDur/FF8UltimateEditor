"""The notes of a monster's AI: a name for its variables and comments on its lines.

The bytecode of a .dat has no room for them, so they live in a file next to it
(c0m010.dat -> c0m010.ai-notes.json) and the .dat itself never changes because of a note.

- A variable name belongs to ONE monster: varA counts something else in each of them. The code
  shows varA as varA_<name>; the compiler ignores what follows varA_, so the code compiles without
  the notes file too. The battle variables (BattleVar96 to 103) are shared by the monsters of a
  fight, but fights use them for different things: each monster has its own names for them too.
- A comment belongs to a COMMAND (CommandAnalyser.notes), so it follows its command when lines are
  added or removed around it. The file keeps the command's position, plus the whole list of commands
  of the section: when the .dat was changed without its notes, both lists are compared (like a diff)
  to find each command again.
"""
import json
import pathlib
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from FF8GameData.monsterdata import AIData

NOTES_SUFFIX = ".ai-notes.json"
VERSION = 1
LOCAL_VARIABLES = [f"var{letter}" for letter in "ABCDEFGH"]
BATTLE_VARIABLES = [f"BattleVar{number}" for number in range(96, 104)]
VARIABLES = [*LOCAL_VARIABLES, *BATTLE_VARIABLES]
_BY_UPPER = {variable.upper(): variable for variable in VARIABLES}
# Written before a comment whose command is no longer the one it was written for
TO_CHECK = "TO CHECK: "

OP_IF = 2
OP_JUMP = 35
TARGET_SELF = 200

_SLOT_ID = re.compile(r"(VAR[A-H])[ _](SLOT[ _]ID)", re.IGNORECASE)
_VARIABLE = "VAR[A-H]|BATTLEVAR(?:9[6-9]|10[0-3])"
_NAMED_VARIABLE = re.compile(rf"({_VARIABLE})_\w+", re.IGNORECASE)
_NAMED_SLOT_ID = re.compile(r"(VAR[A-H])_\w+_(SLOT_ID|MASK)", re.IGNORECASE)


@dataclass
class LineNotes:
    """The comments of one command."""
    above: list = field(default_factory=list)   # texts on their own line, over the command
    end: str = ""                               # text at the end of the command's line
    # (closed, text) on their own line under the command, when no other command follows in the
    # block: closed = how many } are between the command and the comment
    below: list = field(default_factory=list)

    def is_empty(self) -> bool:
        return not (self.above or self.end or self.below)

    def texts(self) -> list:
        return [*self.above, *([self.end] if self.end else []), *(text for _, text in self.below)]

    def marked_to_check(self) -> "LineNotes":
        def mark(text):
            return text if text.startswith(TO_CHECK) else TO_CHECK + text
        return LineNotes([mark(text) for text in self.above], mark(self.end) if self.end else "",
                         [(closed, mark(text)) for closed, text in self.below])


class AINotes:
    """What is noted for one monster, besides the comments (they are on its commands)."""

    def __init__(self):
        self.variables = {}      # "varA" -> its name, for the named ones only
        self.lost = []           # {"section", "code", "text"}: comments whose command is gone
        self.source = None       # the notes file this was read from (or looked for)
        self.unreadable = False  # that file exists but could not be read

    def name(self, variable: str) -> str:
        return self.variables.get(variable, "")

    def set_name(self, variable: str, name: str):
        """"" removes the name."""
        name = clean_name(name)
        if name:
            self.variables[variable] = name
        else:
            self.variables.pop(variable, None)

    def shown(self, variable_text: str) -> str:
        """varA -> varA_DamageType, VARA -> VARA_DAMAGETYPE; unchanged without a name."""
        name = self.name(_BY_UPPER[variable_text.upper()])
        if not name:
            return variable_text
        return f"{variable_text}_{name.upper() if variable_text.isupper() else name}"


def clean_name(name: str) -> str:
    """A name the AI language accepts: letters, digits and _ ("Dégâts reçus" -> Degats_recus)."""
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")


def clean_comment(text: str) -> str:
    """One line, and nothing that would close the code block of an ai.md."""
    return " ".join(text.replace("```", "'''").split())


# ── Variable names in the code ────────────────────────────────────────

def uses_own_variable(command, variable: str) -> bool:
    """Whether a command on varA uses the monster's own one: an IF can read the varA of another
    monster, which is not the one this monster's notes name."""
    return (_BY_UPPER[variable.upper()] in BATTLE_VARIABLES or command.get_id() != OP_IF
            or command.get_op_code()[1] == TARGET_SELF)


def named_parameters(command, notes: AINotes) -> list:
    """The typed parameters of a command, with the names of the monster's variables."""
    parameters = []
    for index, parameter in enumerate(command.param_typed):
        if isinstance(parameter, str):
            slot_id = _SLOT_ID.fullmatch(parameter)
            if slot_id:
                parameter = f"{notes.shown(slot_id[1])}_{slot_id[2]}"
            elif index == 0 and parameter.upper() in _BY_UPPER and uses_own_variable(command, parameter):
                parameter = notes.shown(parameter)
        parameters.append(parameter)
    return parameters


def named_text(command, notes: AINotes, text: str) -> str:
    """The sentence that describes a command, with the names of the monster's variables."""
    def named(match):
        variable = match[1].replace(" ", "")              # an IF row says BATTLE VAR 96
        if not notes.name(_BY_UPPER[variable.upper()]) or not (match[2] or uses_own_variable(command, variable)):
            return match[0]
        return notes.shown(variable) + (match[2] or "")
    return re.sub(r"\b(var[A-H]|BattleVar(?:9[6-9]|10[0-3])|BATTLE VAR (?:9[6-9]|10[0-3]))\b( SLOT ID)?", named, text)


def unnamed_parameter(text: str) -> str:
    """VARA_DAMAGETYPE -> VARA, VARC_MEDIC_SLOT_ID -> VARC_SLOT_ID; any other text as it is."""
    match = _NAMED_SLOT_ID.fullmatch(text)
    if match:
        return f"{match[1]}_{match[2]}"
    match = _NAMED_VARIABLE.fullmatch(text)
    return match[1] if match else text


def adopt_names(notes: AINotes, code: str):
    """A variable without a name takes the one the code gives it: var(varA_DamageType, 0);"""
    for variable, name in re.findall(rf"\bb?(?:var|add)\s*\(\s*({_VARIABLE})_(\w+)", code, re.IGNORECASE):
        variable = _BY_UPPER[variable.upper()]
        if not notes.name(variable):
            notes.set_name(variable, name)


# ── Comments on the commands ──────────────────────────────────────────

def set_end_comment(command, text: str):
    """The comment at the end of a command's line ("" removes it)."""
    notes = command.notes or LineNotes()
    notes.end = clean_comment(text)
    command.notes = None if notes.is_empty() else notes


def _command_hex(command) -> str:
    return bytes([command.get_id(), *command.get_op_code()]).hex()


def _key(command_hex: str) -> str:
    """What makes two commands the same one. The size inside an IF or a JUMP is left out: it
    changes with every line added to their block."""
    op_id = int(command_hex[:2], 16)
    if op_id == OP_IF:
        return command_hex[:12]
    if op_id == OP_JUMP:
        backward = len(command_hex) == 6 and int(command_hex[4:6], 16) & 0x80
        return f"{command_hex[:2]}{'-' if backward else '+'}"
    return command_hex


def _find_again(old: list, new: list) -> dict:
    """old, new: the commands of a section, in hex. {old index: (new index, same command)};
    a command that is gone is not in it."""
    found = {}
    matcher = SequenceMatcher(None, [_key(c) for c in old], [_key(c) for c in new], autojunk=False)
    for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(old_end - old_start):
                found[old_start + offset] = (new_start + offset, True)
        elif tag == "replace":
            if old_end - old_start == new_end - new_start:      # every line was changed in place
                for offset in range(old_end - old_start):
                    found[old_start + offset] = (new_start + offset, False)
            else:                                               # pair the same kind of commands, in order
                next_new = new_start
                for old_index in range(old_start, old_end):
                    for new_index in range(next_new, new_end):
                        if old[old_index][:2] == new[new_index][:2]:
                            found[old_index] = (new_index, False)
                            next_new = new_index + 1
                            break
    return found


def _put(command, notes: LineNotes):
    """Add comments to a command, next to the ones it may have."""
    if command.notes is None:
        command.notes = notes
        return
    command.notes.above.extend(notes.above)
    if notes.end and command.notes.end:
        command.notes.above.append(notes.end)
    elif notes.end:
        command.notes.end = notes.end
    command.notes.below.extend(notes.below)


def _place(ai_notes: AINotes, section: str, old: list, notes_by_index: dict, code_by_index: dict, commands: list):
    """Put the comments written for the old commands (hex) on the commands of the section now."""
    found = _find_again(old, [_command_hex(command) for command in commands])
    for old_index, notes in sorted(notes_by_index.items()):
        if old_index in found:
            new_index, same = found[old_index]
            _put(commands[new_index], notes if same else notes.marked_to_check())
        else:
            ai_notes.lost.extend({"section": section, "code": code_by_index.get(old_index, ""), "text": text}
                                 for text in notes.texts())


def carry_over(ai_notes: AINotes, section_index: int, old_commands: list, new_commands: list):
    """The commands of a section were made again (from the bytes, or from code without comments):
    give the comments of the old ones to the new ones."""
    if old_commands is new_commands or not any(command.notes for command in old_commands):
        return
    _place(ai_notes, AIData.AI_SECTION_LIST[section_index], [_command_hex(command) for command in old_commands],
           {index: command.notes for index, command in enumerate(old_commands) if command.notes},
           {index: _code(command) for index, command in enumerate(old_commands) if command.notes}, new_commands)


def _code(command, decompiler=None) -> str:
    """The command as the code shows it, without names nor comment."""
    if decompiler is not None:
        decompiler.type_resolver.resolve([command])     # its parameters may still be raw bytes
    function = next((info['func_name'] for info in command.game_data.ai_data_json['op_code_info']
                     if info['op_code'] == command.get_id()), "")
    return function + command.get_param_text().rstrip(";")


def _sections(enemy) -> list:
    """[(name, commands)] of the monster's AI, [] for a model without AI."""
    return [(name, section["command"]) for name, section
            in zip(AIData.AI_SECTION_LIST, enemy.battle_script_data.get('ai_data') or []) if section]


# ── The notes as data, and their file ─────────────────────────────────

def to_data(enemy, decompiler=None) -> dict:
    """Every note of the monster, {} when it has none."""
    ai_notes = enemy.ai_notes
    comments, commands_by_section = {}, {}
    for section, commands in _sections(enemy):
        entries = []
        for index, command in enumerate(commands):
            if not command.notes:
                continue
            base = {"command": index, "code": _code(command, decompiler)}
            entries.extend({**base, "place": "above", "text": text} for text in command.notes.above)
            if command.notes.end:
                entries.append({**base, "place": "end", "text": command.notes.end})
            entries.extend({**base, "place": "below", "closed": closed, "text": text}
                           for closed, text in command.notes.below)
        if entries:
            comments[section] = entries
            commands_by_section[section] = " ".join(_command_hex(command) for command in commands)
    if not (ai_notes.variables or comments or ai_notes.lost):
        return {}
    data = {"version": VERSION,
            "variables": {variable: ai_notes.variables[variable] for variable in VARIABLES
                          if variable in ai_notes.variables},
            "comments": comments}
    if ai_notes.lost:
        data["lost"] = [dict(comment) for comment in ai_notes.lost]
    if commands_by_section:
        data["commands"] = commands_by_section
    return data


def apply_data(enemy, data: dict):
    """Replace every note of the monster by these ones."""
    ai_notes = AINotes()
    ai_notes.source, ai_notes.unreadable = enemy.ai_notes.source, enemy.ai_notes.unreadable
    for variable, name in data.get("variables", {}).items():
        if variable in VARIABLES:
            ai_notes.set_name(variable, name)
    ai_notes.lost = [{key: str(comment.get(key, "")) for key in ("section", "code", "text")}
                     for comment in data.get("lost", [])]
    sections = dict(_sections(enemy))
    placed = []
    for commands in sections.values():
        for command in commands:
            placed.append((command, command.notes))
            command.notes = None
    try:
        for section, entries in data.get("comments", {}).items():
            notes_by_index, code_by_index = {}, {}
            for entry in entries:
                index, text = int(entry["command"]), clean_comment(entry["text"])
                notes = notes_by_index.setdefault(index, LineNotes())
                code_by_index[index] = str(entry.get("code", ""))
                if entry["place"] == "end":
                    notes.end = text
                elif entry["place"] == "above":
                    notes.above.append(text)
                else:
                    notes.below.append((int(entry.get("closed", 0)), text))
            _place(ai_notes, section, data.get("commands", {}).get(section, "").split(), notes_by_index, code_by_index,
                   sections.get(section, []))
    except Exception:
        for command, notes in placed:
            command.notes = notes
        raise
    enemy.ai_notes = ai_notes


def notes_path(dat_path) -> pathlib.Path:
    return pathlib.Path(dat_path).with_suffix(NOTES_SUFFIX)


def load(enemy, dat_path):
    """Read the notes file of a .dat onto its parsed monster, if there is one."""
    if not _sections(enemy):
        return
    path = notes_path(dat_path)
    enemy.ai_notes.source = path
    if not path.exists():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["version"] > VERSION:
            raise ValueError("made by a newer version of the editor")
        apply_data(enemy, data)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        enemy.ai_notes.unreadable = True
        print(f"[ai notes] {path} cannot be read, its notes are not shown: {error}")


def save(enemy, dat_path, decompiler=None):
    """Write the notes next to the .dat. Without any note there is no file. A notes file that was
    never read, or could not be, is never lost: it is left alone, or kept as .bak."""
    if not _sections(enemy):
        return
    path = notes_path(dat_path)
    data = to_data(enemy, decompiler)
    ours = enemy.ai_notes.source == path and not enemy.ai_notes.unreadable
    if not data:
        if ours and path.exists():
            path.unlink()
        return
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if path.exists():
        if not enemy.ai_notes.unreadable and path.read_text(encoding="utf-8") == text:
            return
        if not ours:
            backup, number = path.with_name(path.name + ".bak"), 1
            while backup.exists():
                number += 1
                backup = path.with_name(f"{path.name}.bak{number}")
            path.rename(backup)
    path.write_text(text, encoding="utf-8", newline="\n")
    enemy.ai_notes.source, enemy.ai_notes.unreadable = path, False
