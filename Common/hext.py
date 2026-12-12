"""Reading back the .hext patches the tools write (the format FFNx and Hext Tools apply to the exe)."""
import re

_PATCH_LINE = re.compile(r"([0-9A-Fa-f]+)\s*=\s*([0-9A-Fa-f ]+)")


def parse_hext(text):
    """{address: byte} of a .hext's patch lines, each address with the + or - offset in force on its
    line added. Comments (#...) and other lines (such as 600000:1000, a page made writable) are
    ignored."""
    patches = {}
    offset = 0
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("+") or line.startswith("-"):
            offset = int(line[1:], 16) * (1 if line[0] == "+" else -1)
            continue
        match = _PATCH_LINE.fullmatch(line)
        if match:
            address = int(match.group(1), 16) + offset
            for index, byte in enumerate(bytes.fromhex(match.group(2))):
                patches[address + index] = byte
    return patches
