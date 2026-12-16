"""
glTF 2.0 exporter for the FF8 model currently loaded in the 3D viewer (Ifrit3D).

Why glTF and not FBX?
- Blender only imports *binary* FBX, which is a proprietary and undocumented format.
  Writing it by hand is unreliable (an ASCII FBX file is simply rejected by Blender).
- glTF 2.0 is the current open standard for 3D asset exchange. Blender imports it
  natively (File > Import > glTF 2.0), and the whole model fits in a single .glb file.

What is exported (everything in one .glb file):
- The mesh, with per-face UVs, split into one primitive per FF8 texture.
- The textures, embedded in the file as PNG. They are decoded from the TIMs without Qt
  (no QApplication / display needed, the CLI export writes the same images as the GUI):
  a battle model's from its in-memory texture section (FF8GameData.dat.battletextures),
  a manager with other textures gives them with gltf_texture_images() (Seed field models).
- The skeleton, one joint per FF8 bone.
- The skinning: each FF8 vertex follows exactly one bone (weight = 1.0).
- Every animation of the .dat file, one glTF animation (a Blender "action") each.

How the FF8 data is mapped to glTF:
- The viewer already computes, for every animation frame, a world matrix per bone
  (AnimationFrame.bone_matrices). We reuse those matrices instead of re-deriving the
  FF8 rotation conventions, so the export matches the viewer exactly.
- IfritManager._transform_vertex shows how a vertex is placed in the world:
      world = M * (x, -y, -z) + (M41, M42, M43)
  so the "standard" 4x4 world matrix of a bone is:
      | M11 M12 M13 M41 |
      | M21 M22 M23 M42 |        (column-vector convention)
      | M31 M32 M33 M43 |
      |  0   0   0   1  |
  and the vertex must be swizzled to (x, -y, -z) before applying it.
- The bind pose (the rest position of the mesh in Blender) is animation 0, frame 0:
  the same pose the viewer shows when a file is loaded.
- The per-frame local transform of a joint (what glTF animates) is:
      local = inverse(parent_world) * child_world
  decomposed into a translation and a rotation quaternion.
- The whole-model translation of each frame (frame.position, applied by the viewer
  with glTranslate) is baked into the world matrices, so it ends up in the root joint.
"""

import io
import math
import struct

import numpy as np
from PIL import Image

from FF8GameData.dat.battletextures import battle_texture_images
# Shared, Qt-free glTF binary core (also used by the Alexander battle-stage tool).
from FF8GameData.gltf.glbbuilder import (
    GlbBuilder as _GlbBuilder, write_glb as _write_glb,
    COMPONENT_FLOAT, COMPONENT_UNSIGNED_SHORT,
    TARGET_ARRAY_BUFFER, FILTER_NEAREST, WRAP_REPEAT,
)


SEE_THROUGH_SUFFIX = "_see_through"  # of the material name: the importer reads it back


