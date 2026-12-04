"""The magazine values FF8_EN.exe hardcodes, edited as a .hext patch (FFNx applies it to the game).

mmag.bin only places a page's own content; the readers draw the rest from immediates in their code:
the footer window and its hint string, the book text line height, the Duel combo and the weapon
remodel list spacing. Each value here is the operand of the instructions that use it, so the .hext
rewrites those bytes. Addresses: the 2013 Steam English exe (FF8_EN.exe); the other languages
place the code elsewhere, so the patch says which exe it is for (as Alexander's stage patch does).

Most operands are one byte the CPU sign-extends (push imm8, add reg, imm8, lea reg, [reg + disp8]):
those values stay in -128..127 (0..127 where a negative one makes no sense).
"""
import re
import struct
from dataclasses import dataclass

IMAGE_BASE = 0x400000

# Each group is the values that work together: the form shows each in its own box
GROUP_FOOTER = "Footer window (scroll hint of the multi-page books, both readers)"
GROUP_FOOTER_TEXT = "Footer hint text (tkmnmes3.bin section / index, each reader its own)"
GROUP_BOOK_TEXT = "Book text"
GROUP_DUEL = "Zell Duel combo (Combat King)"
GROUP_REMODEL = "Weapon remodel list (Weapons Monthly)"
GROUPS = (GROUP_FOOTER, GROUP_FOOTER_TEXT, GROUP_BOOK_TEXT, GROUP_DUEL, GROUP_REMODEL)

# Operand formats: struct format, signed
BYTE = "<b"
WORD = "<H"
DWORD = "<i"


@dataclass(frozen=True)
class Operand:
    address: int  # virtual address of the operand bytes in FF8_EN.exe
    fmt: str
    what: str  # the instruction, for the .hext comment

    @property
    def size(self):
        return struct.calcsize(self.fmt)


@dataclass(frozen=True)
class ExeValue:
    key: str
    label: str
    group: str
    vanilla: int
    minimum: int
    maximum: int
    operands: tuple
    tooltip: str = ""


def _footer_pair(tutorial, item, fmt, what):
    """The same operand in Menu_Magazine_Draw (Tutorial books) and Menu_ItemMagazine_Draw (Item menu)."""
    return (Operand(tutorial, fmt, f"Menu_Magazine_Draw: {what}"),
            Operand(item, fmt, f"Menu_ItemMagazine_Draw: {what}"))


