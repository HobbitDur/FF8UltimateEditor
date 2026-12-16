"""
Parser for FF8 field character models: .mch files (main_chr.fs) and chara.one
containers (one per field). Produces the same data structures as the battle
.dat analyser (monsterdata), so the Ifrit3D viewer works on them unchanged.

Format references:
- FF8ModdingWiki: Field File Format/FileFormat_MCH.md and FileFormat_ONE.md
- ff8_mch Blender add-on by Shunsq/julianxhokaxhiu (GPLv3), used as reference
  implementation for the binary layouts.

Layout summary:
- d0xx.mch (main characters): TIM offset list (u32s until 0xFFFFFFFF), u32
  model data offset, then TIMs and model data. Field animations for main
  characters are NOT in the mch: each field's chara.one stores them.
- chara.one: u32 model count, then per-model headers (data offset/size, TIM
  offsets, model data offset, name). NPC models are stored inline as
  header-less MCH model data; main characters are stored as a name reference
  plus their animations for that field.
"""
import math
from typing import List, Optional

from PIL import Image

from FF8GameData.monsterdata import (
    BoneSection, Bone, GeometrySection, ObjectData, VerticesData, Vertex,
    GeometryTriangle, GeometryQuad, UV, AnimationSection, Animation,
    AnimationFrame, RotationType, PositionType, Matrix4x4,
)
from FF8GameData.tim.timfile import TimImage, decode_tim

MCH_TRIANGLE_OPCODE = 0x25010607
MCH_QUAD_OPCODE = 0x2d010709
# TIM offset lists (mch header and chara.one NPC headers) store flags in the
# high nibble of each dword: the engine reads offsets as `value & 0x0FFFFFFF`
# and stops on any negative dword (Field_CharaOne 0x532A40). Multi-texture
# files carry a countdown in the high byte (0x20..., 0x10..., 0x00...);
# 0xA0000000 marks a shared-texture reference instead of an offset.
MCH_OFFSET_MASK = 0x0FFFFFFF
MCH_MODEL_HEADER_SIZE = 0x40
MCH_BONE_SIZE = 64
MCH_FACE_SIZE = 64
MCH_VERTEX_SIZE = 8
MCH_SKIN_SIZE = 8
# chara.one main-character entries store the model scale in the 0xd0 flag
# dword; NPC entries have no scale field and use the default.
DEFAULT_MODEL_SCALE = 256.0
# Viewer position scale: mch animation offsets are in 1/256 world units and
# vertices are normalized to 1/256 units too, so /2048 matches Vertex.SCALE.
POSITION_VIEWER_SCALE = 1.0 / 2048.0


def _u32(data, offset: int) -> int:
    return int.from_bytes(data[offset:offset + 4], byteorder='little')


def _u16(data, offset: int) -> int:
    return int.from_bytes(data[offset:offset + 2], byteorder='little')


def _s16(data, offset: int) -> int:
    return int.from_bytes(data[offset:offset + 2], byteorder='little', signed=True)


def _signed12(value: int) -> int:
    """12-bit two's complement (full circle is 4096)."""
    return value - 0x1000 if value >= 0x800 else value


def mch_texture_id(tex_group: int, command: int, flags: int) -> int:
    """Face texture id carrying every per-face attribute the engine reads besides geometry, so
    they survive the viewer and a glTF round trip (material ff8_texture_<id>):
    bits 0-2 = TIM group (face +0x36), bit 3 = bit 0x04 of the face word +0x08, bits 8-15 = the
    primitive command byte +0x1D (bit 0x02 = PSX ABE: STP texels blend only on ABE faces).
    Decoded back with mch_texture_group / mch_texture_is_semi / mch_face_command / mch_face_flags."""
    return (tex_group & 0x7) | (((flags >> 2) & 1) << 3) | ((command & 0xFF) << 8)


def mch_texture_group(tex_id: int) -> int:
    return tex_id & 0x7


def mch_texture_is_semi(tex_id: int) -> bool:
    """ABE face: its STP texels blend (semi-transparent texture variant)."""
    return bool(mch_face_command(tex_id) & 0x02)


def mch_face_command(tex_id: int) -> int:
    return (tex_id >> 8) & 0xFF


def mch_face_flag_04(tex_id: int) -> bool:
    return bool(tex_id & 0x08)


class FieldModel:
    """A parsed field model, exposing the monsterdata sections the 3D viewer uses."""

    def __init__(self):
        self.name = ""
        self.bone_data = BoneSection()
        self.geometry_data = GeometrySection()
        self.animation_data = AnimationSection()
        # One slot per header TIM entry, None when undecodable (keeps face
        # texture ids aligned with their group rank).
        self.tim_images: List[Optional[TimImage]] = []
        self.nb_unknown_faces = 0
        # Model data header offsets (relative to model data start)
        self.anim_offset = 0
        self.tex_anim_offset = 0
        self.tex_anim_size = 0
        # Raw source pieces kept to write the model data back (write_model_data) after the
        # mesh is replaced (glTF import): header, bones, texture animation, face records
        # (templates for the bytes the engine ignores), and the vertex normalization.
        self.raw_header = b""
        self.raw_bones = b""
        self.raw_tex_anim = b""
        self.raw_faces: List[bytes] = []
        self.vertex_scale_factor = 1.0
        self.parsed_geometry = None  # geometry_data as parsed: mesh_replaced compares to it

    @property
    def mesh_replaced(self) -> bool:
        """Whether geometry_data was swapped since parsing (glTF mesh import)."""
        return self.parsed_geometry is not None and self.geometry_data is not self.parsed_geometry


