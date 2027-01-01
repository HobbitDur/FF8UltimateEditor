from lark import Lark

from FF8GameData.gamedata import GameData
from Ifrit.IfritAI.AICompiler.AIAST import Block, Command, IfStatement, Value, ParamList
from Ifrit.IfritAI.AICompiler.AIASTTransformer import AIASTTransformer
from Ifrit.IfritAI.AICompiler.AICodeGenerator import AICodeGenerator
from Ifrit.IfritAI.AICompiler.AICompilerTypeResolver import AICompilerTypeResolver
from Ifrit.IfritAI.AICompiler.AIComments import statement_commands, take_comments


class AICompiler:
    grammar = r"""
            start: stmt*

            # Put if_stmt first
            ?stmt: if_stmt | command

            # Use uppercase terminals for keywords
            if_stmt: IF condition block (ELSEIF condition block)* (ELSE block)?
            condition: "(" param_list ")"

            block: "{" stmt* "}"

            command: ID ("(" param_list? ")")? ";"

            param_list: value ("," value)*
            value: ID | NUMBER | OPERATOR | STRING 

            # Terminals with fixed priorities
            IF.3: "if"
            ELSEIF.3: "elseif"
            ELSE.3: "else"

            # ID is priority 2, lower than keywords but higher than number for % cases
            ID.2: /[a-zA-Z_][a-zA-Z_0-9%]*|[0-9]+%/

            # Standard numbers
            NUMBER: /0x[0-9a-fA-F]+/ | /0b[01]+/ | /-?[0-9]+/

            # Added your special equal sign just in case
            OPERATOR: /[><!]=?|==|⩵/

            STRING: /"(?:[^"\\]|\\.)*"/

            %import common.WS
            %ignore WS
        """

    def __init__(self, game_data: GameData, battle_text=(), info_stat_data={}):
        self.game_data = game_data
        self.parser = Lark(self.grammar, start='start', parser='lalr')
        self.transformer = AIASTTransformer()
        self._battle_text = battle_text
        self._info_stat = info_stat_data
        self.type_resolver = AICompilerTypeResolver(game_data, battle_text, info_stat_data)
        self.generator = AICodeGenerator(game_data)

    def reset_ai_data(self):
        self.type_resolver.reset_type_mapping()
        self.generator.reset_opcode_map()

    def compile(self, source_code: str):
        return self.compile_with_comments(source_code)[0]

    def compile_with_comments(self, source_code: str):
        """(bytecode, [(command index, LineNotes)]): the comments have no place in the bytecode, they
        are returned with the command each one is about."""
        source_code, statement_notes = take_comments(source_code)
        source_code_cleaned = self.clean_all(source_code)
        tree = self.parser.parse(source_code_cleaned)
        ast = self.transformer.transform(tree)
        resolved_ast = self.type_resolver.resolve(ast)
        ast_rainbow_fixed = self.update_stop(resolved_ast)
        ff8_assembly = self.generator.generate(ast_rainbow_fixed)
        command_indexes = statement_commands(ast_rainbow_fixed, self.generator.opcode_map)
        # The code can end with more stops than the bytecode: theirs go to the last one
        notes_by_command = [(command_indexes[min(index, len(command_indexes) - 1)], notes)
                            for index, notes in enumerate(statement_notes) if not notes.is_empty()]
        return ff8_assembly, notes_by_command

    def clean_all(self, source_code: str):
        source_code_cleaned = self._clean_comparator(source_code)
        #source_code_cleaned = self._clean_quote(source_code_cleaned)
        return source_code_cleaned

    def _clean_comparator(self, source_code: str):
        comparator_single = self.game_data.ai_data_json["list_comparator"]
        comparator_code_expected = self.game_data.ai_data_json["list_comparator_ifritAI"]

        source_code_cleaned = str(source_code)
        for index in range(len(comparator_single)):
            source_code_cleaned = source_code_cleaned.replace(comparator_single[index], comparator_code_expected[index])
        return source_code_cleaned

    def _clean_quote(self, source_code: str):
        quote_to_be_changed = [
            "“", "”",  # U+201C, U+201D | English double quotes (curly/smart quotes)
            "«", "»",  # U+00AB, U+00BB | French/European guillemets (double angle)
            "„", "‟",  # U+201E, U+201F | Double low-9 and high-reversed-9 quotes
            "＂",      # U+FF02         | Fullwidth double quote (CJK/Asian)
            "‘", "’",  # U+2018, U+2019 | Single curly quotes / Typographic apostrophes
            "‚", "‛",  # U+201A, U+201B | Single low-9 and high-reversed-9 quotes
            "′", "″"   # U+2032, U+2033 | Prime and double prime symbols
        ]
        quote_expected = "\""
        source_code_cleaned = str(source_code)
        for index in range(len(quote_to_be_changed)):
            source_code_cleaned = source_code_cleaned.replace(quote_to_be_changed[index], quote_expected)
        return source_code_cleaned


    def set_battle_text_info_stat(self, battle_text=None, info_stat=None):
        if battle_text is not None:
            self._battle_text = battle_text
        if info_stat is not None:
            self._info_stat = info_stat
        self.type_resolver.set_battle_text_info_stat(battle_text, info_stat)

    def get_battle_text(self):
        return self._battle_text

    def get_info_stat(self):
        return self._info_stat


    def update_stop(self, ast):
        """Ensure exactly one stop at the end and size is multiple of 4"""
        # Ensure we have a Block at the top level
        if not isinstance(ast, Block):
            ast = Block(statements=[ast])

        # Ensure the top-level block ends with exactly one stop
        ast = self._ensure_top_level_stop(ast)
        # Calculate the current size
        current_size = self._calculate_tree_size(ast)
        # Add padding to make it a multiple of 4
        padding_needed = (4 - (current_size % 4)) % 4
        if padding_needed > 0:
            ast = self._add_top_level_padding(ast, padding_needed)
        return ast

    def _ensure_top_level_stop(self, block):
        """Ensure the top-level block ends with exactly one stop"""
        if not isinstance(block, Block):
            return block

        # Remove all trailing stops from the top level
        while block.statements and self._is_stop_command(block.statements[-1]):
            block.statements.pop()
        # Add exactly one stop at the end
        block.statements.append(Command('stop'))
        return block

    def _add_top_level_padding(self, block, padding_needed):
        """Add padding stops to the top-level block only"""
        # Create padding commands
        padding_stops = [Command('stop') for _ in range(padding_needed)]
        if not isinstance(block, Block):
            return block

        # Insert padding stops right before the last statement (which should be the final stop)
        if block.statements and len(block.statements) >= 1:
            block.statements[-1:-1] = padding_stops
        else:
            block.statements = padding_stops + [Command('stop')]
        return block

    def _calculate_tree_size(self, node):
        """Calculate the total size of the tree based on your rules"""
        if isinstance(node, Block):
            total = 0
            for stmt in node.statements:
                total += self._calculate_tree_size(stmt)
            return total

        elif isinstance(node, IfStatement):
            size = 8  # for the condition
            # Add size of then block (just its content, no extra for the block itself)
            size += self._calculate_tree_size(node.then_block)

            # Add size of elseif branches
            for elif_branch in node.elif_branches:
                size += 8  # for the elseif condition
                size += 3  # The jump for the elseif
                size += self._calculate_tree_size(elif_branch.block)

            # Add size of else block if present
            if node.else_block:
                size += self._calculate_tree_size(node.else_block)
                size += 3  # The jump for the else

            if not node.else_block:
                size += 3  # Need a endif in this case.
            return size

        elif isinstance(node, Command):
            size = 1  # for the command itself
            if node.params:
                size += self._calculate_tree_size(node.params)
            return size

        elif isinstance(node, Value):
            return node.size

        elif isinstance(node, ParamList):
            size = 0
            if node.params:
                for param in node.params:
                    size += self._calculate_tree_size(param)
            return size

        return 0

    def _ast_to_string(self, node, indent=0):
        """Helper to convert AST to string for #printing"""
        spaces = "  " * indent

        if isinstance(node, Block):
            result = f"{spaces}Block:\n"
            for stmt in node.statements:
                result += self._ast_to_string(stmt, indent + 1)
            return result

        elif isinstance(node, IfStatement):
            result = f"{spaces}IfStatement:\n"
            if node.condition:
                result += f"{spaces}  Condition:\n"
                result += self._ast_to_string(node.condition, indent + 2)
            result += f"{spaces}  ThenBlock:\n"
            result += self._ast_to_string(node.then_block, indent + 2)
            for i, elif_branch in enumerate(node.elif_branches):
                result += f"{spaces}  ElseIf {i}:\n"
                result += self._ast_to_string(elif_branch.block, indent + 2)
            if node.else_block:
                result += f"{spaces}  ElseBlock:\n"
                result += self._ast_to_string(node.else_block, indent + 2)
            return result

        elif isinstance(node, Command):
            params = ""
            if node.params and node.params.params:
                params = "(" + ", ".join([str(p.value) for p in node.params.params]) + ")"
            return f"{spaces}Command('{node.name}'{params})\n"

        elif isinstance(node, Value):
            return f"{spaces}Value('{node.value}')\n"

        elif isinstance(node, ParamList):
            result = f"{spaces}ParamList:\n"
            for param in node.params:
                result += self._ast_to_string(param, indent + 1)
            return result

        elif isinstance(node, list):
            result = f"{spaces}List [{len(node)} items]:\n"
            for item in node:
                result += self._ast_to_string(item, indent + 1)
            return result

        else:
            return f"{spaces}{str(node)}\n"

    def _is_stop_command(self, node):
        """Check if a node is a Command('stop')"""
        return isinstance(node, Command) and node.name.lower() == 'stop'
