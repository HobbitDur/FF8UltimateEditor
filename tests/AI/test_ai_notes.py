"""The notes of a monster's AI (FF8GameData/dat/ainotes.py): named variables and comments go through
the code and the notes file, and never change the bytecode."""
import json
import pathlib

import pytest

from FF8GameData.dat import ainotes
from FF8GameData.dat.ainotes import AINotes, LineNotes
from FF8GameData.dat.sectionfiles import aifile
from FF8GameData.gamedata import GameData
from FF8GameData.monsterdata import AIData
from Ifrit.IfritAI.AICompiler.AICompiler import AICompiler
from Ifrit.IfritAI.AICompiler.AIDecompiler import AIDecompiler

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent


class _Text(str):
    """A battle text."""

    def get_str(self):
        return str(self)


@pytest.fixture(scope="module")
def tools():
    game_data = GameData(str(PROJECT_ROOT / "FF8GameData"))
    game_data.load_all()
    texts = [_Text("Some text // here")]
    return AICompiler(game_data, texts, {}), AIDecompiler(game_data, texts, {})


class _Monster:
    """What ainotes needs of a MonsterAnalyser."""

    def __init__(self, tools, *codes):
        self.ai_notes = AINotes()
        codes = [*codes, *["stop();"] * (len(AIData.AI_SECTION_LIST) - len(codes))]
        self.battle_script_data = {'ai_data': [*(aifile.compile_code(code, *tools) for code in codes), {}]}

    def commands(self, section=0):
        return self.battle_script_data['ai_data'][section]["command"]

    def comments(self, section=0):
        return {index: command.notes for index, command in enumerate(self.commands(section)) if command.notes}


def _code(tools, monster, section=0):
    return tools[1].decompile_from_command_list(monster.commands(section), monster.ai_notes).replace("⩵", "==")


COMMENTED = """\
// Init of the counter
var(varA, 0); // 0 = not seen
// Two lines
// over the if
if(HP, SELF, <, 30%) // almost dead
{
    target(SELF);
    if(RANDOM, 3, ==, 0)
    {
        die();
        // end of the inner block
    }
    // end of the then block
}
// for everyone else
else // no heal
{
    var(varA, 1);
    // end of the else block
}
stop();
"""


def test_comments_keep_their_place(tools):
    monster = _Monster(tools, COMMENTED)
    assert _code(tools, monster).startswith(COMMENTED)


def test_comments_do_not_change_the_bytecode(tools):
    bare = "\n".join(line.split("//")[0] for line in COMMENTED.split("\n"))
    assert tools[0].compile(COMMENTED) == tools[0].compile(bare)
    assert tools[0].compile("var(varA, 0);\nstop(); // the end") == [14, 220, 0, 0]


@pytest.mark.parametrize("code, command, notes", [
    ("/* over\n   it */\nstop();", 0, LineNotes(above=["over", "it"])),
    ("// only", 0, LineNotes(above=["only"])),
    ("if(VARA, SELF, ==, 1) { // same line\ndie(); }", 0, LineNotes(end="same line")),
    ("if(VARA, SELF, ==, 1)\n{ // opened\ndie(); }", 1, LineNotes(above=["opened"])),
    ("if(VARA, SELF, ==, 1)\n{\ndie();\n}\nelseif(VARA, SELF, ==, 2) // second\n{\ndie();\n}", 3, LineNotes(end="second")),
])
def test_other_ways_to_write_a_comment(tools, code, command, notes):
    assert _Monster(tools, code).comments() == {command: notes}


def test_a_comment_keeps_the_bytes(tools):
    """The compiler writes as few final stops as it can, and 0 in a parameter the game does not read;
    the game's own files do not."""
    def section(bytecode, loaded=None):
        return {"bytecode": loaded or bytecode, "command": tools[1].decompile_bytecode_to_command_list(bytecode)}

    def compiled(code, old=None):
        return aifile.compile_code(code, *tools, old)["bytecode"]

    stops = [8, 0, 0, 0, 0, 0, 0, 0]
    assert compiled("die(); // x\nstop();", section(stops)) == stops
    assert compiled("setHitAnim(1); // x\nstop();", section(stops)) == [9, 1, 0, 0]
    unread = [2, 9, 200, 3, 4, 0, 4, 0, 8, 35, 0, 0, 0, 0, 0, 0]
    code = "// x\n" + tools[1].decompile_from_command_list(section(unread)["command"])
    assert compiled(code)[2] == 0
    assert compiled(code, section(unread)) == unread
    # A size that is not a multiple of 4: kept when the file has it, corrected when a row edit made it
    assert compiled("die(); // x\nstop();", section([8, 0, 0])) == [8, 0, 0]
    assert compiled("die(); // x\nstop();", section([8, 0, 0], loaded=[8, 0, 0, 0])) == [8, 0, 0, 0]


