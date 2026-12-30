"""Monster battle .dat section 6: the camera animation collection.

Unlike the entity animation section (section 5), section 6 of a monster is NOT a byte-code
program. It is a *camera animation collection*: keyframed camera motions the battle engine
plays while filming the monster (a spell/ability effect points the camera at one of these).
The byte-code camera VM the wiki documents (opcodes 00-09 + the shared arithmetic/jumps)
lives in the camera *setting* half of a full camera blob, which monster files do not carry -
they ship only this collection (verified: all 133 non-empty c0m*.dat camera sections read as
a collection, EOF word == section length, every pointer resolves).

Layout (all offsets little-endian; verified against FF8_EN.exe BS_Camera_StartShot
@0x503520 and BS_Camera_ReadAnimation @0x503C70, and every vanilla monster file):

    collection:
        u16 nbOfSet
        u16 setPointer[nbOfSet]     # relative to collection start, x1
        u16 eof                     # == collection byte length
        ... sets (located by setPointer, not necessarily contiguous) ...

    set (at collection + setPointer[s]):
        s16 animPointer[8]          # x2, relative to the SET start; a slot is empty when
                                    # its target word is 0xFFFF (idle monsters reuse one
                                    # 0xFFFF for several slots, so pointers can overlap)

    animation (at set + 2*animPointer[a]): a chain of blocks, ended by a control word 0xFFFF
        block:
            u16 controlWord         # FOV = (cw>>6)&3, ROLL = (cw>>8)&3, LAYOUT = cw&1
            u16 fov[fov_words]      # 0/1 -> none (keep / default 0x200,0x200);
                                    # 2 -> one word (start==end); 3 -> two words (start,end)
            u16 roll[roll_words]    # 0/1 -> none (copy current / default 0,0);
                                    # 2 -> one word; 3 -> two words
            frame[...]              # until a word with bit15 set (the 0xFFFF terminator,
                                    # consumed); each frame is 18 bytes:
                u16 duration
                u8  posInterpMode ; u8 pad
                s16 posZ ; s16 posX ; s16 posY
                u8  lookInterpMode ; u8 pad
                s16 lookZ ; s16 lookX ; s16 lookY
              The attribute names are old: in the game's axes the three values are X, Y (the height,
              up is negative) and Z, so pos_z is X, pos_x is Y and pos_y is Z.

The model is a *view over the raw section bytes*: every editable field carries its absolute
offset, and setting it patches the raw bytearray in place. Every scalar the editor exposes is
fixed size (durations u16, coordinates s16, modes/FOV/ROLL), so editing a value never changes
the section length - a saved file is byte-for-byte identical except the bytes the user
actually changed. get_bytes() returns that raw bytearray; it is the single source of truth,
exactly like IfritSeq's hex box.
"""
import struct

FRAME_SIZE = 18
_EMPTY_ANIM_POINTER = -1          # 0xFFFF as a signed int16
_END_OF_ANIMATION = 0xFFFF        # a control word that ends the animation
NB_SLOT_PER_SET = 8               # the engine masks the requested anim index with & 7

# How many u16 words the FOV / ROLL field occupies for each 2-bit mode.
_FOV_WORDS = (0, 0, 1, 2)
_ROLL_WORDS = (0, 0, 1, 2)
DEFAULT_FOV = 512                 # FOV mode 1 (BS_Camera_ReadAnimation 0x503C70)
DEFAULT_ROLL = 0                  # roll mode 1


def control_easing(control_word: int) -> int:
    """Bits 1-5 of a block's control word, signed: BS_Camera_EaseTime (0x503FE0) applies a sine n
    times (n > 0, ease out) or 1 - cosine -n times (n < 0, ease in) to the block's time."""
    value = (control_word >> 1) & 0x1F
    return value - 32 if value & 0x10 else value


def make_control_word(fov_mode: int, roll_mode: int, layout: int, easing: int, high_bits: int = 0) -> int:
    """A block control word: bit 0 layout, bits 1-5 easing (-16..15), 6-7 FOV mode, 8-9 roll mode.
    `high_bits` keeps bits 10-14 (not read by the PC engine)."""
    if not -16 <= easing <= 15:
        raise ValueError("the easing goes from -16 to 15")
    return ((high_bits & 0x7C00) | (roll_mode & 3) << 8 | (fov_mode & 3) << 6
            | (easing & 0x1F) << 1 | (layout & 1))