EXE_VALUES = (
    ExeValue("footer_x", "Window X", GROUP_FOOTER, 24, 0, 127,
             _footer_pair(0x4C954B, 0x4FCB4D, WORD, "mov MENU_WINDOW_POS.x, imm16")
             + _footer_pair(0x4C952A, 0x4FCB2F, BYTE, "add eax, imm8 (the hint is centred in the window)"),
             "Left edge of the footer window. The hint is centred in it: x = (width - text width) / 2 + X."),
    ExeValue("footer_y", "Window Y", GROUP_FOOTER, 196, 0, 0xFFFF,
             _footer_pair(0x4C9554, 0x4FCB56, WORD, "mov MENU_WINDOW_POS.y, imm16"),
             "Top edge of the footer window."),
    ExeValue("footer_width", "Window width", GROUP_FOOTER, 336, 0, 0xFFFF,
             _footer_pair(0x4C955D, 0x4FCB5F, WORD, "mov MENU_WINDOW_SIZE.w, imm16")
             + _footer_pair(0x4C9517, 0x4FCB23, DWORD, "mov eax, imm32 (the hint is centred in the window)"),
             "Width of the footer window, which the hint is centred in."),
    ExeValue("footer_height", "Window height", GROUP_FOOTER, 20, 0, 0xFFFF,
             _footer_pair(0x4C9566, 0x4FCB68, WORD, "mov MENU_WINDOW_SIZE.h, imm16"),
             "Height of the footer window."),
    ExeValue("footer_text_y", "Hint Y", GROUP_FOOTER, 200, -0x8000, 0x7FFF,
             _footer_pair(0x4C952C, 0x4FCB32, DWORD, "push imm32 (y of menu_draw_text)"),
             "Where the hint's line starts (the window does not move with it)."),
    ExeValue("tutorial_footer_section", "Tutorial books: section", GROUP_FOOTER_TEXT, 13, 0, 127,
             (Operand(0x4C9504, BYTE, "Menu_Magazine_Draw: push imm8 (getMenuString section)"),),
             "The Tutorial menu's books draw tkmnmes3.bin string section / index (vanilla 13 / 28, "
             "\"... to go to Tutorial\")."),
    ExeValue("tutorial_footer_index", "index", GROUP_FOOTER_TEXT, 28, 0, 127,
             (Operand(0x4C9502, BYTE, "Menu_Magazine_Draw: push imm8 (getMenuString index)"),),
             "The Tutorial menu's books draw tkmnmes3.bin string section / index (vanilla 13 / 28)."),
    ExeValue("item_footer_section", "Item menu: section", GROUP_FOOTER_TEXT, 9, 0, 127,
             (Operand(0x4FCB04, BYTE, "Menu_ItemMagazine_Draw: push imm8 (getMenuString section)"),),
             "A magazine read from the Item menu draws tkmnmes3.bin string section / index (vanilla 9 / 22, "
             "\"... to go to Item screen\")."),
    ExeValue("item_footer_index", "index", GROUP_FOOTER_TEXT, 22, 0, 127,
             (Operand(0x4FCB02, BYTE, "Menu_ItemMagazine_Draw: push imm8 (getMenuString index)"),),
             "A magazine read from the Item menu draws tkmnmes3.bin string section / index (vanilla 9 / 22)."),
    ExeValue("book_line_height", "Line height", GROUP_BOOK_TEXT, 16, 0, 127,
             (Operand(0x4A14E5, BYTE, "sub_4A1200: add eax, imm8 (line break)"),),
             "Pixels between two lines of the pages' text overlays. The same drawer also draws the "
             "Chocobo World texts and the Tutorial menu's Information pages, which change with it.\n"
             "Cronos replaces this instruction (BookLineSpacing.dll spaces each page with its byte 0x19), "
             "so it is not edited with Cronos."),
    ExeValue("duel_button_step", "Button spacing", GROUP_DUEL, 40, -128, 127,
             (Operand(0x4FD872, BYTE, "Menu_ItemMagazine_DrawPage: add edi, imm8 (next button)"),
              Operand(0x4FD875, BYTE, "Menu_ItemMagazine_DrawPage: add eax, imm8 (next separator)")),
             "How far apart the buttons of the combo are drawn."),
    ExeValue("duel_separator_dx", "Separator X", GROUP_DUEL, -16, -128, 127,
             (Operand(0x4FD802, BYTE, "Menu_ItemMagazine_DrawPage: lea eax, [edi + disp8]"),),
             "Where the separator between two buttons is drawn, from the button after it."),
    ExeValue("duel_separator_icon", "Separator icon", GROUP_DUEL, 55, 0, 127,
             (Operand(0x4FD85D, BYTE, "Menu_ItemMagazine_DrawPage: push imm8 (icon.sp1 id)"),),
             "The icon.sp1 sprite drawn between two buttons."),
    ExeValue("remodel_name_dx", "Item name X", GROUP_REMODEL, 14, -128, 127,
             (Operand(0x4FD933, BYTE, "Menu_ItemMagazine_DrawPage: lea eax, [edi + disp8]"),),
             "Where an item's name starts, from its icon."),
    ExeValue("remodel_icon_dy", "Item icon Y", GROUP_REMODEL, -2, -128, 127,
             (Operand(0x4FD90B, BYTE, "Menu_ItemMagazine_DrawPage: lea ecx, [esi + disp8]"),),
             "Where an item's icon is drawn, from its line's text."),
)
EXE_VALUE_BY_KEY = {value.key: value for value in EXE_VALUES}


