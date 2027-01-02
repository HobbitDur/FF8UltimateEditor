import os
from functools import partial

from PyQt6.QtCore import QEvent, QSettings, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QScrollArea, QFileDialog, QHBoxLayout, QLabel, QComboBox, QSlider, \
    QTabWidget, QPushButton, QLineEdit, QMessageBox, QFrame, QDialog, QCheckBox, QMenu

from CCGroup import cardorder, cronoscards
from CCGroup.arrangedialog import ArrangeDialog
from CCGroup.card import Card
from CCGroup.cardwidget import CardWidget, CHANGED_COLOR, picture_size_for
from CCGroup.newcardwidget import NewCardAdapter, NewCardDialog, NewCardWidget
from CCGroup.npccardgamewidget import NpcCardGameWidget
from Common.filebinding import FileBinding
from Common.hext import parse_hext
from Common.autoimport import AutoImportSource
from Common.collapsiblesection import CollapsibleSection
from Common.fieldfolder import check_field_folder, pick_field_folder
from Common.fileregistry import FileRegistry
from FF8GameData.gamedata import GameData


class CCGroupWidget(QWidget):
    file_bindings_changed = pyqtSignal()  # the active tab changed
    # The Opened files entries of the NPC tab's two field folders.
    NPC_REGISTRY_NAME = "CCGroup field folder (edited)"
    NPC_REFERENCE_REGISTRY_NAME = "CCGroup vanilla field folder (reference)"
    # Their remembered folders (FileRegistry.last_folder keys), which Auto-upload reopens too.
    EDITED_FOLDER_KEY = "CCGroup field folder"
    REFERENCE_FOLDER_KEY = "CCGroup vanilla field folder"
    HEXT_FOLDER_KEY = "CCGroup hext"  # the same for Save and Import .hext
    HEXT_NAME_KEY = "ccgroup/hext_name_"  # + the language
    CARD_DATA_SIZE = 8
    CARDS_FILE_NAME = "Cronos cards.csv"
    CARDS_PER_LEVEL = 11  # the in-game Cards menu: levels 1 to 10, 11 cards each
    CARD_GAP = 2  # each side of the line between two cards
    FIT_KEY = "ccgroup/fit_cards"
    ARRANGE_SIZE_KEY = "ccgroup/arrange_window_size"
    GENERAL_OFFSET = 0x400000
    LANG_LIST = ["en", "fr"]
    MOD_LIST = ["Original", "Vanilla card enhanced (Cronos Team)"]

    def __init__(self, icon_path='Resources', game_data_path="FF8GameData", settings: QSettings = None,
                 file_registry=None):
        QWidget.__init__(self)

        if file_registry is None:  # Used alone, it shares its files with nobody
            file_registry = FileRegistry()
        self.file_registry = file_registry
        self.cronos_mode = file_registry.cronos_mode
        file_registry.file_closed.connect(self._on_registry_file_closed)
        if settings is None:
            settings = QSettings("HobbitDur", "FF8UltimateEditor")
        self.settings = settings

        # Window management
        self.window_layout = QVBoxLayout()
        self.setLayout(self.window_layout)
        self.tab_widget = QTabWidget()
        self.window_layout.addWidget(self.tab_widget)
        # The Card values tab: the option bar stays on top, only the card levels below it scroll.
        self.card_values_page = QWidget()
        self.__card_values_layout = QVBoxLayout(self.card_values_page)
        self.__card_values_layout.setContentsMargins(0, 0, 0, 0)
        self.scroll_widget = QWidget()
        self.scroll_area = QScrollArea()
        self.tab_widget.addTab(self.card_values_page, "Card values")
        self.game_data = GameData(game_data_path)
        self.game_data.load_card_data()
        self.npc_card_game_widget = NpcCardGameWidget(icon_path=icon_path, settings=settings,
                                                      game_data=self.game_data, cronos_mode=self.cronos_mode)
        self.npc_card_game_widget.folders_changed.connect(self.__sync_opened_folders)
        self.tab_widget.addTab(self.npc_card_game_widget, "NPC card players")
        self.__migrate_folder_settings()
        self.tab_widget.currentChanged.connect(self.__tab_changed)
        self.tab_widget.setCurrentIndex(self.settings.value("ccgroup/current_tab", defaultValue=0, type=int))
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setWidget(self.scroll_widget)
        self.__layout_main = QVBoxLayout()
        self.__layout_main.setContentsMargins(4, 4, 4, 4)
        self.scroll_widget.setLayout(self.__layout_main)
        self.setWindowTitle("CC Group")
        #self.setMinimumSize(600, 600)
        self.setWindowIcon(QIcon(os.path.join(icon_path, 'icon.ico')))

        # The FF8 exe holds the card values; the .hext export is its "save". Both run from the
        # shared header toolbar (Import, from either tab; Save acts on this tab only - see file_bindings).
        self.exe_binding = FileBinding("FF8 exe", file_registry, load_callback=self.load_file,
                                       save_callback=self.__save_file, file_filter="*.exe")
        # Cronos (MoreCards.dll): its new cards table, <mod>/cronos/cards.csv. A side file offered with the
        # Cronos options; Save writes it back when it was edited. Its new cards show among the vanilla ones,
        # in its order, and the NPC tab follows it (levels, decks).
        self.cards_binding = FileBinding(self.CARDS_FILE_NAME, file_registry, load_callback=self.load_card_table,
                                         save_callback=self.__save_card_table,
                                         file_filter="Cronos cards table (cards*.csv)", complementary=True)
        self.cards_binding.file_closed.connect(lambda _path: self.load_card_table(""))
        self.card_table = None          # cronoscards.CardTable of the open cards.csv
        self.card_table_path = ""
        self.card_table_edited = False  # changed here since it was opened or saved
        self.__saved_order = []         # the cards' order then
        self.__past_orders = []         # the orders before each move, for Undo
        self.card_pictures = {}         # its new cards' own pictures (cronos/cardart)
        self.__hd_pictures = {}         # the same in HD, read when first shown: {picture number: PIL image or None}
        self.__new_widgets = {}         # card id -> NewCardWidget
        self.__shown = []               # every card widget in display order (levels = slices of 11)
        self.__save_dialog = QFileDialog()

        self.__language_label_widget = QLabel(parent=self, text="FF8 language: ")
        language_help = ("The language you play on: the .hext is written for this language's exe.\n"
                         "It follows the opened exe's name (FF8_EN.exe, FF8_FR.exe); for an exe named\n"
                         "otherwise, it also says where the cards are read in it.")
        self.__language_label_widget.setToolTip(language_help)
        self.__language_widget = QComboBox(parent=self)
        self.__language_widget.addItems(self.LANG_LIST)
        self.__language_widget.setToolTip(language_help)
        self.__language_layout = QHBoxLayout()
        self.__language_layout.addWidget(self.__language_label_widget)
        self.__language_layout.addWidget(self.__language_widget)
        self.__language_layout.wheelEvent = lambda event: None
        self.__language_widget.currentIndexChanged.connect(self.__language_changed)

        self.__mod_label_widget = QLabel("Card pictures")
        self.__mod_widget = QComboBox(parent=self)
        self.__mod_widget.addItems(self.MOD_LIST)
        self.__mod_widget.currentIndexChanged.connect(self.__change_card_image)
        self.__mod_widget.wheelEvent = lambda event: None
        self.__mod_layout = QHBoxLayout()
        self.__mod_layout.addWidget(self.__mod_label_widget)
        self.__mod_layout.addWidget(self.__mod_widget)

        self.__size_slider_label = QLabel("Card size:")
        self.__size_slider_label.setToolTip("Change card size (Min:64, Max:256)")
        self.__size_slider_widget = QSlider(Qt.Orientation.Horizontal)
        self.__size_slider_widget.setMinimum(64)
        self.__size_slider_widget.setMaximum(256)
        self.__size_slider_widget.setSingleStep(8)
        self.__size_slider_widget.setPageStep(32)
        self.__size_slider_widget.setValue(128)
        self.__size_slider_widget.setFixedWidth(100)
        self.__size_slider_widget.setToolTip("Change card size (Min:64, Max:256)")
        # The cards are redrawn once the slider is released, not at every step of a drag.
        self.__size_slider_widget.setTracking(False)
        self.__size_slider_widget.valueChanged.connect(self.__change_card_image)
        self.__size_slider_widget.wheelEvent = lambda event: None
        self.__size_value_label = QLabel("128")
        self.__size_value_label.setMinimumWidth(30)
        self.__size_slider_widget.sliderMoved.connect(lambda value: self.__size_value_label.setText(str(value)))
        self.__size_slider_widget.valueChanged.connect(lambda value: self.__size_value_label.setText(str(value)))
        # Fit: the pictures as large as a whole level (11 cards) in the window's width allows.
        self.fit_check = QCheckBox("Fit to window")
        self.fit_check.setToolTip("Size the cards so the 11 cards of a level fit in the window.\n"
                                  "Move the slider to choose the size yourself.")
        self.fit_check.setChecked(self.settings.value(self.FIT_KEY, defaultValue=True, type=bool))
        self.fit_check.toggled.connect(self.__fit_toggled)
        self.__size_slider_widget.actionTriggered.connect(lambda _action: self.fit_check.setChecked(False))
        self.__fit_timer = QTimer(self)  # once the window stops being resized
        self.__fit_timer.setSingleShot(True)
        self.__fit_timer.setInterval(100)
        self.__fit_timer.timeout.connect(self.fit_cards)
        self.scroll_area.installEventFilter(self)
        self.__card_to_show = None
        self.__show_timer = QTimer(self)
        self.__show_timer.setSingleShot(True)
        self.__show_timer.timeout.connect(self.__scroll_to_card)
        self.__size_card_layout = QHBoxLayout()
        self.__size_card_layout.addWidget(self.__size_slider_label)
        self.__size_card_layout.addWidget(self.__size_slider_widget)
        self.__size_card_layout.addWidget(self.__size_value_label)
        self.__size_card_layout.addWidget(self.fit_check)

        self.__layout_top = QHBoxLayout()
        self.__layout_top.addLayout(self.__language_layout)
        self.__layout_top.addLayout(self.__mod_layout)
        self.__layout_top.addLayout(self.__size_card_layout)
        self.__expand_all_button = QPushButton("Expand all")
        self.__expand_all_button.setToolTip("Unfold every card level")
        self.__expand_all_button.clicked.connect(lambda: self.__set_all_levels_expanded(True))
        self.__collapse_all_button = QPushButton("Collapse all")
        self.__collapse_all_button.setToolTip("Fold every card level, to keep only the ones you open")
        self.__collapse_all_button.clicked.connect(lambda: self.__set_all_levels_expanded(False))
        self.__layout_top.addWidget(self.__expand_all_button)
        self.__layout_top.addWidget(self.__collapse_all_button)
        self.import_hext_button = QPushButton("Import .hext...")
        self.import_hext_button.setToolTip(
            "Read a card values .hext (the one Save writes, for the language in FF8 language) back into the\n"
            "cards, as if you had typed them: then Save writes it again. A card the .hext doesn't set keeps\n"
            "its value. Open the FF8 exe first.")
        self.import_hext_button.clicked.connect(lambda: self.import_hext())
        self.__layout_top.addWidget(self.import_hext_button)
        # Cronos' new cards (MoreCards.dll), with the editor's Cronos box: its cards.csv shows and edits them among the
        # vanilla ones. Connected after the NPC tab, which follows the switch first.
        self.cronos_mode.changed.connect(self.__cronos_changed)
        self.add_card_button = QPushButton("+ New card...")
        self.add_card_button.setToolTip("Add a new card to cards.csv, right after the card you pick (that decides\n"
                                        "its level): its values are then edited on the card.")
        self.add_card_button.clicked.connect(self.add_new_card)
        self.__layout_top.addWidget(self.add_card_button)
        self.arrange_button = QPushButton("Arrange cards...")
        self.arrange_button.setToolTip("Every level at once: drag the cards to change their place and level.\n"
                                       "To move one card, right-click it.")
        self.arrange_button.clicked.connect(self.arrange_cards)
        self.__layout_top.addWidget(self.arrange_button)
        self.filter_widget = QLineEdit()
        self.filter_widget.setPlaceholderText("Filter cards (name or id)")
        self.filter_widget.setToolTip("Show only the cards whose name contains this text (or with this id),\n"
                                      "and open the levels that hold them. Empty: every card, levels folded as before.")
        self.filter_widget.setClearButtonEnabled(True)
        self.filter_widget.setMinimumWidth(150)
        self.filter_widget.textChanged.connect(self.__apply_filter)
        self.__layout_top.addWidget(self.filter_widget)
        self.__layout_top.addStretch(1)

        self.current_file_data = bytearray()
        self.file_loaded = ""
        self.__read_language = "en"
        self.game_data.load_exe_data()

        self.__card_values_layout.addLayout(self.__layout_top)
        self.__card_values_layout.addWidget(self.scroll_area)
        self.empty_hint = QLabel("Open the FF8 exe (Import in the header, \"FF8 exe (card values)\") to edit the card values.\n"
                                 "Pick the FF8 language first if the exe's name does not say it (FF8_EN.exe, FF8_FR.exe).")
        self.empty_hint.setStyleSheet("color: gray; padding: 20px;")
        self.__layout_main.addWidget(self.empty_hint)
        # One foldable row per card level, filled when the exe is loaded.
        self.__levels_layout = QVBoxLayout()
        self.__layout_main.addLayout(self.__levels_layout)
        self.__layout_main.addStretch(1)
        self.__card_widget_list = []
        self.level_sections = []  # CollapsibleSection per level, level 1 first
        self.__level_rows = []  # the QHBoxLayout in each section holding its cards
        self.__nb_card = len(self.game_data.card_data_json["card_info"]) - 1 # -1 for the immune

        self.import_hext_button.setEnabled(False)  # until the exe gives the cards
        self.exe_binding.load_opened_file()  # another tool may have opened the exe already
        self.cards_binding.load_opened_file()
        self.__update_cronos_controls()

    def file_bindings(self):
        """What Save and Reload act on: the FF8 exe on the Card values tab. The NPC tab saves its
        field folder through save_folder."""
        if self.tab_widget.currentIndex() == 0:
            return [self.exe_binding] + ([self.cards_binding] if self.cronos_mode.enabled else [])
        return []

    def save_files(self):
        """The shared Save. Card values tab: the .hext (when a vanilla card changed, or nothing else did) and,
        with the Cronos options, cards.csv when it was edited. NPC tab: its field folder."""
        if self.tab_widget.currentIndex() != 0:
            self.save_folder()
            return True
        cards_to_save = self.cronos_mode.enabled and self.card_table is not None and self.card_table_edited
        if self.__card_widget_list and (self.has_unsaved_edits() or not cards_to_save):
            self.exe_binding.save()
        if cards_to_save:
            self.cards_binding.save()
        return True

    def import_entries(self):
        """Import, the same from either tab (each opens its tab): the FF8 exe for the card values, or
        the field folder you edit for the NPC card players - a folder, since they are read from
        every map of the game at once."""
        return [("FF8 exe (card values)", self.open_exe),
                ("Card values .hext (onto the opened exe)", self.import_hext),
                (f"{NpcCardGameWidget.EDITED_TITLE} (NPC card players)", self.open_working_folder)]

    def complementary_entries(self):
        entries = [(f"{NpcCardGameWidget.REFERENCE_TITLE} (NPC card players, read-only)",
                    self.open_reference_folder)]
        if self.cronos_mode.enabled:
            entries.append((f"{self.CARDS_FILE_NAME} (Cronos new cards: <mod>/cronos/cards.csv)",
                            lambda: self.cards_binding.open_remembered(self)))
        return entries

    def open_exe(self):
        if self.exe_binding.open_remembered(self):
            self.tab_widget.setCurrentIndex(0)

    def open_working_folder(self):
        check = pick_field_folder(self, "CC Group", f"{NpcCardGameWidget.EDITED_TITLE}: the 'field' folder"
                                  f" holding mapdata (a mod's, or a whole extracted one)",
                                  self.file_registry.last_folder(self.EDITED_FOLDER_KEY),
                                  remember=lambda folder: self.file_registry.remember_folder(self.EDITED_FOLDER_KEY,
                                                                                             folder))
        if check is not None:
            self.load_working_folder(check.root)

    def open_reference_folder(self):
        check = pick_field_folder(self, "CC Group", f"{NpcCardGameWidget.REFERENCE_TITLE}: the whole game's"
                                  f" 'field' folder holding mapdata", self.file_registry.last_folder(
                                      self.REFERENCE_FOLDER_KEY), complete=True,
                                  remember=lambda folder: self.file_registry.remember_folder(
                                      self.REFERENCE_FOLDER_KEY, folder))
        if check is not None:
            self.load_reference_folder(check.root)

    def load_working_folder(self, folder, show_tab=True):
        """Use a checked field folder (Common.fieldfolder) as the one the NPC tab edits.
        show_tab=False (Auto-upload) keeps the tab the user left open."""
        if show_tab:
            self.tab_widget.setCurrentWidget(self.npc_card_game_widget)
        if self.npc_card_game_widget.set_working_folder(folder):
            self.file_registry.remember_folder(self.EDITED_FOLDER_KEY, folder)

    def load_reference_folder(self, folder, show_tab=True):
        """Use a checked complete field folder (Common.fieldfolder) as the NPC tab's vanilla reference.
        show_tab=False (Auto-upload) keeps the tab the user left open."""
        if show_tab:
            self.tab_widget.setCurrentWidget(self.npc_card_game_widget)
        if self.npc_card_game_widget.set_reference_folder(folder):
            self.file_registry.remember_folder(self.REFERENCE_FOLDER_KEY, folder)

    def auto_import_bindings(self):
        # from either tab, like Import; cards.csv with the Cronos options
        return [self.exe_binding] + ([self.cards_binding] if self.cronos_mode.enabled else [])

    def auto_import_sources(self):
        """Auto-upload also reopens the two field folders last opened (checked again: a folder
        moved or changed since is reported, not loaded)."""
        sources = []
        for key, loader, complete in ((self.REFERENCE_FOLDER_KEY, self.load_reference_folder, True),
                                      (self.EDITED_FOLDER_KEY, self.load_working_folder, False)):
            folder = self.file_registry.last_folder(key)
            if folder:
                sources.append(AutoImportSource(
                    key, ("*.jsm",), lambda _paths, f=folder, load=loader, c=complete: self.__reopen(f, load, c),
                    folder=folder, recursive=True))
        return sources

    @staticmethod
    def __reopen(folder, loader, complete):
        check = check_field_folder(folder, complete=complete)
        if not check.ok:
            raise ValueError(check.error)
        loader(check.root, show_tab=False)  # reopening at launch keeps the remembered tab

    def __migrate_folder_settings(self):
        """Folders remembered by versions that opened the field folder with the header's former
        Open-folder button: vanilla first (ccgroup/npc_last_folder), then a modified folder on top."""
        if self.file_registry.last_folder(self.EDITED_FOLDER_KEY) or \
                self.file_registry.last_folder(self.REFERENCE_FOLDER_KEY):
            return
        vanilla = self.settings.value("ccgroup/npc_last_folder", "", type=str)
        modified = self.settings.value("ccgroup/npc_modified_folder", "", type=str)
        if vanilla and modified:
            self.file_registry.remember_folder(self.REFERENCE_FOLDER_KEY, vanilla)
            self.file_registry.remember_folder(self.EDITED_FOLDER_KEY, modified)
        elif vanilla:
            self.file_registry.remember_folder(self.EDITED_FOLDER_KEY, vanilla)

    def __sync_opened_folders(self):
        """One Opened files entry per field folder the NPC tab uses."""
        npc = self.npc_card_game_widget
        for name, folder in ((self.NPC_REGISTRY_NAME, npc.working_folder),
                             (self.NPC_REFERENCE_REGISTRY_NAME, npc.reference_folder)):
            if folder and self.file_registry.get_path(name) != folder:
                self.file_registry.open_file(name, folder)
            elif not folder and self.file_registry.get_path(name):
                self.file_registry.close_file(name)
        self.file_bindings_changed.emit()  # Save may now have something to do

    def _on_registry_file_closed(self, file_name, _path):
        """A field folder was removed from the Opened files panel: stop using it."""
        npc = self.npc_card_game_widget
        if file_name == self.NPC_REGISTRY_NAME and npc.working_folder:
            npc.close_working_folder()
        elif file_name == self.NPC_REFERENCE_REGISTRY_NAME and npc.reference_folder:
            npc.close_reference_folder()

    def save_folder(self):
        """The header's Save button, multi-file side: on the NPC tab, save the patched .jsm files."""
        active = self.tab_widget.currentWidget()
        saver = getattr(active, "save_folder", None)
        if callable(saver):
            saver()

    def can_save_folder(self):
        active = self.tab_widget.currentWidget()
        predicate = getattr(active, "can_save_folder", None)
        return bool(predicate()) if callable(predicate) else False

    def __tab_changed(self, index: int):
        self.settings.setValue("ccgroup/current_tab", index)
        self.file_bindings_changed.emit()

    def __change_card_image(self):
        self.__give_own_pictures()
        for card_widget in self.__card_widget_list + list(self.__new_widgets.values()):
            card_widget.change_card_mod(self.__mod_widget.currentIndex(), self.__size_slider_widget.value())
        self.__align_cards()

    def eventFilter(self, watched, event):
        if watched is self.scroll_area and event.type() == QEvent.Type.Resize:
            self.__fit_timer.start()
        return super().eventFilter(watched, event)

    def __fit_toggled(self, checked):
        self.settings.setValue(self.FIT_KEY, checked)
        if checked:
            self.fit_cards()

    def fit_cards(self):
        """With "Fit to window": the largest pictures (64 to 256) that keep a level's 11 cards in the window."""
        if not self.fit_check.isChecked() or not self.__shown:
            return
        margins = self.__layout_main.contentsMargins()
        room = (self.scroll_area.width() - 2 * self.scroll_area.frameWidth()
                - self.scroll_area.verticalScrollBar().sizeHint().width() - margins.left() - margins.right())
        gaps = self.CARDS_PER_LEVEL - 1  # a line between two cards, and a gap on each side of it
        line = next((widget.separator.sizeHint().width() for widget in self.__shown if widget.separator is not None), 3)
        room -= gaps * (line + 2 * self.CARD_GAP) + self.CARD_GAP
        size = picture_size_for(room // self.CARDS_PER_LEVEL)
        self.__size_slider_widget.setValue(size)  # kept between its minimum and maximum; redraws when it changed

    def __align_cards(self):
        """Every card as wide as the widest: the columns line up from one level to the next."""
        for widget in self.__shown:
            widget.setMinimumWidth(0)
            widget.layout().activate()  # a picture of another size: its width is known only once laid out again
        width = max((widget.sizeHint().width() for widget in self.__shown), default=0)
        for widget in self.__shown:
            widget.setFixedWidth(width)

    def load_file(self, path):
        """Load the card values out of the FF8 exe (path from the shared header toolbar)."""
        if path:
            self.file_loaded = path
            exe_language = self.__exe_language(path)
            if exe_language and self.__language_widget.currentText() != exe_language:
                self.__language_widget.blockSignals(True)  # the output follows the exe by default
                self.__language_widget.setCurrentText(exe_language)
                self.__language_widget.blockSignals(False)
            self.__read_language = exe_language or self.__language_widget.currentText()

            self.current_file_data = bytearray()
            for card_widget in self.__card_widget_list:
                for widget in (card_widget, card_widget.separator):
                    if widget is not None:
                        widget.setParent(None)
                        widget.deleteLater()
            self.__card_widget_list = []
            with open(self.file_loaded, "rb") as in_file:
                self.current_file_data.extend(in_file.read())  # one read: byte by byte took seconds on the exe

            menu_offset = self.game_data.exe_data_json["card_data_offset"]["eng_menu"]
            menu_offset += self.__get_lang_offset(self.__read_language)
            list_card = []
            id = 0
            for card_data_index in range(menu_offset, menu_offset + self.__nb_card * self.CARD_DATA_SIZE, self.CARD_DATA_SIZE):
                new_card = Card(game_data=self.game_data, id=id, offset=card_data_index,
                                data_hex=self.current_file_data[card_data_index: card_data_index + self.CARD_DATA_SIZE],
                                mod=self.__mod_widget.currentIndex(), card_size=self.__size_slider_widget.value())
                list_card.append(new_card)
                id += 1

            for card in list_card:
                card_widget = CardWidget(card)
                card_widget.allow_cronos(self.cronos_mode.enabled)
                card_widget.values_changed.connect(self.__update_level_titles)
                card_widget.menu_requested.connect(partial(self.__show_card_menu, card.get_id()))
                card_widget.separator = None
                self.__card_widget_list.append(card_widget)
            self.empty_hint.setVisible(not self.__card_widget_list)
            self.import_hext_button.setEnabled(bool(self.__card_widget_list))
            self.__relayout()

    def card_widgets(self):
        return list(self.__card_widget_list)

    def __card_bytes(self, card):
        return bytes([card.top_value, card.down_value, card.left_value, card.right_value, card.get_type_int(),
                      card.power_value])

    def has_unsaved_edits(self) -> bool:
        """True when a card no longer matches what was read from the exe."""
        return any(self.__card_bytes(card_widget.card) !=
                   bytes(self.current_file_data[card_widget.card.offset:card_widget.card.offset + 6])
                   for card_widget in self.__card_widget_list)

    def __exe_language(self, path):
        """FF8_EN.exe, FF8_FR.exe...: the language the exe's name says, or None."""
        name = os.path.splitext(os.path.basename(path))[0].lower()
        for lang in self.LANG_LIST:
            if name.endswith("_" + lang):
                return lang
        return None

    def __language_changed(self):
        """The language box picks the .hext output. It also picks where the cards are read when the
        exe's name does not say its language: then the cards are read again."""
        if not self.file_loaded or not self.__card_widget_list or self.__exe_language(self.file_loaded):
            return
        if self.has_unsaved_edits():
            answer = QMessageBox.question(self, "Change the FF8 language",
                                          "The cards are read again from the exe at this language's place, "
                                          "and the changes not exported to a .hext are lost. Continue?")
            if answer != QMessageBox.StandardButton.Yes:
                self.__language_widget.blockSignals(True)
                self.__language_widget.setCurrentText(self.__read_language)
                self.__language_widget.blockSignals(False)
                return
        self.load_file(self.file_loaded)

    def __apply_filter(self):
        """Hide the cards that do not match the filter, open the levels holding a match and hide the
        others. An empty filter puts every level back as the user last folded it."""
        text = self.filter_widget.text().strip()
        for level_index, section in enumerate(self.level_sections):
            cards = self.__level_cards(level_index)
            matching = [card_widget for card_widget in cards if card_widget.matches(text)]
            shown_before = False  # a separator only between two shown cards
            for card_widget in cards:
                shown = card_widget in matching
                card_widget.setVisible(shown)
                if card_widget.separator is not None:
                    card_widget.separator.setVisible(shown and shown_before)
                shown_before = shown_before or shown
            section.setVisible(bool(matching))
            if text:
                if matching:
                    section.set_expanded(True)  # not remembered: the filter only opens it for now
            else:
                section.set_expanded(self.settings.value(self.__level_key(level_index + 1), True, type=bool))

    def __level_row(self, level_index: int):
        """The row holding the cards of level level_index + 1, made (folded as last time) on first use."""
        while len(self.level_sections) <= level_index:
            number = len(self.level_sections) + 1
            section = CollapsibleSection(f"Level {number}")
            section.remember(self.settings, self.__level_key(number))
            row_widget = QWidget()
            row = QHBoxLayout(row_widget)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(self.CARD_GAP)
            section.content_layout().setContentsMargins(0, 0, 0, 0)  # the whole width for the 11 cards
            row.addStretch(1)
            section.content_layout().addWidget(row_widget)
            self.__levels_layout.addWidget(section)
            self.level_sections.append(section)
            self.__level_rows.append(row)
        return self.__level_rows[level_index]

    @staticmethod
    def __level_key(number):
        return f"ccgroup/card_level_{number}_expanded"

    def __level_cards(self, level_index):
        return self.__shown[level_index * self.CARDS_PER_LEVEL:(level_index + 1) * self.CARDS_PER_LEVEL]

    # ---- Cronos new cards (cards.csv) -----------------------------------------------------------------
    def __cronos_table(self):
        """The cards.csv the tab follows: open, and the Cronos options on."""
        return self.card_table if self.cronos_mode.enabled else None

    def __cronos_changed(self, _enabled: bool):
        self.__update_cronos_controls()
        for card_widget in self.__card_widget_list:
            card_widget.allow_cronos(self.cronos_mode.enabled)
        self.__relayout()
        self.file_bindings_changed.emit()

    def __update_cronos_controls(self):
        help_text = "The pictures shown here: the game's, or those of the mod Vanilla card enhanced (HD)."
        if self.cronos_mode.enabled:
            help_text += "\nWith a Cronos cards.csv, its new cards follow."
        self.__mod_widget.setToolTip(help_text)
        self.add_card_button.setVisible(self.cronos_mode.enabled)
        self.arrange_button.setVisible(self.cronos_mode.enabled)
        for button in (self.add_card_button, self.arrange_button):
            button.setEnabled(self.card_table is not None and bool(self.__card_widget_list))

    # ---- moving cards (their order is cards.csv's) ------------------------------------------------------
    def __card_names(self):
        return {widget.card.get_id(): widget.card.get_name() for widget in self.__shown}

    def set_card_order(self, order, show=None):
        """Put the cards in this order, as an edit of cards.csv. show: a card id to bring into view."""
        table = self.__cronos_table()
        if table is None or list(order) == table.order:
            return
        past = list(table.order)
        table.set_order(order, self.__card_names())
        self.__past_orders.append(past)
        self.__placement_changed()
        if show is not None:
            self.show_card(show)

    def can_undo_move(self) -> bool:
        table = self.__cronos_table()  # a card added or removed since: no longer the same cards
        return bool(table is not None and self.__past_orders and sorted(self.__past_orders[-1]) == sorted(table.order))

    def undo_move(self):
        if self.can_undo_move():
            self.card_table.set_order(self.__past_orders.pop(), self.__card_names())
            self.__placement_changed()

    def show_card(self, card_id):
        """Open the card's level and scroll to it."""
        slot = next((slot for slot, widget in enumerate(self.__shown) if widget.card.get_id() == card_id), None)
        if slot is None:
            return
        section = self.level_sections[slot // self.CARDS_PER_LEVEL]
        if not section.is_expanded():
            section.set_expanded(True)
            section.toggled.emit(True)  # remembered like a click
        self.__card_to_show = card_id
        self.__show_timer.start()  # once the level is laid out

    def __scroll_to_card(self):
        widget = next((widget for widget in self.__shown if widget.card.get_id() == self.__card_to_show), None)
        if widget is not None:
            self.scroll_area.ensureWidgetVisible(widget)

    def card_menu(self, card_id):
        """The right-click menu of a card: Move to > a level > after which of its cards. None without the Cronos options."""
        if not self.cronos_mode.enabled:
            return None
        menu = QMenu(self)
        table = self.__cronos_table()
        if table is None:
            menu.addAction(f"Open {self.CARDS_FILE_NAME} to move cards").setEnabled(False)
            return menu
        names, order = self.__card_names(), table.order
        move = menu.addMenu(f"Move {names[card_id]} to")
        for level in range(1, len(self.level_sections) + 1):
            slots = cardorder.level_slots(order, level)
            if not slots:
                continue
            here = order.index(card_id) in slots
            level_menu = move.addMenu(f"Level {level}: {names[order[slots.start]]} … {names[order[slots.stop - 1]]}"
                                      + ("  (now here)" if here else ""))
            level_menu.setToolTipsVisible(True)
            places = cardorder.places(order, card_id, level)
            # A level holds 11 cards: one leaves each level on the way, the same ones whatever the place.
            leaving = cardorder.level_changes(order, cardorder.moved(order, card_id, places[0][0])) if places else []
            leaving = [f"{names[other]} {old} → {new}" for other, old, new in leaving if other != card_id]
            if leaving:
                more = f" and {len(leaving) - 3} more" if len(leaving) > 3 else ""
                level_menu.addAction(f"Also changes level: {', '.join(leaving[:3])}{more}").setEnabled(False)
                level_menu.addSeparator()
            for slot, after in places:
                action = level_menu.addAction("First of the level" if after is None else f"After {names[after]}")
                action.triggered.connect(lambda _checked, slot=slot: self.set_card_order(
                    cardorder.moved(order, card_id, slot), show=card_id))
        undo = menu.addAction("Undo the last move")
        undo.setEnabled(self.can_undo_move())
        undo.triggered.connect(self.undo_move)
        menu.addSeparator()
        menu.addAction("Arrange cards...").triggered.connect(self.arrange_cards)
        return menu

    def __show_card_menu(self, card_id, position):
        menu = self.card_menu(card_id)
        if menu is not None:
            menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            menu.popup(position)

    def arrange_cards(self):
        """The window with every level, to drag cards."""
        table = self.__cronos_table()
        if table is None or not self.__shown:
            return
        pictures = {widget.card.get_id(): widget.face for widget in self.__shown}
        dialog = ArrangeDialog(table.order, self.__saved_order, self.__card_names(), pictures, self)
        size = self.settings.value(self.ARRANGE_SIZE_KEY)
        if isinstance(size, QSize):
            room = self.screen().availableGeometry().size() - QSize(60, 80)
            dialog.resize(size.boundedTo(room))
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.set_card_order(dialog.arranged_order())
        if not dialog.isMaximized():
            self.settings.setValue(self.ARRANGE_SIZE_KEY, dialog.size())
        dialog.deleteLater()

    def load_card_table(self, path):
        """Open a Cronos cards.csv ("" = close it). Lines MoreCards would skip are reported, and kept as they are."""
        table, pictures = None, {}
        if path:
            try:
                table = cronoscards.CardTable.read(path)
            except (OSError, UnicodeDecodeError) as error:
                QMessageBox.warning(self, "Cronos cards.csv", f"Cannot read {path}:\n{error}")
                return
            if table.errors:
                QMessageBox.warning(self, "Cronos cards.csv",
                                    f"{len(table.errors)} line(s) MoreCards would skip, not shown here (Save keeps"
                                    f" them as they are in the file):\n" + "\n".join(table.errors[:20]))
            pictures = cronoscards.own_pictures(path)
        self.card_table, self.card_table_path, self.card_pictures = table, path, pictures
        self.__hd_pictures = {}
        self.card_table_edited = False
        self.__saved_order = list(table.order) if table is not None else []
        self.__past_orders = []
        self.npc_card_game_widget.set_card_table(table, pictures)
        self.__update_cronos_controls()
        self.__relayout()

    def __save_card_table(self):
        if self.card_table is None or not self.card_table_path:
            return
        try:
            self.card_table.write(self.card_table_path)
        except OSError as error:
            QMessageBox.warning(self, "Cronos cards.csv", f"Cannot write {self.card_table_path}:\n{error}")
            return
        self.card_table_edited = False
        self.__saved_order = list(self.card_table.order)

    def __own_picture(self, number):
        """One of the table's own pictures (PIL) in the chosen design, None when there is none."""
        if self.__mod_widget.currentIndex() == 1 and number in self.card_pictures:
            if number not in self.__hd_pictures:
                self.__hd_pictures[number] = cronoscards.hd_picture(self.card_table_path, number)
            if self.__hd_pictures[number] is not None:
                return self.__hd_pictures[number]
        return self.card_pictures.get(number)

    def __card_picture(self, card_id):
        """A new card's picture (PIL): its own one, else the vanilla card it borrows."""
        own = self.__own_picture(card_id)
        if own is not None:
            return own
        card = self.card_table.new_card(card_id) if self.card_table is not None else None
        design = "img_enhanced" if self.__mod_widget.currentIndex() == 1 else "img"
        return self.game_data.card_data_json["card_info"][card.art if card is not None else 0][design]

    def __give_own_pictures(self):
        """The name and picture the table gives a vanilla card (Fujin); the widgets that changed."""
        table, changed = self.__cronos_table(), []
        for widget in self.__card_widget_list:
            card, card_id = widget.card, widget.card.get_id()
            name = table.name_of(card_id) if table is not None else ""
            picture = self.__own_picture(table.picture_of(card_id)) if table is not None else None
            if name != card.own_name or picture is not card.own_picture:
                card.own_name, card.own_picture = name, picture
                changed.append(widget)
            others = table.pictures_of(card_id) if table is not None else []
            widget.show_other_pictures(others, self.__own_picture)
        return changed

    def __card_edited(self):
        self.card_table_edited = True
        self.npc_card_game_widget.set_card_table(self.card_table, self.card_pictures)  # names, decks
        self.__update_level_titles()

    def __placement_changed(self):
        self.__card_edited()
        self.__relayout()

    def add_new_card(self):
        """+ New card: a card right after the picked one, named in the dialog; its values on the card."""
        if self.card_table is None:
            return
        news = self.card_table.new_cards()
        after = news[-1].card_id if news else 76
        try:
            card = self.card_table.add_new_card(after, name="New card")
        except ValueError as error:
            QMessageBox.warning(self, "New card", str(error))
            return
        names = self.npc_card_game_widget.card_images.names
        names[card.card_id] = card.name
        dialog = NewCardDialog(card, self.card_table, names, self, title=f"New card {card.card_id}")
        if dialog.exec() != QDialog.DialogCode.Accepted:
            self.card_table.remove_new_card(card.card_id)
            return
        dialog.apply()
        self.__placement_changed()

    def __relayout(self):
        """Put every card in its level row: vanilla id order, or with the Cronos options and a cards.csv its
        order, new cards included (made or dropped here)."""
        if not self.__card_widget_list:
            return
        table = self.__cronos_table()
        by_id = {widget.card.get_id(): widget for widget in self.__card_widget_list}
        wanted = {card.card_id: card for card in table.new_cards()} if table is not None else {}
        for card_id, widget in list(self.__new_widgets.items()):
            if card_id not in wanted or widget.new_card is not wanted[card_id]:
                widget.setParent(None)
                widget.deleteLater()
                del self.__new_widgets[card_id]
        for widget in self.__give_own_pictures():
            widget.change_card_mod(self.__mod_widget.currentIndex(), self.__size_slider_widget.value())
        names = self.npc_card_game_widget.card_images.names
        for card_id, card in wanted.items():
            if card_id not in self.__new_widgets:
                adapter = NewCardAdapter(self.game_data, card, self.__card_picture,
                                         card_size=self.__size_slider_widget.value())
                adapter.other_picture_source = self.__own_picture
                widget = NewCardWidget(adapter, table, names)
                widget.separator = None
                widget.edited.connect(self.__card_edited)
                widget.menu_requested.connect(partial(self.__show_card_menu, card_id))
                widget.placement_changed.connect(self.__placement_changed)
                self.__new_widgets[card_id] = widget
            by_id[card_id] = self.__new_widgets[card_id]
        order = table.order if table is not None else [widget.card.get_id() for widget in self.__card_widget_list]
        for widget in self.__shown:  # out of the rows (the widgets are kept), separators dropped
            for row in self.__level_rows:
                row.removeWidget(widget)
            if widget.separator is not None:
                widget.separator.setParent(None)
                widget.separator.deleteLater()
                widget.separator = None
        self.__shown = [by_id[card_id] for card_id in order if card_id in by_id]
        for index, widget in enumerate(self.__shown):
            row = self.__level_row(index // self.CARDS_PER_LEVEL)
            if index % self.CARDS_PER_LEVEL:  # a line between two cards, so each reads apart
                separator = QFrame()
                separator.setFrameShape(QFrame.Shape.VLine)
                separator.setFrameShadow(QFrame.Shadow.Sunken)
                widget.separator = separator
                row.insertWidget(row.count() - 1, separator)
            row.insertWidget(row.count() - 1, widget)  # in display order, before the stretch
        self.__align_cards()
        self.fit_cards()
        self.__update_cronos_controls()
        self.__update_level_titles()
        self.__apply_filter()

    def level_title(self, level_index):
        """Level N: first … last card, the range and average of the card totals (top + bottom +
        left + right), and how many cards differ from vanilla - all readable on a folded level."""
        cards = self.__level_cards(level_index)
        title = f"Level {level_index + 1}"
        if not cards:
            return title
        totals = [card_widget.total() for card_widget in cards]
        title += f": {cards[0].card.get_name()} … {cards[-1].card.get_name()}"
        title += f"   ·   total {min(totals)}–{max(totals)}, avg {sum(totals) / len(totals):.1f}"
        changed = sum(card_widget.is_changed() for card_widget in cards)
        if changed:
            title += f"   ·   {changed} changed"
        return title

    def __update_level_titles(self):
        """Title each level (see level_title), blue when one of its cards differs from vanilla."""
        for level_index, section in enumerate(self.level_sections):
            cards = self.__level_cards(level_index)
            tooltip = "\n".join(f"{card_widget.card.get_name()}: total {card_widget.total()}"
                                 + (" (changed)" if card_widget.is_changed() else "") for card_widget in cards)
            changed = any(card_widget.is_changed() for card_widget in cards)
            section.set_title(self.level_title(level_index), tooltip, CHANGED_COLOR if changed else None)

    def __set_all_levels_expanded(self, expanded: bool):
        for section in self.level_sections:
            if section.is_expanded() != expanded:
                section.set_expanded(expanded)
                section.toggled.emit(expanded)  # remembered like a click

    def __save_file(self):
        # Where the last .hext was saved or imported, under the name last given for this language.
        language = self.__language_widget.currentText()
        folder = self.file_registry.last_folder(self.HEXT_FOLDER_KEY)
        name = self.settings.value(self.HEXT_NAME_KEY + language, f"monster_card_injection_{language}.hext", type=str)
        file_to_save = self.__save_dialog.getSaveFileName(
            parent=self, caption="Save hext file", filter="*.hext",
            directory=os.path.join(folder if os.path.isdir(folder) else os.getcwd(), name))[0]
        if not file_to_save:
            return  # the dialog was cancelled
        self.file_registry.remember_folder(self.HEXT_FOLDER_KEY, os.path.dirname(file_to_save))
        self.settings.setValue(self.HEXT_NAME_KEY + language, os.path.basename(file_to_save))
        hext_str = ""
        # First writing base data (not sure why necessary, but everyone does it)
        hext_str += "#Base writing (not sure why necessary)\n"
        hext_str += "600000:1000\n\n"
        # Then adding the offset of the data
        hext_str += "#Offset to dynamic data\n"
        hext_str += "+{:X}\n\n".format(self.GENERAL_OFFSET)

        menu_offset = self.game_data.exe_data_json["card_data_offset"]["eng_menu"]
        menu_offset += self.__get_lang_offset()

        game_offset = self.game_data.exe_data_json["card_data_offset"]["eng_game_data"]
        game_offset += self.__get_lang_offset()

        # Now adding the card data for the menu
        hext_str += "#Data represent the following values:\n"
        hext_str += "#Top value, Down value, Left value, Right value, Type value, Power value (followed by 2 zeros bytes)\n"
        if any(value > 10 for card_widget in self.__card_widget_list for value in self.__card_bytes(card_widget.card)[:4]):
            hext_str += "#With Cronos: 0B is S. From 10 up, a side drawn for each match (?): the centre is the right digit and the left one\n"
            hext_str += "#how far it goes up and down (27: 7, 2 each way, so 5 to 9), FF: any value\n"
        hext_str += "#The type values have the following meaning:\n"
        hext_str += "#0:None, 1:Fire, 2:Ice, 4:Thunder, 8:Earth, 16:Bio, 32:Wind, 64:Water, 128:Holy\n"
        hext_str += "#The power value: When you lose a game card, the pnj will choose the card with the highest power value\n\n"

        hext_str += "#Start of menu card data is at 0x{:X}\n\n".format(menu_offset)

        for card_index, card_widget in enumerate(self.__card_widget_list):
            card = card_widget.card
            hext_str += f"#Address To Do Le Ri Ty Po for monster {card.get_name()} with id {card.get_id()}\n"
            hext_str += "{:X}".format(menu_offset + card_index * self.CARD_DATA_SIZE)
            hext_str += " = "
            hext_str += "{:02X}".format(card.top_value) + " " + "{:02X}".format(card.down_value) + " " + "{:02X}".format(
                card.left_value) + " " + "{:02X}".format(card.right_value) + " " + "{:02X}".format(card.get_type_int()) + " " + "{:02X}".format(
                card.power_value) + " 00 00"
            hext_str += "\n\n"

        hext_str += "\n\n"
        hext_str += "#Start of mini game card data is at 0x{:X}\n\n".format(game_offset)
        hext_str += "#To have the same code, we just move the pointer of 0x{:X}-0x{:X}=0x{:X}\n".format(game_offset, menu_offset, game_offset - menu_offset)
        hext_str += "+{:X}\n\n".format(self.GENERAL_OFFSET + (game_offset - menu_offset))

        # flemme, same code that up but don't want to lose time
        for card_index, card_widget in enumerate(self.__card_widget_list):
            card = card_widget.card
            hext_str += f"#Address To Do Le Ri Ty Po for monster {card.get_name()} with id {card.get_id()}\n"
            hext_str += "{:X}".format(menu_offset + card_index * self.CARD_DATA_SIZE)
            hext_str += " = "
            hext_str += "{:02X}".format(card.top_value) + " " + "{:02X}".format(card.down_value) + " " + "{:02X}".format(
                card.left_value) + " " + "{:02X}".format(card.right_value) + " " + "{:02X}".format(card.get_type_int()) + " " + "{:02X}".format(
                card.power_value) + " 00 00"
            hext_str += "\n\n"

        # Saving hext
        with open(file_to_save, "w") as hext_file:
            hext_file.write(hext_str)

    def hext_card_values(self, text, language=None):
        """{card id: (top, down, left, right, type, power)} of a card values .hext written for
        language's exe (default: the language box). Read from the menu table, or from the mini-game
        table for a card the .hext only sets there."""
        patches = parse_hext(text)
        offsets = self.game_data.exe_data_json["card_data_offset"]
        lang_offset = self.__get_lang_offset(language)
        values = {}
        for table in ("eng_menu", "eng_game_data"):
            start = offsets[table] + lang_offset + self.GENERAL_OFFSET
            for card_id in range(self.__nb_card):
                address = start + card_id * self.CARD_DATA_SIZE
                data = [patches.get(address + index) for index in range(6)]
                if card_id not in values and None not in data:
                    values[card_id] = tuple(data)
        return values

    def import_hext(self, path=None) -> int:
        """Import .hext: put a card values .hext's values in the cards (see hext_card_values).
        Returns how many cards it changed."""
        self.tab_widget.setCurrentIndex(0)
        if not self.__card_widget_list:
            QMessageBox.information(self, "Import .hext", "Open the FF8 exe first (Import in the header, "
                                    "\"FF8 exe (card values)\"): the .hext only sets values on top of its cards.")
            return 0
        if path is None:
            path = QFileDialog.getOpenFileName(self, "Import a card values .hext",
                                               self.file_registry.last_folder(self.HEXT_FOLDER_KEY) or "",
                                               "Hext (*.hext *.txt)")[0]
            if not path:
                return 0
        self.file_registry.remember_folder(self.HEXT_FOLDER_KEY, os.path.dirname(path))
        try:
            with open(path, encoding="utf-8", errors="replace") as hext_file:
                text = hext_file.read()
            values = self.hext_card_values(text)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Import .hext", f"Cannot read {path}:\n{error}")
            return 0
        language = self.__language_widget.currentText()
        # The tables of two languages overlap (FR starts 48 cards after EN), so a .hext of the other
        # language also hits cards of this one, shifted: its own language is the one it covers most.
        best = max(self.LANG_LIST, key=lambda lang: len(self.hext_card_values(text, lang)))
        if len(self.hext_card_values(text, best)) > len(values):
            QMessageBox.information(self, "Import .hext", f"This .hext is written for the {best} exe, not the "
                                    f"{language} one: pick {best} in FF8 language, then import it again.")
            return 0
        if not values:
            QMessageBox.information(self, "Import .hext", f"This .hext sets no card of the {language} exe.")
            return 0
        changed, refused = 0, []
        for card_widget in self.__card_widget_list:
            card_id = card_widget.card.get_id()
            if card_id not in values:
                continue
            top, down, left, right, type_id, power = values[card_id]
            if (max(top, down, left, right) > (cronoscards.ANY_SIDE if self.cronos_mode.enabled else 10)
                    or not all(map(cronoscards.valid_side_byte, (top, down, left, right)))
                    or not card_widget.known_type(type_id)):
                refused.append(f"{card_widget.card.get_name()} ({card_id})")
                continue
            if card_widget.set_values(top, down, left, right, type_id, power):
                changed += 1
        self.__update_level_titles()
        message = (f"{len(values)} card(s) read from {os.path.basename(path)}: {changed} changed, "
                   f"{len(values) - changed - len(refused)} already the same.")
        if len(values) < self.__nb_card:
            message += f"\n{self.__nb_card - len(values)} card(s) it doesn't set keep their value."
        if refused:
            message += ("\nLeft as they were (a side above A without the Cronos options, or an unknown element): " + ", ".join(refused))
        if changed:
            message += "\nSave writes the .hext with them."
        QMessageBox.information(self, "Import .hext", message)
        return changed

    def __get_lang_offset(self, language=None):
        """The card table's distance from the English one, in the exe of language (default: the
        language box, the .hext output)."""
        language = language or self.__language_widget.currentText()
        if language == "en":
            return 0
        offsets = self.game_data.exe_data_json["card_data_offset"]
        if language + "_offset" not in offsets:
            print(f"Error, no offset found for lang {language}")
            return 0
        return offsets[language + "_offset"]