class GltfExporter:
    # Battle .dat animations play at 15 frames per second; a manager can say otherwise
    # with anim_native_fps (field models: 30).
    FPS = 15.0
    # How a bone matrix takes a vertex: battle .dat = M * (x, -y, -z) (see the module
    # docstring); a manager can override it with vertex_axis_signs (field models: plain M * v).
    VERTEX_AXIS_SIGNS = (1.0, -1.0, -1.0)

    def __init__(self, ifrit_manager):
        self.ifrit_manager = ifrit_manager
        self.fps = float(getattr(ifrit_manager, 'anim_native_fps', self.FPS))
        self.axis_signs = getattr(ifrit_manager, 'vertex_axis_signs', self.VERTEX_AXIS_SIGNS)

    def export(self, filepath: str, first_animation_id: int = None):
        """
        Export the currently loaded model to a .glb file.
        first_animation_id: animation to write first in the file. Most glTF players
        auto-play the first animation, so passing the animation currently selected
        in the viewer makes the exported file play the same thing.
        """
        enemy = self.ifrit_manager.enemy
        bones = enemy.bone_data.bones
        all_animations = enemy.animation_data.animations
        # Without animation data there is no bind pose to skin against, so weapons
        # without animation (and any file without bones) are exported as a static mesh.
        skinned = bool(bones) and any(anim.frames for anim in all_animations)

        builder = _GlbBuilder()
        gltf = {
            "asset": {"version": "2.0", "generator": "FF8UltimateEditor - Ifrit3D"},
            "scene": 0,
        }

        # --- Mesh vertices ---
        raw_positions, vertex_bone_ids = self._collect_vertices()
        if skinned:
            bind_animation = next(anim for anim in all_animations if anim.frames)
            bind_globals = self._global_bone_matrices(bind_animation.frames[0])
            # Store the mesh in its bind pose: the pose the viewer shows on load.
            sx, sy, sz = self.axis_signs
            world_positions = []
            for (x, y, z), bone_id in zip(raw_positions, vertex_bone_ids):
                world_positions.append(_transform_point(bind_globals[bone_id], (sx * x, sy * y, sz * z)))
        else:
            world_positions = raw_positions

        # --- Materials, textures and mesh primitives ---
        material_of_look = self._build_materials(builder, gltf)
        primitives = self._build_primitives(builder, world_positions, vertex_bone_ids,
                                            skinned, material_of_look)
        gltf["meshes"] = [{"name": self.model_name(), "primitives": primitives}]

        mesh_node = {"name": self.model_name(), "mesh": 0}
        nodes = [mesh_node]
        scene_root_nodes = [0]

        # --- Skeleton, skin and animations ---
        if skinned:
            first_joint_node = len(nodes)
            bind_locals = self._local_bone_transforms(bind_globals, bones)
            for bone_id, (translation, rotation, scale) in enumerate(bind_locals):
                node = {
                    "name": f"bone_{bone_id:02d}",
                    "translation": list(translation),
                    "rotation": list(rotation),
                }
                # Only emit scale when it actually departs from unity, so the
                # common (unscaled) bones keep the smallest possible file.
                if any(abs(s - 1.0) > 1e-6 for s in scale):
                    node["scale"] = list(scale)
                nodes.append(node)
            for bone_id, bone in enumerate(bones):
                if bone.parent_id != 0xFFFF:
                    parent_node = nodes[first_joint_node + bone.parent_id]
                    parent_node.setdefault("children", []).append(first_joint_node + bone_id)
            root_joint_nodes = [first_joint_node + bone_id
                                for bone_id, bone in enumerate(bones) if bone.parent_id == 0xFFFF]
            scene_root_nodes.extend(root_joint_nodes)

            # The inverse bind matrices bring a mesh vertex back into bone space.
            ibm_flat = []
            for bone_global in bind_globals:
                inverse = _mat4_inverse(bone_global)
                # glTF matrices are stored column by column
                ibm_flat.extend(inverse[row][col] for col in range(4) for row in range(4))
            gltf["skins"] = [{
                "joints": [first_joint_node + bone_id for bone_id in range(len(bones))],
                "inverseBindMatrices": builder.add_accessor(ibm_flat, COMPONENT_FLOAT, "MAT4"),
                "skeleton": root_joint_nodes[0],
            }]
            mesh_node["skin"] = 0

            gltf["animations"] = self._build_animations(builder, bones, all_animations,
                                                        first_joint_node, first_animation_id)

        gltf["nodes"] = nodes
        gltf["scenes"] = [{"nodes": scene_root_nodes}]
        gltf["bufferViews"] = builder.buffer_views
        gltf["accessors"] = builder.accessors
        gltf["buffers"] = [{"byteLength": len(builder.binary_data)}]

        _write_glb(filepath, gltf, builder.binary_data)

    # ------------------------------------------------------------------
    # Mesh
    # ------------------------------------------------------------------

    def _collect_vertices(self):
        """
        Return (positions, bone_ids) for every vertex of the model.
        The order matches the global indices used by GeometrySection.get_triangles_with_uv()
        and get_quads_with_uv() (objects, then vertex groups, then vertices).
        """
        positions = []
        bone_ids = []
        for obj in self.ifrit_manager.enemy.geometry_data.object_data:
            for vertices_data in obj.vertices_data:
                for vertex in vertices_data.vertices:
                    positions.append(vertex.get_list())
                    bone_ids.append(vertices_data.bone_id)
        return positions, bone_ids

    def _collect_triangulated_faces(self):
        """
        Return every face of the model as a triangle: (vertex_indices, uvs, (tex_id, see_through)).
        Quads (PSX strip order: A B on top, C D below) are split into the same two
        triangles as the OpenGL viewer, both wound like the quad (A,B,C): A,B,D then
        A,D,C. A,C,D would flip the second half - the viewer culls back faces like the
        game, so half the imported quad would vanish (and Blender shows it inside out).
        """
        # depth_bias (the 4th element of get_*_with_uv) is a PSX rendering hint with no
        # glTF equivalent, so it's dropped here rather than threaded through the exporter.
        geometry = self.ifrit_manager.enemy.geometry_data
        faces = [(indices, uvs, (tex_id, see_through))
                 for (indices, uvs, tex_id, _depth_bias), see_through
                 in zip(geometry.get_triangles_with_uv(), geometry.get_triangles_see_through())]
        for ((a, b, c, d), (uv_a, uv_b, uv_c, uv_d), tex_id, _depth_bias), see_through in zip(
                geometry.get_quads_with_uv(), geometry.get_quads_see_through()):
            faces.append(((a, b, d), (uv_a, uv_b, uv_d), (tex_id, see_through)))
            faces.append(((a, d, c), (uv_a, uv_d, uv_c), (tex_id, see_through)))
        return faces

    def _build_primitives(self, builder, world_positions, vertex_bone_ids, skinned,
                          material_of_look):
        """
        Build one glTF primitive per look: texture id, opaque or see-through.
        FF8 UVs belong to face corners (not to vertices), so vertices are not shared:
        each triangle gets its own three vertices. Simple, and Blender can always
        merge them back with "Merge by distance".
        """
        faces_by_look = {}
        for face in self._collect_triangulated_faces():
            faces_by_look.setdefault(face[2], []).append(face)

        primitives = []
        for look, faces in sorted(faces_by_look.items()):
            positions = []
            uvs = []
            joints = []
            for vertex_indices, face_uvs, _ in faces:
                for corner in range(3):
                    vertex_index = vertex_indices[corner]
                    positions.append(world_positions[vertex_index])
                    uvs.append(face_uvs[corner])
                    joints.append(vertex_bone_ids[vertex_index])

            attributes = {
                "POSITION": builder.add_accessor(
                    [coord for position in positions for coord in position],
                    COMPONENT_FLOAT, "VEC3", target=TARGET_ARRAY_BUFFER, with_min_max=True),
                "TEXCOORD_0": builder.add_accessor(
                    [coord for uv in uvs for coord in uv],
                    COMPONENT_FLOAT, "VEC2", target=TARGET_ARRAY_BUFFER),
            }
            if skinned:
                # Each vertex follows exactly one bone: joint = bone id, weight = 1.
                joints_flat = []
                weights_flat = []
                for bone_id in joints:
                    joints_flat.extend((bone_id, 0, 0, 0))
                    weights_flat.extend((1.0, 0.0, 0.0, 0.0))
                attributes["JOINTS_0"] = builder.add_accessor(
                    joints_flat, COMPONENT_UNSIGNED_SHORT, "VEC4", target=TARGET_ARRAY_BUFFER)
                attributes["WEIGHTS_0"] = builder.add_accessor(
                    weights_flat, COMPONENT_FLOAT, "VEC4", target=TARGET_ARRAY_BUFFER)

            primitives.append({
                "attributes": attributes,
                "material": material_of_look[look],
            })
        return primitives

    # ------------------------------------------------------------------
    # Materials and textures
    # ------------------------------------------------------------------

    def _texture_images(self):
        """
        The PIL images to embed, one per texture of the viewer's list (the faces' sorted
        texture ids map to it by rank). Qt-free on purpose: the export never reads the
        viewer's QPixmaps, so the GUI and the CLI write the same images.
        A manager whose textures are not a battle .dat section (Seed field models) gives
        them with gltf_texture_images(); a battle model's come from its in-memory texture
        section, as the viewer decodes them (IfritManager._analyze_native).
        """
        provider = getattr(self.ifrit_manager, 'gltf_texture_images', None)
        if provider is not None:
            return list(provider())
        return battle_texture_images(self.ifrit_manager.enemy)

    def _build_materials(self, builder, gltf):
        """
        Create one material per look (texture id, see-through or not) used by the faces, and
        embed the texture PNGs in the binary buffer. Returns {look: material_index}.
        """
        looks = sorted({look for _, _, look in self._collect_triangulated_faces()})
        used_tex_ids = sorted({tex_id for tex_id, _ in looks})
        names = [f"ff8_texture_{tex_id}" + (SEE_THROUGH_SUFFIX if see_through else "")
                 for tex_id, see_through in looks]
        material_of_look = {look: rank for rank, look in enumerate(looks)}
        images = self._texture_images()

        if not images:
            # No texture extracted: flat materials, same color as the viewer. Still one per
            # texture id: the importer reads the id back from the material name.
            gltf["materials"] = [{
                "name": name,
                "pbrMetallicRoughness": {
                    "baseColorFactor": [0.45, 0.65, 0.95, 1.0],
                    "metallicFactor": 0.0,
                    "roughnessFactor": 1.0,
                },
                "doubleSided": True,
            } for name in names]
            return material_of_look

        # Pixel-art look: nearest filtering and repeat wrapping, like the viewer.
        gltf["samplers"] = [{
            "magFilter": FILTER_NEAREST,
            "minFilter": FILTER_NEAREST,
            "wrapS": WRAP_REPEAT,
            "wrapT": WRAP_REPEAT,
        }]
        gltf["images"] = []
        gltf["textures"] = []
        semi_transparent = []  # per texture: has partly transparent texels (PSX STP blending)
        image_of_texture = {}  # the same image listed for several ids is embedded once
        for image in images:
            key = id(image)
            if key not in image_of_texture:
                png_bytes, has_partial_alpha = _image_to_png_bytes(image)
                image_of_texture[key] = (len(gltf["images"]), has_partial_alpha)
                gltf["images"].append({
                    "name": f"texture_{len(gltf['images'])}",
                    "mimeType": "image/png",
                    "bufferView": builder.add_buffer_view(png_bytes),
                })
            image_index, has_partial_alpha = image_of_texture[key]
            semi_transparent.append(has_partial_alpha)
            gltf["textures"].append({"sampler": 0, "source": image_index})

        # Map raw tex_ids to textures with the same rule as the viewer
        # (FF8OpenGLWidget.set_texture_pixmaps): sorted unique ids, clamped to
        # the number of available textures.
        gltf["materials"] = []
        for (tex_id, see_through), name in zip(looks, names):
            texture_index = min(used_tex_ids.index(tex_id), len(images) - 1)
            if see_through:
                # The game adds these faces to what is behind: black shows nothing. glTF has no
                # additive blending, so the brightness of a texel becomes its opacity.
                png_bytes, _ = _image_to_png_bytes(_light_as_alpha(images[texture_index]))
                gltf["images"].append({
                    "name": name,
                    "mimeType": "image/png",
                    "bufferView": builder.add_buffer_view(png_bytes),
                })
                gltf["textures"].append({"sampler": 0, "source": len(gltf["images"]) - 1})
                gltf["materials"].append({
                    "name": name,
                    "pbrMetallicRoughness": {
                        "baseColorTexture": {"index": len(gltf["textures"]) - 1},
                        "metallicFactor": 0.0,
                        "roughnessFactor": 1.0,
                    },
                    "alphaMode": "BLEND",
                    "doubleSided": True,
                })
                continue
            material = {
                "name": name,
                "pbrMetallicRoughness": {
                    "baseColorTexture": {"index": texture_index},
                    "metallicFactor": 0.0,
                    "roughnessFactor": 1.0,
                },
                # Cut out the transparent texels (CLUT word 0x0000), like the viewer
                "alphaMode": "MASK",
                "alphaCutoff": 0.5,
                "doubleSided": True,
            }
            if semi_transparent[texture_index]:
                # Half-transparent texels (PSX semi-transparency) must blend, not be cut
                material["alphaMode"] = "BLEND"
                del material["alphaCutoff"]
            gltf["materials"].append(material)
        return material_of_look

    # ------------------------------------------------------------------
    # Skeleton and animations
    # ------------------------------------------------------------------

    @staticmethod
    def _global_bone_matrices(frame):
        """
        Standard 4x4 world matrix of every bone for one animation frame, including
        the whole-model translation of the frame (see the module docstring).
        """
        if len(frame.position) >= 3:
            tx = frame.position[0].get_pos_world()
            ty = frame.position[1].get_pos_world()
            tz = frame.position[2].get_pos_world()
        else:
            tx = ty = tz = 0.0

        matrices = []
        for m in frame.bone_matrices:
            matrices.append([
                [m.M11, m.M12, m.M13, m.M41 + tx],
                [m.M21, m.M22, m.M23, m.M42 + ty],
                [m.M31, m.M32, m.M33, m.M43 + tz],
                [0.0, 0.0, 0.0, 1.0],
            ])
        return matrices

    @staticmethod
    def _local_bone_transforms(global_matrices, bones):
        """
        Local transform of every bone relative to its parent, as
        (translation, rotation quaternion, scale) tuples. Root bones are relative
        to the scene. Scale is (1, 1, 1) for the usual unscaled bones.
        """
        local_transforms = []
        for bone_id, bone in enumerate(bones):
            bone_global = global_matrices[bone_id]
            if bone.parent_id == 0xFFFF:
                local = bone_global
            else:
                local = _mat_mul(_mat4_inverse(global_matrices[bone.parent_id]), bone_global)
            translation = (local[0][3], local[1][3], local[2][3])
            rotation, scale = _decompose_rotation_scale(local)
            local_transforms.append((translation, rotation, scale))
        return local_transforms

    def _build_animations(self, builder, bones, all_animations, first_joint_node,
                          first_animation_id=None):
        """
        One glTF animation per FF8 animation, with a keyframe on every frame for the
        translation and rotation of every joint.
        Animations are named "anim_<FF8 id>_<frame count>f" (e.g. "anim_3_45f"), and
        the one selected in the viewer is written first so that glTF players auto-play it.
        """
        anim_ids = list(range(len(all_animations)))
        if first_animation_id is not None and first_animation_id in anim_ids:
            anim_ids.remove(first_animation_id)
            anim_ids.insert(0, first_animation_id)

        gltf_animations = []
        for anim_id in anim_ids:
            anim = all_animations[anim_id]
            if not anim.frames:
                continue

            # translations[bone_id][frame] = (x, y, z) ; rotations[...] = (x, y, z, w)
            # scales[bone_id][frame] = (sx, sy, sz)
            frame_translations, frame_rotations, frame_scales = _animation_local_transforms(
                [self._global_bone_matrices(frame) for frame in anim.frames], bones)
            # Keep quaternions on the same hemisphere as the previous frame,
            # otherwise the interpolation takes the "long way around".
            for frame_id in range(1, len(anim.frames)):
                flip = np.einsum('bi,bi->b', frame_rotations[frame_id - 1], frame_rotations[frame_id]) < 0
                frame_rotations[frame_id][flip] *= -1
            translations = [[tuple(v) for v in frame_translations[:, bone_id]] for bone_id in range(len(bones))]
            rotations = [[tuple(v) for v in frame_rotations[:, bone_id]] for bone_id in range(len(bones))]
            scales = [[tuple(v) for v in frame_scales[:, bone_id]] for bone_id in range(len(bones))]

            times = [frame_id / self.fps for frame_id in range(len(anim.frames))]
            input_accessor = builder.add_accessor(times, COMPONENT_FLOAT, "SCALAR",
                                                  with_min_max=True)

            samplers = []
            channels = []
            for bone_id in range(len(bones)):
                samplers.append({
                    "input": input_accessor,
                    "interpolation": "LINEAR",
                    "output": builder.add_accessor(
                        [coord for translation in translations[bone_id] for coord in translation],
                        COMPONENT_FLOAT, "VEC3"),
                })
                channels.append({
                    "sampler": len(samplers) - 1,
                    "target": {"node": first_joint_node + bone_id, "path": "translation"},
                })
                samplers.append({
                    "input": input_accessor,
                    "interpolation": "LINEAR",
                    "output": builder.add_accessor(
                        [coord for rotation in rotations[bone_id] for coord in rotation],
                        COMPONENT_FLOAT, "VEC4"),
                })
                channels.append({
                    "sampler": len(samplers) - 1,
                    "target": {"node": first_joint_node + bone_id, "path": "rotation"},
                })
                # Emit a scale track only if this bone is ever scaled in the
                # animation; most bones stay (1, 1, 1) and need no channel.
                if any(any(abs(s - 1.0) > 1e-6 for s in frame_scale)
                       for frame_scale in scales[bone_id]):
                    samplers.append({
                        "input": input_accessor,
                        "interpolation": "LINEAR",
                        "output": builder.add_accessor(
                            [coord for scale in scales[bone_id] for coord in scale],
                            COMPONENT_FLOAT, "VEC3"),
                    })
                    channels.append({
                        "sampler": len(samplers) - 1,
                        "target": {"node": first_joint_node + bone_id, "path": "scale"},
                    })

            gltf_animations.append({
                "name": f"anim_{anim_id}_{len(anim.frames)}f",
                "samplers": samplers,
                "channels": channels,
            })
        return gltf_animations

    def model_name(self):
        """Monster (or field model) name usable as a file/object name."""
        enemy = self.ifrit_manager.enemy
        info_stat_data = getattr(enemy, 'info_stat_data', None) or {}
        name = str(info_stat_data.get("monster_name", "") or getattr(enemy, 'name', ""))
        name = "".join(char for char in name if char.isalnum() or char in " _-").strip()
        return name or "ff8_model"