def parse_model_data(data, base: int, vertex_scale_factor: float = 1.0) -> FieldModel:
    """Parse header-less MCH model data starting at `base`.

    vertex_scale_factor normalizes vertices so that bone lengths (1/256 world
    units) and vertices share the same unit: raw * 256 / character_scale.
    """
    model = FieldModel()

    nb_bones = _u32(data, base)
    nb_vertices = _u32(data, base + 0x04)
    model.tex_anim_size = _u32(data, base + 0x08)
    nb_faces = _u32(data, base + 0x0C)
    nb_skins = _u32(data, base + 0x14)
    bone_offset = _u32(data, base + 0x20)
    vertex_offset = _u32(data, base + 0x24)
    model.tex_anim_offset = _u32(data, base + 0x28)
    face_offset = _u32(data, base + 0x2C)
    skin_offset = _u32(data, base + 0x34)
    model.anim_offset = _u32(data, base + 0x38)

    if nb_bones > 512 or nb_vertices > 100000 or nb_faces > 100000:
        raise ValueError(f"Model data at {hex(base)} looks invalid "
                         f"(bones:{nb_bones}, vertices:{nb_vertices}, faces:{nb_faces})")
    model.raw_header = bytes(data[base:base + MCH_MODEL_HEADER_SIZE])
    model.raw_bones = bytes(data[base + bone_offset:base + bone_offset + nb_bones * MCH_BONE_SIZE])
    model.raw_tex_anim = bytes(data[base + model.tex_anim_offset:
                                    base + model.tex_anim_offset + model.tex_anim_size])
    model.raw_faces = [bytes(data[base + face_offset + i * MCH_FACE_SIZE:
                                  base + face_offset + (i + 1) * MCH_FACE_SIZE]) for i in range(nb_faces)]
    model.vertex_scale_factor = vertex_scale_factor

    # --- Bones (64 bytes each: parent u16 1-based, +8: length s16) ---
    model.bone_data.nb_bone = nb_bones
    for i in range(nb_bones):
        bone_pos = base + bone_offset + i * MCH_BONE_SIZE
        bone = Bone()
        raw_parent = _u16(data, bone_pos)
        bone.parent_id = 0xFFFF if raw_parent == 0 else raw_parent - 1
        bone.set_size_raw(_s16(data, bone_pos + 8))
        model.bone_data.bones.append(bone)

    # --- Vertices (8 bytes: x, y, z s16 + 2 unknown) ---
    vertices = []
    for i in range(nb_vertices):
        vertex_pos = base + vertex_offset + i * MCH_VERTEX_SIZE
        vertex = Vertex()
        # Slots chosen so get_list() == (-_x, _z, -_y) yields the plain PSX
        # file coordinates; the frame matrices handle all axis conversion.
        vertex._x = -round(_s16(data, vertex_pos) * vertex_scale_factor)
        vertex._z = round(_s16(data, vertex_pos + 2) * vertex_scale_factor)
        vertex._y = -round(_s16(data, vertex_pos + 4) * vertex_scale_factor)
        vertices.append(vertex)

    # --- Skin objects (8 bytes: first vertex u16, count u16, bone u16 1-based) ---
    skins = []
    for i in range(nb_skins):
        skin_pos = base + skin_offset + i * MCH_SKIN_SIZE
        first = _u16(data, skin_pos)
        count = _u16(data, skin_pos + 2)
        raw_bone = _u16(data, skin_pos + 4)
        bone_id = 0 if raw_bone == 0 else raw_bone - 1
        skins.append((first, count, bone_id))
    skins.sort(key=lambda skin: skin[0])

    object_data = ObjectData()
    covered = 0
    for first, count, bone_id in skins:
        if first > covered:  # gap: bind unclaimed vertices to the root bone
            object_data.vertices_data.append(_make_vertices_data(0, vertices[covered:first]))
        vertices_data = _make_vertices_data(bone_id, vertices[first:first + count])
        object_data.vertices_data.append(vertices_data)
        covered = max(covered, first + count)
    if covered < nb_vertices:
        object_data.vertices_data.append(_make_vertices_data(0, vertices[covered:]))
    object_data.nb_vertices_data = len(object_data.vertices_data)

    # --- Faces (64 bytes each) ---
    for i in range(nb_faces):
        face_pos = base + face_offset + i * MCH_FACE_SIZE
        opcode = _u32(data, face_pos)
        indexes = [_u16(data, face_pos + 0x0C + 2 * j) for j in range(4)]
        uvs = []
        for j in range(4):
            uv = UV()
            uv._u = data[face_pos + 0x2C + 2 * j]
            uv._v = data[face_pos + 0x2C + 2 * j + 1]
            uvs.append(uv)
        tex_group = _u16(data, face_pos + 0x36)
        # Byte 0x1D is the render-primitive command byte (Field_Chara-
        # CreateModelInstance / sub_531310); bit 0x02 = ABE (PSX semi-
        # transparency enable). STP-flagged texels only blend on ABE faces,
        # so ABE faces use the "semi" texture and the rest the "opaque" one.
        # The tex id carries it, with the face word +0x08 flag: see mch_texture_id().
        tex_id = mch_texture_id(tex_group, data[face_pos + 0x1D], _u16(data, face_pos + 0x08))

        if opcode == MCH_TRIANGLE_OPCODE:
            triangle = GeometryTriangle()
            triangle.vertex_indexes = indexes[:3]
            # get_triangles_with_uv pairs vta with index[2], vtb with [0], vtc with [1]
            triangle.vta = uvs[2]
            triangle.vtb = uvs[0]
            triangle.vtc = uvs[1]
            triangle.tex_id_1 = tex_id
            # tex_id_2 is the battle TPage word (0xFE00 bits = see-through face): none here
            triangle.tex_id_2 = 0
            object_data.triangles.append(triangle)
        elif opcode == MCH_QUAD_OPCODE:
            quad = GeometryQuad()
            quad.vertex_indexes = indexes
            quad.vta, quad.vtb, quad.vtc, quad.vtd = uvs
            quad.tex_id_1 = tex_id
            quad.tex_id_2 = 0
            object_data.quads.append(quad)
        else:
            model.nb_unknown_faces += 1
    object_data.nb_triangle = len(object_data.triangles)
    object_data.nb_quad = len(object_data.quads)

    model.geometry_data.nb_object = 1
    model.geometry_data.object_data = [object_data]
    model.geometry_data.end = nb_vertices
    model.parsed_geometry = model.geometry_data
    return model