def test_slashes_in_a_text_are_not_a_comment(tools):
    monster = _Monster(tools, 'print("Some text // here"); // said once')
    assert monster.commands()[0].get_op_code() == [0]
    assert monster.comments() == {0: LineNotes(end="said once")}


def test_generated_comment_is_not_kept(tools):
    code = tools[1].decompile_from_command_list(_Monster(tools, "print(0);").commands())
    assert "// (Some text // here)" in code
    assert _Monster(tools, code).comments() == {}
    line = code.split("\n")[0]
    for written in (line + " // mine", line + " mine"):
        monster = _Monster(tools, written)
        assert monster.comments() == {0: LineNotes(end="mine")}
        assert _code(tools, monster).split("\n")[0] == line + " // mine"
    # The ability was changed in the line, which still says the old one
    old = "// (Low - Fire | Med - Fire | High - Fire)"
    assert _Monster(tools, f"prepareAnim(2); {old} // mine").comments() == {0: LineNotes(end="mine")}
    assert _Monster(tools, f"prepareAnim(2); {old}").comments() == {}


def test_variable_names(tools):
    monster = _Monster(tools, """
        var(varA, 0);
        add(varC, 1);
        target(VARC_SLOT_ID);
        if(VARA, SELF, ==, 1) { die(); }
        if(VARA, LAST_ATTACKER, ==, 1) { die(); }""")
    monster.ai_notes.set_name("varA", "Dégâts reçus !")
    monster.ai_notes.set_name("varC", "Medic")
    assert monster.ai_notes.variables == {"varA": "Degats_recus", "varC": "Medic"}
    code = _code(tools, monster)
    for line in ("var(varA_Degats_recus, 0);", "add(varC_Medic, 1);", "target(varC_Medic_SLOT_ID)",
                 "if(VARA_DEGATS_RECUS, SELF, ==, 1)", "if(VARA, LAST_ATTACKER, ==, 1)"):
        assert line.lower() in code.lower(), code
    bare = tools[1].decompile_from_command_list(monster.commands())
    assert "MEDIC" not in bare.upper()                       # names do not stay on the commands
    assert tools[0].compile(code) == tools[0].compile(bare)


def test_battle_variable_names(tools):
    monster = _Monster(tools, "bvar(BattleVar100, 99);\nbadd(BattleVar101, 1);\nif(BATTLEVAR100, ==, 1) { die(); }")
    monster.ai_notes.set_name("BattleVar100", "Coordination mode")
    code = _code(tools, monster)
    assert code.startswith("bvar(BattleVar100_Coordination_mode, 99);\nbadd(BattleVar101, 1);\n"
                           "if(BATTLEVAR100_COORDINATION_MODE, ==, 1)\n")
    assert tools[0].compile(code) == tools[0].compile(tools[1].decompile_from_command_list(monster.commands()))
    rows = [ainotes.named_text(command, monster.ai_notes, command.get_text()) for command in monster.commands()[:3]]
    assert "BattleVar100_Coordination_mode" in rows[0] and "BattleVar101 " in rows[1]
    assert "BATTLEVAR100_COORDINATION_MODE" in rows[2]
    notes = AINotes()
    ainotes.adopt_names(notes, code)
    assert notes.variables == {"BattleVar100": "Coordination_mode"}


def test_code_names_an_unnamed_variable():
    notes = AINotes()
    notes.set_name("varB", "Kept")
    ainotes.adopt_names(notes, "var(varA_DamageType, 0);\nadd(varB_Other, 1);\nvar(varC, 2);")
    assert notes.variables == {"varA": "DamageType", "varB": "Kept"}


def _reload(tools, monster, tmp_path, *codes):
    """Save the notes, then load them on the monster as `codes` make it."""
    ainotes.save(monster, tmp_path / "c0m010.dat", tools[1])
    loaded = _Monster(tools, *codes)
    ainotes.load(loaded, tmp_path / "c0m010.dat")
    return loaded