class CameraParseError(ValueError):
    """The section does not read as a camera animation collection."""


class CameraField:
    """One scalar living at an absolute offset in the shared section buffer.

    Reading and writing go straight to the buffer, so the model never holds a second copy
    that could drift from the bytes, and an edit is a byte patch of known size.
    """
    __slots__ = ("data", "offset", "kind")

    def __init__(self, data: bytearray, offset: int, kind: str):
        self.data = data
        self.offset = offset
        self.kind = kind  # 'u16' | 's16' | 'u8'

    @property
    def bit_size(self) -> int:
        return 8 if self.kind == "u8" else 16

    @property
    def minimum(self) -> int:
        return -32768 if self.kind == "s16" else 0

    @property
    def maximum(self) -> int:
        return {"u8": 0xFF, "u16": 0xFFFF, "s16": 32767}[self.kind]

    def get(self) -> int:
        if self.kind == "u8":
            return self.data[self.offset]
        fmt = "<h" if self.kind == "s16" else "<H"
        return struct.unpack_from(fmt, self.data, self.offset)[0]

    def set(self, value: int):
        if not self.minimum <= value <= self.maximum:
            raise ValueError(f"{value} out of range for {self.kind}")
        if self.kind == "u8":
            self.data[self.offset] = value & 0xFF
        else:
            fmt = "<h" if self.kind == "s16" else "<H"
            struct.pack_into(fmt, self.data, self.offset, value)


class CameraFrame:
    """One 18-byte keyframe: a camera position and look-at, held for `duration` ticks."""

    def __init__(self, data: bytearray, offset: int):
        self.offset = offset
        self.duration = CameraField(data, offset + 0, "u16")
        self.pos_interp_mode = CameraField(data, offset + 2, "u8")
        # byte 3: padding (engine skips it)
        self.pos_z = CameraField(data, offset + 4, "s16")
        self.pos_x = CameraField(data, offset + 6, "s16")
        self.pos_y = CameraField(data, offset + 8, "s16")
        self.look_interp_mode = CameraField(data, offset + 10, "u8")
        # byte 11: padding
        self.look_z = CameraField(data, offset + 12, "s16")
        self.look_x = CameraField(data, offset + 14, "s16")
        self.look_y = CameraField(data, offset + 16, "s16")

    def fields(self):
        """(label, CameraField) pairs, in display order."""
        return [
            ("Duration", self.duration),
            ("Pos interp", self.pos_interp_mode),
            ("Pos X", self.pos_z), ("Pos Y", self.pos_x), ("Pos Z", self.pos_y),
            ("Look interp", self.look_interp_mode),
            ("Look X", self.look_z), ("Look Y", self.look_x), ("Look Z", self.look_y),
        ]


class CameraBlock:
    """One control-word block: FOV/ROLL setup + a list of keyframes."""

    def __init__(self, data: bytearray, offset: int):
        self.offset = offset
        self.control_word = struct.unpack_from("<H", data, offset)[0]
        self.fov_mode = (self.control_word >> 6) & 3
        self.roll_mode = (self.control_word >> 8) & 3
        self.layout = self.control_word & 1
        self.easing = control_easing(self.control_word)
        self.fov_start = None
        self.fov_end = None
        self.roll_start = None
        self.roll_end = None
        self.frames = []
        self.end = offset  # set by _parse

    def optional_fields(self):
        """(label, CameraField) pairs for the FOV/ROLL values that are actually stored."""
        result = []
        if self.fov_start is not None:
            result.append(("FOV start", self.fov_start))
        if self.fov_end is not None and self.fov_end is not self.fov_start:
            result.append(("FOV end", self.fov_end))
        if self.roll_start is not None:
            result.append(("Roll start", self.roll_start))
        if self.roll_end is not None and self.roll_end is not self.roll_start:
            result.append(("Roll end", self.roll_end))
        return result


class CameraAnimation:
    """One camera animation: a chain of blocks. Empty when the slot points at a 0xFFFF."""

    def __init__(self, slot: int, offset: int):
        self.slot = slot
        self.offset = offset
        self.empty = False
        self.blocks = []


class CameraSet:
    """One set of 8 animation slots."""

    def __init__(self, index: int, offset: int):
        self.index = index
        self.offset = offset
        self.animations = []  # 8 CameraAnimation