def _face_record(template: bytes, opcode: int, indexes, uvs, tex_id: int) -> bytes:
    """One 64-byte face from a template face of the model. The engine (sub_531310 command 17)
    reads only the opcode, the s16 at 0x08 (bit 0x04 semi-transparency), the vertex indexes
    (0x0C), the primitive command byte 0x1D (bit 0x02 = ABE), the UVs (0x2C) and the TIM index
    (0x36): the rest is copied from the template."""
    record = bytearray(template)
    record[0:4] = opcode.to_bytes(4, 'little')
    for slot in range(4):
        index = indexes[slot] if slot < len(indexes) else 0
        record[0x0C + 2 * slot:0x0E + 2 * slot] = index.to_bytes(2, 'little')
        u, v = uvs[slot] if slot < len(uvs) else (0, 0)
        record[0x2C + 2 * slot] = u & 0xFF
        record[0x2D + 2 * slot] = v & 0xFF
    record[0x1D] = mch_face_command(tex_id)
    flags = _u16(record, 0x08) & ~0x04
    if mch_face_flag_04(tex_id):
        flags |= 0x04
    record[0x08:0x0A] = flags.to_bytes(2, 'little')
    record[0x36:0x38] = mch_texture_group(tex_id).to_bytes(2, 'little')
    return bytes(record)


def _default_face(opcode: int) -> bytes:
    """Face template for a model without any face of that kind (values of the vanilla faces)."""
    record = bytearray(MCH_FACE_SIZE)
    record[0:4] = opcode.to_bytes(4, 'little')
    record[0x08] = 1
    record[0x1C:0x20] = bytes((0x80, 0x7F, 0x80, 0x80))
    return bytes(record)


def write_model_data(model: FieldModel, animation_bytes: bytes) -> bytes:
    """Serialize header-less MCH model data from `model` (its current geometry) plus the given
    section 7 bytes. Bones, texture animation and the unknown header fields are written back
    from the parsed source; vertices, faces, skin objects and the draw group (section 5) are
    rebuilt. Layout as in every vanilla file: header, bones, vertices, texture animation,
    faces, section 5, skins, animation, back to back."""
    vertices = []
    skins = []
    for obj in model.geometry_data.object_data:
        for vertices_data in obj.vertices_data:
            if vertices_data.vertices:
                skins.append((len(vertices), len(vertices_data.vertices), vertices_data.bone_id + 1))
            vertices.extend(vertices_data.vertices)

    def raw16(value):
        return max(-32768, min(32767, int(round(value)))) & 0xFFFF

    factor = model.vertex_scale_factor or 1.0
    vertex_bytes = bytearray()
    for vertex in vertices:  # inverse of parse_model_data's slot mapping
        for value in (-vertex._x / factor, vertex._z / factor, -vertex._y / factor, 0):
            vertex_bytes += raw16(value).to_bytes(2, 'little')

    # Templates for the bytes the engine ignores: a face of the same kind and attributes
    # when the model has one (keeps them close to the original), else any of that kind.
    templates = {}
    for record in model.raw_faces:
        opcode = _u32(record, 0)
        attributes = mch_texture_id(_u16(record, 0x36), record[0x1D], _u16(record, 0x08))
        templates.setdefault((opcode, attributes), record)
        templates.setdefault((opcode, None), record)

    def template_for(opcode, tex_id):
        return (templates.get((opcode, tex_id))
                or templates.get((opcode, None)) or _default_face(opcode))

    faces = bytearray()
    nb_triangles = nb_quads = 0
    for obj in model.geometry_data.object_data:
        for triangle in obj.triangles:
            uvs = [(uv._u, uv._v) for uv in (triangle.vtb, triangle.vtc, triangle.vta)]
            faces += _face_record(template_for(MCH_TRIANGLE_OPCODE, triangle.tex_id_1), MCH_TRIANGLE_OPCODE,
                                  list(triangle.vertex_indexes[:3]), uvs, triangle.tex_id_1)
            nb_triangles += 1
        for quad in obj.quads:
            uvs = [(uv._u, uv._v) for uv in (quad.vta, quad.vtb, quad.vtc, quad.vtd)]
            faces += _face_record(template_for(MCH_QUAD_OPCODE, quad.tex_id_1), MCH_QUAD_OPCODE,
                                  list(quad.vertex_indexes[:4]), uvs, quad.tex_id_1)
            nb_quads += 1

    # One draw group covering every skin object, triangle and quad (what most vanilla models have).
    group = bytearray(32)
    group[0:4] = (0).to_bytes(2, 'little') + len(skins).to_bytes(2, 'little')
    group[16:24] = (0).to_bytes(2, 'little') + nb_triangles.to_bytes(2, 'little') \
        + (0).to_bytes(2, 'little') + nb_quads.to_bytes(2, 'little')
    skin_bytes = b"".join(first.to_bytes(2, 'little') + count.to_bytes(2, 'little')
                          + bone.to_bytes(2, 'little') + b"\x00\x00" for first, count, bone in skins)

    sections = [model.raw_bones, bytes(vertex_bytes), model.raw_tex_anim, bytes(faces), bytes(group),
                skin_bytes]
    offsets = []
    position = MCH_MODEL_HEADER_SIZE
    for section in sections:
        offsets.append(position)
        position += len(section)
    anim_offset = position

    header = bytearray(model.raw_header.ljust(MCH_MODEL_HEADER_SIZE, b"\x00"))
    header[0x04:0x08] = len(vertices).to_bytes(4, 'little')
    header[0x0C:0x10] = (nb_triangles + nb_quads).to_bytes(4, 'little')
    header[0x10:0x14] = (1).to_bytes(4, 'little')
    header[0x14:0x18] = len(skins).to_bytes(4, 'little')
    header[0x1C:0x20] = nb_triangles.to_bytes(2, 'little') + nb_quads.to_bytes(2, 'little')
    for slot, offset in zip((0x20, 0x24, 0x28, 0x2C, 0x30, 0x34), offsets):
        header[slot:slot + 4] = offset.to_bytes(4, 'little')
    header[0x38:0x3C] = anim_offset.to_bytes(4, 'little')
    return bytes(header) + b"".join(sections) + animation_bytes


