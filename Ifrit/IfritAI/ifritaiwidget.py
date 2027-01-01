import os
from typing import List

from PyQt6.QtCore import Qt, QSize, QSettings, pyqtSignal
from PyQt6.QtGui import QIcon, QKeyEvent
from PyQt6.QtWidgets import QVBoxLayout, QWidget, QScrollArea, QPushButton, QFileDialog, QComboBox, QHBoxLayout, QLabel, \
    QColorDialog, QCheckBox, QMessageBox, QApplication

from FF8GameData.dat.commandanalyser import CommandAnalyser, CurrentIfType
from FF8GameData.gamedata import GameData
from FF8GameData.monsterdata import AIData
from Ifrit.IfritAI.AICompiler.AICompiler import AICompiler
from Ifrit.IfritAI.AICompiler.AIDecompiler import AIDecompiler
from Ifrit.IfritAI.codewidget import CodeWidget

from Ifrit.IfritAI.commandwidget import CommandWidget
from Ifrit.IfritAI.notespanel import NotesPanel
from Ifrit.ifritmanager import IfritManager
from FF8GameData.dat.sectionfiles import aifile

from FF8GameData.dat.monsteranalyser import MonsterAnalyser


class IfritAIWidget(QWidget):
    ADD_LINE_SELECTOR_ITEMS = ["Condition", "Command"]
    EXPERT_SELECTOR_ITEMS = ["User-friendly", "Hex-editor", "Raw-code", "IfritAI-code"]
    MAX_COMMAND_PARAM = 7
    MAX_OP_ID = 61
    MAX_OP_CODE_VALUE = 255
    MIN_OP_CODE_VALUE = 0

    # Any change to the AI data: a command row edited, a line added/removed with +/-, code
    # compiled, an .md imported.
    ai_edited = pyqtSignal()
    # The command rows were rebuilt (section switched, line inserted...): the new rows' controls
    # are not wired to the host's edit detection yet.
    lines_rebuilt = pyqtSignal()

    def __init__(self,  settings:QSettings, ifrit_manager:IfritManager, icon_path="Resources", game_data_folder="FF8GameData"):
        QWidget.__init__(self)
        self.settings = settings
        self.current_if_index = 0
        self.file_loaded = ""
        self.window_layout = QVBoxLayout()
        self.setLayout(self.window_layout)
        self.scroll_widget = QWidget()
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setWidget(self.scroll_widget)
        self.ifrit_manager = ifrit_manager
        self.current_if_type = CurrentIfType.NONE
        # Main window
        self.__ifrit_icon = QIcon(os.path.join(icon_path, 'ifrit.ico'))

        self.layout_main = QVBoxLayout()

        self._file_dialog_folder = ""

        self.file_dialog_export = QFileDialog()

        self.info_button = QPushButton()
        self.info_button.setIcon(QIcon(os.path.join(icon_path, 'info.png')))
        # self.info_button.setIconSize(QSize(40, 40))
        self.info_button.setIconSize(QSize(30, 30))
        self.info_button.setFixedSize(40, 40)
        self.info_button.setToolTip("Show toolmaker info")
        self.info_button.clicked.connect(self.__show_info)

        self.script_section = QComboBox()
        self.script_section.addItems(AIData.AI_SECTION_LIST)
        self.script_section.setCurrentIndex(1)
        self.script_section.activated.connect(self.__section_change)
        self.script_section.setToolTip("Enemy AI as 5 section, you can choose which one you want to edit there")

        self.button_color_picker = QPushButton()
        self.button_color_picker.setText('Color')
        self.button_color_picker.setFixedSize(40, 40)
        self.button_color_picker.clicked.connect(self.__select_color)
        self.button_color_picker.setToolTip("To choose which color to highlight the variable")

        self._import_md_button = QPushButton()
        self._import_md_button.setIcon(QIcon(os.path.join(icon_path, 'md_upload.png')))
        self._import_md_button.setIconSize(QSize(30, 30))
        self._import_md_button.setFixedSize(40, 40)
        self._import_md_button.setToolTip("This allow to import AI from md files")
        self._import_md_button.clicked.connect(self._load_md_file)
        self._import_md_button.setEnabled(False)
        self._import_md_folder = ""

        self._export_md_button = QPushButton()
        self._export_md_button.setIcon(QIcon(os.path.join(icon_path, 'md_save.png')))
        self._export_md_button.setIconSize(QSize(30, 30))
        self._export_md_button.setFixedSize(40, 40)
        self._export_md_button.setToolTip("This allow to export AI to md files")
        self._export_md_button.clicked.connect(self._export_md_file)
        self._export_md_button.setEnabled(False)
        self._export_md_folder = ""

        self.notes_panel = NotesPanel(self.ifrit_manager, parent=self)
        self.notes_panel.changed.connect(self._notes_changed)
        self.notes_button = QPushButton("Variables")
        self.notes_button.setCheckable(True)
        self.notes_button.setToolTip("Give a name to the variables this monster uses: its own (varA to varH) and the battle ones (BattleVar96 to 103)")
        self.notes_button.toggled.connect(self._show_notes_panel)
        self.notes_button.setChecked(self.settings.value("ifrit/AI/show_variables", defaultValue=False, type=bool))
        self.notes_panel.setVisible(self.notes_button.isChecked())

        expert_tooltip_text = "IfritAI offer 4 different mod of editing:<br/>" + \
                              "<b><u>" + self.EXPERT_SELECTOR_ITEMS[0] + ":</u></b> For modifying having a set of expected value<br/>" + \
                              "<b><u>" + self.EXPERT_SELECTOR_ITEMS[1] + ":</u></b> For modifying directly the hex<br/>" + \
                              "<b><u>" + self.EXPERT_SELECTOR_ITEMS[2] + ":</u></b> For getting raw function with list of value<br/>" + \
                              "<b><u>" + self.EXPERT_SELECTOR_ITEMS[3] + ":</u></b> AI editor with IfritAI language. " + \
                              "Write // before a comment, then press Compile: it is saved with the file."
        self.expert_selector_title = QLabel("Expert mode: ")
        self.expert_selector_title.setToolTip(expert_tooltip_text)
        self.expert_selector = QComboBox()
        self.expert_selector.addItems(self.EXPERT_SELECTOR_ITEMS)
        self.expert_selector.setCurrentIndex(self.settings.value("ifrit/AI/expert_selector", defaultValue=4, type=int))
        self.expert_selector.activated.connect(self.__change_expert)

        self.expert_layout = QHBoxLayout()
        self.expert_layout.addWidget(self.expert_selector_title)
        self.expert_layout.addWidget(self.expert_selector)
        self.expert_selector.setToolTip(expert_tooltip_text)

        self.hex_selector = QCheckBox()
        self.hex_selector.setChecked(self.settings.value("ifrit/AI/hex_selector", defaultValue=False, type=bool))
        self.hex_selector.setText("Hex value")
        self.hex_selector.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.hex_selector.toggled.connect(self.__change_hex)
        self.hex_selector.setToolTip("Change all int value to hex value. Doesn't work on IfritAI code")


        self.layout_top = QHBoxLayout()
        self.layout_top.addWidget(self.info_button)
        self.layout_top.addWidget(self.button_color_picker)
        self.layout_top.addWidget(self._import_md_button)
        self.layout_top.addWidget(self._export_md_button)
        self.layout_top.addLayout(self.expert_layout)
        self.layout_top.addWidget(self.hex_selector)
        self.layout_top.addWidget(self.script_section)
        self.layout_top.addWidget(self.notes_button)
        self.layout_top.addStretch(1)

        self.code_widget = CodeWidget(self.ifrit_manager.game_data, current_ai_section=self.script_section.currentIndex(), ifrit_manager=self.ifrit_manager, expert_level=self.expert_selector.currentIndex(),
                                      code_changed_hook=self.code_expert_changed_hook)
        self.code_widget.hide()

        self.main_horizontal_layout = QHBoxLayout()
        self.main_horizontal_layout.addWidget(self.code_widget)

        # The main horizontal will be for code expert, when ai layout will be for others

        self.ai_layout = QVBoxLayout()
        self.main_horizontal_layout.addLayout(self.ai_layout)
        self.ai_layout.addLayout(QHBoxLayout())
        self.ai_layout.addStretch(1)
        self.command_line_widget = []
        self.ai_line_layout = []
        self.add_button_widget = []
        self.remove_button_widget = []

        self.window_layout.addLayout(self.layout_top)
        self.window_layout.addWidget(self.notes_panel)
        self.window_layout.addWidget(self.scroll_area)
        self.scroll_widget.setLayout(self.layout_main)
        self.layout_main.addLayout(self.main_horizontal_layout)

        self.__hide_show_expert()
        # self.show()

    def keyPressEvent(self, event: QKeyEvent):
        # 1. Check if the key combination is exactly Ctrl + C
        # Note: PyQt6 requires full Enum paths
        is_ctrl_c = (event.modifiers() == Qt.KeyboardModifier.ControlModifier and
                     event.key() == Qt.Key.Key_C)
        # 2. Check your specific business logic condition (Index 1)
        if is_ctrl_c and self.expert_selector.currentIndex() == 1 and self.file_loaded:
            self._copy_hex()
            # Mark the event as handled so it doesn't trigger default behavior
            event.accept()
            return

            # 3. Fallback: If conditions aren't met, pass the event to the parent class
        # This ensures Ctrl+C still works normally for other widgets/cases
        super().keyPressEvent(event)

    def _copy_hex(self):
        clipboard = QApplication.clipboard()

        hex_data = self.ifrit_manager.enemy.battle_script_data['ai_data'][self.script_section.currentIndex()]['bytecode']
        clipboard.setText(str(hex_data))

    def __show_info(self):
        message_box = QMessageBox()
        message_box.setText(f"Tool done by <b>Hobbitdur</b>.<br/>"
                            f"You can support me on <a href='https://www.patreon.com/HobbitMods'>Patreon</a>.<br/>"
                            f"Special thanks to :<br/>"
                            f"&nbsp;&nbsp;-<b>Nihil</b> for beta testing and finding unknown values.<br/>"
                            f"&nbsp;&nbsp;-<b>myst6re</b> for all the retro-engineering.<br/>"
                            f"For more info on the command, you can check the <a href=\"https://hobbitdur.github.io/FF8ModdingWiki/technical-reference/battle/battle-scripts/\">wiki</a>.")
        message_box.setIcon(QMessageBox.Icon.Information)
        message_box.setWindowIcon(self.__ifrit_icon)
        message_box.setWindowTitle("IfritAI - Info")
        message_box.exec()

    def code_expert_changed_hook(self, command_list: List[CommandAnalyser]):
        command_list_from_widget = [command_widget.get_command() for command_widget in self.command_line_widget]
        delete_data = False
        for command in command_list_from_widget:
            self.__remove_line(command, delete_data=delete_data)
        for command in command_list:
            self.__append_line(new_command=command, create_data=delete_data)
        self.__change_expert()
        self.__hide_show_expert()
        self.notes_panel.refresh()   # the code may have named a variable
        self.lines_rebuilt.emit()
        self.ai_edited.emit()   # compiled code replaced the section's commands

    def _show_notes_panel(self, shown):
        self.notes_panel.setVisible(shown)
        self.settings.setValue("ifrit/AI/show_variables", shown)

    def _notes_changed(self):
        """A variable was named: show it in the rows and in the code. Code being typed is kept as it
        is (it compiles with the old name too) and shows the new one once compiled."""
        for command_widget in self.command_line_widget:
            command_widget.set_text(self.ifrit_manager.enemy.ai_notes)
        if not self.code_widget.has_uncompiled_code():
            scroll_bar = self.code_widget.code_area_widget.verticalScrollBar()
            position = scroll_bar.value()
            self._set_text_expert()
            scroll_bar.setValue(position)
        self.ai_edited.emit()

    def __hide_show_expert(self):
        expert_chosen = self.expert_selector.currentIndex()
        if expert_chosen in (2, 3):  # Expert mode
            self.code_widget.show()
            for i in range(len(self.add_button_widget)):
                self.add_button_widget[i].hide()
            for i in range(len(self.remove_button_widget)):
                self.remove_button_widget[i].hide()
        else:
            self.code_widget.hide()
            for i in range(len(self.add_button_widget)):
                self.add_button_widget[i].show()
            for i in range(len(self.remove_button_widget)):
                self.remove_button_widget[i].show()
        if expert_chosen in (2, 3):
            self.hex_selector.setEnabled(False)
            for i in range(len(self.command_line_widget)):
                self.command_line_widget[i].hide()
        else:
            self.hex_selector.setEnabled(True)
            for i in range(len(self.command_line_widget)):
                self.command_line_widget[i].show()

    def __change_expert(self):
        expert_chosen = self.expert_selector.currentIndex()
        for line in self.command_line_widget:
            line.change_expert(expert_chosen)
        self.__hide_show_expert()
        self._set_text_expert()
        self.settings.setValue("ifrit/AI/expert_selector", expert_chosen)

    def _set_text_expert(self):
        expert_chosen = self.expert_selector.currentIndex()
        command_list = [command_widget.get_command() for command_widget in self.command_line_widget]
        if expert_chosen == 2:  # Raw data
            self.code_widget.set_text_from_command(command_list)
        #elif expert_chosen == 3:  # IfritAI legacy language
        #    self.code_widget.set_ifrit_ai_legacy_code_from_command(command_list)
        elif expert_chosen == 3:  # IfritAI language
            self.code_widget.set_ifrit_ai_code_from_command(command_list, self.ifrit_manager.decompiler, self.ifrit_manager.enemy.ai_notes)
        if expert_chosen in (2, 3):
            self.code_widget.change_expert_level(expert_chosen, self.script_section.currentIndex())

    def __change_hex(self):
        hex_chosen = self.hex_selector.isChecked()
        self.code_widget.change_hex(hex_chosen)
        for line in self.command_line_widget:
            line.change_print_hex(hex_chosen)
        self.settings.setValue("ifrit/AI/hex_selector", self.hex_selector.isChecked())

    def __select_color(self):
        color = QColorDialog.getColor()
        if color.isValid():
            self.ifrit_manager.game_data.color = color.name()
            for command_widget in self.command_line_widget:
                command_widget.get_command().set_color(color.name())
                command_widget.set_text()

    def __save_file(self):
        self.__section_change()

    def __section_change(self):
        self.__clear_lines(delete_data=False)
        self.__setup_section_data()

    def __append_line(self, new_command: CommandAnalyser = None, create_data=True):
        if not new_command:
            new_command = CommandAnalyser(0, [], self.ifrit_manager.game_data, info_stat_data=self.ifrit_manager.enemy.info_stat_data,
                                          battle_text=self.ifrit_manager.enemy.battle_script_data['battle_text'], line_index=len(self.command_line_widget),
                                          current_if_type=self.current_if_type)
            self.current_if_type = new_command.get_current_if_type()
        if create_data:
            self.ifrit_manager.enemy.append_command(self.script_section.currentIndex(), new_command)

        self.__add_line(new_command)
        self.__compute_if()

    def __insert_line(self, current_line_command: CommandAnalyser = None, new_command: CommandAnalyser = None, create_data=True):
        # As we are inserting, moving all lines by 1
        if current_line_command:
            index_insert = current_line_command.line_index
            for index, command_widget in enumerate(self.command_line_widget):
                if command_widget.get_command().line_index >= current_line_command.line_index:
                    command_widget.get_command().line_index += 1
        else:
            index_insert = 0

        if not new_command:  # Shouldn't need the current if type
            new_command = CommandAnalyser(0, [], self.ifrit_manager.game_data, info_stat_data=self.ifrit_manager.enemy.info_stat_data,
                                          battle_text=self.ifrit_manager.enemy.battle_script_data['battle_text'], line_index=index_insert)

        if create_data:
            self.ifrit_manager.enemy.insert_command(self.script_section.currentIndex(), new_command, index_insert)

        self.__add_line(new_command)
        self.__compute_if()
        self.lines_rebuilt.emit()
        if create_data:
            self.ai_edited.emit()

    def __add_line(self, command: CommandAnalyser):
        # Add the + button
        add_button = QPushButton()
        add_button.setText("+")
        add_button.setFixedSize(40, 40)
        add_button.clicked.connect(lambda: self.__insert_line(command, create_data=True))
        remove_button = QPushButton()
        remove_button.setText("-")
        remove_button.setFixedSize(40, 40)
        remove_button.clicked.connect(lambda: self.__remove_line(command, delete_data=True))
        # Creating new element to list
        self.add_button_widget.insert(command.line_index, add_button)
        self.remove_button_widget.insert(command.line_index, remove_button)
        command_widget = CommandWidget(command, self.expert_selector.currentIndex(), self.hex_selector.isChecked(),
                                       self.ifrit_manager.enemy.ai_notes)
        command_widget.op_id_changed_signal_emitter.op_id_signal.connect(self.__compute_if)
        command_widget.op_id_changed_signal_emitter.data_edited.connect(self.ai_edited)
        self.command_line_widget.insert(command.line_index, command_widget)

        # Adding widget to layout
        self.ai_line_layout.insert(command.line_index, QHBoxLayout())
        self.ai_line_layout[command.line_index].addWidget(self.add_button_widget[command.line_index])
        self.ai_line_layout[command.line_index].addWidget(self.remove_button_widget[command.line_index])
        self.ai_line_layout[command.line_index].addWidget(self.command_line_widget[command.line_index])
        # Adding to the "main" layout
        self.ai_layout.insertLayout(command.line_index, self.ai_line_layout[command.line_index])

    def __pop_command_widget(self, delete_data=True):
        self.__remove_line(self.command_line_widget[-1].command, delete_data=delete_data)

    def __remove_line(self, command, delete_data=True):
        # Removing the widget
        index_to_remove = -1

        # Updating the line index of all command widget
        for index, command_widget in enumerate(self.command_line_widget):
            if command_widget.get_command().line_index == command.line_index:
                index_to_remove = index
            elif command_widget.get_command().line_index > command.line_index:
                command_widget.get_command().line_index -= 1
        if delete_data:
            self.ifrit_manager.enemy.remove_command(self.script_section.currentIndex(), index_to_remove)

        self.add_button_widget[index_to_remove].deleteLater()
        self.add_button_widget[index_to_remove].setParent(None)
        self.remove_button_widget[index_to_remove].deleteLater()
        self.remove_button_widget[index_to_remove].setParent(None)
        self.command_line_widget[index_to_remove].deleteLater()
        self.command_line_widget[index_to_remove].setParent(None)
        # Deleting element from list
        del self.add_button_widget[index_to_remove]
        del self.remove_button_widget[index_to_remove]
        del self.command_line_widget[index_to_remove]
        del self.ai_line_layout[index_to_remove]
        self.ai_layout.takeAt(index_to_remove)

        self.__compute_if()
        if delete_data:
            self.ai_edited.emit()

    def __clear_layout_except_item(self, layout):
        if layout:
            for i in reversed(range(layout.count())):
                item = layout.takeAt(i)
                widget = item.widget()
                sub_layout = item.layout()
                if sub_layout:
                    self.__clear_layout_except_item(sub_layout)
                    layout.removeItem(sub_layout)
                elif widget:
                    widget.setParent(None)
                    widget.deleteLater()

    def __compute_if(self):
        array_sorted = self.qsort_command_widget(self.command_line_widget)
        if_index = 0
        for command_widget in array_sorted:
            if command_widget.get_command().get_id() == 35:
                if command_widget.get_command().get_op_code()[0] == 0 or command_widget.get_command().get_op_code()[0] == 3:
                    if_index -= 1
            #command_widget.set_if_index(if_index)
            if command_widget.get_command().get_id() == 2:
                if_index += 1

    def __reset_if(self):
        for command_widget in self.command_line_widget:
            command_widget.set_if_index(0)

    def load_file(self, path: str):
        self.__load_file(path)

    def save_file(self):
        self.__save_file()

    def qsort_command_widget(self, inlist: [CommandWidget]):
        if inlist == []:
            return []
        else:
            pivot = inlist[0]
            lesser = self.qsort_command_widget(
                [x for x in inlist[1:] if x.get_command().line_index < pivot.get_command().line_index])
            greater = self.qsort_command_widget(
                [x for x in inlist[1:] if x.get_command().line_index >= pivot.get_command().line_index])
            return lesser + [pivot] + greater

    def __load_file(self, file_to_load: str):
        if file_to_load:
            self._import_md_button.setEnabled(True)
            self._export_md_button.setEnabled(True)
            self.__clear_lines(delete_data=False)
            self.__setup_section_data()


    def __clear_lines(self, delete_data=False):
        command_list = [x.get_command() for x in self.command_line_widget]
        i=0
        for command in command_list:
            self.__remove_line(command, delete_data)
            i+=1

    def __setup_section_data(self):
        line_index = 0
        index_section = AIData.AI_SECTION_LIST.index(self.script_section.currentText())
        if self.ifrit_manager.enemy.battle_script_data['ai_data']:
            for command in self.ifrit_manager.enemy.battle_script_data['ai_data'][index_section]["command"]:
                command.line_index = line_index
                command.set_color(AIData.COLOR)
                self.__append_line(command, create_data=False)
                line_index += 1
        self.notes_panel.refresh()
        self._set_text_expert()
        self.__hide_show_expert()
        self.__compute_if()
        self.lines_rebuilt.emit()

    def _load_md_file(self):
        md_file_to_load = self.file_dialog_export.getOpenFileName(parent=self, caption="Md file to import", filter="*.md", directory=self._import_md_folder)[0]
        # md_file_to_load = os.path.join("../Cronos/md_file", "c0m001.md")  # For developing faster
        if md_file_to_load:
            self._import_md_folder = os.path.dirname(md_file_to_load)
            self.__clear_lines(delete_data=False)
            self.create_ai_data_from_md(md_file_to_load, self.ifrit_manager.game_data, self.ifrit_manager.enemy, self.ifrit_manager.enemy.battle_script_data['ai_data'], self.expert_selector.currentIndex(),self.ifrit_manager.compiler, self.ifrit_manager.decompiler)
            self.ifrit_manager.enemy.ai = self.ifrit_manager.enemy.battle_script_data['ai_data']
            self.__setup_section_data()
            self.ai_edited.emit()

    @staticmethod
    def create_ai_data_from_md(md_file: str, game_data:GameData, enemy: MonsterAnalyser, ai_data, current_index, compiler:AICompiler, decompiler:AIDecompiler):
        if md_file:
            with open(md_file, 'r', encoding='utf-8') as file:
                content = file.read()
            aifile.replace_ai(enemy, content, [aifile.compile_code(code, compiler, decompiler)
                                               for code in aifile.md_to_code_blocks(content)])



    def _export_md_file(self):
        default_name = self.ifrit_manager.enemy.origin_file_name.replace('.dat', '.md')
        md_file_to_export = self.file_dialog_export.getSaveFileName(parent=self, caption="Md file to save", directory=os.path.join(self._export_md_folder, default_name))[0]
        # md_file_to_export = os.path.join("../Cronos/md_file", "c0m001.md")  # For developing faster
        if md_file_to_export:
            self.create_md_from_ai_data(md_file_to_export, self.ifrit_manager.game_data, self.ifrit_manager.enemy.battle_script_data['ai_data'], self.expert_selector.currentIndex(), self.ifrit_manager.decompiler, self.ifrit_manager.enemy.ai_notes)
            self._export_md_folder = os.path.dirname(md_file_to_export)

    @staticmethod
    def create_md_from_ai_data(md_file: str, game_data: GameData, ai_data, current_expert_index: int, decompiler: AIDecompiler,
                               ai_notes=None):
        with open(md_file, 'w', encoding='utf-8') as file:
            file.write(aifile.ai_data_to_md(ai_data, decompiler, ai_notes))