class CameraCollection:
    """The whole section 6, parsed as an editable view over its raw bytes."""

    def __init__(self, data: bytearray):
        self.data = data
        self.nb_set = 0
        self.eof = 0
        self.set_pointers = []
        self.sets = []
        self.empty = len(data) < 6
        if not self.empty:
            self._parse()

    # ------------------------------------------------------------------ parse
    def _u16(self, offset: int) -> int:
        if offset + 2 > len(self.data):
            raise CameraParseError(f"read past end at offset {offset}")
        return struct.unpack_from("<H", self.data, offset)[0]

    def _parse(self):
        self.nb_set = self._u16(0)
        if not 1 <= self.nb_set <= 32:
            raise CameraParseError(f"implausible set count {self.nb_set}")
        self.set_pointers = [self._u16(2 + 2 * index) for index in range(self.nb_set)]
        self.eof = self._u16(2 + 2 * self.nb_set)
        if self.eof != len(self.data):
            raise CameraParseError(f"eof word {self.eof} != section length {len(self.data)}")
        for index, pointer in enumerate(self.set_pointers):
            self.sets.append(self._parse_set(index, pointer))

    def _parse_set(self, index: int, set_offset: int) -> CameraSet:
        if not 0 <= set_offset < len(self.data):
            raise CameraParseError(f"set {index} pointer {set_offset} out of range")
        camera_set = CameraSet(index, set_offset)
        for slot in range(NB_SLOT_PER_SET):
            pointer = struct.unpack_from("<h", self.data, set_offset + 2 * slot)[0]
            camera_set.animations.append(self._parse_animation(slot, set_offset, pointer))
        return camera_set

    def _parse_animation(self, slot: int, set_offset: int, pointer: int) -> CameraAnimation:
        anim_offset = set_offset + 2 * pointer
        animation = CameraAnimation(slot, anim_offset)
        if pointer == _EMPTY_ANIM_POINTER or not 0 <= anim_offset < len(self.data) \
                or self._u16(anim_offset) == _END_OF_ANIMATION:
            animation.empty = True
            return animation
        position = anim_offset
        while True:
            control_word = self._u16(position)
            if control_word & 0x8000:  # 0xFFFF: end of the animation
                break
            block, position = self._parse_block(position)
            animation.blocks.append(block)
        return animation

    def _parse_block(self, offset: int):
        block = CameraBlock(self.data, offset)
        position = offset + 2
        fov_words = _FOV_WORDS[block.fov_mode]
        if fov_words >= 1:
            block.fov_start = CameraField(self.data, position, "u16")
            block.fov_end = (CameraField(self.data, position + 2, "u16") if fov_words == 2
                             else block.fov_start)  # 'same' mode shares the one word
        position += 2 * fov_words
        roll_words = _ROLL_WORDS[block.roll_mode]
        if roll_words >= 1:
            block.roll_start = CameraField(self.data, position, "u16")
            block.roll_end = (CameraField(self.data, position + 2, "u16") if roll_words == 2
                              else block.roll_start)
        position += 2 * roll_words
        while True:
            word = self._u16(position)
            if word & 0x8000:  # frame terminator (0xFFFF), consumed
                position += 2
                break
            if position + FRAME_SIZE > len(self.data):
                raise CameraParseError(f"frame at {position} runs past end of section")
            block.frames.append(CameraFrame(self.data, position))
            position += FRAME_SIZE
        block.end = position
        return block, position

    # ------------------------------------------------------------------- bytes
    def get_bytes(self) -> bytearray:
        """The section bytes, the single source of truth (patched in place on edit)."""
        return self.data

    def is_empty(self) -> bool:
        return self.empty


def parse_camera_collection(data) -> CameraCollection:
    """Parse section 6 into an editable collection. Raises CameraParseError on anything that
    does not read as a collection (so a caller can fall back to keeping the section raw)."""
    return CameraCollection(bytearray(data))


def _keyframe_bytes(pos, look, duration: int) -> bytes:
    """One 18-byte keyframe from (x, y, z) tuples. Stored order is Z, X, Y (see the layout)."""
    x, y, z = pos
    lx, ly, lz = look
    return (struct.pack("<H", duration) + struct.pack("<BB", 0, 0) + struct.pack("<hhh", z, x, y)
            + struct.pack("<BB", 0, 0) + struct.pack("<hhh", lz, lx, ly))