def virtual_to_file_offset(exe_bytes, address):
    """File offset of a virtual address of a PE image (through its section table)."""
    pe = struct.unpack_from("<I", exe_bytes, 0x3C)[0]
    sections = struct.unpack_from("<H", exe_bytes, pe + 6)[0]
    optional_size = struct.unpack_from("<H", exe_bytes, pe + 20)[0]
    image_base = struct.unpack_from("<I", exe_bytes, pe + 24 + 28)[0]
    rva = address - image_base
    table = pe + 24 + optional_size
    for index in range(sections):
        virtual_size, virtual_address, raw_size, raw_pointer = struct.unpack_from("<IIII", exe_bytes,
                                                                                    table + 40 * index + 8)
        if virtual_address <= rva < virtual_address + max(virtual_size, raw_size):
            return raw_pointer + rva - virtual_address
    raise ValueError(f"0x{address:X} is in no section of this exe")


def operand_bytes(operand: Operand, value: int) -> bytes:
    if operand.fmt == WORD:
        value &= 0xFFFF
    return struct.pack(operand.fmt, value)


# The opcode bytes in front of each operand: an exe whose code differs there (another build or
# language, or a patched instruction such as Cronos's BookLineSpacing.dll's) is not read from.
_WINDOW_STORE = bytes.fromhex("66 C7 05")  # mov word ptr [MENU_WINDOW_*], imm16
OPCODES = {
    0x4C954B: _WINDOW_STORE + bytes.fromhex("80 6A D7 01"), 0x4FCB4D: _WINDOW_STORE + bytes.fromhex("80 6A D7 01"),
    0x4C9554: _WINDOW_STORE + bytes.fromhex("82 6A D7 01"), 0x4FCB56: _WINDOW_STORE + bytes.fromhex("82 6A D7 01"),
    0x4C955D: _WINDOW_STORE + bytes.fromhex("84 6A D7 01"), 0x4FCB5F: _WINDOW_STORE + bytes.fromhex("84 6A D7 01"),
    0x4C9566: _WINDOW_STORE + bytes.fromhex("86 6A D7 01"), 0x4FCB68: _WINDOW_STORE + bytes.fromhex("86 6A D7 01"),
    0x4C952A: bytes.fromhex("83 C0"), 0x4FCB2F: bytes.fromhex("83 C0"),  # add eax, imm8
    0x4C9517: bytes.fromhex("B8"), 0x4FCB23: bytes.fromhex("B8"),  # mov eax, imm32
    0x4C952C: bytes.fromhex("68"), 0x4FCB32: bytes.fromhex("68"),  # push imm32
    0x4C9504: bytes.fromhex("6A"), 0x4C9502: bytes.fromhex("6A"),  # push imm8
    0x4FCB04: bytes.fromhex("6A"), 0x4FCB02: bytes.fromhex("6A"),
    0x4A14E5: bytes.fromhex("83 C0"),  # add eax, imm8
    0x4FD872: bytes.fromhex("83 C7"), 0x4FD875: bytes.fromhex("83 C0"),  # add edi / eax, imm8
    0x4FD802: bytes.fromhex("8D 47"),  # lea eax, [edi + disp8]
    0x4FD85D: bytes.fromhex("6A"),  # push imm8
    0x4FD933: bytes.fromhex("8D 47"),  # lea eax, [edi + disp8]
    0x4FD90B: bytes.fromhex("8D 4E"),  # lea ecx, [esi + disp8]
}