def _animation_local_transforms(frame_globals, bones):
    """Vectorized GltfExporter._local_bone_transforms over every frame of an animation (the
    per-matrix Python version made exporting take ~0.5 s per model). Same math and the same
    quaternion branch choice as _decompose_rotation_scale / _quat_from_matrix.

    frame_globals: per frame, the list of 4x4 world matrices (GltfExporter._global_bone_matrices).
    Returns float arrays translations (F, B, 3), rotations (F, B, 4) as (x, y, z, w), scales (F, B, 3).
    """
    globals_array = np.asarray(frame_globals, dtype=np.float64)          # (F, B, 4, 4)
    nb_frames, nb_bones = globals_array.shape[:2]
    parents = [bone.parent_id for bone in bones]
    has_parent = np.array([parent != 0xFFFF for parent in parents], dtype=bool)
    parent_index = np.array([parent if parent != 0xFFFF else 0 for parent in parents], dtype=np.int64)

    try:
        parent_inverse = np.linalg.inv(globals_array[:, parent_index])
    except np.linalg.LinAlgError:  # a singular matrix: fall back to the exact scalar routine
        parent_inverse = np.array([[_mat4_inverse(frame[parent].tolist()) for parent in parent_index]
                                   for frame in globals_array])
    local = np.where(has_parent[None, :, None, None], parent_inverse @ globals_array, globals_array)

    translations = local[:, :, :3, 3].copy()
    basis = local[:, :, :3, :3]                                           # rows x columns
    scales = np.linalg.norm(basis, axis=2)                               # column lengths (F, B, 3)
    scales[scales == 0] = 1.0
    rot = basis / scales[:, :, None, :]
    det = np.linalg.det(rot)
    reflected = det < 0
    scales[..., 0] = np.where(reflected, -scales[..., 0], scales[..., 0])
    rot[..., :, 0] = np.where(reflected[..., None], -rot[..., :, 0], rot[..., :, 0])

    m00, m01, m02 = rot[..., 0, 0], rot[..., 0, 1], rot[..., 0, 2]
    m10, m11, m12 = rot[..., 1, 0], rot[..., 1, 1], rot[..., 1, 2]
    m20, m21, m22 = rot[..., 2, 0], rot[..., 2, 1], rot[..., 2, 2]
    trace = m00 + m11 + m22
    with np.errstate(invalid='ignore', divide='ignore'):
        s0 = np.sqrt(np.maximum(trace + 1.0, 0)) * 2
        s1 = np.sqrt(np.maximum(1.0 + m00 - m11 - m22, 0)) * 2
        s2 = np.sqrt(np.maximum(1.0 + m11 - m00 - m22, 0)) * 2
        s3 = np.sqrt(np.maximum(1.0 + m22 - m00 - m11, 0)) * 2
        candidates = [
            np.stack([(m21 - m12) / s0, (m02 - m20) / s0, (m10 - m01) / s0, 0.25 * s0], axis=-1),
            np.stack([0.25 * s1, (m01 + m10) / s1, (m02 + m20) / s1, (m21 - m12) / s1], axis=-1),
            np.stack([(m01 + m10) / s2, 0.25 * s2, (m12 + m21) / s2, (m02 - m20) / s2], axis=-1),
            np.stack([(m02 + m20) / s3, (m12 + m21) / s3, 0.25 * s3, (m10 - m01) / s3], axis=-1),
        ]
    branch = np.where(trace > 0, 0, np.where((m00 > m11) & (m00 > m22), 1, np.where(m11 > m22, 2, 3)))
    rotations = np.choose(branch[..., None], candidates)
    rotations /= np.linalg.norm(rotations, axis=-1, keepdims=True)
    return translations, rotations, scales


