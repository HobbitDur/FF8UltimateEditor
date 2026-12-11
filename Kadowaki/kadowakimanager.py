import json
import os

from FF8GameData import itemids
from FF8GameData.gamedata import GameData


class MenuItem:
    """One 4-byte entry of the mitem.bin file, indexed by item ID."""

    def __init__(self, item_id, name, type_id=0, flags=0, param1=0, param2=0):
        self.item_id = item_id
        self.name = name
        self.type_id = type_id
        self.flags = flags
        self.param1 = param1
        self.param2 = param2

    def to_bytes(self):
        return bytes([self.type_id, self.flags, self.param1, self.param2])

    def __str__(self):
        return (f"{self.name} (id {self.item_id}): type {self.type_id}, flags 0x{self.flags:02x}, "
                f"param1 {self.param1}, param2 {self.param2}")


class KadowakiManager:
    NB_BYTE_PER_ITEM = 4

    def __init__(self, game_data: GameData):
        self.game_data = game_data
        self.file_path = ""
        self.menu_items = []
        self._lookup_json_cache = {}
        # The ability names come only from a kernel.bin (the tool sets them) - none built in.
        self.ability_names = []
        # Item names of an opened kernel.bin ({id: name}), over item.json's: the only names of
        # the items FFNx's AddMoreItems adds (199-255).
        self.item_names = {}
        # The Cronos box: an item type's "cronos" entry of mitem.json (what a Cronos DLL makes of
        # the type, e.g. RevivePercent's revive % in param1) replaces those keys of the type.
        self.cronos = False

    def load_file(self, file_path):
        self.file_path = file_path
        with open(file_path, "rb") as in_file:
            file_data = in_file.read()
        self.menu_items = []
        nb_items = len(file_data) // self.NB_BYTE_PER_ITEM
        for item_id in range(nb_items):
            offset = item_id * self.NB_BYTE_PER_ITEM
            self.menu_items.append(MenuItem(item_id, self.get_item_name(item_id), file_data[offset],
                                            file_data[offset + 1], file_data[offset + 2], file_data[offset + 3]))

    def save_file(self, file_path=""):
        if not file_path:
            file_path = self.file_path
        file_data = bytearray()
        for menu_item in self.menu_items:
            file_data.extend(menu_item.to_bytes())
        with open(file_path, "wb") as out_file:
            out_file.write(file_data)

    def append_item(self):
        """One more row, for the next item id (FFNx AddMoreItems reads up to id 255). It starts
        as "Refine only" with no field use - what FFNx gives an item whose row is missing."""
        if len(self.menu_items) >= itemids.ITEM_ID_COUNT:
            return None
        item_id = len(self.menu_items)
        self.menu_items.append(MenuItem(item_id, self.get_item_name(item_id), type_id=10))
        return self.menu_items[-1]

    def remove_last_item(self):
        """Drop the last row, only one the game never had (ids 199+)."""
        if len(self.menu_items) <= itemids.VANILLA_ITEM_COUNT:
            return False
        self.menu_items.pop()
        return True

    def move_item(self, item_id, step):
        """Swap row `item_id` with the one above (step -1) or below (+1): both items change id
        (itemids.move_target). Returns the id the item moved to, None if it cannot move."""
        target = itemids.move_target(item_id, step, len(self.menu_items))
        if target is None:
            return None
        items = self.menu_items
        items[item_id], items[target] = items[target], items[item_id]
        for moved_id in (item_id, target):
            items[moved_id].item_id = moved_id
            items[moved_id].name = self.get_item_name(moved_id)
        return target

    def rename_items(self):
        for menu_item in self.menu_items:
            menu_item.name = self.get_item_name(menu_item.item_id)

    def get_item_name(self, item_id):
        if self.item_names.get(item_id):
            return self.item_names[item_id]
        for item in self.game_data.item_data_json["items"]:
            # item.json goes on past the game's items (255 "Immune" is a monster data label)
            if item["id"] == item_id and item_id < itemids.VANILLA_ITEM_COUNT:
                return item["name"]
        return f"Item {item_id}"

    def get_item_type_info(self, type_id):
        """Return the mitem.json definition of an item type, None if the type is unknown. With the
        Cronos box ticked, as the Cronos mod reads it (its "cronos" keys over the vanilla ones)."""
        for item_type in self.game_data.mitem_data_json["item_type"]:
            if item_type["id"] == type_id:
                if self.cronos and item_type.get("cronos"):
                    return {**item_type, **item_type["cronos"]}
                return item_type
        return None

    def get_param_type_info(self, param_type_name):
        """Return the mitem.json definition of a param type (widget, description, values...)."""
        for param_type in self.game_data.mitem_data_json["param_type"]:
            if param_type["name"] == param_type_name:
                return param_type
        return None

    def get_param_list_values(self, param_type_info):
        """Return the [{id, name}] choices of a "list" param type, resolving the optional source json."""
        list_values = []
        source = param_type_info.get("source")
        if source == "gforce":
            list_values.extend(self.game_data.gforce_data_json["gforce"])
        elif source == "junctionable_ability":  # Ability names: only from a kernel.bin
            for ability_id, name in enumerate(self.ability_names):
                list_values.append({"id": ability_id,
                                    "name": name or ("None" if ability_id == 0 else f"Ability {ability_id}")})
        elif source == "quistis_blue_magic":  # Blue Magic limits in kernel order (limit_break.json)
            for entry in self._load_lookup_json("limit_break.json")["quistis_blue_magic"]:
                list_values.append({"id": entry["bit"], "name": entry["name"]})
        list_values.extend(param_type_info.get("values", []))
        list_values.extend(param_type_info.get("extra_values", []))
        return list_values

    def _load_lookup_json(self, json_name):
        """Load (once) a json of the shared FF8GameData resources that has no GameData loader."""
        if json_name not in self._lookup_json_cache:
            file_path = os.path.join(self.game_data.resource_folder_json, json_name)
            with open(file_path, encoding="utf8") as json_file:
                self._lookup_json_cache[json_name] = json.load(json_file)
        return self._lookup_json_cache[json_name]