def _make_vertices_data(bone_id: int, vertices: List[Vertex]) -> VerticesData:
    vertices_data = VerticesData()
    vertices_data.bone_id = bone_id
    vertices_data.nb_vertices = len(vertices)
    vertices_data.vertices = vertices
    return vertices_data


def _make_position(raw_group) -> List[PositionType]:
    """Map a file (x, y, z) root translation (field axes, z vertical) to
    viewer axes: RotX(-90) view conversion then the RotY(-90) facing turn,
    (x, y, z) -> (y, z, x)."""
    file_x, file_y, file_z = raw_group
    position = []
    for raw, sign in ((file_y, 1.0), (file_z, 1.0), (file_x, 1.0)):
        position_type = PositionType(0, raw)
        position_type.scale = sign * POSITION_VIEWER_SCALE
        position.append(position_type)
    return position


class FieldAnimation(Animation):
    """Animation whose frames use the field skeleton math.

    create_interpolated_frames (the viewer's "To 60 FPS" feature) builds the
    in-between frames through _create_frame_between, which computes battle
    .dat-style matrices and .dat-scaled positions; rebuild both field-style.
    """

    @staticmethod
    def _create_frame_between(frame_a: AnimationFrame, frame_b: AnimationFrame, step: float,
                              bones: List[Bone], **kwargs) -> AnimationFrame:
        # kwargs carries the interpolation mode and the neighbouring frames straight through:
        # picking the curve is the battle code's job, only the field-specific rebuild below is ours
        new_frame = Animation._create_frame_between(frame_a, frame_b, step, bones, **kwargs)
        for axis in range(3):
            new_frame.position[axis].scale = frame_a.position[axis].scale
        compute_frame_matrices(new_frame, bones)
        return new_frame


def parse_packed_animation_section(data, offset: int, nb_model_bones: int,
                                   end: Optional[int] = None) -> AnimationSection:
    """Parse a field animation section (chara.one format, Vehek's layout):
    u16 animation count, then per animation: u16 frame count, u16 bone count,
    frames of 3 s16 offsets + bone count * 4 packed bytes (12-bit rotations).
    """
    section = AnimationSection()
    if end is None:
        end = len(data)
    if offset + 2 > end:
        return section
    nb_animations = _u16(data, offset)
    pos = offset + 2
    for _ in range(nb_animations):
        if pos + 4 > end:
            break
        nb_frames = _u16(data, pos)
        nb_anim_bones = _u16(data, pos + 2)
        frame_size = 6 + 4 * nb_anim_bones
        if nb_frames > 1000 or nb_anim_bones > 512 or pos + 4 + nb_frames * frame_size > end:
            break
        pos += 4
        animation = FieldAnimation()
        for _ in range(nb_frames):
            frame = AnimationFrame(nb_model_bones)
            frame.position = _make_position((_s16(data, pos), _s16(data, pos + 2), _s16(data, pos + 4)))
            # Bits 6-7 of each pose's 4th byte are unused by the engine decode
            # but set in a few vanilla files; kept for byte-exact saving.
            frame.pose_high_bits = []
            pos += 6
            for bone_index in range(nb_anim_bones):
                byte_1, byte_2, byte_3, byte_4 = data[pos:pos + 4]
                pos += 4
                frame.pose_high_bits.append(byte_4 & 0xC0)
                # Axis mapping from the engine pose decode (sub_533CD0):
                # byte 1 -> X, byte 2 -> Y, byte 3 -> Z (byte 4 = high bits).
                # Values are shifted left twice (the engine stores them <<2 and
                # its sine tables index with & 0xFFF): full circle = 1024 raw.
                rot_x = _signed12(((byte_1 | ((byte_4 & 0x03) << 8)) << 2) & 0xFFF)
                rot_y = _signed12(((byte_2 | ((byte_4 & 0x0C) << 6)) << 2) & 0xFFF)
                rot_z = _signed12(((byte_3 | ((byte_4 & 0x30) << 4)) << 2) & 0xFFF)
                if bone_index < nb_model_bones:
                    frame.rotation_vector_data[bone_index] = [
                        RotationType(True, 0, rot_x),
                        RotationType(True, 0, rot_y),
                        RotationType(True, 0, rot_z),
                    ]
            for bone_index in range(nb_anim_bones, nb_model_bones):
                frame.rotation_vector_data[bone_index] = [
                    RotationType(True, 0, 0),
                    RotationType(True, 0, 0),
                    RotationType(True, 0, 0),
                ]
            animation.frames.append(frame)
        section.animations.append(animation)
    section.nb_animations = len(section.animations)
    if section.nb_animations < nb_animations:
        # A few vanilla entries declare animations whose headers are garbage
        # (e.g. bgroom_2): keep the declared count and the raw remainder so
        # saving reproduces the file byte-exactly.
        section.declared_nb_animations = nb_animations
        section.raw_tail = bytes(data[pos:end])
    return section


