import os

from PyQt6.QtCore import QSettings, QSignalBlocker, Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QListWidget,
                             QComboBox, QCheckBox, QGroupBox, QSpinBox, QGridLayout)

from Common.filebinding import FileBinding
from Common.itemrowcontrols import ItemRowControls
from Common.kernelnamesource import KernelNameSource
from Common.fileregistry import FileRegistry
from FF8GameData.gamedata import GameData
from Kadowaki.kadowakimanager import KadowakiManager
from SmallWidget.listsearchbar import ListSearchBar


class ParamWidget(QGroupBox):
    """One of the two type-dependent parameters (param1/param2).
    The inner widget adapts to the param type defined in mitem.json:
    - "none": the parameter is unused for this item type
    - "int": a raw byte value
    - "flags": 8 checkboxes, one per bit
    - "list": a choice between named values (from an inline list or another json like gforce.json)"""

    def __init__(self, title, manager: KadowakiManager, value_changed_callback):
        QGroupBox.__init__(self, title)
        self.manager = manager
        self._value_changed_callback = value_changed_callback
        self._widget_type = "none"
        self._raw_value = 0

        self._unused_label = QLabel("Unused")
        self._unused_label.setStyleSheet("font-style: italic;")

        self._int_spinbox = QSpinBox()
        self._int_spinbox.setRange(0, 255)
        self._int_spinbox.valueChanged.connect(self._on_value_changed)

        self._flag_checkboxes = [QCheckBox() for _ in range(8)]
        flag_layout = QGridLayout()
        for bit, checkbox in enumerate(self._flag_checkboxes):
            checkbox.toggled.connect(self._on_value_changed)
            flag_layout.addWidget(checkbox, bit % 4, bit // 4)
        self._flag_container = QWidget()
        self._flag_container.setLayout(flag_layout)

        self._list_combo = QComboBox()
        self._list_combo_ids = []
        self._list_combo.activated.connect(self._on_value_changed)
        # A list named only by a kernel.bin (abilities) has nothing to offer without one.
        self._kernel_only_empty = False
        self._kernel_notice = KernelNameSource.make_notice("ability")
        self._kernel_notice.hide()

        self._layout = QVBoxLayout()
        self._layout.addWidget(self._unused_label)
        self._layout.addWidget(self._int_spinbox)
        self._layout.addWidget(self._flag_container)
        self._layout.addWidget(self._list_combo)
        self._layout.addWidget(self._kernel_notice)
        self._layout.addStretch(1)
        self.setLayout(self._layout)

    def set_param_type(self, param_type_name):
        """Adapt the inner widget to the given param type of mitem.json (keeping the current byte value)."""
        current_value = self.get_value()
        param_type_info = self.manager.get_param_type_info(param_type_name)
        if not param_type_info:  # Unknown param type, fallback to raw int so the value stays editable
            param_type_info = {"name": param_type_name, "widget": "int", "description": "Unknown param type"}
        self._widget_type = param_type_info["widget"]
        self.setTitle(f"{self.title().split(':')[0]}: {param_type_info['name']}")
        self.setToolTip(param_type_info.get("description", ""))

        self._unused_label.setVisible(self._widget_type == "none")
        self._int_spinbox.setVisible(self._widget_type == "int")
        with QSignalBlocker(self._int_spinbox):   # a byte, or less when the type caps it (a revive %)
            self._int_spinbox.setRange(0, param_type_info.get("max", 255))
        self._flag_container.setVisible(self._widget_type == "flags")
        self._list_combo.setVisible(self._widget_type == "list")

        if self._widget_type == "flags":
            flag_values = param_type_info["values"]
            for bit, checkbox in enumerate(self._flag_checkboxes):
                checkbox.setVisible(bit < len(flag_values))
                if bit < len(flag_values):
                    checkbox.setText(flag_values[bit]["name"])
                    checkbox.setToolTip(flag_values[bit].get("description", ""))
        elif self._widget_type == "list":
            with QSignalBlocker(self._list_combo):
                self._list_combo.clear()
                self._list_combo_ids = []
                for value_info in self.manager.get_param_list_values(param_type_info):
                    self._list_combo.addItem(value_info["name"])
                    self._list_combo_ids.append(value_info["id"])
        # Abilities are named only by a kernel.bin: without one, show the id alone, greyed out.
        self._kernel_only_empty = (self._widget_type == "list"
                                   and param_type_info.get("source") == "junctionable_ability"
                                   and not self.manager.ability_names)
        self._list_combo.setEnabled(not self._kernel_only_empty)
        self._kernel_notice.setVisible(self._kernel_only_empty)
        self.set_value(current_value)

    def set_value(self, value):
        with QSignalBlocker(self._int_spinbox):
            self._int_spinbox.setValue(value)
        for bit, checkbox in enumerate(self._flag_checkboxes):
            with QSignalBlocker(checkbox):
                checkbox.setChecked(bool(value & (1 << bit)))
        with QSignalBlocker(self._list_combo):
            if self._widget_type == "list":
                if value not in self._list_combo_ids:  # Unknown value, add a temporary entry to not lose it
                    self._list_combo.addItem(f"{value}: open kernel.bin to name it"
                                             if self._kernel_only_empty else f"Unknown ({value})")
                    self._list_combo_ids.append(value)
                self._list_combo.setCurrentIndex(self._list_combo_ids.index(value))

    def get_value(self):
        if self._widget_type == "int":
            return self._int_spinbox.value()
        elif self._widget_type == "flags":
            value = 0
            for bit, checkbox in enumerate(self._flag_checkboxes):
                if checkbox.isChecked():
                    value += 1 << bit
            return value
        elif self._widget_type == "list":
            if self._list_combo.currentIndex() >= 0:
                return self._list_combo_ids[self._list_combo.currentIndex()]
            return 0
        else:  # "none": keep the raw byte value untouched
            return self._raw_value

    def set_raw_value(self, value):
        """Byte value kept for "none" param types, so unused data is written back unchanged."""
        self._raw_value = value

    def _on_value_changed(self):
        self._value_changed_callback()


class KadowakiWidget(QWidget):
    """Item menu editor (mitem.bin editor)."""

    CRONOS_KEY = "kadowaki/cronos_checkbox"

    def __init__(self, icon_path="Resources", game_data_folder="FF8GameData", file_registry=None):
        QWidget.__init__(self)

        if file_registry is None:  # The tool is used alone, it shares its files with nobody
            file_registry = FileRegistry()

        self.game_data = GameData(game_data_folder)
        self.game_data.load_item_data()
        self.game_data.load_mitem_data()
        self.game_data.load_gforce_data()
        self.manager = KadowakiManager(self.game_data)

        self.setWindowTitle("Kadowaki")
        self.setWindowIcon(QIcon(os.path.join(icon_path, 'hobbitdur.ico')))

        # File section: mitem.bin, this tool's one editable file, driven by the shared
        # header toolbar (Import / Save) through the registry.
        self.mitem_binding = FileBinding("mitem.bin", file_registry,
                                         load_callback=self.load_file, save_callback=self.save_file)
        # kernel.bin, complementary: the only source of the ability names (GF ability params).
        self.kernel_names = KernelNameSource(self.game_data, file_registry)
        self.kernel_names.changed.connect(self._on_kernel_names_changed)

        # Item list (left side), with a Ctrl+F search bar filtering it (item name or item id)
        self.item_list = QListWidget()
        self.item_list.setFixedWidth(180)
        self.item_list.currentRowChanged.connect(self.reload_selected_item)
        self.item_search = ListSearchBar.wrap(self.item_list, match_index=True)
        # Items 199-255 (FFNx AddMoreItems): rows added or removed at the end of the list.
        self.item_rows = ItemRowControls("field use")
        self.item_rows.add_requested.connect(self._add_item)
        self.item_rows.remove_requested.connect(self._remove_last_item)
        self.item_rows.move_requested.connect(self._move_item)
        self.item_list.currentRowChanged.connect(self.item_rows.set_selected_id)
        self.item_search.column.layout().addWidget(self.item_rows)

        # Editor (right side)
        self.item_name_label = QLabel("")
        self.item_name_label.setStyleSheet("font-size: 14pt; font-weight: bold;")

        self.type_combo = QComboBox()
        self.type_combo.setToolTip("Behaviour of the item in the menu, it defines how param1 and param2 are used")
        for index, item_type in enumerate(self.game_data.mitem_data_json["item_type"]):
            self.type_combo.addItem(item_type["name"])
            self.type_combo.setItemData(index, item_type["description"], Qt.ItemDataRole.ToolTipRole)
        self.type_combo.activated.connect(self._on_type_changed)
        type_layout = QHBoxLayout()
        type_label = QLabel("Type:")
        type_label.setToolTip(self.type_combo.toolTip())
        type_layout.addWidget(type_label)
        type_layout.addWidget(self.type_combo)
        type_layout.addStretch(1)

        self.flag_group = QGroupBox("Flags")
        self.flag_group.setToolTip("Targeting and usability of the item")
        self.flag_checkboxes = [QCheckBox() for _ in range(8)]
        flag_layout = QGridLayout()
        for bit, flag_info in enumerate(self.game_data.mitem_data_json["flag"]):
            self.flag_checkboxes[bit].setText(flag_info["name"])
            self.flag_checkboxes[bit].setToolTip(flag_info["description"])
            self.flag_checkboxes[bit].toggled.connect(self._on_data_changed)
            flag_layout.addWidget(self.flag_checkboxes[bit], bit % 4, bit // 4)
        self.flag_group.setLayout(flag_layout)

        self.param1_widget = ParamWidget("Param 1", self.manager, self._on_data_changed)
        self.param2_widget = ParamWidget("Param 2", self.manager, self._on_data_changed)
        param_layout = QHBoxLayout()
        param_layout.addWidget(self.param1_widget)
        param_layout.addWidget(self.param2_widget)

        self.editor_container = QWidget()
        editor_layout = QVBoxLayout()
        editor_layout.addWidget(self.item_name_label)
        editor_layout.addLayout(type_layout)
        editor_layout.addWidget(self.flag_group)
        editor_layout.addLayout(param_layout)
        editor_layout.addStretch(1)
        self.editor_container.setLayout(editor_layout)
        self.editor_container.setEnabled(False)

        main_editor_layout = QHBoxLayout()
        main_editor_layout.addWidget(self.item_search.column)
        main_editor_layout.addWidget(self.editor_container)

        # Unlock switch, as in SolomonRing: the flags the game never reads are greyed out, ticked
        # they can be edited anyway (for a mod giving them a use, or to tidy the stored byte).
        self.unlock_check = QCheckBox("Unlock fields unused by the vanilla game")
        self.unlock_check.setToolTip(
            "Off (default): a field the unmodified game never reads is shown - so you can see its "
            "value - but greyed out, so you cannot change something that does nothing.\n"
            "On: every field becomes editable, for a mod that gave those bytes a purpose. "
            "This only changes what the UI lets you edit; loading and saving are identical either way.")
        self.unlock_check.toggled.connect(self._on_unlock_toggled)
        # Cronos switch, this tool's own (each tool remembers its box): the item types the Cronos
        # mod reads differently, from their "cronos" entry of mitem.json.
        self.settings = QSettings("HobbitDur", "FF8UltimateEditor")
        self.cronos_check = QCheckBox("Cronos")
        self.cronos_check.setToolTip(
            "Item types as the Cronos mod reads them (RevivePercent.dll): param1 of \"Revive character\" and\n"
            "\"Revive GF\" (G-Returner) is the HP the revive gives back, in % of max HP (0 = vanilla 1/8, at most 100).\n"
            "Phoenix Down and Mega Phoenix take it from their kernel battle record instead (SolomonRing, Cronos box).\n"
            "Only names and fields change: the values loaded and saved are the same either way.")
        self.cronos_check.setChecked(self.settings.value(self.CRONOS_KEY, defaultValue=False, type=bool))
        self.manager.cronos = self.cronos_check.isChecked()
        self._refresh_type_tooltips()
        self.cronos_check.toggled.connect(self._on_cronos_toggled)
        unlock_row = QHBoxLayout()
        unlock_row.addWidget(self.unlock_check)
        unlock_row.addWidget(self.cronos_check)
        unlock_row.addStretch(1)

        main_layout = QVBoxLayout()
        main_layout.addLayout(unlock_row)
        main_layout.addLayout(main_editor_layout)
        self.setLayout(main_layout)

        self.mitem_binding.load_opened_file()  # Another tool may have opened mitem.bin already
        self.kernel_names.binding.load_opened_file()  # ...or a kernel.bin

    def file_bindings(self):
        """The files the shared header toolbar drives for this tool: mitem.bin, and kernel.bin as
        a complementary file naming the abilities."""
        return [self.mitem_binding, self.kernel_names.binding]

    def _on_kernel_names_changed(self):
        """A kernel.bin was opened or removed: re-label the ability choices of the shown item
        (edits are already in the item data, so nothing is lost)."""
        self.manager.ability_names = list(self.kernel_names.abilities)
        self.manager.item_names = dict(self.kernel_names.items)
        self.manager.rename_items()
        self._relabel_items()
        menu_item = self._selected_menu_item()
        if menu_item:
            self.item_name_label.setText(menu_item.name)
            self._update_param_widgets(menu_item)

    def _item_label(self, menu_item):
        return f"{menu_item.item_id}: {menu_item.name}" if menu_item.item_id >= 199 else menu_item.name

    def _relabel_items(self):
        for row, menu_item in enumerate(self.manager.menu_items):
            item = self.item_list.item(row)
            if item is not None:
                item.setText(self._item_label(menu_item))

    def _add_item(self):
        if self.manager.append_item() is None:
            return
        self.item_list.addItem(self._item_label(self.manager.menu_items[-1]))
        self.item_list.setCurrentRow(self.item_list.count() - 1)
        self.item_rows.set_row_count(len(self.manager.menu_items))
        self._mark_edited()

    def _remove_last_item(self):
        if not self.manager.remove_last_item():
            return
        self.item_list.takeItem(self.item_list.count() - 1)
        self.item_rows.set_row_count(len(self.manager.menu_items))
        self._mark_edited()

    def _move_item(self, step):
        """Move up / down: the selected item's field use swaps with the next one's, and the
        selection follows it to its new id (the names stay: they are the kernel.bin's, by id)."""
        item_id = self.item_list.currentRow()
        target = self.manager.move_item(item_id, step)
        if target is None:
            return
        self._relabel_items()
        self.item_list.setCurrentRow(target)
        self.reload_selected_item()
        self._mark_edited()

    def _mark_edited(self):
        dirty_state = getattr(self, "dirty_state", None)
        if dirty_state is not None:
            dirty_state.mark()

    def load_file(self, file_name):
        self.manager.load_file(file_name)
        self.editor_container.setEnabled(True)
        with QSignalBlocker(self.item_list):
            self.item_list.clear()
            self.item_list.addItems([self._item_label(menu_item) for menu_item in self.manager.menu_items])
        self.item_rows.set_row_count(len(self.manager.menu_items))
        self.item_search.select_first_match()  # Row 0, or the first match if a search is typed in

    def save_file(self):
        if self.manager.file_path:
            self.manager.save_file()

    def reload_selected_item(self):
        """Refresh the whole editor from the selected item data."""
        menu_item = self._selected_menu_item()
        if not menu_item:
            return
        self.item_name_label.setText(menu_item.name)
        with QSignalBlocker(self.type_combo):
            known_type = self.manager.get_item_type_info(menu_item.type_id) is not None
            if self.type_combo.count() > len(self.game_data.mitem_data_json["item_type"]):
                self.type_combo.removeItem(self.type_combo.count() - 1)  # Remove previous "Unknown" temporary entry
            if known_type:
                self.type_combo.setCurrentIndex(menu_item.type_id)
            else:
                self.type_combo.addItem(f"Unknown ({menu_item.type_id})")
                self.type_combo.setCurrentIndex(self.type_combo.count() - 1)
        for bit, checkbox in enumerate(self.flag_checkboxes):
            with QSignalBlocker(checkbox):
                checkbox.setChecked(bool(menu_item.flags & (1 << bit)))
        self._update_param_widgets(menu_item)

    def _selected_menu_item(self):
        index = self.item_list.currentRow()
        if 0 <= index < len(self.manager.menu_items):
            return self.manager.menu_items[index]
        return None

    def _update_param_widgets(self, menu_item):
        """Adapt param1/param2 widgets to the item type and show the item values."""
        item_type_info = self.manager.get_item_type_info(menu_item.type_id)
        if item_type_info:
            param1_type = item_type_info["param1"]
            param2_type = item_type_info["param2"]
        else:  # Unknown type, edit params as raw values
            param1_type = "unknown"
            param2_type = "unknown"
        self.param1_widget.set_raw_value(menu_item.param1)
        self.param2_widget.set_raw_value(menu_item.param2)
        self.param1_widget.set_param_type(param1_type)
        self.param2_widget.set_param_type(param2_type)
        self.param1_widget.set_value(menu_item.param1)
        self.param2_widget.set_value(menu_item.param2)
        self._update_flag_group(item_type_info)

    def _update_flag_group(self, item_type_info):
        """Grey out the flags of a type the game never reads them for (magazines, Pet nametag,
        Chocobo tag, Magical Lamp, Solomon Ring: Mitem_GetEffectiveFlags 0x4F7530 returns a constant
        for them). The byte stays as it is in the file."""
        ignored = bool(item_type_info and item_type_info.get("flags_ignored"))
        self.flag_group.setEnabled(not ignored or self.unlock_check.isChecked())
        if ignored:
            self.flag_group.setTitle(f"Flags (not read by the game for a {item_type_info['name']} item)")
            self.flag_group.setToolTip("The game ignores this byte for this type and uses its own targeting, "
                                       "so these boxes change nothing in game. They show the byte as stored; "
                                       "tick \"Unlock fields unused by the vanilla game\" to edit it.")
        else:
            self.flag_group.setTitle("Flags")
            self.flag_group.setToolTip("Targeting and usability of the item")

    def _on_unlock_toggled(self):
        menu_item = self._selected_menu_item()
        self._update_flag_group(self.manager.get_item_type_info(menu_item.type_id) if menu_item else None)

    def _refresh_type_tooltips(self):
        """Each type's description in the type list, as the Cronos box reads it."""
        for index, item_type in enumerate(self.game_data.mitem_data_json["item_type"]):
            shown = self.manager.get_item_type_info(item_type["id"]) or item_type
            self.type_combo.setItemData(index, shown["description"], Qt.ItemDataRole.ToolTipRole)

    def _on_cronos_toggled(self, checked):
        """The Cronos box: the params of the types Cronos reads differently get their Cronos meaning
        (the shown item's values stay as they are in the file)."""
        self.settings.setValue(self.CRONOS_KEY, bool(checked))
        self.manager.cronos = bool(checked)
        self._refresh_type_tooltips()
        menu_item = self._selected_menu_item()
        if menu_item:
            self._update_param_widgets(menu_item)

    def _on_type_changed(self):
        menu_item = self._selected_menu_item()
        if not menu_item:
            return
        if self.type_combo.currentIndex() < len(self.game_data.mitem_data_json["item_type"]):
            menu_item.type_id = self.game_data.mitem_data_json["item_type"][self.type_combo.currentIndex()]["id"]
        self._update_param_widgets(menu_item)  # Params keep their byte value but are reinterpreted for the new type

    def _on_data_changed(self):
        """Save the editor state to the selected item data."""
        menu_item = self._selected_menu_item()
        if not menu_item:
            return
        flags = 0
        for bit, checkbox in enumerate(self.flag_checkboxes):
            if checkbox.isChecked():
                flags += 1 << bit
        menu_item.flags = flags
        menu_item.param1 = self.param1_widget.get_value()
        menu_item.param2 = self.param2_widget.get_value()
