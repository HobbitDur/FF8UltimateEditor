"""
Inserting, removing and replacing instructions in the middle of a field script (.jsm).

The script data is a flat array of 4-byte instructions; everything that points into it must follow
when instructions move:
  - the script entry-point table (u16 per script, position in instructions in the low 15 bits, a flag
    in bit 15; its last entry is the end of the data): every position after the edit shifts;
  - the relative jumps JMP (0x02) and JPF (0x03): param = target index - own index (24-bit signed).
    Each one is recomputed from its own new position and its target's new position.
Nothing else in a .jsm holds an instruction position: GJMP and the REQ family name a script, LBL holds
its own script index, and the header offsets point before the script data.

The scripts must stay in the order of the table. The game does not run the file as it is: when the
field loads (FF8_EN.exe sub_52B3E0) it copies the scripts of the entities in use one after the other,
each one from its own entry up to the NEXT entry of the table. A script put at the end of the file while
its entry is in the middle of the table has its end before its start: only its first instruction is
copied (the bcgate_1 mechanic: silent, and all the models blue after 11 talks). So code is never
appended, it goes inside the script it belongs to; put_scripts_in_order repairs the files where an
older version of this tool did append some.

Inserted instructions belong to the instruction they are put before: a jump that targeted it now
lands on the first inserted one, so every path that reached it runs them too (e.g. a value stored
right before a CARDGAME's pushes is set whichever branch leads to the match).
"""
import struct

OPCODE_JMP = 0x02
OPCODE_JPF = 0x03
OPCODE_LBL = 0x05
RELATIVE_JUMP_OPCODES = (OPCODE_JMP, OPCODE_JPF)
MAX_POSITION = 0x7FFF  # 15-bit instruction position in the entry table


def encode(opcode: int, param: int = 0):
    """An instruction word: opcode in the high byte, 24-bit param (negative values wrap)."""
    return (opcode << 24) | (param & 0xFFFFFF)


def _sign_extend_24(value: int):
    return value - 0x1000000 if value & 0x800000 else value


def _layout(data: bytes):
    offset_section1, offset_script = struct.unpack_from("<HH", data, 4)
    if offset_section1 > offset_script or offset_script > len(data):
        raise ValueError("Not a field script: bad header offsets")
    nb_entries = (offset_script - offset_section1) // 2
    nb_instructions = (len(data) - offset_script) // 4
    return offset_section1, offset_script, nb_entries, nb_instructions


def _rebuild(data: bytes, new_words: list, position_map, target_map, old_words: list):
    """New file: entry table remapped with position_map, every relative jump re-aimed (its own new
    index from position_map, its target's from target_map). old_words[i] is None for a removed one."""
    offset_section1, offset_script, nb_entries, nb_instructions = _layout(data)
    result = bytearray(data[:offset_script])
    for entry_index in range(nb_entries):
        entry_offset = offset_section1 + entry_index * 2
        entry = struct.unpack_from("<H", data, entry_offset)[0]
        position = position_map(entry & 0x7FFF)
        if position > MAX_POSITION:
            raise ValueError("The field script is too long: its script table cannot address it")
        struct.pack_into("<H", result, entry_offset, (entry & 0x8000) | position)
    words = list(new_words)
    for old_index, word in enumerate(old_words):
        if word is None or word >> 24 not in RELATIVE_JUMP_OPCODES:
            continue
        new_index = position_map(old_index)
        target = target_map(old_index + _sign_extend_24(word & 0xFFFFFF))
        offset = target - new_index
        if not -0x800000 <= offset <= 0x7FFFFF:
            raise ValueError("A jump does not fit after the edit")
        words[new_index] = encode(word >> 24, offset)
    for word in words:
        result += struct.pack("<I", word)
    result += data[offset_script + nb_instructions * 4:]  # trailing bytes (none in vanilla files)
    return result


def instruction_words(data: bytes):
    _, offset_script, _, nb_instructions = _layout(data)
    return [struct.unpack_from("<I", data, offset_script + index * 4)[0] for index in range(nb_instructions)]


def _jumps(words: list):
    """(index, target) of every relative jump."""
    return [(index, index + _sign_extend_24(word & 0xFFFFFF)) for index, word in enumerate(words)
            if word >> 24 in RELATIVE_JUMP_OPCODES]


def script_starts(data: bytes):
    """Start (instruction index) of each script, in table order, without the end of the data and the
    padding that follow. [] when the header does not describe its entities like the PC game's files
    (a few unused maps)."""
    if len(data) < 8:
        return []
    nb_entity = sum(data[0:4])
    try:
        offset_section1, _, nb_entries, _ = _layout(data)
    except ValueError:
        return []
    if nb_entity == 0 or offset_section1 < 8 + 2 * nb_entity:
        return []
    entities = struct.unpack_from(f"<{nb_entity}H", data, 8)
    nb_scripts = max((entity >> 7) + (entity & 0x7F) + 1 for entity in entities)
    if nb_scripts >= nb_entries:
        return []
    return [position & 0x7FFF for position in struct.unpack_from(f"<{nb_scripts}H", data, offset_section1)]


def out_of_order_scripts(data: bytes):
    """The scripts (table indexes) that start after a script following them in the table: the game
    cannot load them (see the module doc). [] for a sound file."""
    result = []
    lowest_after = None
    starts = script_starts(data)
    for script in range(len(starts) - 1, -1, -1):
        if lowest_after is not None and starts[script] > lowest_after:
            result.append(script)
        lowest_after = starts[script] if lowest_after is None else min(lowest_after, starts[script])
    return result[::-1]