def test_notes_file(tools, tmp_path):
    monster = _Monster(tools, COMMENTED, "die(); // in another section")
    monster.ai_notes.set_name("varA", "Seen")
    loaded = _reload(tools, monster, tmp_path, COMMENTED, "die();")
    data = json.loads((tmp_path / "c0m010.ai-notes.json").read_text(encoding="utf-8"))
    assert data["variables"] == {"varA": "Seen"}
    assert data["comments"]["Enemy turn"] == [{"command": 0, "code": "die()", "place": "end", "text": "in another section"}]
    assert loaded.comments() == monster.comments() and loaded.comments(1) == monster.comments(1)
    assert loaded.ai_notes.variables == monster.ai_notes.variables and not loaded.ai_notes.lost
    assert ainotes.to_data(loaded, tools[1]) == data


def test_comments_follow_their_command_when_the_dat_changed(tools, tmp_path):
    monster = _Monster(tools, """
        setHitAnim(1); // first
        if(RANDOM, 3, ==, 0) // one in three
        { die(); }
        prepareAnim(2); // the anim
        target(SELF); // gone""")
    loaded = _reload(tools, monster, tmp_path, """
        statChange(SPEED, 100%);
        setHitAnim(1);
        if(RANDOM, 3, ==, 0) { die(); setHitAnim(4); }
        prepareAnim(3);""")
    by_code = {(command.get_id(), *command.get_op_code()[:3]): command.notes.end for command in loaded.commands() if command.notes}
    assert by_code == {(9, 1): "first", (2, 2, 3, 0): "one in three", (5, 3): "TO CHECK: the anim"}
    assert loaded.ai_notes.lost == [{"section": "Init code", "code": "target(SELF)", "text": "gone"}]


def test_without_notes_there_is_no_file(tools, tmp_path):
    path = tmp_path / "c0m010.ai-notes.json"
    monster = _Monster(tools, "die(); // x")
    ainotes.load(monster, tmp_path / "c0m010.dat")
    ainotes.save(monster, tmp_path / "c0m010.dat", tools[1])
    assert path.exists()
    ainotes.set_end_comment(monster.commands()[0], "")
    ainotes.save(monster, tmp_path / "c0m010.dat", tools[1])
    assert not path.exists()


def test_notes_that_were_not_read_are_never_lost(tools, tmp_path):
    path = tmp_path / "c0m010.ai-notes.json"
    path.write_text("{ broken", encoding="utf-8")
    monster = _Monster(tools, "die();")
    ainotes.save(monster, tmp_path / "c0m010.dat", tools[1])         # never loaded
    ainotes.load(monster, tmp_path / "c0m010.dat")
    assert monster.ai_notes.unreadable
    ainotes.save(monster, tmp_path / "c0m010.dat", tools[1])
    assert path.read_text(encoding="utf-8") == "{ broken"
    ainotes.set_end_comment(monster.commands()[0], "new")
    ainotes.save(monster, tmp_path / "c0m010.dat", tools[1])
    assert (tmp_path / "c0m010.ai-notes.json.bak").read_text(encoding="utf-8") == "{ broken"
    assert json.loads(path.read_text(encoding="utf-8"))["comments"]


def test_ai_md(tools):
    monster = _Monster(tools, "var(varA, 0); // a < b <i> & ```")
    monster.ai_notes.set_name("varA", "Seen")
    md = aifile.ai_data_to_md(monster.battle_script_data['ai_data'], tools[1], monster.ai_notes)
    assert "var(varA_Seen, 0); // a < b <i> & '''" in md
    other = _Monster(tools, "stop();")
    blocks = aifile.md_to_code_blocks(md)
    aifile.replace_ai(other, md, [aifile.compile_code(code, *tools) for code in blocks])
    assert other.ai_notes.variables == monster.ai_notes.variables
    assert other.comments() == {0: LineNotes(end="a < b <i> & '''")}
    # An md without comments keeps those of the monster
    bare = aifile.ai_data_to_md(other.battle_script_data['ai_data'], tools[1])
    assert "Seen" not in bare and "<i>" not in bare
    aifile.replace_ai(other, bare, [aifile.compile_code(code, *tools) for code in aifile.md_to_code_blocks(bare)])
    assert other.comments() == {0: LineNotes(end="a < b <i> & '''")}


def test_comment_of_a_command_that_lost_its_line(tools):
    monster = _Monster(tools, "if(VARA, SELF, ==, 1)\n{\ndie();\n}\nelse // otherwise\n{\ndie();\n}")
    commands = monster.commands()
    commands[2].set_op_code([0, 0])                # the else is now an empty jump, not written
    assert "// otherwise" in _code(tools, monster)
