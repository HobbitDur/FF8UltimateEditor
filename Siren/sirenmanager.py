from FF8GameData import itemids
from FF8GameData.gamedata import GameData


class PriceEntry:
    """One 4-byte entry of the price.bin file, indexed by item ID.

    Layout (little endian):
        - offset 0 (uint16): buy price divided by 10 (the game multiplies it back by 10)
        - offset 2 (byte)  : sell price multiplier
        - offset 3 (byte)  : unused padding (preserved as-is on save)

    The in-game sell price is (buy_price / 10) * sell_mult / 2, without its decimals (the game
    never rounds up: 149.5 is sold 149) and at least 1 G (FF8_EN.exe 0x4EDC50).
    Item id 0 ("Nothing") is a dummy entry with a price of 0.

    Cronos (``cronos`` True): its ShopPriceStep5.hext makes the game read the same bytes in finer
    steps, buy price = value at offset 0 * 5 and sell price = that value * sell_mult / 40, so one
    point of multiplier is 0.5 % of the buy price (vanilla: 5 %). A vanilla record keeps its prices
    there with its first value * 2 and its multiplier * 10.
    """

    PRICE_STEP = 10  # The game stores buy_price / 10 and multiplies it back by 10
    SELL_DIVISOR = 2
    CRONOS_PRICE_STEP = 5  # Cronos ShopPriceStep5.hext
    CRONOS_SELL_DIVISOR = 40

    def __init__(self, item_id, name, price_div10=0, sell_mult=0, padding=0):
        self.item_id = item_id
        self.name = name
        self.price_div10 = price_div10
        self.sell_mult = sell_mult
        self.padding = padding  # Byte 3, unused by the game but kept to stay byte-perfect
        self.cronos = False  # True: the prices are read and written in Cronos's steps (see the class doc)

    @property
    def price_step(self):
        return self.CRONOS_PRICE_STEP if self.cronos else self.PRICE_STEP

    @property
    def sell_divisor(self):
        return self.CRONOS_SELL_DIVISOR if self.cronos else self.SELL_DIVISOR

    @property
    def buy_price(self):
        return self.price_div10 * self.price_step

    @buy_price.setter
    def buy_price(self, value):
        self.price_div10 = max(0, min(int(value) // self.price_step, 0xFFFF))

    @property
    def sell_price(self):
        """The price the shop pays back when selling the item, without the Sell-High ability
        (display only)."""
        return max(1, self.price_div10 * self.sell_mult // self.sell_divisor)

    def to_bytes(self):
        return bytes([
            self.price_div10 & 0xFF,
            (self.price_div10 >> 8) & 0xFF,
            self.sell_mult & 0xFF,
            self.padding & 0xFF,
        ])

    def __str__(self):
        return (f"{self.name} (id {self.item_id}): buy {self.buy_price} G, "
                f"sell mult {self.sell_mult}, sell {self.sell_price} G")


class SirenManager:
    """price.bin editor logic, ported from the original Siren C# tool (Worker.cs)."""

    NB_BYTE_PER_ITEM = 4

    def __init__(self, game_data: GameData):
        self.game_data = game_data
        self.file_path = ""
        self.price_entries = []
        # Item names of an opened kernel.bin ({id: name}), over item.json's: the only names of
        # the items FFNx's AddMoreItems adds (199-255).
        self.item_names = {}
        self.cronos = False  # Cronos's price steps (ShopPriceStep5.hext), see PriceEntry

    @property
    def price_step(self):
        return PriceEntry.CRONOS_PRICE_STEP if self.cronos else PriceEntry.PRICE_STEP

    @property
    def sell_divisor(self):
        return PriceEntry.CRONOS_SELL_DIVISOR if self.cronos else PriceEntry.SELL_DIVISOR

    @property
    def max_buy_price(self):
        return 0xFFFF * self.price_step

    def set_cronos(self, enabled):
        """Read and write the prices in Cronos's steps or in the vanilla ones. The bytes of the
        loaded entries are not changed, only how their prices read."""
        self.cronos = bool(enabled)
        for price_entry in self.price_entries:
            price_entry.cronos = self.cronos

    def load_file(self, file_path):
        self.file_path = file_path
        with open(file_path, "rb") as in_file:
            file_data = in_file.read()
        self.price_entries = []
        nb_items = len(file_data) // self.NB_BYTE_PER_ITEM
        for item_id in range(nb_items):
            offset = item_id * self.NB_BYTE_PER_ITEM
            price_div10 = file_data[offset] | (file_data[offset + 1] << 8)
            sell_mult = file_data[offset + 2]
            padding = file_data[offset + 3]
            self.price_entries.append(
                PriceEntry(item_id, self.get_item_name(item_id), price_div10, sell_mult, padding))
        self.set_cronos(self.cronos)

    def save_file(self, file_path=""):
        if not file_path:
            file_path = self.file_path
        file_data = bytearray()
        for price_entry in self.price_entries:
            file_data.extend(price_entry.to_bytes())
        with open(file_path, "wb") as out_file:
            out_file.write(file_data)

    def append_item(self):
        """One more row, for the next item id (FFNx AddMoreItems reads up to id 255), priced 0 -
        what FFNx gives an item whose row is missing."""
        if len(self.price_entries) >= itemids.ITEM_ID_COUNT:
            return None
        item_id = len(self.price_entries)
        self.price_entries.append(PriceEntry(item_id, self.get_item_name(item_id)))
        self.price_entries[-1].cronos = self.cronos
        return self.price_entries[-1]

    def remove_last_item(self):
        """Drop the last row, only one the game never had (ids 199+)."""
        if len(self.price_entries) <= itemids.VANILLA_ITEM_COUNT:
            return False
        self.price_entries.pop()
        return True

    def rename_items(self):
        for price_entry in self.price_entries:
            price_entry.name = self.get_item_name(price_entry.item_id)

    def get_item_name(self, item_id):
        if self.item_names.get(item_id):
            return self.item_names[item_id]
        for item in self.game_data.item_data_json["items"]:
            # item.json goes on past the game's items (255 "Immune" is a monster data label)
            if item["id"] == item_id and item_id < itemids.VANILLA_ITEM_COUNT:
                return item["name"]
        return f"Item {item_id}"