# ----------------------------------------------------------------------
# Small math helpers (plain nested lists, no dependency)
# ----------------------------------------------------------------------

def _transform_point(matrix, point):
    """Apply a 4x4 matrix (column-vector convention) to a 3D point."""
    x, y, z = point
    return (
        matrix[0][0] * x + matrix[0][1] * y + matrix[0][2] * z + matrix[0][3],
        matrix[1][0] * x + matrix[1][1] * y + matrix[1][2] * z + matrix[1][3],
        matrix[2][0] * x + matrix[2][1] * y + matrix[2][2] * z + matrix[2][3],
    )


def _mat_mul(a, b):
    """Multiply two 4x4 matrices: result = a * b."""
    return [[sum(a[row][k] * b[k][col] for k in range(4)) for col in range(4)]
            for row in range(4)]


def _mat4_inverse(matrix):
    """True inverse of a 4x4 matrix (Gauss-Jordan with partial pivoting).

    FF8 bone matrices are NOT always pure rotation+translation: the animation
    build can leave a small scale in them, so the transpose-based
    _rigid_inverse would be wrong (it silently mis-skins scaled bones). This
    full inverse is exact for those, which the .glb re-importer relies on to
    recover vertex positions. Falls back to _rigid_inverse if singular.
    """
    aug = [list(matrix[r]) + [1.0 if c == r else 0.0 for c in range(4)]
           for r in range(4)]
    for col in range(4):
        pivot = max(range(col, 4), key=lambda r: abs(aug[r][col]))
        if abs(aug[pivot][col]) < 1e-12:
            return _rigid_inverse(matrix)
        aug[col], aug[pivot] = aug[pivot], aug[col]
        inv_pivot = 1.0 / aug[col][col]
        aug[col] = [value * inv_pivot for value in aug[col]]
        for r in range(4):
            if r != col and aug[r][col] != 0.0:
                factor = aug[r][col]
                aug[r] = [aug[r][k] - factor * aug[col][k] for k in range(8)]
    return [row[4:] for row in aug]