def put_scripts_in_order(data: bytes):
    """A copy of the .jsm with its scripts in the order of the table (the same data when they are).

    An appended talk (older versions of this tool) left the NPC's original talk where it was, without
    an entry: code of nobody at the end of the script before it, starting with the same LBL. It goes
    back after the appended code, which ends by jumping to it - that jump is no longer needed - or is
    dropped when nothing runs it (a talk that was replaced)."""
    misplaced = out_of_order_scripts(data)
    if not misplaced:
        return bytes(data)
    starts = script_starts(data)
    words = instruction_words(data)
    if min(starts) != 0 or max(starts) >= len(words):
        raise ValueError("The scripts are out of order and the script table does not cover the whole file")
    originals = {}  # misplaced script -> LBL of its original code
    for script in misplaced:
        label = words[starts[script]]
        others = [index for index, word in enumerate(words) if word == label and index not in starts]
        if label >> 24 == OPCODE_LBL and len(others) == 1:
            originals[script] = others[0]
    cuts = sorted({*starts, *originals.values(), len(words)})

    def end_of(start):
        return next(cut for cut in cuts if cut > start)

    jumps = _jumps(words)
    order = []  # old indexes, in their new order
    same_as = {}  # removed instruction -> the one that now stands for it
    placed = set()
    for script, start in enumerate(starts):
        if start in placed:  # two entries on one script
            continue
        placed.add(start)
        code = list(range(start, end_of(start)))
        if script in originals:
            original = originals[script]
            body = list(range(original + 1, end_of(original)))
            same_as[original] = start
            if body and any(target in range(original, body[-1] + 1) for index, target in jumps
                            if not original <= index <= body[-1]):
                if (code[-1], body[0]) in jumps and words[code[-1]] >> 24 == OPCODE_JMP:
                    same_as[code.pop()] = body[0]
                code += body
        order += code
    new_index = {old: new for new, old in enumerate(order)}
    new_index[len(words)] = len(order)
    kept_words = [word if index in new_index else None for index, word in enumerate(words)]

    def target_map(target):
        return new_index.get(same_as.get(target, target), target)

    result = _rebuild(data, [words[old] for old in order], lambda position: new_index[position], target_map, kept_words)
    if out_of_order_scripts(result):
        raise ValueError("The scripts could not be put in order")
    return bytes(result)


def insert_instructions(data: bytes, index: int, words: list, jumps_run_them: bool = True):
    """A copy of the .jsm with `words` inserted before instruction `index` (relative to the script
    data). Refused before a script's first instruction (its LBL): the new code would end the
    previous script instead. jumps_run_them False: a jump to `index` still goes to the instruction that
    was there, the new code only runs when the script comes to it from above."""
    _, _, nb_entries, nb_instructions = _layout(data)
    if not 0 < index < nb_instructions:
        raise ValueError(f"Cannot insert at instruction {index}")
    offset_section1 = struct.unpack_from("<H", data, 4)[0]
    starts = {struct.unpack_from("<H", data, offset_section1 + entry * 2)[0] & 0x7FFF for entry in range(nb_entries)}
    if index in starts:
        raise ValueError(f"Instruction {index} starts a script: insert after its LBL")
    count = len(words)
    old_words = instruction_words(data)
    new_words = old_words[:index] + list(words) + old_words[index:]

    def position_map(position):
        return position + count if position >= index else position

    def target_map(target):
        return target + count if target > index or (target == index and not jumps_run_them) else target

    return _rebuild(data, new_words, position_map, target_map, old_words)


def replace_instructions(data: bytes, start: int, end: int, words: list):
    """A copy of the .jsm with instructions [start, end) replaced by `words`. Refused when it would
    remove a script start, or code another part of the file jumps to."""
    offset_section1, _, nb_entries, nb_instructions = _layout(data)
    if not 0 < start < end <= nb_instructions:
        raise ValueError(f"Cannot replace instructions {start}-{end - 1}")
    starts = {struct.unpack_from("<H", data, offset_section1 + entry * 2)[0] & 0x7FFF for entry in range(nb_entries)}
    if any(start <= position < end for position in starts):
        raise ValueError("The instructions to replace hold a script start")
    old_words = instruction_words(data)
    if any(start <= target < end for index, target in _jumps(old_words) if not start <= index < end):
        raise ValueError("Another script jumps into the instructions to replace")
    new_words = old_words[:start] + list(words) + old_words[end:]
    kept_words = old_words[:start] + [None] * (end - start) + old_words[end:]
    moved_by = len(words) - (end - start)

    def position_map(position):
        return position + moved_by if position >= end else position

    return _rebuild(data, new_words, position_map, position_map, kept_words)


def remove_instructions(data: bytes, index: int, count: int):
    """A copy of the .jsm without instructions [index, index + count). Jumps into the removed range
    land on what follows it. Refused when it would remove a script start or a jump."""
    _, _, nb_entries, nb_instructions = _layout(data)
    if count <= 0 or not 0 < index or index + count > nb_instructions:
        raise ValueError(f"Cannot remove instructions {index}-{index + count - 1}")
    offset_section1 = struct.unpack_from("<H", data, 4)[0]
    starts = {struct.unpack_from("<H", data, offset_section1 + entry * 2)[0] & 0x7FFF for entry in range(nb_entries)}
    if any(index <= start < index + count for start in starts):
        raise ValueError("The instructions to remove hold a script start")
    old_words = instruction_words(data)
    if any(word >> 24 in RELATIVE_JUMP_OPCODES for word in old_words[index:index + count]):
        raise ValueError("The instructions to remove hold a jump")
    new_words = old_words[:index] + old_words[index + count:]
    kept_words = old_words[:index] + [None] * count + old_words[index + count:]

    def position_map(position):
        return position - count if position >= index + count else position

    def target_map(target):
        if target >= index + count:
            return target - count
        return min(target, index)

    return _rebuild(data, new_words, position_map, target_map, kept_words)