def write_packed_animation_section(animation_data: AnimationSection) -> bytes:
    """Serialize an animation section back to the packed chara.one format
    (exact inverse of parse_packed_animation_section).

    Angles are quantized to the format's 10-bit resolution (a no-op for
    unmodified frames, whose two low bits are always zero); root offsets and
    rotations wrap into their 16/12-bit ranges.
    """
    out = bytearray()
    declared = getattr(animation_data, 'declared_nb_animations', len(animation_data.animations))
    out += declared.to_bytes(2, 'little')
    for animation in animation_data.animations:
        frames = animation.frames
        nb_bones = len(frames[0].rotation_vector_data) if frames else 0
        out += len(frames).to_bytes(2, 'little')
        out += nb_bones.to_bytes(2, 'little')
        for frame in frames:
            # position slots hold the raw file values as (y, z, x) - see _make_position
            for position_type in (frame.position[2], frame.position[0], frame.position[1]):
                out += (int(round(position_type.get_pos_raw())) & 0xFFFF).to_bytes(2, 'little')
            high_bits = getattr(frame, 'pose_high_bits', ())
            for bone_index, rotations in enumerate(frame.rotation_vector_data):
                packed = [(int(round(rotations[axis].get_rotate_raw())) & 0xFFF) >> 2
                          for axis in range(3)]
                out.append(packed[0] & 0xFF)
                out.append(packed[1] & 0xFF)
                out.append(packed[2] & 0xFF)
                out.append(((packed[0] >> 8) & 0x3)
                           | (((packed[1] >> 8) & 0x3) << 2)
                           | (((packed[2] >> 8) & 0x3) << 4)
                           | (high_bits[bone_index] if bone_index < len(high_bits) else 0))
    out += getattr(animation_data, 'raw_tail', b'')
    return bytes(out)


def parse_uncompressed_animation_section(data, offset: int, nb_model_bones: int,
                                         end: Optional[int] = None) -> AnimationSection:
    """Parse the animation section embedded in main_chr .mch files:
    u16 animation count, then per animation: u16 frame count, u16 bone count,
    frames of 3 s16 offsets + bone count * 3 u16 rotations (4096 = full circle).
    Usually a single rest-pose animation.
    """
    section = AnimationSection()
    if end is None:
        end = len(data)
    if offset + 2 > end:
        return section
    nb_animations = _u16(data, offset)
    pos = offset + 2
    for _ in range(nb_animations):
        if pos + 4 > end:
            break
        nb_frames = _u16(data, pos)
        nb_anim_bones = _u16(data, pos + 2)
        pos += 4
        frame_size = 6 + 6 * nb_anim_bones
        if nb_frames > 1000 or nb_anim_bones > 512 or pos + nb_frames * frame_size > end:
            break
        animation = FieldAnimation()
        for _ in range(nb_frames):
            frame = AnimationFrame(nb_model_bones)
            frame.position = _make_position((_s16(data, pos), _s16(data, pos + 2), _s16(data, pos + 4)))
            pos += 6
            for bone_index in range(nb_anim_bones):
                rot_x = _s16(data, pos)
                rot_y = _s16(data, pos + 2)
                rot_z = _s16(data, pos + 4)
                pos += 6
                if bone_index < nb_model_bones:
                    frame.rotation_vector_data[bone_index] = [
                        RotationType(True, 0, rot_x),
                        RotationType(True, 0, rot_y),
                        RotationType(True, 0, rot_z),
                    ]
            for bone_index in range(nb_anim_bones, nb_model_bones):
                frame.rotation_vector_data[bone_index] = [
                    RotationType(True, 0, 0),
                    RotationType(True, 0, 0),
                    RotationType(True, 0, 0),
                ]
            animation.frames.append(frame)
        section.animations.append(animation)
    section.nb_animations = len(section.animations)
    return section


# --- Field skeleton math, engine-exact (FF8_EN.exe field model runtime:
# --- Field_CharaAnimateAndBuildSkeletons 0x533CD0,
# --- Field_CharaBuildBoneRotationMatrix 0x533F90).
# Pose bytes 1, 2, 3 hold three 10-bit angles a, b, c (high bits in byte 4),
# stored <<2 by the engine: full circle = 1024 raw / 4096 shifted. In the
# GTE word layout (as applied to vectors: out_i = row_i . v), each bone's
# local rotation is the classic composition
#   local = RotX(a) * RotY(b) * RotZ(c)      (positive angles)
# in PSX coordinates (x right, y down, z forward). Hierarchy:
#   world = parent_world * local
#   position = parent_world * (0, 0, parent_length) + parent_position
# The engine parents every model under a pre-root record with a constant
# RotY(+90 deg) (angles (0,1024,0), Field_CharaCreateModelInstance 0x531980).
# The viewer is y-up: a 180-degree X flip is baked into the pre-root.


# The field world is z-vertical (entity yaw is a Z rotation, sub_472B30);
# models are authored y-vertical and the engine pre-root RotY(+90) stands
# them up into that world. VIEW_CONVERT maps the z-vertical field world to
# the viewer's y-up world (RotX(-90)); VIEWER_FACING_DEG turns the model
# to face the default camera (purely cosmetic).
VIEW_CONVERT_X_SIGN = -1.0
VIEWER_FACING_DEG = -90.0


def _pre_root_matrix() -> Matrix4x4:
    """Facing turn * view conversion (RotX(-90)) * engine pre-root RotY(+90)."""
    facing = Matrix4x4.CreateRotationY(VIEWER_FACING_DEG)
    view = Matrix4x4.CreateRotationX(VIEW_CONVERT_X_SIGN * 90.0)
    pre = Matrix4x4.CreateRotationY(90.0)
    return Matrix4x4.MultiplyRowMajor(facing, Matrix4x4.MultiplyRowMajor(view, pre))


