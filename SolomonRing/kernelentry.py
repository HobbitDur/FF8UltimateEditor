from FF8GameData.gamedata import GameData
from FF8GameData.kernel.kernelsubsectiondata import SubSectionData



def slot_array_is_packed(entry) -> bool:
    """Whether a Slot array (section 27) holds Cronos's 18 columns a row, two in each byte (SlotColumns.hext), and not the
    vanilla 12. A byte of the vanilla table is a set id, 0 to 15, and its last three columns are used; the 18 columns
    leave the last three bytes of each row at 0."""
    table = [entry.get(f"slot_{i}") for i in range(60)]
    return any(byte > 15 for byte in table) and not any(byte for i, byte in enumerate(table) if i % 12 >= 9)


class KernelEntry:
    """Generic accessor for a single entry (subsection) of a kernel data section.

    Generalizes the original ``GFData`` helper: raw numeric/flag fields are read
    and written in place on the subsection payload (offset math identical to
    ``GFData``), while name/description strings are read and written through the
    linked text section. On save the ``KernelManager`` recomputes every text
    offset and rebuilds the section bytes, so callers only mutate values here.

    ``field_defs`` is the list of field dicts for the section (see
    ``kernel_bin_data.json`` -> ``section_fields``). Each field has at least
    ``name``, ``offset`` (from the start of the subsection, i.e. including the
    leading text-offset words) and ``size``. Optional ``kind`` drives the editor
    widget (``int`` | ``enum`` | ``flags`` | ``ref``); it is irrelevant here.
    """

    def __init__(self, subsection: SubSectionData, text_section, nb_text_offset: int,
                 entry_index: int, field_defs: list, game_data: GameData):
        self.game_data = game_data
        self._subsection = subsection
        self._text_section = text_section
        self._nb_text_offset = nb_text_offset
        self._entry_index = entry_index
        self._fields = {f["name"]: f for f in field_defs}
        # The payload is the last data element of the subsection (after the text offsets).
        self._payload = subsection.get_data_list()[-1].get_data_hex()
        self._payload_start = subsection.nb_data_with_offset() * SubSectionData.OFFSET_SIZE

    @property
    def entry_index(self) -> int:
        """This entry's index in its section (a Blue Magic parameter row's spell and crisis level)."""
        return self._entry_index

    # ------------------------------------------------------------------ raw fields
    def has_field(self, name: str) -> bool:
        return name in self._fields

    def get(self, field_name: str) -> int:
        field = self._fields[field_name]
        offset = field["offset"] - self._payload_start
        raw = int.from_bytes(self._payload[offset: offset + field["size"]], "little")
        mask = field.get("mask")
        if raw == field.get("empty"):
            # An empty slot holds no flag: only the field that names the slot's content reads as "None".
            return mask if "pair_bit" in field else 0
        # The Duel's order bit (two buttons, the higher one first) comes with the buttons it orders.
        value = (raw & (mask | field.get("order_bit", 0))) if mask is not None else raw
        return value >> field.get("shift", 0)

    def set(self, field_name: str, value: int):
        """Write ``value`` into this field. When the field def carries a ``mask``
        (a sub-byte bitfield sharing its offset with sibling fields, e.g. the
        battle-command menu-flags byte split into a 3-bit flag group and a 5-bit
        submenu id), only the masked bits are touched - the other fields sharing
        that byte are read-modify-write preserved. A field with an ``empty`` word
        (Zell's Duel buttons) goes through _slot_word instead. ``shift``: the value read and given
        is the masked one without its low zeros (a Slot set in the high half of a byte)."""
        field = self._fields[field_name]
        offset = field["offset"] - self._payload_start
        size = field["size"]
        mask = field.get("mask")
        value = int(value) << field.get("shift", 0)
        if mask is not None:
            raw = int.from_bytes(self._payload[offset: offset + size], "little")
            if "empty" in field:
                value = self._slot_word(field, raw, value & (mask | field.get("order_bit", 0)))
            else:
                value = (raw & ~mask) | (value & mask)
        value &= (1 << (8 * size)) - 1
        self._payload[offset: offset + size] = value.to_bytes(length=size, byteorder="little")

    @staticmethod
    def _slot_word(field: dict, raw: int, value: int) -> int:
        """The whole word of a slot the game tests as ``raw == empty`` (Zell's Duel buttons,
        0xFFFF = unused). Keeping the bits outside the mask would turn an empty slot given a
        button into 0x0F10 (bit 0x800 = two buttons: the status page draws a stray icon) and
        a button set to "None" into 0xF0FF (not empty for the game: an input nobody can do).

        The field naming the button (it has ``pair_bit``) owns every bit but ``keeps``, the
        flag of the field sharing its word; ``pair_bit`` follows the number of buttons. The
        flag's own field only changes its bit, and nothing on an empty slot. ``order_bit`` (two buttons, the
        higher one first: Cronos's DLLs draw them in that order) only stays with two buttons."""
        empty, mask = field["empty"], field["mask"]
        if "pair_bit" not in field:
            return empty if raw == empty else (raw & ~mask) | value
        buttons, order = value & mask, value & field.get("order_bit", 0)
        if buttons == mask:
            return empty
        kept = 0 if raw == empty else raw & field.get("keeps", 0)
        two = buttons.bit_count() > 1
        return buttons | kept | (field["pair_bit"] if two else 0) | (order if two else 0)

    # ------------------------------------------------------------------ text fields
    def has_text(self, text_index: int) -> bool:
        if not self._text_section or text_index >= self._nb_text_offset:
            return False
        return self._text_list_index(text_index) < len(self._text_section.get_text_list())

    def _text_list_index(self, text_index: int) -> int:
        return self._entry_index * self._nb_text_offset + text_index

    def get_text(self, text_index: int) -> str:
        if not self.has_text(text_index):
            return ""
        return self._text_section.get_text_list()[self._text_list_index(text_index)].get_str()

    def display_name(self, fallback: str) -> str:
        """Name for lists and pickers; keep the original game text untouched."""
        name = self.get_text(0).strip()
        return fallback if not name or name.casefold() == "#nomsg" else name

    def set_text(self, text_index: int, value: str):
        if not self.has_text(text_index):
            return
        self._text_section.get_text_list()[self._text_list_index(text_index)].set_str(value)