def build_default_animation() -> bytes:
    """Bytes for a minimal, ready-to-edit new camera animation: one block (default FOV/roll)
    with two keyframes (a start and an end, seeded with sane framing values copied from a
    vanilla shot), then the end-of-animation marker."""
    # control word: FOV mode 1 (default 0x200), ROLL mode 1 (default 0), layout 0 -> 0x0140.
    # Default modes store no FOV/roll words, so the block is just the keyframe list.
    control_word = (1 << 6) | (1 << 8)
    data = bytearray(struct.pack("<H", control_word))
    data += _keyframe_bytes((1739, 2985, -4001), (355, 236, 316), 15)
    data += _keyframe_bytes((1848, 5044, 286), (0, 0, 0), 15)
    data += struct.pack("<H", 0xFFFF)  # frame-list terminator
    data += struct.pack("<H", 0xFFFF)  # end-of-animation control word
    return bytes(data)


def add_animation_to_slot(data, set_index: int, slot: int) -> bytearray:
    """Return new section bytes with a default animation placed in a currently-empty slot.

    The animation is appended at the end of the section and the slot's pointer is repointed at
    it; the collection's EOF word (its byte length) and 4-byte alignment are kept consistent.
    Structural edit - unlike value edits, this changes the section length, which the file
    writer absorbs by recomputing the header offsets from each section's size.
    """
    collection = parse_camera_collection(data)
    if not 0 <= set_index < collection.nb_set:
        raise ValueError(f"set {set_index} does not exist")
    if not 0 <= slot < NB_SLOT_PER_SET:
        raise ValueError(f"slot {slot} is out of range")
    set_start = collection.set_pointers[set_index]
    new_data = bytearray(collection.get_bytes())
    # The anim pointer is (offset from the set start) / 2, so the animation must begin an even
    # number of bytes from the set: pad until it does.
    while (len(new_data) - set_start) % 2 != 0:
        new_data.append(0x00)
    anim_offset = len(new_data)
    pointer = (anim_offset - set_start) // 2
    if not -32768 <= pointer <= 32767:
        raise ValueError("the camera section is too large to add another animation")
    new_data += build_default_animation()
    while len(new_data) % 4 != 0:  # keep the section 4-byte aligned like vanilla
        new_data.append(0x00)
    struct.pack_into("<h", new_data, set_start + 2 * slot, pointer)   # repoint the slot
    struct.pack_into("<H", new_data, 2 + 2 * collection.nb_set, len(new_data))  # EOF == length
    return new_data


# --------------------------------------------------------------------- structural edits
# The edits below change the collection's length, so they rebuild it compactly instead of
# patching it in place: each set is its 8 slot pointers followed by its animations (an animation
# shared by several slots is written once, the empty slots share one 0xFFFF word), and the EOF
# word is the new length. Unedited animations keep their bytes; only the layout moves.

def _animation_bytes(collection, animation) -> bytes:
    """An animation's bytes, its blocks and the 0xFFFF control word that ends it."""
    end = animation.blocks[-1].end if animation.blocks else animation.offset
    return bytes(collection.data[animation.offset:end + 2])


def _slot_layout(collection):
    """[[(key, bytes or None) x 8] per set]; slots sharing an animation share its key."""
    return [[(None, None) if animation.empty else (animation.offset, _animation_bytes(collection, animation))
             for animation in camera_set.animations] for camera_set in collection.sets]


def _serialize(layout) -> bytearray:
    data = bytearray(2 + 2 * len(layout) + 2)
    set_pointers = []
    for slots in layout:
        set_start = len(data)
        set_pointers.append(set_start)
        data += bytes(2 * NB_SLOT_PER_SET)
        written, empty_at = {}, None
        for slot, (key, animation) in enumerate(slots):
            if animation is None:
                if empty_at is None:
                    empty_at = len(data)
                    data += struct.pack("<H", _END_OF_ANIMATION)
                offset = empty_at
            else:
                if key not in written:
                    written[key] = len(data)
                    data += animation
                offset = written[key]
            pointer = (offset - set_start) // 2
            if pointer > 32767:
                raise ValueError("the camera collection is too large (a set holds at most 64 KB)")
            struct.pack_into("<h", data, set_start + 2 * slot, pointer)
    struct.pack_into("<H", data, 0, len(layout))
    for index, pointer in enumerate(set_pointers):
        struct.pack_into("<H", data, 2 + 2 * index, pointer)
    if len(data) > 0xFFFF:
        raise ValueError("the camera collection is too large (64 KB at most)")
    struct.pack_into("<H", data, 2 + 2 * len(layout), len(data))
    return data