def compute_frame_matrices(frame: AnimationFrame, bones: List[Bone]):
    """Build world-space bone matrices for one frame."""
    for bone_id, bone in enumerate(bones):
        rots = frame.rotation_vector_data[bone_id]
        x_rot = Matrix4x4.CreateRotationX(rots[0].get_rotate_deg())
        y_rot = Matrix4x4.CreateRotationY(rots[1].get_rotate_deg())
        z_rot = Matrix4x4.CreateRotationZ(rots[2].get_rotate_deg())
        local = Matrix4x4.MultiplyRowMajor(x_rot, Matrix4x4.MultiplyRowMajor(y_rot, z_rot))
        parent_id = bone.parent_id
        if parent_id != 0xFFFF:
            parent_mat = frame.bone_matrices[parent_id]
            parent_size = bones[parent_id].get_size()
        else:
            parent_mat = _pre_root_matrix()
            parent_size = 0.0
        world = Matrix4x4.MultiplyRowMajor(parent_mat, local)
        world.M41 = parent_mat.M13 * parent_size + parent_mat.M41
        world.M42 = parent_mat.M23 * parent_size + parent_mat.M42
        world.M43 = parent_mat.M33 * parent_size + parent_mat.M43
        frame.bone_matrices[bone_id] = world


def compute_animation_matrices(animation_section: AnimationSection, bone_section: BoneSection):
    """Build world-space bone matrices for every frame (what the viewer consumes)."""
    for animation in animation_section.animations:
        for frame in animation.frames:
            compute_frame_matrices(frame, bone_section.bones)


class MchFile:
    """A main_chr d0xx.mch file: TIM offset list, model data offset, then content."""

    def __init__(self, data):
        self.data = data
        self.tim_offsets: List[int] = []
        pos = 0
        while pos + 4 <= len(data):
            value = _u32(data, pos)
            pos += 4
            if value & 0x80000000:  # terminator (0xFFFFFFFF)
                break
            self.tim_offsets.append(value & MCH_OFFSET_MASK)
        else:
            raise ValueError("Not a valid MCH file (no TIM offset terminator)")
        self.model_address = _u32(data, pos) & MCH_OFFSET_MASK
        if self.model_address + 0x40 > len(data):
            raise ValueError("Not a valid MCH file (model data offset out of range)")

    def rebuild_with_model(self, model: FieldModel) -> bytes:
        """The .mch bytes with `model`'s mesh written in (TIM list + TIMs kept, they always
        come before the model data; the mch rest animation is copied verbatim - the game
        replaces it with each field's chara.one animations anyway)."""
        rest_animation = bytes(self.data[self.model_address + model.anim_offset:])
        return bytes(self.data[:self.model_address]) + write_model_data(model, rest_animation)

    def build_model(self, character_scale: float = DEFAULT_MODEL_SCALE) -> FieldModel:
        factor = DEFAULT_MODEL_SCALE / character_scale if character_scale else 1.0
        model = parse_model_data(self.data, self.model_address, factor)
        model.tim_images = [decode_tim(self.data, offset) for offset in self.tim_offsets]
        # The game never reads the mch-internal rest animation (the loader
        # patches the anim offset to the chara.one block before converting);
        # it is dev-tool leftover data in an uncompressed 6-byte format.
        model.animation_data = parse_uncompressed_animation_section(
            self.data, self.model_address + model.anim_offset, model.bone_data.nb_bone)
        compute_animation_matrices(model.animation_data, model.bone_data)
        return model


class CharaOneEntry:
    def __init__(self):
        self.index = 0
        self.name = ""
        self.data_offset = 0  # absolute offset of the model textures + data block
        self.size = 0
        self.is_main = False  # main character: model comes from main_chr d0xx.mch
        self.scale_raw = 0  # raw scale (main characters only); world scale = raw / 16
        # Main characters: main_chr model number = low 16 bits of the 0xD0 flag. The engine
        # (Field_CharaOne 0x532A40) loads main_chr/d<NNN>.mch from it; the optional 4-char header
        # name is never read (e.g. bgmast_6 has nameless main entries).
        self.main_chr_id: Optional[int] = None
        self.tim_offsets: List[int] = []  # absolute offsets
        # NPC variant with no own texture: index of the entry whose texture is
        # reused (0xA0 dword in place of the TIM list, bits 20-27 = entry index).
        self.shared_tex_entry: Optional[int] = None
        self.model_offset = 0  # absolute offset of the model data (NPC only)
        # Header layout info, kept so saving can patch the entry in place.
        self.header_pos = 0  # file position of this entry's header (offset field)
        self.has_size_bis = False

    def get_scale(self) -> float:
        if self.is_main and self.scale_raw:
            return self.scale_raw / 16.0
        return DEFAULT_MODEL_SCALE

    @property
    def mch_file_name(self) -> str:
        """main_chr file of a main character entry, as the engine builds it (d + 3 digits)."""
        return f"d{self.main_chr_id:03d}.mch"

    def __repr__(self):
        kind = "main" if self.is_main else "npc"
        return (f"CharaOneEntry({self.index}:{self.name} [{kind}] data:{hex(self.data_offset)} "
                f"size:{hex(self.size)} tims:{len(self.tim_offsets)})")


def _is_model_name(raw: bytes) -> bool:
    """4-char model names like d000, p065, n002, o028."""
    return len(raw) == 4 and all(0x30 <= b <= 0x7A and b != 0x3F for b in raw)