def _decompose_rotation_scale(matrix):
    """Split the 3x3 part of a 4x4 into (rotation_quaternion, (sx, sy, sz)).

    Scale is the length of each basis column; the columns are normalised to get
    a pure rotation. A reflection (negative determinant) is folded into a
    negative X scale so the quaternion stays a proper rotation.
    """
    cols = [[matrix[0][i], matrix[1][i], matrix[2][i]] for i in range(3)]
    scale = [math.sqrt(sum(c * c for c in col)) or 1.0 for col in cols]
    rot = [[cols[c][r] / scale[c] for c in range(3)] for r in range(3)]  # rot[row][col]
    det = (rot[0][0] * (rot[1][1] * rot[2][2] - rot[1][2] * rot[2][1])
           - rot[0][1] * (rot[1][0] * rot[2][2] - rot[1][2] * rot[2][0])
           + rot[0][2] * (rot[1][0] * rot[2][1] - rot[1][1] * rot[2][0]))
    if det < 0:
        scale[0] = -scale[0]
        for r in range(3):
            rot[r][0] = -rot[r][0]
    rotation = _quat_from_matrix([[rot[0][0], rot[0][1], rot[0][2], 0.0],
                                  [rot[1][0], rot[1][1], rot[1][2], 0.0],
                                  [rot[2][0], rot[2][1], rot[2][2], 0.0],
                                  [0.0, 0.0, 0.0, 1.0]])
    return rotation, tuple(scale)


