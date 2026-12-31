# test_code_byte_generator.py
"""
Tests for AI Code Generator.
Tests that AST nodes are correctly converted to FF8 bytecode.
"""
import pathlib

import pytest

from FF8GameData.dat.daterrors import ParamBattleTextError, ParamAptitudeError, ParamMagicIdError, ParamTargetBasicError, ParamIntError, \
    ParamMonsterAbilityError, ParamLocalVarError, ParamBattleVarError, ParamGlobalVarError, ParamTargetSlotError, ParamBoolError, \
    ParamAttackAnimationError, ParamInt16Error, ParamActivateError, ParamSceneOutSlotIdError, ParamMagicTypeError, ParamGfError, \
    ParamSlotIdEnableError, \
    ParamCardError, ParamItemError, ParamSlotIdError, ParamScanTextError, ParamTargetAdvanceGenericError, SubjectIdError, \
    SubjectComparatorError, SubjectTeamError
from FF8GameData.gamedata import GameData
from Ifrit.IfritAI.AICompiler.AICompiler import AICompiler


class TestAICompiler:
    """Test suite for AI Code Generator"""

    @pytest.fixture
    def compiler(self):
        """Create a Lark parser using the grammar from AICompiler"""
        from Ifrit.IfritAI.AICompiler.AICompiler import AICompiler

        # Use the actual grammar from AICompiler
        battle_text = ["First battle text", "Second battle text", "Third battle text", "“I'm  done for…”"]
        info_stat_data = {}  # TODO
        #game_data = GameData(os.path.join("..", "..", "..", "FF8GameData"))
        project_root = pathlib.Path(__file__).parent.parent.parent
        game_data = GameData(str(project_root / "FF8GameData"))
        game_data.load_all()
        compiler = AICompiler(game_data, battle_text, info_stat_data)
        return compiler


    def test_stop(self, compiler: AICompiler):
        source_code_raw = \
            """
            stop;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_print(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            print(1);
            """
        ## Type data
        source_code_type = \
            """
            print("Second battle text");
            """
        ## Error data
        source_code_error = \
            """
            print("Text not existing");
            """
        # The expected output
        expected = [0x01, 0x01, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

    def test_print_text_id_not_in_the_file(self, compiler: AICompiler):
        """A numeric text id compiles even when the file does not hold that text: a new c0m file
        (Cronos c0m145) has no texts until its xlsx fills them in. A text given by name still has
        to exist."""
        assert compiler.compile("print(11);") == [0x01, 11, 0, 0]
        assert compiler.compile("printWithDelay(11, 5);") == [34, 11, 5, 0]
        with pytest.raises(ParamBattleTextError):
            compiler.compile('print("Text not existing");')

    def test_print_double_space(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            print(3);
            """
        ## Type data
        source_code_type = \
            """
            print("“I'm  done for…”");
            """
        # The expected output
        expected = [0x01, 0x03, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_prepareMagic(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            prepareMagic(1);
            """
        ## Type data
        source_code_type = \
            """
            prepareMagic(Fire);
            """
        ## Error data
        source_code_error = \
            """
            prepareMagic(Tutu);
            """
        # The expected output
        expected = [3, 1, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamMagicIdError):
            compiler.compile(source_code_error)

    def test_target(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            target(1);
            """
        ## Type data
        source_code_type = \
            """
            target(Zell);
            """
        ## Error data
        source_code_error = \
            """
            target(Tutu);
            """
        # The expected output
        expected = [4, 1, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamTargetBasicError):
            compiler.compile(source_code_error)

    def test_prepareAnim(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            prepareAnim(1);
            """
        ## Type data
        source_code_type = \
            """
            prepareAnim(1);
            """
        ## Error data
        source_code_error = \
            """
            prepareAnim(-10);
            """
        # The expected output
        expected = [5, 1, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamIntError):
            compiler.compile(source_code_error)

    def test_usePrepared(self, compiler: AICompiler):
        source_code_raw = \
            """
            usePrepared;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [6, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_prepareMonsterAbility(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            prepareMonsterAbility(3);
            """
        ## Type data
        source_code_type = \
            """
            prepareMonsterAbility("Attack (Cronos)");
            """
        ## Error data
        source_code_error = \
            """
            prepareMonsterAbility(Tutu);
            """
        # The expected output
        expected = [7, 3, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamMonsterAbilityError):
            compiler.compile(source_code_error)

    def test_die(self, compiler: AICompiler):
        source_code_raw = \
            """
            die;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [8, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_setHitAnim(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            setHitAnim(1);
            """
        ## Type data
        source_code_type = \
            """
            setHitAnim(1);
            """
        ## Error data
        source_code_error = \
            """
            setHitAnim(-10);
            """
        # The expected output
        expected = [9, 1, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamIntError):
            compiler.compile(source_code_error)

    def test_useRandom(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            useRandom(1,2,3);
            """
        ## Type data
        source_code_type = \
            """
            useRandom(1,2,3);
            """
        ## Error data
        source_code_error = \
            """
            useRandom(tutu, tata, toto);
            """
        # The expected output
        expected = [11, 1, 2, 3, 0, 0, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamIntError):
            compiler.compile(source_code_error)

    def test_use(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            use(1);
            """
        ## Type data
        source_code_type = \
            """
            use(1);
            """
        ## Error data
        source_code_error = \
            """
            use(tutu);
            """
        # The expected output
        expected = [12, 1, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamIntError):
            compiler.compile(source_code_error)

    def test_unknown13(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            noOp13(1);
            """
        ## Type data
        source_code_type = \
            """
            noOp13(1);
            """
        ## Error data
        source_code_error = \
            """
            noOp13(tutu);
            """
        # The expected output
        expected = [13, 1, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamIntError):
            compiler.compile(source_code_error)

    def test_var(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            var(221, 10);
            """
        ## Type data
        source_code_type = \
            """
             var(varB, 10);
            """
        ## Error data
        source_code_error = \
            """
            var(GlobalVar80, 10);
            """
        # The expected output
        expected = [14, 221, 10, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamLocalVarError):
            compiler.compile(source_code_error)

    def test_var_specialCases(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            var(221, 203);
            """
        ## Type data
        source_code_type = \
            """
             var(varB, "LAST ATTACKER SLOT ID");
            """
        # The expected output
        expected = [14, 221, 203, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_bvar(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            bvar(96, 10);
            """
        ## Type data
        source_code_type = \
            """
             bvar(BattleVar96, 10);
            """
        ## Error data
        source_code_error = \
            """
            bvar(GlobalVar80, 10);
            """
        # The expected output
        expected = [15, 96, 10, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamBattleVarError):
            compiler.compile(source_code_error)

    def test_gvar(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            gvar(80, 10);
            """
        ## Type data
        source_code_type = \
            """
             gvar(GlobalVar80, 10);
            """
        ## Error data
        source_code_error = \
            """
            gvar(BattleVar96, 10);
            """
        # The expected output
        expected = [17, 80, 10, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamGlobalVarError):
            compiler.compile(source_code_error)

    def test_add(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            add(221, 10);
            """
        ## Type data
        source_code_type = \
            """
             add(varB, 10);
            """
        ## Error data
        source_code_error = \
            """
            add(GlobalVar80, 10);
            """
        # The expected output
        expected = [18, 221, 10, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamLocalVarError):
            compiler.compile(source_code_error)

    def test_add_specialCases(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            add(221, 203);
            """
        ## Type data
        source_code_type = \
            """
             add(varB, "LAST ATTACKER SLOT ID");
            """
        # The expected output
        expected = [18, 221, 203, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_badd(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            badd(96, 10);
            """
        ## Type data
        source_code_type = \
            """
             badd(BattleVar96, 10);
            """
        ## Error data
        source_code_error = \
            """
            badd(GlobalVar80, 10);
            """
        # The expected output
        expected = [19, 96, 10, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamBattleVarError):
            compiler.compile(source_code_error)

    def test_gadd(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            gadd(80, 10);
            """
        ## Type data
        source_code_type = \
            """
             gadd(GlobalVar80, 10);
            """
        ## Error data
        source_code_error = \
            """
            gadd(BattleVar96, 10);
            """
        # The expected output
        expected = [21, 80, 10, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamGlobalVarError):
            compiler.compile(source_code_error)

    def test_recover(self, compiler: AICompiler):
        source_code_raw = \
            """
            recover;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [0x16, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_cannotEscape(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            cannotEscape(1);
            cannotEscape(0);
            """
        ## Type data
        source_code_type = \
            """
            cannotEscape(true);
            cannotEscape(false);
            """
        ## Error data
        source_code_error = \
            """
            cannotEscape(lux_is_op);
            """
        # The expected output
        expected = [23, 1, 23, 0, 0, 0, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamBoolError):
            compiler.compile(source_code_error)

    def test_printSpeed(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            printSpeed(1);
            """
        ## Type data
        source_code_type = \
            """
            printSpeed("Second battle text");
            """
        ## Error data
        source_code_error = \
            """
            printSpeed("Text not existing");
            """
        # The expected output
        expected = [24, 1, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamBattleTextError):
            compiler.compile(source_code_error)

    def test_doNothing(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            doNothing(1);
            """

        # The expected output
        expected = [25, 1, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_printAndLock(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            printAndLock(1);
            """
        ## Type data
        source_code_type = \
            """
            printAndLock("Second battle text");
            """
        ## Error data
        source_code_error = \
            """
            printAndLock("Text not existing");
            """
        # The expected output
        expected = [26, 1, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamBattleTextError):
            compiler.compile(source_code_error)

    def test_enterAlt(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            enterWithAnim(1, 0);
            """

        # The expected output
        expected = [27, 1, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_waitText(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            waitText(2);
            """

        # The expected output
        expected = [28, 2, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_leave(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            leave(200);
            """
        ## Type data
        source_code_type = \
            """
            leave(SELF);
            """
        source_code_error = \
            """
            leave(8);
            """
        # The expected output
        expected = [29, 200, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamTargetSlotError):
            compiler.compile(source_code_error)

    def test_attackAnimation(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            attackAnimation(17);
            """
        ## Type data
        source_code_type = \
            """
            attackAnimation("Elvoret Entrance");
            """
        source_code_error = \
            """
            attackAnimation("nerf lux op champ");
            """
        # The expected output
        expected = [30, 17, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamAttackAnimationError):
            compiler.compile(source_code_error)

    def test_enter(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            enter(3);
            """
        # The expected output
        expected = [31, 3, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_waitTextFast(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            waitTextFast(2);
            """
        # The expected output
        expected = [32, 2, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"


    def test_setAddr(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        compiler.game_data.load_ai_data("ai_cronos.json")
        compiler.reset_ai_data()
        source_code_raw = \
            """
            setAddr(0x01CFE93C, 0x40, 2);
            """
        # The expected output
        expected = [34,  0x3C, 0xE9, 0xCF, 0x01, 0x40, 2, 0, 0, 0, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        compiler.game_data.load_ai_data("ai_vanilla.json")
        compiler.reset_ai_data()

    def test_addCast_and_useCasts(self, compiler: AICompiler):
        """Opcodes 13 and 10 are Cronos's AddCast.dll: with its AI file they are addCast(line) and useCasts()."""
        compiler.game_data.load_ai_data("ai_cronos.json")
        compiler.reset_ai_data()
        try:
            compiled = compiler.compile(
                """
                targetBattleSlot(0);
                addCast(2);
                targetBattleSlot(1);
                addCast(2);
                useCasts();
                """)
        finally:
            compiler.game_data.load_ai_data("ai_vanilla.json")
            compiler.reset_ai_data()
        assert compiled[:9] == [43, 0, 13, 2, 43, 1, 13, 2, 10] and not any(compiled[9:])

    def test_if_last_action_result(self, compiler: AICompiler):
        """Left value 6 of ATTACKER is Cronos's AttackResult.dll: only its AI file knows it."""
        source = """
            if({}, ==, {})
            {{
                stop;
            }}
            """
        compiler.game_data.load_ai_data("ai_cronos.json")
        compiler.reset_ai_data()
        try:
            compiled = [compiler.compile(source.format("LAST_ACTION_RESULT", name))
                        for name in ("Hit", "Protected", "Shelled", "Missed", "Immune", "Reflected")]
            raw = compiler.compile(source.format("10, 6", 2).replace("==", "0"))
        finally:
            compiler.game_data.load_ai_data("ai_vanilla.json")
            compiler.reset_ai_data()
        for value, code in enumerate(compiled):
            assert code[:10] == [2, 10, 6, 0, value, 0, 4, 0, 0, 35]
        assert raw == compiled[2]
        with pytest.raises(SubjectIdError):
            compiler.compile(source.format("LAST_ACTION_RESULT", "Missed"))

    def test_printWithDelay(self, compiler: AICompiler):
        # The game reads 2 parameter bytes for opcode 34: the text, then the delay
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            printWithDelay(1, 5);
            """
        ## Type data
        source_code_type = \
            """
            printWithDelay("Second battle text", 5);
            """
        ## Error data
        source_code_error = \
            """
            printWithDelay("Text not existing", 5);
            """
        # The expected output
        expected = [34, 1, 5, 0]  # opcode, text, delay, padding to 4 bytes

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamBattleTextError):
            compiler.compile(source_code_error)

    def test_jump(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            jump(10);
            """
        ## Error data
        source_code_error = \
            """
            jump(10000000000);
            """
        # The expected output
        expected = [35, 10, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        with pytest.raises(ParamInt16Error):
            compiler.compile(source_code_error)

    def test_jump_negative(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            jump(-10);
            """
        ## Error data
        source_code_error = \
            """
            jump(-10000000000);
            """
        # The expected output
        expected = [35, 246, 255, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        with pytest.raises(ParamInt16Error):
            compiler.compile(source_code_error)

    def test_fillAtb(self, compiler: AICompiler):
        source_code_raw = \
            """
            fillAtb;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [36, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_setScanText(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            setScanText(1);
            """
        ## Type data
        source_code_type = \
            """
            setScanText("Second battle text");
            """
        ## Error data
        source_code_error = \
            """
            setScanText("Text not existing");
            """
        # The expected output
        expected = [37, 1, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamScanTextError):
            compiler.compile(source_code_error)

    def test_setScanText_255(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            setScanText(255);
            """
        ## Type data
        source_code_type = \
            """
            setScanText(255);
            """

        # The expected output
        expected = [37, 255, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_targetStatus(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            targetStatus(200, 3, 1, 0);
            """
        ## Type data
        source_code_type = \
            """
            targetStatus("ENEMY TEAM", !=, Poison, False);
            """
        ## Error data
        source_code_error = \
            """
            targetStatus(250, 3, 1, 0);
            """
        # The expected output
        expected = [38, 0, 200, 3, 1, 0, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamTargetAdvanceGenericError):
            compiler.compile(source_code_error)

    def test_autoStatus(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            autoStatus(1, 2);
            """
        ## Type data
        source_code_type = \
            """
            autoStatus(ACTIVATE, Petrify);
            """
        ## Error data
        source_code_error = \
            """
            autoStatus(2, 2);
            """
        # The expected output
        expected = [39, 2, 1, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamActivateError):
            compiler.compile(source_code_error)

    def test_statChange(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            statChange(5,6);
            """
        ## Type data
        source_code_type = \
            """
            statChange(Evade,60%);
            """
        ## Error data
        source_code_error = \
            """
            statChange(Evadeu,60%);
            """
        # The expected output
        expected = [40, 5, 6, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamAptitudeError):
            compiler.compile(source_code_error)

    def test_draw(self, compiler: AICompiler):
        source_code_raw = \
            """
            draw;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [41, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_cast(self, compiler: AICompiler):
        source_code_raw = \
            """
            cast;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [42, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_targetAllySlot(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            targetBattleSlot(1);
            """
        ## Type data
        source_code_type = \
            """
            targetBattleSlot(1);
            """
        ## Error data
        source_code_error = \
            """
            targetBattleSlot(8);
            """
        # The expected output
        expected = [43, 1, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamSlotIdError):
            compiler.compile(source_code_error)

    def test_vanish(self, compiler: AICompiler):
        source_code_raw = \
            """
            vanish;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [44, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_elemDmgMod(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            elemDmgMod(2, 100);
            """
        ## Type data
        source_code_type = \
            """
            elemDmgMod(Thunder, 800%);
            """
        ## Error data
        source_code_error = \
            """
            elemDmgMod(Turlututu, 80);
            """
        # The expected output
        expected = [45, 2, 100, 0, 0, 0, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamMagicTypeError):
            compiler.compile(source_code_error)

    def test_elemDmgMod2Bytes(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            elemDmgMod(3, 900);
            """
        ## Type data
        source_code_type = \
            """
            elemDmgMod(Earth, 0%);
            """
        # The expected output
        expected = [45, 3, 132, 3, 0, 0, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_blowAway(self, compiler: AICompiler):
        source_code_raw = \
            """
            blowAway;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [46, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_targetable(self, compiler: AICompiler):
        source_code_raw = \
            """
            targetable;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [47, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_untargetable(self, compiler: AICompiler):
        source_code_raw = \
            """
            untargetable;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [48, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_giveGF(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            giveGF(1);
            """
        ## Type data
        source_code_type = \
            """
            giveGF(Shiva);
            """
        ## Error data
        source_code_error = \
            """
            giveGF(50);
            """
        # The expected output
        expected = [49, 1, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamGfError):
            compiler.compile(source_code_error)

    def test_prepareSummon(self, compiler: AICompiler):
        source_code_raw = \
            """
            prepareSummon;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [50, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_activate(self, compiler: AICompiler):
        source_code_raw = \
            """
            activate;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [51, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_enable(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            enable(1);
            """
        ## Type data
        source_code_type = \
            """
            enable(1);
            """
        ## Error data
        source_code_error = \
            """
            enable(8);
            """
        # The expected output
        expected = [52, 1, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamSceneOutSlotIdError):
            compiler.compile(source_code_error)

    def test_loadAndTargetable(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            loadAndTargetable(209);
            """
        ## Type data
        source_code_type = \
            """
            loadAndTargetable("LAST ENABLED MONSTER");
            """
        ## Error data
        source_code_error = \
            """
            loadAndTargetable(8);
            """
        # The expected output
        expected = [53, 209, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamSlotIdEnableError):
            compiler.compile(source_code_error)

    def test_gilgamesh(self, compiler: AICompiler):
        source_code_raw = \
            """
            gilgamesh;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [54, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_giveCard(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            giveCard(2);
            """
        ## Type data
        source_code_type = \
            """
            giveCard("Bite Bug");
            """
        ## Error data
        source_code_error = \
            """
            giveCard(120);
            """
        # The expected output
        expected = [55, 2, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamCardError):
            compiler.compile(source_code_error)

    def test_giveItem(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            giveItem(2);
            """
        ## Type data
        source_code_type = \
            """
            giveItem("Potion+");
            """
        ## Error data
        source_code_error = \
            """
            giveItem(220);
            """
        # The expected output
        expected = [56, 2, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamItemError):
            compiler.compile(source_code_error)

    def test_gameOver(self, compiler: AICompiler):
        source_code_raw = \
            """
            gameOver;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [57, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_targetableSlot(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            targetableSlot(2);
            """
        ## Type data
        source_code_type = \
            """
            targetableSlot(2);
            """
        ## Error data
        source_code_error = \
            """
            targetableSlot(8);
            """
        # The expected output
        expected = [58, 2, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamSlotIdError):
            compiler.compile(source_code_error)

    def test_assignSlot(self, compiler: AICompiler):
        # First declare different source code case
        ## Raw data (already int)
        source_code_raw = \
            """
            assignSlot(2, 0);
            """
        ## Type data
        source_code_type = \
            """
            assignSlot(2, "FIRST SLOT AVAILABLE");
            """
        ## Error data
        source_code_error = \
            """
            assignSlot(8, "FIRST SLOT AVAILABLE");
            """
        # The expected output
        expected = [59, 2, 0, 0]

        # The work
        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)

        # Assert the expected result
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"
        with pytest.raises(ParamSceneOutSlotIdError):
            compiler.compile(source_code_error)

    def test_addCurrentHP(self, compiler: AICompiler):
        # The engine handler (0x489F30) reads a signed int16 LE: (int16)(b0 | b1 << 8)
        assert compiler.compile("addCurrentHP(10);") == [60, 10, 0, 0]
        assert compiler.compile("addCurrentHP(1000);") == [60, 0xE8, 0x03, 0]
        assert compiler.compile("addCurrentHP(-10);") == [60, 0xF6, 0xFF, 0]
        # addCurrentHP must not swallow the following opcode anymore
        assert compiler.compile("addCurrentHP(1); fillAtb();") == [60, 1, 0, 36, 0, 0, 0, 0]
        with pytest.raises(ParamInt16Error):
            compiler.compile("addCurrentHP(40000);")

    def test_proofOfOmega(self, compiler: AICompiler):
        source_code_raw = \
            """
            proofOfOmega;
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [61, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_html_comparator_equal(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(2, 3, 0, 0)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(RANDOM, 3, ⩵, 0)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 2, 3, 0, 0, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_html_comparator_different(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(2, 3, 3, 0)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(RANDOM, 3, ≠, 0)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 2, 3, 3, 0, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_html_comparator_inferior_equal(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(2, 3, 4, 0)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(RANDOM, 3, ≤, 0)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 2, 3, 4, 0, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_html_comparator_superior_equal(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(2, 3, 5, 0)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(RANDOM, 3, ≥, 0)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 2, 3, 5, 0, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_hp_specific_target(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(0,200, 3, 5)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(HP,Self, !=, 50%)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 0, 200, 3, 5, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_hp_generic_target(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(1,200, 1, 5)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(HP_IN,enemy_team, <, 50%)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 1, 200, 1, 5, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_rand(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(2, 3, 0, 0)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(RANDOM, 3, ==, 0)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 2, 3, 0, 0, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_enc_id(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(3, 0, 0, 1024)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(ENCOUNTER_ID, ==, 1024)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 3, 0, 0, 0, 4, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_status_specific_target(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(4, 200, 0, 1)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(STATUS, Self, ==, Poison)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 4, 200, 0, 1, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_status_generic_target(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(5, 201, 0, 3)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(STATUS_IN, ally_team, ==, Blind)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 5, 201, 0, 3, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_alive_in_team(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(6, 201, 0, 1)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(NB_ALIVE_IN, ally_team, ==, 1)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 6, 201, 0, 1, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_level(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(7, 200, 1, 10)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(LEVEL, Self, <, 10)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 7, 200, 1, 10, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_dead(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(8, 0, 0, 7)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(IN_BATTLE, ==, Edea)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 8, 0, 0, 7, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    @pytest.mark.parametrize("old, new", [
        ("if(DEAD, ==, Edea) { stop; }", "if(IN_BATTLE, ==, Edea) { stop; }"),
        ("if(STATUS_OF_ALL_IN, ENEMY_TEAM, ==, Protect) { stop; }", "if(STATUS_OF_ALL_ENEMIES, Protect) { stop; }"),
        ("if(STATUS_OF_ALL_ENEMIES, ==, Protect) { stop; }", "if(STATUS_OF_ALL_ENEMIES, Protect) { stop; }"),
        ("if(LAST_ATTACKER_cOm_ID, ==, SELF) { stop; }", "if(LAST_ATTACKER_SLOT, ==, SELF) { stop; }"),
        ("if(SPECIAL_BYTE_CHECK, ==, UNKNOWN2) { stop; }", "if(SPECIAL_BYTE_CHECK, ==, POSSESS_PHOENIX) { stop; }"),
        ("if(TonberryCount80, ==, 1) { stop; }", "if(BiggsSecondFight, ==, 1) { stop; }"),
        ("target(varC_MASK);", "target(varC_SLOT_ID);"),
    ])
    def test_old_names_still_compile(self, compiler: AICompiler, old, new):
        assert compiler.compile(old) == compiler.compile(new)

    def test_if_status_of_all_enemies(self, compiler: AICompiler):
        assert compiler.compile("if(STATUS_OF_ALL_ENEMIES, Protect) { stop; }")[:6] == [2, 20, 200, 0, 21, 0]

    @pytest.mark.parametrize("code, error", [
        ("if(STATUS_OF_ALL_ENEMIES, !=, Protect) { stop; }", SubjectComparatorError),
        ("if(ALIVE, <, Rinoa) { stop; }", SubjectComparatorError),
        ("if(STATUS_OF_ALL_IN, ALLY_TEAM, ==, Protect) { stop; }", SubjectTeamError),
    ])
    def test_condition_the_game_does_not_know(self, compiler: AICompiler, code, error):
        with pytest.raises(error):
            compiler.compile(code)

    def test_if_alive(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(9, 0, 0, 4)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(ALIVE, ==, Rinoa)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 9, 0, 0, 4, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_last_dmg_type(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(10, 0, 0, 1)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(LAST_ACTION_DAMAGE_TYPE, ==, Magical)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 10, 0, 0, 1, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_last_attacker(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(10, 1, 0, 1)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(LAST_ATTACKER, ==, Zell)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 10, 1, 0, 1, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_turn_counter(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(10, 2, 0, 2)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(SELF_TURN_COUNTER, ==, 2)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 10, 2, 0, 2, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_last_attacker_used_command_type(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(10, 3, 0, 4)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(LAST_ACTION_COMMAND, ==, Item)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 10, 3, 0, 4, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_last_action_id(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(10, 4, 0, 1)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(LAST_ACTION_ID, ==, 1)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 10, 4, 0, 1, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_last_attack_was_of_element(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(10, 5, 0, 2)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(LAST_ACTION_ELEMENT, ==, Thunder)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 10, 5, 0, 2, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_last_attacker_id(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(10, 203, 0, 200)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(LAST_ATTACKER_cOm_ID, ==, Self)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 10, 203, 0, 200, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_difficulty(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(14, 200, 5, 1)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if("DIFFICULTY", >=, 1)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 14, 200, 5, 1, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_alive_in_slot(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(15, 200, 3, 4)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(ALIVE_IN_SLOT, !=, 4)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 15, 200, 3, 4, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_gender_in_team(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(16, 0, 0, 202)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(GENDER_IN_TEAM, ==, Male)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 16, 0, 0, 202, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_gforce_drawn(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(17, 200, 3, 204)
            {
                stop;
            }
            """
        # 204 here should be true
        source_code_type = \
            """
            if(GFORCE_DRAWABLE, !=)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 17, 200, 3, 204, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_var(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(222, 200, 0, 1)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(varC, Self, ==, 1)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 222, 200, 0, 1, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_bvar(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(100, 200, 2, 3)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(BATTLEVAR100, >, 3)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 100, 200, 2, 3, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_gvar(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(84, 200, 0, 1)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(FIRSTBUGSEEN, ==, 1)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 84, 200, 0, 1, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_var_of_target(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(220, 203, 0, 1)
            {
                stop;
            }
            """
        source_code_type = \
            """
            if(varA, LAST_ATTACKER, ==, 1)
            {
                stop;
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 220, 203, 0, 1, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0, 0]

        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_else(self, compiler: AICompiler):
        source_code_raw = \
            """
            if (1,200,3,4) { die(); } else { statChange(5,6); } 
            """
        source_code_type = \
            """
            if(HP_IN,ENEMY_TEAM, !=, 40%)
            {
                die;
            }
            else
            {
               statChange(Evade,60%); 
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 1, 200, 3, 4, 0, 4, 0, 8, 35, 3, 0, 40, 5, 6, 0]
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_elseif(self, compiler: AICompiler):
        source_code_raw = \
            """
            if (1,200,3,4) { die(); } elseif(220, 200, 0, 0) { die; } 
            """
        source_code_type = \
            """
            if(HP_IN,ENEMY_TEAM, !=, 40%)
            {
                die;
            }
            elseif(varA, Self, ==, 0)
            {
                die();
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = \
            [2, 1, 200, 3, 4, 0, 4, 0,
             8,
             35, 12, 0,
             2, 220, 200, 0, 0, 0, 4, 0,
             8,
             35, 0, 0, 0, 0, 0, 0]
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_elseif_else(self, compiler: AICompiler):
        source_code_raw = \
            """
            if (1,200,3,4) { die(); } elseif(220, 200, 0, 0) { die; } else { statChange(5,6); } 
            """
        source_code_type = \
            """
            if(HP_IN,ENEMY_TEAM, !=, 40%)
            {
                die;
            }
            elseif(varA, Self, ==, 0)
            {
                die();
            }
            else
            {
               statChange(Evade,60%); 
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 1, 200, 3, 4, 0, 4, 0, 8, 35, 15, 0, 2, 220, 200, 0, 0, 0, 4, 0, 8, 35, 3, 0, 40, 5, 6, 0]
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_elseif_else2(self, compiler: AICompiler):
        source_code_raw = \
            """
            if (1,200,3,4) { die(); } 
            elseif(220, 200, 0, 0) { if(220, 200, 3, 3) { die; } } 
            else { statChange(5,6); } 
            """
        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [2, 1, 200, 3, 4, 0, 4, 0, 8, 35, 26, 0, 2, 220, 200, 0, 0, 0, 15, 0,
                    2, 220, 200, 3, 3, 0, 4, 0, 8, 35, 0, 0, 35, 3, 0, 40, 5, 6, 0, 0]
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_if_elseif2_else(self, compiler: AICompiler):
        source_code_raw = \
            """
            if (1,200,3,4) { 
                die(); 
            } 
            elseif(220, 200, 0, 0) { 
                die; 
            } 
            elseif(220, 200, 0, 1) { 
                stop; 
            } 
            else{ 
                statChange(5,6); 
            } 
            """
        source_code_type = \
            """
            if(HP_IN,ENEMY_TEAM, !=, 40%)
            {
                die;
            }
            elseif(varA, Self, ==, 0)
            {
                die();
            }
            elseif(varA, Self, ==, 1)
            {
                stop();
            }
            else
            {
               statChange(Evade,60%); 
            }
            """

        code_raw_compiled = compiler.compile(source_code_raw)
        code_type_compiled = compiler.compile(source_code_type)
        expected = [
            2, 1, 200, 3, 4, 0, 4, 0,
            8,
            35, 27, 0,
            2, 220, 200, 0, 0, 0, 4, 0,
            8,
            35, 15, 0,
            2, 220, 200, 0, 1, 0, 4, 0,
            0,
            35, 3, 0,
            40, 5, 6, 0]
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    #
    # def test_if_rainbow_bug(self, compiler: AICompiler):
    #     source_code_raw = \
    #         """
    #         if(222, 200, 0, 1)
    #         {
    #             stop;
    #         }
    #         stop;
    #         stop;
    #         """
    #     source_code_type = \
    #         """
    #         if(varC, Self, ==, 1)
    #         {
    #             stop;
    #         }
    #         stop;
    #         stop;
    #         """
    #
    #     code_raw_compiled = compiler.compile(source_code_raw)
    #     code_type_compiled = compiler.compile(source_code_type)
    #     expected = [2, 222, 200, 0, 1, 0, 4, 0, 0, 35, 0, 0, 0, 0, 0]
    #
    #     assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
    #     assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_else_complexe_case_1(self, compiler: AICompiler):
        source_code_type = \
            """
            if(100, 200, 3, 99)
            {
                if(101, 200, 5, 4)
                {
                    bvar(100, 99);
                    bvar(101, 0);
                }
            }
            else
            {
                var(227, 0);
                add(227, 203);
                if(227, 200, 1, 64)
                {
                    if(6, 200, 2, 1)
                    {
                        print(0);
                        if(6, 200, 0, 3)
                        {
                            if(2, 3, 0, 0)
                            {
                                bvar(100, 0);
                            }
                            elseif(2, 2, 0, 0)
                            {
                                bvar(100, 1);
                            }
                            else
                            {
                                bvar(100, 2);
                            }
                        }
                        elseif(6, 200, 0, 2)
                        {
                            if(2, 2, 0, 0)
                            {
                                bvar(100, 0);
                            }
                            else
                            {
                                bvar(100, 1);
                            }
                        }
                    }
                }
            }
            """

        code_type_compiled = compiler.compile(source_code_type)
        expected = [2, 100, 200, 3, 99, 0, 20, 0, 2, 101, 200, 5, 4, 0, 9, 0, 15, 100, 99, 15,
                    101, 0, 35, 0, 0, 35, 100, 0, 14, 227, 0, 18, 227, 203, 2, 227, 200, 1, 64, 0,
                    86, 0, 2, 6, 200, 2, 1, 0, 75, 0, 1, 0, 2, 6, 200, 0, 3, 0, 34, 0,
                    2, 2, 3, 0, 0, 0, 6, 0, 15, 100, 0, 35, 17, 0, 2, 2, 2, 0, 0, 0,
                    6, 0, 15, 100, 1, 35, 3, 0, 15, 100, 2, 35, 28, 0, 2, 6, 200, 0, 2, 0,
                    20, 0, 2, 2, 2, 0, 0, 0, 6, 0, 15, 100, 0, 35, 3, 0, 15, 100, 1, 35,
                    0, 0, 35, 0, 0, 35, 0, 0, 0, 0, 0, 0]
        assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"

    def test_if_else_complexe_case_2(self, compiler: AICompiler):
        source_code_raw = \
            """
            if(100, 200, 3, 99)
            {
            	if(101, 200, 5, 4)
            	{
            		bvar(100, 99);
            	}
            }
            else
            {
            	var(227, 0);
            	if(227, 200, 1, 64)
            	{
            		if(6, 200, 2, 1)
            		{
            			var(220, 0);
            			if(6, 200, 0, 3)
            			{
            				if(2, 3, 0, 0)
            				{
            					bvar(100, 0);
            				}
            				elseif(2, 2, 0, 0)
            				{
            					bvar(100, 1);
            				}
            				else
            				{
            					bvar(100, 2);
            				}
            			}
            		}
            	}
            }
            """
        code_raw_compiled = compiler.compile(source_code_raw)
        expected = [2, 100, 200, 3, 99, 0, 17, 0, 2, 101, 200, 5, 4, 0, 6, 0, 15, 100, 99, 35,
                    0, 0, 35, 70, 0, 14, 227, 0, 2, 227, 200, 1, 64, 0, 59, 0, 2, 6, 200, 2,
                    1, 0, 48, 0, 14, 220, 0, 2, 6, 200, 0, 3, 0, 34, 0, 2, 2, 3, 0, 0,
                    0, 6, 0, 15, 100, 0, 35, 17, 0, 2, 2, 2, 0, 0, 0, 6, 0, 15, 100, 1,
                    35, 3, 0, 15, 100, 2, 35, 0, 0, 35, 0, 0, 35, 0, 0, 0]
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"

    def test_if_else_complexe_case_3(self, compiler: AICompiler):
        source_code_raw = """
                                if(100, 200, 3, 99)
                                {
                                    if(100, 200, 4, 2)
                                    {
                                        if(101, 200, 5, 4)
                                        {
                                            die;
                                        }
                                    }
                                    elseif(100, 200, 0, 10)
                                    {
                                        die;
                                        if(101, 200, 5, 2)
                                        {
                                            die;
                                        }
                                    }
                                    elseif(100, 200, 0, 20)
                                    {
                                        die;
                                        if(101, 200, 4, 5)
                                        {
                                            die;
                                        }
                                        elseif(101, 200, 5, 6)
                                        {
                                            die;
                                        }
                                    }
                                    elseif(100, 200, 0, 30)
                                    {
                                        die;
                                        if(101, 200, 4, 3)
                                        {
                                            die;
                                        }
                                        elseif(101, 200, 5, 6)
                                        {
                                            die;
                                        }
                                    }
                                }
                                else
                                {
                                    die;
                                    if(2, 3, 0, 0)
                                    {
                                        if(6, 201, 3, 1)
                                        {
                                            if(1, 87, 2, 0)
                                            {
                                                if(9, 0, 3, 88)
                                                {
                                                    if(227, 200, 1, 64)
                                                    {
                                                        if(6, 200, 2, 1)
                                                        {
                                                            die;
                                                            if(6, 20, 0, 3)
                                                            {
                                                                die;
                                                                if(2, 3, 0, 0)
                                                                {
                                                                    die;
                                                                }
                                                                elseif(2, 2, 0, 0)
                                                                {
                                                                    die;
                                                                }
                                                            }
                                                            elseif(6, 200, 0, 2)
                                                            {
                                                                die;
                                                                if(2, 2, 0, 0)
                                                                {
                                                                    die;
                                                                }
                                                            }
                                                        }
                                                    }
                                                    elseif(227, 200, 1, 128)
                                                    {
                                                        die;
                                                    }
                                                    elseif(227, 200, 1, 192)
                                                    {
                                                        die;
                                                    }
                                                    else
                                                    {
                                                        die;
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                                """
        source_code_type = """
                                if(BattleVar100, !=, 99)
                                {
                                    if(BattleVar100, <=, 2)
                                    {
                                        if(BattleVar101, >=, 4)
                                        {
                                            die;
                                        }
                                    }
                                    elseif(BattleVar100, ==, 10)
                                    {
                                        die;
                                        if(BattleVar101, >=, 2)
                                        {
                                            die;
                                        }
                                    }
                                    elseif(BattleVar100, ==, 20)
                                    {
                                        die;
                                        if(BattleVar101, <=, 5)
                                        {
                                            die;
                                        }
                                        elseif(BattleVar101, >=, 6)
                                        {
                                            die;
                                        }
                                    }
                                    elseif(BattleVar100, ==, 30)
                                    {
                                        die;
                                        if(BattleVar101, <=, 3)
                                        {
                                            die;
                                        }
                                        elseif(BattleVar101, >=, 6)
                                        {
                                            die;
                                        }
                                    }
                                }
                                else
                                {
                                    die;
                                    if(RANDOM, 3, ==, 0)
                                    {
                                        if(NUM_ALIVE_IN, ALLY_TEAM, !=, 1)
                                        {
                                            if(HP_IN, "G-Soldier", >,  0%)
                                            {
                                                if(ALIVE, !=, "Elite Soldier")
                                                {
                                                    if(varH, Self, <, 64)
                                                    {
                                                        if(NUM_ALIVE_IN, ENEMY_TEAM, >, 1)
                                                        {
                                                            die;
                                                            if(NUM_ALIVE_IN, ENEMY_TEAM, ==, 3)
                                                            {
                                                                die;
                                                                if(RANDOM, 3, ==, 0)
                                                                {
                                                                    die;
                                                                }
                                                                elseif(RANDOM, 2, ==, 0)
                                                                {
                                                                    die;
                                                                }
                                                            }
                                                            elseif(NUM_ALIVE_IN, ENEMY_TEAM, ==, 2)
                                                            {
                                                                die;
                                                                if(RANDOM, 2, ==, 0)
                                                                {
                                                                    die;
                                                                }
                                                            }
                                                        }
                                                    }
                                                    elseif(varH, Self, <, 128)
                                                    {
                                                        die;
                                                    }
                                                    elseif(varH, Self, <, 192)
                                                    {
                                                        die;
                                                    }
                                                    else
                                                    {
                                                        die;
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                                """

        code_raw_compiled = compiler.compile(source_code_raw)
        # code_type_compiled = compiler.compile(source_code_type)
        expected = [
            2, 100, 200, 3, 99, 0, 122, 0,
            2, 100, 200, 4, 2, 0, 15, 0,
            2, 101, 200, 5, 4, 0, 4, 0,
            8,
            35, 0, 0,
            35, 96, 0,
            2, 100, 200, 0, 10, 0, 16, 0,
            8,
            2, 101, 200, 5, 2, 0, 4, 0,
            8,
            35, 0, 0,
            35, 72, 0,
            2, 100, 200, 0, 20, 0, 28, 0,
            8,
            2, 101, 200, 4, 5, 0, 4, 0,
            8,
            35, 12, 0,
            2, 101, 200, 5, 6, 0, 4, 0,
            8,
            35, 0, 0,
            35, 36, 0,
            2, 100, 200, 0, 30, 0, 28, 0,
            8,
            2, 101, 200, 4, 3, 0, 4, 0,
            8,
            35, 12, 0,
            2, 101, 200, 5, 6, 0, 4, 0,
            8,
            35, 0, 0,
            35, 0, 0,
            35, 153, 0,  # else
            8,  # die
            2, 2, 3, 0, 0, 0, 144, 0,  # if(2, 3, 0, 0)
            2, 6, 201, 3, 1, 0, 133, 0,  # if(6, 201, 3, 1)
            2, 1, 87, 2, 0, 0, 122, 0,  # if(1, 87, 2, 0)
            2, 9, 0, 3, 88, 0, 111, 0,  # if(9, 0, 3, 88)
            2, 227, 200, 1, 64, 0, 75, 0,  # if(227, 200, 1, 64)
            2, 6, 200, 2, 1, 0, 64, 0,  # if(6, 200, 2, 1)
            8,  # die;
            2, 6, 20, 0, 3, 0, 28, 0,  # if(6, 20, 0, 3)
            8,  # die
            2, 2, 3, 0, 0, 0, 4, 0,  # if(2, 3, 0, 0)
            8,
            35, 12, 0,
            2, 2, 2, 0, 0, 0, 4, 0,  # elseif(2, 2, 0, 0)
            8,  # die;
            35, 0, 0,
            35, 24, 0,
            2, 6, 200, 0, 2, 0, 16, 0,  # elseif(6, 200, 0, 2)
            8,
            2, 2, 2, 0, 0, 0, 4, 0,
            8,
            35, 0, 0,
            35, 0, 0,
            35, 0, 0,
            35, 25, 0,
            2, 227, 200, 1, 128, 0, 4, 0,  # elseif(227, 200, 1, 128)
            8,
            35, 13, 0,
            2, 227, 200, 1, 192, 0, 4, 0,  # elseif(227, 200, 1, 192)
            8,
            35, 1, 0,
            8,
            35, 0, 0,
            35, 0, 0,
            35, 0, 0,
            35, 0, 0,
            0]
        assert code_raw_compiled == expected, f"Expected {expected}, got {code_raw_compiled}"
        # assert code_type_compiled == expected, f"Expected {expected}, got {code_type_compiled}"


if __name__ == "__main__":
    pytest.main([__file__, "-vv", "-x", "--tb=short"])  # Capture all print
    # pytest.main([__file__, "-v", "-x", "--tb=short", "-s"])