class CharaOne:
    """A field chara.one container.

    Two layouts exist in the PC files:
    - headered: u32 model count then per-model headers (most fields). Optional
      fields vary per file: duplicated size, model name, 0xEEEEEEEE marker.
    - headerless: u32 EOF then raw TIM / model-data / animation blocks back to back, with the
      model index stored at the END of the file, read backwards (PS-style layout kept for some
      fields, see _parse_headerless_index).
    """

    def __init__(self, data):
        self.data = data
        self.entries: List[CharaOneEntry] = []
        self.headerless = False
        first_dword = _u32(data, 0)
        if first_dword == len(data):
            self.headerless = True
            self._parse_headerless()
        elif first_dword <= 64:
            self._parse_headered(first_dword)
        else:
            raise ValueError(f"Not a valid chara.one file (first dword: {hex(first_dword)})")

    def _parse_headered(self, nb_models: int):
        data = self.data
        pos = 4
        for i in range(nb_models):
            entry = CharaOneEntry()
            entry.index = i
            entry.header_pos = pos
            # PC version: data offsets are relative to just after the model count
            entry.data_offset = _u32(data, pos) + 4
            entry.size = _u32(data, pos + 4)
            pos += 8
            if _u32(data, pos) == entry.size:  # optional duplicated size field
                entry.has_size_bis = True
                pos += 4
            flag = _u32(data, pos)
            if flag >> 24 == 0xd0:
                entry.is_main = True
                entry.scale_raw = (flag >> 8) & 0xFFFF
                entry.main_chr_id = flag & 0xFFFF
                pos += 4
                pos += 4  # model data offset field (always 0 for main models)
            elif flag >> 28 == 0xA:
                # Shared-texture variant: single 0xA0 dword instead of a TIM
                # list, then terminator and model data offset as usual.
                entry.shared_tex_entry = (flag >> 20) & 0xFF
                pos += 4
                pos += 4  # 0xFFFFFFFF terminator
                entry.model_offset = (_u32(data, pos) & MCH_OFFSET_MASK) + entry.data_offset
                pos += 4
            else:
                while _u32(data, pos) & 0x80000000 == 0:  # terminator: any negative dword
                    entry.tim_offsets.append((_u32(data, pos) & MCH_OFFSET_MASK) + entry.data_offset)
                    pos += 4
                    if pos + 4 > len(data):
                        raise ValueError("Not a valid chara.one file (unterminated TIM list)")
                pos += 4
                entry.model_offset = (_u32(data, pos) & MCH_OFFSET_MASK) + entry.data_offset
                pos += 4
            # Optional: 4-char model name + 4 unknown bytes
            if _is_model_name(bytes(data[pos:pos + 4])):
                entry.name = bytes(data[pos:pos + 4]).decode('ascii')
                pos += 8
            elif entry.is_main:
                entry.name = entry.mch_file_name[:-4]  # nameless main entry: name it after its mch
            else:
                entry.name = f"model{i}"
            if entry.shared_tex_entry is not None \
                    and _u32(data, pos) == entry.shared_tex_entry:
                pos += 4  # shared-texture entries repeat the referenced index here
            if _u32(data, pos) == 0xEEEEEEEE:  # optional end marker
                pos += 4
            self.entries.append(entry)

    def _parse_headerless(self):
        if not self._parse_headerless_index():
            self._parse_headerless_scan()

    def _parse_headerless_index(self) -> bool:
        """Read the model index stored at the end of a headerless file, backwards.

        Last dword = model count (= the SETMODEL ids 0..count-1 of the field script). Before it,
        walking toward the start of the file, model 0 first:
        - main character: 0xD0xxxxxx flag (low 16 bits = main_chr dNNN.mch), then the absolute
          offset of its animation block (uncompressed 6-byte format, no geometry);
        - NPC: its absolute TIM offset(s), 0xFFFFFFFF, then the absolute model data offset.
        Returns False (nothing parsed) when the tail isn't such an index."""
        data = self.data
        size = len(data)
        count = _u32(data, size - 4)
        if not 0 < count <= 64:
            return False
        pos = size - 8
        entries = []
        for index in range(count):
            entry = CharaOneEntry()
            entry.index = index
            if pos < 4:
                return False
            flag = _u32(data, pos)
            if flag >> 24 == 0xD0:
                entry.is_main = True
                entry.main_chr_id = flag & 0xFFFF
                entry.scale_raw = (flag >> 8) & 0xFFFF
                entry.data_offset = _u32(data, pos - 4)
                entry.name = entry.mch_file_name[:-4]
                pos -= 8
            else:
                while pos >= 4 and _u32(data, pos) != 0xFFFFFFFF:
                    entry.tim_offsets.insert(0, _u32(data, pos))
                    pos -= 4
                    if len(entry.tim_offsets) > 6:
                        return False
                if pos < 4 or not entry.tim_offsets:
                    return False
                entry.model_offset = _u32(data, pos - 4)
                entry.data_offset = min(entry.tim_offsets + [entry.model_offset])
                entry.name = f"model{index}"
                pos -= 8
            offsets = entry.tim_offsets + [entry.data_offset, entry.model_offset]
            if any(not 4 <= offset < pos + 4 for offset in offsets if offset):
                return False
            entries.append(entry)
        # Each block runs to the start of the next one (or to the index itself).
        index_start = pos + 4
        starts = sorted({entry.data_offset for entry in entries} | {index_start})
        for entry in entries:
            entry.size = next(start for start in starts if start > entry.data_offset) - entry.data_offset
        self.entries = entries
        return True

    def _parse_headerless_scan(self):
        """Scan raw TIM / model-data chunks (PS-style layout, uncompressed on PC)."""
        data = self.data
        end = len(data)
        pos = 4
        pending_tims = []
        while pos + 8 <= end:
            if _u32(data, pos) == 0x10 and _u32(data, pos + 4) in (0x02, 0x03, 0x08, 0x09):
                pending_tims.append(pos)
                pos = self._tim_end(pos)
                continue
            chunk_end = self._next_signature(pos + 4)
            entry = CharaOneEntry()
            entry.index = len(self.entries)
            entry.name = f"model{entry.index}"
            entry.data_offset = pos
            entry.size = chunk_end - pos
            entry.tim_offsets = pending_tims
            entry.model_offset = pos
            pending_tims = []
            self.entries.append(entry)
            pos = chunk_end

    def _tim_end(self, offset: int) -> int:
        pos = offset + 8
        if _u32(self.data, offset + 4) & 0x8:  # CLUT block
            pos += _u32(self.data, pos)
        pos += _u32(self.data, pos)  # image block (size includes its header)
        return pos

    def _next_signature(self, offset: int) -> int:
        """Find the next TIM signature (4-aligned) or end of file."""
        data = self.data
        pos = (offset + 3) & ~3
        while pos + 8 <= len(data):
            if _u32(data, pos) == 0x10 and _u32(data, pos + 4) in (0x02, 0x03, 0x08, 0x09):
                return pos
            pos += 4
        return len(data)

    def build_npc_model(self, entry: CharaOneEntry) -> FieldModel:
        if entry.is_main:
            raise ValueError(f"{entry.name} is a main character reference, use build_main_model")
        model = parse_model_data(self.data, entry.model_offset, 1.0)
        model.name = entry.name
        tim_offsets = entry.tim_offsets
        if entry.shared_tex_entry is not None \
                and entry.shared_tex_entry < len(self.entries):
            tim_offsets = self.entries[entry.shared_tex_entry].tim_offsets
        model.tim_images = [decode_tim(self.data, offset) for offset in tim_offsets]
        end = entry.data_offset + entry.size
        # Headerless (PS-layout) files keep their animations in the uncompressed 6-byte format of
        # the mch files: read as packed 4-byte poses they came out folded and truncated (bccent12,
        # glsta3, test10: 1 crumpled animation instead of 2-3 standing ones).
        parse_animations = parse_uncompressed_animation_section if self.headerless             else parse_packed_animation_section
        model.animation_data = parse_animations(
            self.data, entry.model_offset + model.anim_offset, model.bone_data.nb_bone, end)
        compute_animation_matrices(model.animation_data, model.bone_data)
        return model

    def build_main_model(self, entry: CharaOneEntry, mch_data) -> FieldModel:
        """Combine a main_chr .mch (geometry/textures) with this field's animations."""
        mch_file = MchFile(mch_data)
        model = parse_model_data(mch_file.data, mch_file.model_address,
                                 DEFAULT_MODEL_SCALE / entry.get_scale())
        model.name = entry.name
        model.tim_images = [decode_tim(mch_file.data, offset) for offset in mch_file.tim_offsets]
        end = entry.data_offset + entry.size
        # Headerless files store main character animations uncompressed (6-byte), like their NPCs.
        parse_animations = parse_uncompressed_animation_section if self.headerless \
            else parse_packed_animation_section
        model.animation_data = parse_animations(
            self.data, entry.data_offset, model.bone_data.nb_bone, end)
        compute_animation_matrices(model.animation_data, model.bone_data)
        return model

    # ------------------------------------------------------------------ saving

    def _build_entry_block(self, entry: CharaOneEntry, model: FieldModel) -> bytes:
        """Data block for an entry with `model`'s animations serialized in."""
        animation_bytes = write_packed_animation_section(model.animation_data)
        if entry.is_main:
            return animation_bytes  # its mesh lives in main_chr: see build_main_mch
        if model.mesh_replaced:
            # TIMs always come before the model data: keep them, rebuild the model data.
            tims = bytes(self.data[entry.data_offset:entry.model_offset])
            return tims + write_model_data(model, animation_bytes)
        # The animation section is the last section of the model data:
        # keep everything up to it (TIMs + geometry) and append.
        cut = (entry.model_offset + model.anim_offset) - entry.data_offset
        return bytes(self.data[entry.data_offset:entry.data_offset + cut]) + animation_bytes

    def _entry_changed(self, entry: CharaOneEntry, block: bytes) -> bool:
        """True when the block differs from the entry's original content."""
        if len(block) > entry.size:
            return True
        return block != bytes(self.data[entry.data_offset:entry.data_offset + len(block)])

    def changed_entries(self, models) -> List[int]:
        """Entry indices whose model (entry index -> FieldModel) carries
        animations differing from the file."""
        return [index for index, model in models.items()
                if self._entry_changed(self.entries[index], self._build_entry_block(self.entries[index], model))]

    def rebuild_with_models(self, models) -> bytes:
        """Return the full chara.one bytes with every modified model's
        animations written in (models: entry index -> FieldModel). Unmodified
        models and all other entries are kept byte-identical."""
        if self.headerless:
            raise ValueError("Saving is not supported for headerless (PS-layout) chara.one files")
        replaced_blocks = {}
        for index, model in models.items():
            entry = self.entries[index]
            block = self._build_entry_block(entry, model)
            if self._entry_changed(entry, block):
                replaced_blocks[index] = block
        return self._rebuild(replaced_blocks)

    def rebuild_with_animations(self, entry_index: int, model: FieldModel) -> bytes:
        """Single-model variant of rebuild_with_models."""
        return self.rebuild_with_models({entry_index: model})

    def _rebuild(self, replaced_blocks) -> bytes:
        """Patch the container: replaced_blocks maps entry index -> new data
        block bytes. If a new block fits in the entry's original space it is
        written in place; otherwise it is appended at the end of the file and
        the entry header is patched to point there (the original block stays
        as dead space — the game only reads through the header offsets). Some
        files have several entries sharing one data block, which in-place
        writing and appending both handle safely."""
        out = bytearray(self.data)
        for index in sorted(replaced_blocks):
            entry = self.entries[index]
            block = replaced_blocks[index]
            if len(block) <= entry.size:
                out[entry.data_offset:entry.data_offset + entry.size] = block.ljust(entry.size, b'\x00')
            else:
                new_offset = (len(out) + 0x7FF) & ~0x7FF
                padded_size = (len(block) + 0x7FF) & ~0x7FF  # sector-align like vanilla
                out.extend(b'\x00' * (new_offset - len(out)))
                out.extend(block.ljust(padded_size, b'\x00'))
                out[entry.header_pos:entry.header_pos + 4] = (new_offset - 4).to_bytes(4, 'little')
                out[entry.header_pos + 4:entry.header_pos + 8] = padded_size.to_bytes(4, 'little')
                if entry.has_size_bis:
                    out[entry.header_pos + 8:entry.header_pos + 12] = padded_size.to_bytes(4, 'little')
        return bytes(out)