def _rigid_inverse(matrix):
    """
    Inverse of a rotation + translation matrix: transpose the 3x3 rotation part
    and rotate the translation back. Valid because bone matrices contain no scale.
    """
    inverse = [[0.0] * 4 for _ in range(4)]
    for row in range(3):
        for col in range(3):
            inverse[row][col] = matrix[col][row]
    for row in range(3):
        inverse[row][3] = -(inverse[row][0] * matrix[0][3]
                            + inverse[row][1] * matrix[1][3]
                            + inverse[row][2] * matrix[2][3])
    inverse[3][3] = 1.0
    return inverse


def _quat_from_matrix(matrix):
    """
    Rotation quaternion (x, y, z, w) of the 3x3 part of a 4x4 matrix.
    Standard Shepperd's method: pick the most numerically stable branch.
    """
    m00, m01, m02 = matrix[0][0], matrix[0][1], matrix[0][2]
    m10, m11, m12 = matrix[1][0], matrix[1][1], matrix[1][2]
    m20, m21, m22 = matrix[2][0], matrix[2][1], matrix[2][2]

    trace = m00 + m11 + m22
    if trace > 0:
        s = math.sqrt(trace + 1.0) * 2
        w = 0.25 * s
        x = (m21 - m12) / s
        y = (m02 - m20) / s
        z = (m10 - m01) / s
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.0 + m00 - m11 - m22) * 2
        w = (m21 - m12) / s
        x = 0.25 * s
        y = (m01 + m10) / s
        z = (m02 + m20) / s
    elif m11 > m22:
        s = math.sqrt(1.0 + m11 - m00 - m22) * 2
        w = (m02 - m20) / s
        x = (m01 + m10) / s
        y = 0.25 * s
        z = (m12 + m21) / s
    else:
        s = math.sqrt(1.0 + m22 - m00 - m11) * 2
        w = (m10 - m01) / s
        x = (m02 + m20) / s
        y = (m12 + m21) / s
        z = 0.25 * s

    length = math.sqrt(x * x + y * y + z * z + w * w)
    return (x / length, y / length, z / length, w / length)