class ZoneExeValues:
    """The values in use: an opened FF8_EN.exe's (the base), edited by the user or by a .hext.
    Until an exe is opened the base is the vanilla game's, which only the preview uses."""

    def __init__(self):
        self.base = {value.key: value.vanilla for value in EXE_VALUES}
        self.values = dict(self.base)
        self.exe_loaded = False

    def __getitem__(self, key):
        return self.values[key]

    def set(self, key, value):
        spec = EXE_VALUE_BY_KEY[key]
        if not spec.minimum <= value <= spec.maximum:
            raise ValueError(f"{spec.label}: {value} is out of {spec.minimum}..{spec.maximum}")
        self.values[key] = value

    def reset(self):
        """Back to the exe's values."""
        self.values = dict(self.base)

    def reset_value(self, key):
        self.values[key] = self.base[key]

    def changed(self):
        """The values edited from the exe's, in the table's order."""
        return [spec for spec in EXE_VALUES if self.values[spec.key] != self.base[spec.key]]

    @staticmethod
    def read_exe(exe_bytes):
        """{key: value} of an FF8_EN.exe. ValueError when its code is not the one these addresses are
        for (each operand's opcode is checked), or when one value's operands disagree."""
        values = {}
        for spec in EXE_VALUES:
            read = []
            for operand in spec.operands:
                start = virtual_to_file_offset(exe_bytes, operand.address)
                opcode = OPCODES[operand.address]
                if exe_bytes[start - len(opcode):start] != opcode:
                    raise ValueError(f"0x{operand.address:X} ({operand.what}) is not that instruction in this exe: "
                                     "Zone reads the 2013 Steam English FF8_EN.exe")
                read.append(struct.unpack(operand.fmt, exe_bytes[start:start + operand.size])[0])
            if len(set(read)) != 1:
                raise ValueError(f"{spec.group} - {spec.label}: its instructions hold different values {read}")
            values[spec.key] = read[0]
        return values

    def load_exe(self, exe_bytes):
        """Take an FF8_EN.exe's values as the base (edits are dropped)."""
        self.base = self.read_exe(exe_bytes)
        self.values = dict(self.base)
        self.exe_loaded = True

    def close_exe(self):
        self.__init__()

    def hext_text(self, title="Zone"):
        """The .hext giving FF8_EN.exe the edited values (only those)."""
        lines = [f"#{title}: magazine values of the EN FF8 exe (FF8_EN.exe) - the addresses differ in the other "
                 "languages, do not use it with them.",
                 "#Made with the FF8 Ultimate Editor's Zone tool, by HobbitDur.",
                 f"+{IMAGE_BASE:X}"]
        for spec in self.changed():
            value = self.values[spec.key]
            lines.append("")
            lines.append(f"#{spec.group} - {spec.label}: {self.base[spec.key]} -> {value}")
            for operand in spec.operands:
                lines.append(f"#{operand.what}")
                lines.append(f"{operand.address - IMAGE_BASE:X} = {operand_bytes(operand, value).hex(' ').upper()}")
        lines.append("")
        return "\n".join(lines)

    @staticmethod
    def parse_hext(text):
        """{virtual address: byte} of a .hext's patch lines (its + offsets applied)."""
        patches = {}
        offset = 0
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            if line.startswith("+") or line.startswith("-"):
                offset = int(line[1:], 16) * (1 if line[0] == "+" else -1)
                continue
            match = re.fullmatch(r"([0-9A-Fa-f]+)\s*=\s*([0-9A-Fa-f ]+)", line)
            if match:
                address = int(match.group(1), 16) + offset
                for index, byte in enumerate(bytes.fromhex(match.group(2))):
                    patches[address + index] = byte
        return patches

    def load_hext(self, text):
        """Apply a .hext over the exe's values (its other lines are ignored). Returns the labels it set."""
        patches = self.parse_hext(text)
        self.reset()
        found = []
        for spec in EXE_VALUES:
            operand = spec.operands[0]
            data = [patches.get(operand.address + index) for index in range(operand.size)]
            if None in data:
                continue
            value = struct.unpack(operand.fmt, bytes(data))[0]
            if spec.minimum <= value <= spec.maximum:
                self.values[spec.key] = value
                found.append(spec.label)
        return found