def _edit_slot(data, set_index: int, slot: int, edit) -> bytearray:
    """Rebuild the collection with one slot's animation replaced by edit(collection, animation),
    which returns the new animation bytes (None empties the slot)."""
    collection = parse_camera_collection(data)
    if not 0 <= set_index < collection.nb_set:
        raise ValueError(f"set {set_index} does not exist")
    if not 0 <= slot < NB_SLOT_PER_SET:
        raise ValueError(f"slot {slot} is out of range")
    layout = _slot_layout(collection)
    animation = collection.sets[set_index].animations[slot]
    layout[set_index][slot] = (object(), edit(collection, animation))  # its own copy from now on
    return _serialize(layout)


def rebuild_collection(data) -> bytearray:
    """The same collection, rebuilt compactly (every slot keeps its animation bytes)."""
    return _serialize(_slot_layout(parse_camera_collection(data)))


def _frame_of(animation, block_index: int, frame_index: int):
    if animation.empty or not 0 <= block_index < len(animation.blocks):
        raise ValueError(f"block {block_index} does not exist")
    frames = animation.blocks[block_index].frames
    if not 0 <= frame_index < len(frames):
        raise ValueError(f"keyframe {frame_index} does not exist")
    return frames[frame_index]


def insert_keyframe(data, set_index: int, slot: int, block_index: int, frame_index: int) -> bytearray:
    """Duplicate a keyframe right after itself (the new one starts as an exact copy)."""
    def edit(collection, animation):
        frame = _frame_of(animation, block_index, frame_index)
        raw = _animation_bytes(collection, animation)
        at = frame.offset - animation.offset + FRAME_SIZE
        return raw[:at] + raw[at - FRAME_SIZE:at] + raw[at:]
    return _edit_slot(data, set_index, slot, edit)


def remove_keyframe(data, set_index: int, slot: int, block_index: int, frame_index: int) -> bytearray:
    """Remove a keyframe. A block keeps at least one."""
    def edit(collection, animation):
        frame = _frame_of(animation, block_index, frame_index)
        if len(animation.blocks[block_index].frames) == 1:
            raise ValueError("a block keeps at least one keyframe")
        raw = _animation_bytes(collection, animation)
        at = frame.offset - animation.offset
        return raw[:at] + raw[at + FRAME_SIZE:]
    return _edit_slot(data, set_index, slot, edit)


def set_slot_animation(data, set_index: int, slot: int, animation: bytes = None) -> bytearray:
    """Put an animation in a slot (default: build_default_animation()); None empties the slot."""
    return _edit_slot(data, set_index, slot, lambda _collection, _old: animation)


def clear_slot(data, set_index: int, slot: int) -> bytearray:
    return set_slot_animation(data, set_index, slot, None)


def set_block_control(data, set_index: int, slot: int, block_index: int, fov_mode: int = None,
                      roll_mode: int = None, layout: int = None, easing: int = None) -> bytearray:
    """Change a block's control word. A FOV or roll mode stores 0, 1 or 2 words, so changing one
    can change the block's length: the values are kept where they can be (a fixed value becomes
    start and end; a start/end pair keeps its start), else the engine defaults are written."""
    def edit(collection, animation):
        if animation.empty or not 0 <= block_index < len(animation.blocks):
            raise ValueError(f"block {block_index} does not exist")
        block = animation.blocks[block_index]
        new_fov = block.fov_mode if fov_mode is None else fov_mode
        new_roll = block.roll_mode if roll_mode is None else roll_mode
        control_word = make_control_word(new_fov, new_roll, block.layout if layout is None else layout,
                                         block.easing if easing is None else easing, block.control_word)

        def words(count, start, end, default):
            start = default if start is None else start.get()
            end = start if end is None else end.get()
            return (start, end)[:count]
        values = (words(_FOV_WORDS[new_fov], block.fov_start, block.fov_end, DEFAULT_FOV)
                  + words(_ROLL_WORDS[new_roll], block.roll_start, block.roll_end, DEFAULT_ROLL))
        raw = _animation_bytes(collection, animation)
        start = block.offset - animation.offset
        frames = (block.frames[0].offset if block.frames else block.end - 2) - animation.offset
        head = struct.pack("<H", control_word) + b"".join(struct.pack("<H", v & 0xFFFF) for v in values)
        return raw[:start] + head + raw[frames:]
    return _edit_slot(data, set_index, slot, edit)