# ----------------------------------------------------------------------
# glTF binary (.glb) writing helpers
# ----------------------------------------------------------------------
# _GlbBuilder and _write_glb now live in FF8GameData.gltf.glbbuilder (imported
# at the top of this module) so the Alexander battle-stage tool can share them.


def _light_as_alpha(image):
    """The texture of see-through faces for a renderer without additive blending: opacity = the
    brightest channel, colour divided by it (over black, the same picture)."""
    texels = np.asarray(image.convert('RGBA')).astype(np.uint16)
    light = texels[..., :3].max(axis=-1) * (texels[..., 3] > 0)
    result = np.dstack((texels[..., :3] * 255 // np.maximum(light, 1)[..., None], light))
    return Image.fromarray(result.clip(0, 255).astype(np.uint8), 'RGBA')


def _image_to_png_bytes(image):
    """
    Encode a PIL image as RGBA PNG bytes (in memory). Returns (png_bytes, has_partial_alpha).

    The images come from the TIM decoder, so they carry their real alpha (a texel is
    transparent iff its CLUT word is 0x0000; opaque black stays opaque): it is kept as is.
    """
    image = image.convert('RGBA')
    alpha = np.asarray(image.getchannel('A'))
    has_partial_alpha = bool(((alpha > 0) & (alpha < 255)).any())
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue(), has_partial_alpha
