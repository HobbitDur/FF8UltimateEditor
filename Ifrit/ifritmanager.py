import atexit
import copy
import os
import pathlib
import re
import shutil
import subprocess
import uuid
from typing import List, Tuple

import numpy as np

from PIL import Image
from PIL.ImageQt import QPixmap
from PyQt6.QtGui import QColor, QImage
from FF8GameData.dat.monsteranalyser import GarbageFileError, MonsterAnalyser
from FF8GameData.dat import ainotes, interpolation
from FF8GameData.dat.animdiff import NEUTRAL_SCALE, ROW_POSITION
from FF8GameData.dat.animloopdetector import analyse_animation_usage, is_looping, ANIM_UNUSED
from FF8GameData.dat.animchain import analyse_animation_chain
from FF8GameData.dat.animsplitter import (split_and_convert_animation, get_converted_frame_count,
                                          get_max_frame_for_animation, get_nb_part_needed,
                                          can_split_animation, MAX_ANIMATION_ID, MAX_ANIMATION_FRAME)
from FF8GameData.dat import dat30, battlememory, battletextures, weapongrip
from FF8GameData.dat.entranceanimation import EntranceAnimationView
from FF8GameData.tim.timfile import (decode_tim, force_opaque, word_to_rgba, PalettedTim,
                                     encode_clut, encode_indices)
from FF8GameData.gamedata import GameData
from FF8GameData.monsterdata import (Matrix4x4, Animation, EntityType, Bone,
                                     RotationType, RotationVectorDataSupp)
from Ifrit.IfritAI.AICompiler.AICompiler import AICompiler
from Ifrit.IfritAI.AICompiler.AIDecompiler import AIDecompiler
from Ifrit.IfritXlsx import xlsxmanager
from Ifrit.IfritXlsx.xlsxmanager import DatToXlsx, XlsxToDat
from Common.apppaths import app_path


class MetaData:
    def __init__(self, meta_file_path: pathlib.Path = None):
        self.meta_file_path = meta_file_path
        self.meta_data_str = ""
        self.depth=8
        self.imageX=0
        self.imageY=0
        self.paletteX=0
        self.paletteY=0
        if meta_file_path:
            self.extract_data_from_str(meta_file_path.read_text(encoding="utf-8"))

    def __str__(self):
        return f"MetaData(Depth:{self.depth}, imageX:{self.imageX}, imageY:{self.imageY}, paletteX:{self.paletteX}, paletteY:{self.paletteY})"

    def __repr__(self):
        return self.__str__()

    def extract_data_from_str(self, str_data: str):
        self.meta_data_str = str_data
        values = str_data.split("\n")
        self.depth = int(values[0].split("=")[1])
        self.imageX = int(values[1].split("=")[1])
        self.imageY = int(values[2].split("=")[1])
        self.paletteX = int(values[3].split("=")[1])
        self.paletteY = int(values[4].split("=")[1])


class TextureData:
    @staticmethod
    def _load_pixmap(path: pathlib.Path) -> QPixmap:
        """Load a PNG into a QPixmap, bypassing Qt's pixmap file cache.

        QPixmap(fileName) caches on absolute path + file size + last-modified
        time TRUNCATED TO WHOLE SECONDS. Every texture export lands on the same
        scratch path (temp_vincent_tim/<file>/<file>.<n>.palette.png), palettes
        of different monsters routinely have identical sizes, and loading two
        monsters less than a second apart is normal -- so all three key parts
        collide and Qt hands back the PREVIOUS monster's pixels. That silently
        exported the wrong palette (one monster's texture rebuilt against
        another's colours). Going through QImage, which has no such cache,
        always reads what is actually on disk.
        """
        return QPixmap.fromImage(QImage(str(path)))

    def __init__(self, meta:MetaData=None, texture_path: pathlib.Path=None, palette_path:pathlib.Path=None):
        if meta:
            self.meta = meta
        else:
            self.meta = self._create_dummy_meta()
        if texture_path:
            self.texture_image = self._load_pixmap(texture_path)
        else:
            self.texture_image = None
        if palette_path:
            self.palette_image = self._load_pixmap(palette_path)
        else:
            self.palette_image = None
        # The TIM this texture was read from (PalettedTim), when read natively: saving keeps
        # the palette index of every texel that still shows what this TIM rendered there
        self.source_tim = None
    @staticmethod
    def _create_dummy_meta():
        new_meta = MetaData()
        new_meta.depth = 8
        new_meta.imageX = 0
        new_meta.imageY = 0
        new_meta.paletteX = 0
        new_meta.paletteY = 0
        return new_meta
    def create_dummy_images(self):
        self.texture_image = self._create_dummy_image(width=128, height=128)
        self.palette_image = self._create_dummy_image(width=256, height=1)
    @staticmethod
    def _create_dummy_image(color=QColor(0, 255, 0), width=128, height=128):
        pix = QPixmap(width, height)
        pix.fill(color)
        return pix
    def __str__(self):
        return f"Texture(Meta:{self.meta}, Texture:{self.texture_image.size()}, Palette:{self.palette_image.size()})"
    def __repr__(self):
        return self.__str__()



class IfritManager:
    def __init__(self, game_data_folder="FF8GameData", vincent_tim_path=None, game_data=None):
        # A caller loading several models (e.g. a party) can pass one already-load_all()ed
        # GameData to share, instead of paying that cost per manager.
        if game_data is not None:
            self.game_data = game_data
        else:
            self.game_data = GameData(game_data_folder)
            self.game_data.load_all()
        self.enemy = MonsterAnalyser(self.game_data)
        self.compiler = AICompiler(self.game_data, self.enemy.battle_script_data['battle_text'], self.enemy.info_stat_data)
        self.decompiler = AIDecompiler(self.game_data, self.enemy.battle_script_data['battle_text'], self.enemy.info_stat_data)

        self.texture_data = []
        # True while textures only carry RGB (VincentTim PNGs): the GL widget
        # then keys pure black to transparent as an approximation. Set to
        # False when _apply_clut_alpha succeeds and real per-texel alpha from
        # the TIM CLUT words is available.
        self.texture_black_is_transparent = True
        # VincentTim scratch space. This MUST be private to this manager: the
        # texture export/inject pipeline writes loose files here and picks them
        # back up with a directory glob, and _save()/_import() delete the whole
        # tree when they are done. A directory shared between managers is
        # therefore silently destructive -- two of them working at the same
        # time (the GUI plus a CLI run, two test sessions, two editors on the
        # same checkout) would glob each other's half-written files and rmtree
        # them mid-operation, producing corrupted textures rather than an
        # error. Keyed by pid + a random suffix so it is unique per process AND
        # per instance.
        # app_path, not __file__: in the release exe __file__ is a temporary unpack folder.
        self.temp_path = (app_path("Ifrit", "temp_vincent_tim")
                          / f"{os.getpid()}_{uuid.uuid4().hex[:8]}")
        atexit.register(self._cleanup_temp_path)

        if vincent_tim_path is None:
            self.vincent_tim_path = app_path("ExternalTools", "VincentTim", "tim.exe")
        else:
            self.vincent_tim_path = pathlib.Path(vincent_tim_path).resolve()
        self._dat_xlsx_manager = DatToXlsx()
        self._xlsx_to_dat_manager = XlsxToDat()

    def _cleanup_temp_path(self):
        """Remove this manager's private scratch dir (and the shared parent
        once the last one is gone). Best-effort: never break a run over it."""
        try:
            if self.temp_path.exists():
                shutil.rmtree(self.temp_path, ignore_errors=True)
            parent = self.temp_path.parent
            if parent.exists() and not any(parent.iterdir()):
                parent.rmdir()
        except OSError:
            pass

    def close_xlsx_file(self):
        self._xlsx_to_dat_manager.close_file()
        self._dat_xlsx_manager.close_file()

    def create_xlsx_file(self, xlsx_file, with_stat_graph=True):
        self._dat_xlsx_manager.create_file(xlsx_file, with_stat_graph)

    def load_xlsx_file(self, xlsx_file):
        self._xlsx_to_dat_manager.load_file(xlsx_file)

    def parse_file(self, file_path) -> MonsterAnalyser:
        """Parse one battle .dat into its own MonsterAnalyser (data model only).

        Deliberately does NOT run analyze()/VincentTim: extracting textures spawns an
        external process per file and is only needed for the file the user is actually
        looking at. A multi-file load parses every file with this (fast) and defers the
        texture step to set_active_enemy() when a file is opened. AI is decompiled here
        (analyse_loaded_data) and stored in the returned enemy, so switching to it later
        needs no re-decompile."""
    def parse_file(self, file_path, free_animation=False) -> MonsterAnalyser:
        enemy = MonsterAnalyser(self.game_data)
        enemy.load_file_data(file_path, self.game_data)
        enemy.analyse_loaded_data(self.game_data, self.decompiler)
        ainotes.load(enemy, file_path)   # the names and comments of its AI, from the file next to it
        # The expanded animation is ~90% of a parsed file's RAM. Shed it for a multi-file load:
        #   free_animation=True  -> drop the WHOLE expansion (rotations + matrices) ~0.5 MB, and
        #                           re-expand from the raw section bytes on first 3D view.
        #   free_animation=False -> drop only the DERIVED matrices (~12 MB kept as source), the
        #                           default for single-file / direct callers (tests, Watts...).
        # Either way it is rebuilt on demand (_ensure_matrices) and save re-expands itself.
        ad = getattr(enemy, 'animation_data', None)
        if ad:
            if free_animation:
                enemy.free_animation()
            else:
                ad.free_bone_matrices()
        return enemy

    def _ensure_matrices(self):
        """Make the active enemy's animation ready to read: re-expand it if it was fully freed
        (multi-file load) and rebuild the derived bone matrices if only those were freed. Called
        before any 3D/skeleton read or edit. No-op once ready."""
        if hasattr(self.enemy, 'ensure_animation_expanded'):
            self.enemy.ensure_animation_expanded()   # re-expands source AND builds matrices
        for ad in self._animation_sections():
            if ad is not None and not getattr(ad, 'matrices_built', True) and self.enemy.bone_data:
                ad.build_bone_matrices(self.enemy.bone_data.bones)

    def free_matrices(self):
        """Drop the active enemy's derived bone matrices (rebuilt on the next 3D read)."""
        ad = getattr(self.enemy, 'animation_data', None)
        if ad is not None:
            ad.free_bone_matrices()

    def extract_textures(self, enemy: MonsterAnalyser, file_path):
        """Run the (slow, external VincentTim) texture extraction for `enemy` and return its
        (texture_data, texture_black_is_transparent) WITHOUT changing which file is active.

        Lets a multi-file session pre-extract every file's textures once and cache the result,
        so activating a file later is a cheap in-memory restore (set_active_enemy(..., textures=))
        instead of another tim.exe run - the whole point of "pay the load cost up front, none
        while switching"."""
        prev = (self.enemy, self.texture_data, self.texture_black_is_transparent)
        self.enemy = enemy
        self.texture_data = []
        self.texture_black_is_transparent = True
        try:
            self.analyze(file_path)
        except Exception as e:
            print(f"[texture] Could not extract textures for {file_path}: {e}")
        result = (self.texture_data, self.texture_black_is_transparent)
        self.enemy, self.texture_data, self.texture_black_is_transparent = prev
        return result

    def extract_textures_from_memory(self, enemy: MonsterAnalyser):
        """Extract textures reflecting the enemy's CURRENT in-memory bytes, not the file on disk.

        Used to refresh a file's cached textures right after a texture edit is folded in (inject),
        while the real file may still be unsaved: the edited section is only in memory, so we
        serialise the enemy to a scratch .dat and run the normal extraction on that. Returns the
        same (texture_data, black_is_transparent) tuple extract_textures() does."""
        # Put the scratch .dat in its OWN subdir: analyze() derives its export dir as
        # temp_path/<scratch-file-name>, so a scratch file sitting directly in temp_path would
        # collide with that dir (same path). A distinctive name also avoids clashing with a real
        # loaded file's export dir.
        scratch_dir = self.temp_path / "_reextract_src"
        scratch = scratch_dir / "ifrit_reextract_src.dat"
        scratch_dir.mkdir(parents=True, exist_ok=True)
        enemy.write_data_to_file(self.game_data, str(scratch))
        try:
            return self.extract_textures(enemy, str(scratch))
        finally:
            try:
                shutil.rmtree(scratch_dir, ignore_errors=True)
            except OSError:
                pass

    def set_active_enemy(self, enemy: MonsterAnalyser, file_path, textures=None):
        """Make an already-parsed enemy the active one: point the compiler at its data and set up
        its textures. `textures` is a cached (texture_data, black_is_transparent) tuple from
        extract_textures() - restored in-memory (instant). Only when it is None (cache miss) does
        this run the slow VincentTim extraction itself."""
        self.enemy = enemy
        self.compiler.set_battle_text_info_stat(enemy.battle_script_data['battle_text'], enemy.info_stat_data)
        if textures is not None:
            # Shallow-copy the cached list: the texture grid appends its "Add New" placeholder to
            # the manager's list, which must not leak back into the cached copy (or it would grow
            # a dummy per activation).
            cached_data, cached_flag = textures
            self.texture_data = list(cached_data)
            self.texture_black_is_transparent = cached_flag
        else:
            self.texture_data = []          # reset from previous file
            self.texture_black_is_transparent = True
            try:
                self.analyze(file_path)     # populates self.texture_data via VincentTim
            except Exception as e:
                print(f"[texture] Could not extract textures: {e}")

    def init_from_file(self, file_path):
        """Parse a single file and make it active (parse + activate in one call)."""
        self.set_active_enemy(self.parse_file(file_path), file_path)

    def entrance_section_index(self):
        """Section of the active file's battle-entrance animation (character body 7, weapon 8,
        Edea 10), or None when it has none."""
        return self.enemy.entrance_section_index()

    def entrance_view(self):
        """This manager seen through its file's battle-entrance block: same state, same file,
        but `enemy.animation_data` is the entrance animation. Edits made through it are the
        file's and are saved with it. See FF8GameData/dat/entranceanimation.py."""
        return _EntranceManagerView(self)

    def _animation_sections(self):
        """Every parsed animation block of the file: section 3, plus the entrance block once
        parsed. A skeleton edit reshapes / reposes them all, whichever one is on screen."""
        monster = getattr(self.enemy, 'monster', self.enemy)
        sections = [monster.animation_data]
        if getattr(monster, 'entrance_animation_data', None) is not None:
            sections.append(monster.entrance_animation_data)
        return sections

    @staticmethod
    def entity_type_from_filename(file_path):
        """Infer the model kind from a battle-model filename alone (c0mXXX -> MONSTER,
        dYwXXX -> WEAPON, dYcXXX -> CHARACTER). Used to synthesize a blank model for an empty
        placeholder .dat, which has no header to classify. Returns None for anything else."""
        name = os.path.basename(str(file_path)).lower()
        if re.match(r'c0m\d{3}\.dat$', name):
            return EntityType.MONSTER
        if re.match(r'd[0-9a-f]w\d{3}\.dat$', name):
            return EntityType.WEAPON
        if re.match(r'd[0-9a-f]c\d{3}\.dat$', name):
            return EntityType.CHARACTER
        return None

    # Types we can synthesize a clean blank for: purely model sections (skeleton/geometry/
    # animation/sequence), all empty-able to a valid default. MONSTER/MONSTER_NO_MODEL are
    # excluded - they carry info_stat + AI, whose parse-shaped defaults can't be conjured from
    # nothing (a real one only exists after parsing actual bytes), and no empty monster/no-model
    # placeholder file exists anyway (the only 0-byte battle model is the weapon slot d0w007.dat).
    BLANKABLE_ENTITY_TYPES = {EntityType.WEAPON, EntityType.CHARACTER,
                              EntityType.WEAPON_NO_ANIM, EntityType.CHARACTER_NO_WEAPON}

    def create_blank_enemy(self, file_path) -> MonsterAnalyser:
        """Build an editable, empty-sectioned enemy for an empty placeholder .dat so it opens in
        the editor (with all its type's tabs, showing nothing) instead of being skipped. Returns
        None if the filename isn't a recognized model kind, or is a kind we can't blank cleanly
        (monsters - see BLANKABLE_ENTITY_TYPES), so the caller falls back to skipping it."""
        entity_type = self.entity_type_from_filename(file_path)
        if entity_type not in self.BLANKABLE_ENTITY_TYPES:
            return None
        return MonsterAnalyser.create_blank(self.game_data, file_path, entity_type)

    def save_file(self, file_path):
        self.save_enemy(self.enemy, file_path)

    def save_enemy(self, enemy: MonsterAnalyser, file_path):
        """Write a specific (not necessarily active) enemy back to its file - used by the
        multi-file 'save all changed' path to persist every edited file, not just the one
        currently shown. The notes of its AI go to the file next to it."""
        enemy.write_data_to_file(self.game_data, file_path)
        ainotes.save(enemy, file_path, self.decompiler)

    # ── Batch fps conversion ──────────────────────────────────────────

    BATTLE_NATIVE_FPS = 15
    # Only these hold a skeleton + animations: c0mXXX monsters, dXcYYY character bodies
    # and dXwYYY weapons. battle.fs holds other .dat files that are not models at all
    # (b0wave.dat = texture + font + AKAO music, r0win.dat = victory poses with its own
    # layout...): reading one as a model gives garbage at best, and r0win.dat makes the
    # analyser hang on data it takes for an AI script.
    BATTLE_MODEL_FILE_PATTERN = re.compile(r'^(c0m\d{3}|d[0-9a-f][cw]\d{3})\.dat$', re.IGNORECASE)
    BATTLE_MODEL_FILE_FILTER = "Monster, character, weapon (c0m*.dat d?c*.dat d?w*.dat)"

    @classmethod
    def is_battle_model_file(cls, file_path) -> bool:
        """True for a CANONICAL game model file, on the name only (c0mXXX/dXcYYY/dXwYYY). Used
        where only stock files make sense (the fps-batch family grouping). To decide whether the
        user may OPEN a file in the editor, use is_openable_model_file - it also accepts custom
        names like shiva.dat."""
        return bool(cls.BATTLE_MODEL_FILE_PATTERN.match(os.path.basename(str(file_path))))

    # The .dat inside battle.fs that are NOT models and must never be fed to the model parser:
    # magic/summon effects (magNN_x.dat - a different format entirely), the wave/intro file
    # (bXwave.dat) and the victory-pose file (rXwin.dat). These are excluded by NAME because
    # content can't tell them apart - r0win.dat even presents a structurally valid 2-bone weapon
    # header and then churns ~36s through garbage before failing. Anything else (a real model
    # under a custom name, e.g. shiva.dat) is allowed through and classified by its header.
    NON_MODEL_BATTLE_FILE_PATTERN = re.compile(r'^(mag\d+_[a-z]|b[0-9a-f]wave|r[0-9a-f]win)\.dat$',
                                               re.IGNORECASE)

    @classmethod
    def is_openable_model_file(cls, file_path) -> bool:
        """True if the user may open this file as a battle model: any .dat that isn't one of the
        known non-model battle files. Deliberately permissive (a blocklist, not an allowlist) so
        custom-named models open; the header still gets the final say when it's actually parsed."""
        name = os.path.basename(str(file_path))
        if not name.lower().endswith('.dat'):
            return False
        return not cls.NON_MODEL_BATTLE_FILE_PATTERN.match(name)

    @staticmethod
    def is_character_family_file(file_path) -> bool:
        """True for a character body or weapon file (dXcYYY / dXwYYY)."""
        name = os.path.basename(str(file_path)).lower()
        return len(name) > 2 and name.startswith('d') and name[2] in ('c', 'w')

    @staticmethod
    def character_slot_of(file_path):
        """The character id a dXcYYY body / dXwYYY weapon belongs to: the 2nd filename character
        X (hex 0-a), which is the character index (d0c/d0w = Squall, d1c/d1w = Zell...). A body
        and a weapon correspond when their slot matches. Returns None for non-character files."""
        name = os.path.basename(str(file_path)).lower()
        if len(name) > 2 and name.startswith('d') and name[2] in ('c', 'w'):
            return name[1]
        return None

    @staticmethod
    def is_weapon_file(file_path) -> bool:
        """True for a weapon file (dXwYYY) on the name."""
        name = os.path.basename(str(file_path)).lower()
        return len(name) > 2 and name.startswith('d') and name[2] == 'w'

    @staticmethod
    def get_file_family_list(file_path) -> list:
        """The files that must be converted together with this one.

        A character is a body + a weapon, both animated by the SAME animation id, each
        reading its own file (Battle_QueueAnimation @0x509520 queues the id on both).
        Their animations have matching frame counts in vanilla, so converting one without
        the other makes the weapon finish early and freeze while the body keeps moving.
        A monster file animates nothing but itself.
        """
        path = pathlib.Path(file_path)
        name = path.name.lower()
        if not IfritManager.is_character_family_file(name) or not path.parent.is_dir():
            return [path]
        family = sorted(file for file in path.parent.iterdir()
                        if file.is_file() and IfritManager.is_battle_model_file(file.name)
                        and file.name.lower().startswith(name[:2]))
        return family or [path]

    def convert_file_list_to_fps(self, file_list, target_fps: int, split_when_too_long: bool = True,
                                 progress_callback=None,
                                 mode: str = interpolation.LINEAR) -> list:
        """Convert every .dat of file_list to target_fps, in place.

        30 fps is the real conversion for FFNx True30FPS (_convert_file_list_to_real30): the
        animations get 2n frames AND the sequences are rewritten for a VM ticking at 30 Hz, a
        character family is converted whole or not at all. 60 fps only interpolates the
        animations (no engine runs the sequences at 60 Hz).

        `mode` is the interpolation curve the inserted frames follow, the same for every file of
        the batch (FF8GameData/dat/interpolation.py).
        Returns one report dict per file: file, name, nb_converted, split_list,
        skipped_list [(anim id, reason)], error, source (weapon read for a character).
        progress_callback(index, file_name) may return False to stop early.
        """
        factor = max(1, target_fps // self.BATTLE_NATIVE_FPS)
        if factor == dat30.FACTOR:
            return self._convert_file_list_to_real30(file_list, split_when_too_long,
                                                     progress_callback, mode)
        report_list = []
        for index, file_path in enumerate(file_list):
            if progress_callback and progress_callback(index, os.path.basename(file_path)) is False:
                break
            report_list.append(self._convert_one_file_to_fps(file_path, factor, split_when_too_long,
                                                             mode))
        return report_list

    def _convert_one_file_to_fps(self, file_path, factor: int, split_when_too_long: bool,
                                 mode: str = interpolation.LINEAR) -> dict:
        """Convert every animation of one file, or none of them.

        The frame count of an animation IS its duration: the engine reads one frame per
        tick. So an animation left at 15 fps inside a file converted to 60 fps would play
        four times too fast — a half converted file is worse than an untouched one. When
        one animation cannot make it, the file is reported and left alone, and the 30 fps
        conversion is then the way to still gain something on it.
        """
        report = {'file': os.path.basename(file_path), 'name': "", 'nb_converted': 0,
                  'split_list': [], 'skipped_list': [], 'error': "", 'source': ""}
        # Checked on the name BEFORE reading: a battle .dat that is not a model does not
        # simply fail to parse, r0win.dat hangs the analyser on data it reads as an AI
        # script.
        if not self.is_battle_model_file(file_path):
            report['error'] = ("not a monster (c0mXXX.dat), character (dXcYYY.dat) or weapon "
                               "(dXwYYY.dat) file: it holds no model animation")
            return report
        try:
            monster = MonsterAnalyser(self.game_data)
            monster.load_file_data(str(file_path), self.game_data)
            monster.analyse_loaded_data(self.game_data)
        except Exception as e:
            report['error'] = f"the file cannot be read ({type(e).__name__})"
            return report

        report['name'] = str(monster.info_stat_data.get('monster_name', "") or "")
        if not monster.animation_data.nb_animations or not monster.bone_data:
            report['error'] = "no animation in this file"
            return report

        usage = analyse_animation_usage(self.game_data, monster)
        report['source'] = usage['source']
        if not usage['kind_dict']:
            report['error'] = ("the looping animations cannot be detected: no animation "
                               "sequence section, and no weapon file of this character next to it")
            return report

        # A character body and its weapons are animated by the SAME animation ids and must
        # keep matching frame counts. Only the weapon carries the sequences, so only the
        # weapon could be split — which would leave the body behind, and make the sequence
        # ask both for a part id the body does not have. So no file of a character family
        # is ever split: the animation is left alone in the body AND in the weapon, which
        # take the same decision since they read the same sequences.
        is_family = self.is_character_family_file(file_path)
        allow_split = split_when_too_long and not is_family

        bones = monster.bone_data.bones
        nb_animation_before = monster.animation_data.nb_animations

        # 1. decide for every animation, without touching anything
        plan_list = []  # (anim_id, smooth_loop, max_frame, needs_split)
        for anim_id in range(nb_animation_before):
            nb_frame = len(monster.animation_data.animations[anim_id].frames)
            if nb_frame < 2:
                continue  # a single pose: nothing to interpolate
            smooth_loop = is_looping(usage['kind_dict'].get(anim_id, ANIM_UNUSED))
            max_frame = get_max_frame_for_animation(anim_id in usage['slowable_set'])
            if get_converted_frame_count(nb_frame, factor, smooth_loop) <= max_frame:
                plan_list.append((anim_id, smooth_loop, max_frame, False))
                continue
            reason = self._get_no_split_reason(monster, anim_id, nb_frame, factor, smooth_loop,
                                               max_frame, allow_split, is_family)
            if reason:
                report['skipped_list'].append((anim_id, reason))
            else:
                plan_list.append((anim_id, smooth_loop, max_frame, True))

        if report['skipped_list']:
            return report  # one animation cannot make it: the whole file is left untouched

        # 2. apply
        chain_frames = dat30.chain_frame_dict(monster.animation_data.animations,
                                              analyse_animation_chain(self.game_data, monster),
                                              monster.bone_data.unknown00)
        for anim_id, smooth_loop, max_frame, needs_split in plan_list:
            if not needs_split:
                monster.animation_data.animations[anim_id].create_interpolated_frames(
                    bones, factor, smooth_loop, mode=mode, chain_frame=chain_frames.get(anim_id))
                report['nb_converted'] += 1
                continue
            nb_frame = len(monster.animation_data.animations[anim_id].frames)
            split_report = split_and_convert_animation(
                self.game_data, monster.animation_data, monster.seq_animation_data,
                bones, anim_id, factor, smooth_loop, max_frame, mode)
            report['split_list'].append((anim_id, nb_frame, split_report['nb_part'],
                                         split_report['new_id_list']))
            report['nb_converted'] += split_report['nb_part']

        try:
            monster.write_data_to_file(self.game_data, str(file_path))
        except Exception as e:
            report['error'] = f"the file cannot be saved ({type(e).__name__}: {e})"
        return report

    # â”€â”€ Real 30 fps (FFNx True30FPS): animations + sequences â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

    @staticmethod
    def _new_fps_report(file_path) -> dict:
        return {'file': os.path.basename(str(file_path)), 'name': "", 'nb_converted': 0,
                'split_list': [], 'skipped_list': [], 'error': "", 'source': "",
                'real30': True, 'sequence_report': None, 'nb_extra': 0, 'warning_list': [],
                'camera_report': None}

    def _group_families(self, file_list) -> list:
        """The files of file_list grouped so a character body and its weapons are converted
        together (or not at all); a monster is a group of its own. Order kept."""
        group_by_key = {}
        group_list = []
        for file_path in file_list:
            slot = self.character_slot_of(file_path)
            if slot is not None:
                key = ("character", os.path.normcase(os.path.dirname(os.path.abspath(str(file_path)))),
                       slot)
            else:
                key = ("file", os.path.normcase(str(file_path)))
            if key not in group_by_key:
                group_by_key[key] = []
                group_list.append(group_by_key[key])
            group_by_key[key].append(file_path)
        return group_list

    def _convert_file_list_to_real30(self, file_list, split_when_too_long: bool,
                                     progress_callback=None, mode: str = interpolation.LINEAR) -> list:
        """30 fps for FFNx True30FPS: section 3 doubled (2n frames), the sequences rewritten
        (FF8GameData/dat/seqrewrite30.py), the battle-entry block of a character doubled
        (FF8GameData/dat/dat30.py). A character family (body + every weapon in the list) is
        converted whole or not at all."""
        report_list = []
        index = 0
        for group in self._group_families(file_list):
            group_report = []
            hold_step_dict = self._family_hold_step_dict(group)
            body_hold_step_dict = self._family_hold_step_dict(group, with_weapons=False)
            for file_path in group:
                if progress_callback and progress_callback(index, os.path.basename(str(file_path))) is False:
                    for report in group_report:
                        report.pop('_monster', None)
                    return report_list
                index += 1
                # A body holds its own snaps only: held on every snap of its weapons too, the whole
                # character froze (6 of the 15 in-betweens of Selphie's attack, anim 5: filmed as a
                # shaking nunchaku). Its weapons hold every snap, their grip pinned in the hand.
                is_body = os.path.basename(str(file_path)).lower()[2:3] == 'c'
                group_report.append(self._convert_one_file_to_real30(
                    file_path, split_when_too_long, mode, body_hold_step_dict if is_body else hold_step_dict))
            self._pin_family_grips(group_report)
            self._write_real30_group(group_report)
            report_list.extend(group_report)
        return report_list

    @staticmethod
    def _pin_family_grips(group_report):
        """Every converted weapon of a character family keeps its grip in its body's hand on the
        new in-between frames (FF8GameData/dat/weapongrip.py): blended on their own, the weapon
        leaves the hand for one frame on a fast swing. Only when the whole family converted (it is
        written whole or not at all), and only with its body in the list."""
        if any((report.get('_monster') is None and not report.get('_not_a_model')) or report['skipped_list']
               for report in group_report):
            return
        model_by_name = {report['file']: report['_monster'] for report in group_report
                         if report.get('_monster') is not None}
        for name, grip_report in weapongrip.pin_family_grips(model_by_name).items():
            for report in group_report:
                if report['file'] == name:
                    report['grip_report'] = grip_report

    def _write_real30_group(self, group_report):
        """Save every converted file of a family, or none when one of them was refused. A file
        that is not a model at all (d0w007, the empty placeholder) does not block its family."""
        blocking = [report for report in group_report
                    if report['skipped_list']
                    or (report.get('_monster') is None and not report.get('_not_a_model'))]
        data_list = []
        for report in group_report:
            monster = report.pop('_monster', None)
            report.pop('_not_a_model', None)
            if monster is None:
                continue
            if blocking:
                report['error'] = ("left untouched: its character family cannot be converted "
                                   f"({', '.join(r['file'] for r in blocking)})")
                report['nb_converted'] = 0
                report['split_list'] = []
                report['sequence_report'] = None
                report['nb_extra'] = 0
                report['camera_report'] = None
                continue
            # Every file of the family is built in memory before any is written: a file that
            # cannot be built leaves the whole family untouched on disk.
            try:
                data_list.append((report, monster.origin_path, bytes(monster.get_bytes(self.game_data))))
            except Exception as e:
                report['error'] = f"the file cannot be built ({type(e).__name__}: {e})"
                for other, _path, _data in data_list:
                    other['error'] = other['error'] or "left untouched: another file of its family failed"
                return
        self._add_memory_warnings(data_list)
        for report, path, data in data_list:
            try:
                with open(path, "wb") as file:
                    file.write(data)
            except OSError as e:
                report['error'] = f"the file cannot be saved ({type(e).__name__}: {e})"

    @staticmethod
    def _add_memory_warnings(data_list):
        """Warn when a converted file no longer fits the vanilla battle memory (the 30 fps FFNx
        build enlarges it; FF8GameData/dat/battlememory.py)."""
        body_list, weapon_list = [], []
        for report, path, data in data_list:
            name = os.path.basename(str(path))
            report['warning_list'].extend(battlememory.file_warning_list(name, data))
            lower = name.lower()
            if len(lower) > 2 and lower[0] == 'd' and lower[2] == 'c':
                body_list.append((report, name, data))
            elif len(lower) > 2 and lower[0] == 'd' and lower[2] == 'w':
                weapon_list.append((name, data))
        for report, body_name, body in body_list:
            pairs = [(name, data) for name, data in weapon_list if name[1] == body_name[1]] or [("(no weapon)", b"")]
            worst = max(pairs, key=lambda pair: battlememory.party_bytes(pair[1]) if pair[1] else 0)
            report['warning_list'].extend(battlememory.pair_warning_list(body_name, body, *worst))

    def _family_hold_step_dict(self, group, with_weapons: bool = True) -> dict:
        """{anim id: frames whose step a character's files hold whole}: the snaps
        (Animation.snap_step_set) of every file of the family, merged (with_weapons=False: of its
        bodies only). A weapon draws on its body's animation and frame and hangs from its hand: its
        snapped bones held on their own are still carried round by the hand (Selphie's nunchaku,
        d5w028 anim 29 frames 31 and 33, filmed going round the far side), so every weapon holds
        all the family's snaps whole, rigid as vanilla shows them, its grip pinned in the hand
        (weapongrip: before it, the hands missed the nunchaku). The body and its weapons hold the
        body's own snaps together; the snaps of a weapon with a steady grip leave the body
        blending (those of one without, Ward's harpoon, which no pinning keeps in the hand, hold
        the body too).
        The last frame's index is in the set when the end of one of these files does not meet its start:
        the files that follow it hold their last pose too instead of going back to the start.
        {} for a monster (its own snaps hold the snapping bones only)."""
        if len(group) < 2 and not any(self.is_character_family_file(path) for path in group):
            return {}
        model_by_name = {}
        for file_path in group:
            if not self.is_character_family_file(file_path):
                continue
            try:
                model = MonsterAnalyser(self.game_data)
                model.load_file_data(str(file_path), self.game_data)
                model.analyse_loaded_data(self.game_data)
            except Exception:
                continue
            if model.bone_data and model.bone_data.bones:
                model_by_name[os.path.basename(str(file_path)).lower()] = model
        body = next((model for name, model in model_by_name.items() if name[2:3] == 'c'), None)
        hold_step_dict = {}
        for name, model in model_by_name.items():
            if (not with_weapons and name[2:3] != 'c'
                    and (body is None or weapongrip.has_steady_grip(body, model))):
                continue
            for anim_id, animation in enumerate(model.animation_data.animations):
                step_set = set(animation.snap_step_set(model.bone_data.bones))
                # The end too: Laguna's body (d8c017 anim 30) ends near enough to its start to pass for
                # a loop, his machine gun (d8w035) does not. He ducked half-way back for one frame with
                # his gun still up: they hold their last pose together.
                if animation.does_not_wrap():
                    step_set.add(len(animation.frames) - 1)
                if step_set:
                    hold_step_dict.setdefault(anim_id, set()).update(step_set)
        return hold_step_dict

    def _convert_one_file_to_real30(self, file_path, split_when_too_long: bool,
                                    mode: str = interpolation.LINEAR, hold_step_dict: dict = None) -> dict:
        """Convert one file IN MEMORY. The report carries the analyser under '_monster' for
        _write_real30_group, which saves the family or nothing."""
        report = self._new_fps_report(file_path)
        if not self.is_battle_model_file(file_path):
            report['error'] = ("not a monster (c0mXXX.dat), character (dXcYYY.dat) or weapon "
                               "(dXwYYY.dat) file: it holds no model animation")
            report['_not_a_model'] = True
            return report
        try:
            monster = MonsterAnalyser(self.game_data)
            monster.load_file_data(str(file_path), self.game_data)
            monster.analyse_loaded_data(self.game_data)
        except Exception as e:
            report['error'] = f"the file cannot be read ({type(e).__name__})"
            report['_not_a_model'] = True
            return report
        report['name'] = str(monster.info_stat_data.get('monster_name', "") or "")
        report['_monster'] = monster
        message = self.convert_loaded_monster_to_real30(monster, split_when_too_long, mode, report,
                                                        hold_step_dict)
        if message:
            report['error'] = message
            report.pop('_monster', None)
            if message == self._NO_MODEL_MESSAGE:
                report['_not_a_model'] = True
        elif report['skipped_list']:
            report.pop('_monster', None)
        return report

    _NO_MODEL_MESSAGE = "no animation and no sequence in this file"

    def convert_loaded_monster_to_real30(self, monster, split_when_too_long: bool = True,
                                         mode: str = interpolation.LINEAR, report: dict = None,
                                         hold_step_dict: dict = None) -> str:
        """Convert a loaded analyser to real 30 fps in memory (nothing saved). Fills `report`
        (see _new_fps_report) and returns an error message, or "" when it worked or when an
        animation cannot make it (then 'skipped_list' says which, and nothing was touched)."""
        if report is None:
            report = self._new_fps_report(getattr(monster, 'origin_path', "") or "")
        has_sequence = bool((monster.seq_animation_data or {}).get('seq_animation_data'))
        has_animation = bool(monster.animation_data.nb_animations and monster.bone_data
                             and monster.bone_data.bones)
        if not has_animation and not has_sequence:
            return self._NO_MODEL_MESSAGE
        kind_dict, chain_dict = {}, {}
        if has_animation:
            usage = analyse_animation_usage(self.game_data, monster)
            report['source'] = usage['source']
            kind_dict = usage['kind_dict']
            if not kind_dict:
                return ("the looping animations cannot be detected: no animation sequence "
                        "section, and no weapon file of this character next to it")
            chain_dict = analyse_animation_chain(self.game_data, monster)
            if dat30.looks_already_converted(monster, kind_dict, chain_dict):
                report['warning_list'].append(
                    "looks already converted (every animation has an even frame count and its "
                    "one-shot animations end on a held pose): converting twice doubles again")
        if dat30.camera_looks_already_converted(monster):
            report['warning_list'].append(
                "the camera looks already converted (every keyframe duration is even): "
                "converting twice doubles again")
        origin = getattr(monster, 'origin_path', "") or ""
        allow_split = split_when_too_long and not self.is_character_family_file(origin)
        try:
            result = dat30.convert_monster_to_real30(self.game_data, monster, kind_dict,
                                                     allow_split, mode, chain_dict,
                                                     self._driver_frame_count(monster, origin),
                                                     hold_step_dict)
        except Exception as e:
            return f"the conversion failed ({type(e).__name__}: {e})"
        for key in ('nb_converted', 'split_list', 'skipped_list', 'sequence_report', 'nb_extra',
                    'camera_report'):
            report[key] = result[key]
        return ""

    def _driver_frame_count(self, monster, origin):
        """Vanilla frame counts of the animations a sequence's `C3 0A` reads: a character weapon's
        sequences run on its body (the first body file next to it), anything else on itself.
        None to let the converter use the file's own."""
        name = os.path.basename(str(origin)).lower()
        if not (len(name) > 2 and name[0] == 'd' and name[2] == 'w'):
            return None
        folder = os.path.dirname(str(origin)) or "."
        for body_name in sorted(os.listdir(folder)):
            lower = body_name.lower()
            if lower.startswith(name[:2] + 'c') and lower.endswith('.dat'):
                try:
                    body = MonsterAnalyser(self.game_data)
                    body.load_file_data(os.path.join(folder, body_name), self.game_data)
                    body.analyse_loaded_data(self.game_data)
                except Exception:
                    continue
                # still the file being converted from: a family is saved only once all of it is
                # converted (_write_real30_group)
                count_list = [len(animation.frames) for animation in body.animation_data.animations]
                if count_list:
                    return count_list
        return None

    def _get_no_split_reason(self, monster, anim_id, nb_frame, factor, smooth_loop, max_frame,
                             allow_split, is_family) -> str:
        """Why this too-long animation cannot be split. Empty when it can."""
        if not allow_split:
            reason = f"{nb_frame} frames: too long once converted (limit {max_frame})"
            if is_family:
                reason += (", and a character animation cannot be split: the body and its "
                           "weapons share the animation ids, so both would have to be cut and "
                           "only the weapon holds the sequences")
            return reason
        nb_part = get_nb_part_needed(nb_frame, factor, smooth_loop, max_frame)
        if nb_part < 2:
            return f"{nb_frame} frames: cannot be cut in parts small enough"
        can_split, reason = can_split_animation(self.game_data, monster.seq_animation_data,
                                                monster.animation_data, anim_id, nb_part)
        if not can_split:
            return f"{nb_frame} frames, cannot be split: {reason}"
        return ""

    def update_from_xlsx(self):
        #self.enemy.analyse_loaded_data(self.game_data)
        #self.ai_data = self.enemy.battle_script_data['ai_data']
        self.enemy.analyze_battle_script_section(self.game_data)


    def _get_bone_matrices(self, anim_id: int, frame_id: int) -> List[Matrix4x4]:
        """
        Returns world-space bone matrices for a given animation and frame.
        Now uses pre‑computed matrices from AnimationSection.
        """
        self._ensure_matrices()          # rebuild if this file's matrices were freed
        anim_section = self.enemy.animation_data

        if not anim_section or not anim_section.nb_animations:
            # Return identity matrices for static pose if we have bones
            if self.enemy.bone_data:
                return [Matrix4x4() for _ in range(len(self.enemy.bone_data.bones))]
            return []

        # Validate animation ID
        if anim_id >= len(anim_section.animations):
            print(f"[ERROR] anim_id {anim_id} out of range (max {len(anim_section.animations) - 1})")
            return []

        anim = anim_section.animations[anim_id]

        # Validate frame ID
        if frame_id >= anim.get_nb_frame():
            print(f"[WARN] frame_id {frame_id} >= nb_frames {anim.get_nb_frame()}, clamping to 0")
            frame_id = 0

        frame = anim.frames[frame_id]

        # Check if matrices exist
        if not hasattr(frame, 'bone_matrices') or frame.bone_matrices is None:
            print("[ERROR] No pre‑computed bone_matrices found in frame!")

        matrices = frame.bone_matrices
        return matrices

    def get_skeleton_lines(self, anim_id: int = 0, frame_id: int = 0) -> tuple:
        """
        Returns (lines_list, parents_list)
        lines_list: list of (start_pos, end_pos) or None
        parents_list: list of parent IDs for each bone
        """
        world_matrices = self._get_bone_matrices(anim_id, frame_id)
        if not world_matrices:
            return [None] * len(self.enemy.bone_data.bones), []

        bones = self.enemy.bone_data.bones
        lines = [None] * len(bones)
        parents = [bone.parent_id for bone in bones]

        for k, bone in enumerate(bones):
            if bone.parent_id == 0xFFFF:
                lines[k] = None
                continue

            if k >= len(world_matrices) or bone.parent_id >= len(world_matrices):
                continue

            parent_mat = world_matrices[bone.parent_id]
            child_mat = world_matrices[k]
            if parent_mat is None or child_mat is None:
                continue

            def to_viewer(mat: Matrix4x4):
                return mat.M41, mat.M42, mat.M43

            parent_pos = to_viewer(parent_mat)
            child_pos = to_viewer(child_mat)
            lines[k] = (parent_pos, child_pos)

        return lines, parents

    def get_animated_vertices(self, anim_id: int, frame_id: int, next_frame_id: int = None, step: float = 0.0,
                              geometry=None) -> List[Tuple[float, float, float]]:
        """
        Get animated vertices for current frame.
        If next_frame_id is provided, interpolate between frames using step (0.0-1.0).

        `geometry` poses a DIFFERENT model's geometry with THIS enemy's bone matrices - used for
        the reduced weapon files (WEAPON_NO_ANIM, Zell/Kiros): their mesh carries no skeleton or
        animation of its own, its vertices are bound by bone_id directly to the CHARACTER BODY's
        bones (e.g. Zell's gloves to hand bones 21/22), so it is posed by the body's matrices.
        """
        self._ensure_matrices()          # rebuild if this file's matrices were freed
        anim = self.enemy.animation_data.animations[anim_id]
        frame = anim.frames[frame_id]
        matrices = frame.bone_matrices  # already built!

        if next_frame_id is not None:
            next_frame = anim.frames[next_frame_id]
            next_matrices = next_frame.bone_matrices
        else:
            next_matrices = None

        # Get static vertices with bone assignments
        if geometry is None:
            geometry = self.enemy.geometry_data
        all_vertices = []

        # Process each object
        for obj_idx, obj in enumerate(geometry.object_data):
            # Collect all vertices from this object with their bone IDs
            verts_with_bones = []
            for vert_data in obj.vertices_data:
                bone_id = vert_data.bone_id
                for vertex in vert_data.vertices:
                    verts_with_bones.append((vertex.get_list(), bone_id))

            # Transform each vertex
            for vert_pos, bone_id in verts_with_bones:
                # Get matrix for this bone
                mat = matrices[bone_id]

                # Apply transformation (same as C# CalculateFrame)
                transformed = self._transform_vertex(vert_pos, mat)

                if next_matrices is not None:
                    # Interpolate with next frame
                    next_mat = next_matrices[bone_id]
                    next_transformed = self._transform_vertex(vert_pos, next_mat)

                    # Linear interpolation
                    transformed = (
                        transformed[0] * (1 - step) + next_transformed[0] * step,
                        transformed[1] * (1 - step) + next_transformed[1] * step,
                        transformed[2] * (1 - step) + next_transformed[2] * step
                    )

                all_vertices.append(transformed)

        return all_vertices

    def _transform_vertex(self, vertex: Tuple[float, float, float], matrix: Matrix4x4) -> Tuple[float, float, float]:
        """
        Transform a vertex by a bone matrix.
        Matches C# CalculateFrame logic:
        rootFramePos = new Vector3(
            matrix.M11 * tuple.Item1.X + matrix.M41 + matrix.M12 * -tuple.Item1.Z + matrix.M13 * -tuple.Item1.Y,
            matrix.M21 * tuple.Item1.X + matrix.M42 + matrix.M22 * -tuple.Item1.Z + matrix.M23 * -tuple.Item1.Y,
            matrix.M31 * tuple.Item1.X + matrix.M43 + matrix.M32 * -tuple.Item1.Z + matrix.M33 * -tuple.Item1.Y)
        """
        x, y, z = vertex

        # The vertex is already in viewer space (x, y, z)
        # Apply bone transformation
        result_x = matrix.M11 * x + matrix.M12 * -y + matrix.M13 * -z + matrix.M41
        result_y = matrix.M21 * x + matrix.M22 * -y + matrix.M23 * -z + matrix.M42
        result_z = matrix.M31 * x + matrix.M32 * -y + matrix.M33 * -z + matrix.M43

        return (result_x, result_y, result_z)


    @staticmethod
    def _tims_in_file(data: bytes):
        """The 4/8bpp TIMs of a monster .dat's texture section, or of a file that is just TIMs
        back to back (a .tim, the summon-import blob), as (raw bytes, PalettedTim) pairs.
        None when it is neither."""
        def u32(offset):
            return int.from_bytes(data[offset:offset + 4], 'little')

        def tim_length(pos):
            if pos + 20 > len(data) or u32(pos) != 0x10:
                return 0
            img_pos = pos + 8 + u32(pos + 8)
            if img_pos + 12 > len(data):
                return 0
            return img_pos - pos + u32(img_pos)

        def parse_all(starts):
            tims = []
            for start in starts:
                length = tim_length(start)
                tim = PalettedTim.parse(data[start:start + length]) if length else None
                if tim is None:
                    return None
                tims.append((data[start:start + length], tim))
            return tims or None

        # Monster .dat: 11 section offsets, section 11 = [nb][offsets..][eof] then the TIMs
        if len(data) >= 48 and u32(0) == 11:
            offsets = [u32(4 + 4 * k) for k in range(11)]
            if all(a <= b for a, b in zip(offsets, offsets[1:])) and offsets[-1] < len(data):
                sec = offsets[10]
                nb = u32(sec)
                if 0 < nb <= 64:
                    return parse_all([sec + u32(sec + 4 + 4 * k) for k in range(nb)])
            return None
        starts, pos = [], 0
        while pos < len(data):
            length = tim_length(pos)
            if not length:
                return None
            starts.append(pos)
            pos += length
        return parse_all(starts) if pos == len(data) else None

    def _analyze_native(self, file_path_to_analyze) -> bool:
        """Monster textures read straight from the TIMs: one TextureData per TIM, a multi-row
        CLUT kept as one palette image (one pixel row per CLUT row), real per-texel alpha.
        False (nothing added) when the file does not hold plain 4/8bpp TIMs.

        A character / weapon file's TIMs come from its parsed texture section (character 6, weapon
        7, Edea 9, reduced weapon 5), each drawn on a 128 x 128 canvas at its place in the texture
        page - the layout its geometry's UVs address (as the VincentTim path's
        _create_bigger_image_with_placement); saving crops it back (_build_tims_native)."""
        placed = self.enemy.entity_type in self._PLACED_TEXTURE_TYPES
        if self.enemy.entity_type == EntityType.MONSTER:
            tims = self._tims_in_file(pathlib.Path(file_path_to_analyze).read_bytes())
        elif placed:
            tims = battletextures.section_tims(self.enemy)
        else:
            return False
        if not tims:
            return False
        # The same Qt-free decoding as the glTF export (battletextures.battle_texture_images)
        images = battletextures.decode_texture_images(tims, placed)
        if images is None:
            return False
        textures = []
        for (raw, tim), image in zip(tims, images):
            meta = MetaData()
            meta.depth = 4 if tim.bpp == 0 else 8
            meta.imageX, meta.imageY = tim.image_x, tim.image_y
            meta.paletteX, meta.paletteY = tim.clut_x, tim.clut_y
            texture = TextureData(meta)
            texture.texture_image = self._pil_to_pixmap(image)
            palette = Image.new('RGBA', (len(tim.clut_rows[0]), len(tim.clut_rows)))
            palette.putdata([(r, g, b, 255 if a else 0) for row in tim.clut_rows
                             for r, g, b, a in map(word_to_rgba, row)])
            texture.palette_image = self._pil_to_pixmap(palette)
            texture.source_tim = tim
            textures.append(texture)
        self.texture_data.extend(textures)
        self.texture_black_is_transparent = False
        return True

    # character / weapon textures: drawn at their place on a 128 x 128 canvas (see _analyze_native)
    _PLACED_TEXTURE_TYPES = battletextures.PLACED_TEXTURE_TYPES
    _PLACED_TEXTURE_SIZE = battletextures.PLACED_TEXTURE_SIZE

    @staticmethod
    def _texture_place(meta):
        return battletextures.texture_place(meta.imageX, meta.imageY)

    @staticmethod
    def _pil_to_pixmap(img: Image.Image) -> QPixmap:
        img = img.convert('RGBA')
        return QPixmap.fromImage(QImage(img.tobytes('raw', 'RGBA'), img.width, img.height,
                                        4 * img.width, QImage.Format.Format_RGBA8888).copy())

    def analyze(self, file_path_to_analyze):
        if self._analyze_native(file_path_to_analyze):
            return
        if not self.vincent_tim_path.exists():
            raise FileNotFoundError(f"Critical Error: 'tim.exe' not found")

        specific_temp = self.temp_path / pathlib.Path(file_path_to_analyze).name
        # specific_temp is keyed only by filename and is never cleaned up on
        # its own -- a stale leftover from a previous/crashed run (or another
        # analyze() call using the same basename) would otherwise be picked
        # up alongside this call's freshly-exported files below and inflate
        # the texture count. Start from a clean slate every time.
        if specific_temp.exists():
            shutil.rmtree(specific_temp)
        specific_temp.mkdir(parents=True, exist_ok=True)

        try:
            subprocess.run([
                str(self.vincent_tim_path),
                "--export-all",
                "--analysis",
                str(file_path_to_analyze),
                str(specific_temp)
            ], check=True, capture_output=True)
            # --- CRITICAL: Use specific_temp for EVERYTHING below ---

            # 1. Count all .meta files in this specific subfolder
            meta_files = list(specific_temp.glob("*.meta"))
            # 2. Count palette files in this specific subfolder
            palette_files = list(specific_temp.glob("*palette.png"))
            # 3. Count texture files in this specific subfolder
            texture_files = [f for f in specific_temp.glob("*.png") if "palette" not in f.name.lower()]
            texture_png_count = len(texture_files)

            # --- PROCESS PALETTES ---
            for palette_path in palette_files:
                with Image.open(palette_path) as img:
                    if img.height > 1:
                        # Pass specific_temp to your helper if it needs it
                        self._cut_palette_file(img, specific_temp)
                        should_delete = True
                    else:
                        should_delete = False
                if should_delete:
                    palette_path.unlink()

            # --- PROCESS TEXTURES ---
            for texture_path in texture_files:
                match = re.search(r'(\d+)\.png$', texture_path.name)
                if not match:
                    continue

                target_index = int(match.group(1))
                with Image.open(texture_path) as img:
                    if self.enemy.entity_type in (EntityType.WEAPON, EntityType.WEAPON_NO_ANIM, EntityType.CHARACTER):
                        meta_data = MetaData(meta_files[0])
                        self._create_bigger_image_with_placement(img, meta_data.imageX % 128, meta_data.imageY % 128, texture_path)
                    elif self.enemy.entity_type != EntityType.WEAPON and img.width != img.height:
                            self._cut_texture_file(img, target_index, texture_path)

            # --- DUPLICATE METAS ---
            for template_meta in meta_files:
                parts = template_meta.name.split('.')
                for i in range(1, texture_png_count):
                    new_parts = parts.copy()
                    new_parts[-2] = str(i)
                    new_name = ".".join(new_parts)
                    target_path = specific_temp / new_name  # Use subfolder path

                    if not target_path.exists():
                        shutil.copy2(template_meta, target_path)

            # --- FINAL MATCHING (Sorted ensures index alignment) ---
            final_metas = sorted(list(specific_temp.glob("*.meta")))
            final_textures = sorted([f for f in specific_temp.glob("*.png") if "palette" not in f.name.lower()])
            final_palettes = sorted(list(specific_temp.glob("*palette.png")))
            if len(final_metas) == len(final_textures) == len(final_palettes):
                for i in range(len(final_metas)):
                    self.texture_data.append(TextureData(
                        meta=MetaData(final_metas[i]),
                        texture_path=final_textures[i],
                        palette_path=final_palettes[i]
                    ))
                # Real per-texel alpha from the TIM CLUT words (PSX rule);
                # keeps black keying as fallback when it cannot apply
                self._apply_clut_alpha()
            else:
                print(f"Mismatch in {specific_temp.name}: M:{len(final_metas)} T:{len(final_textures)} P:{len(final_palettes)}")

        except subprocess.CalledProcessError as e:
            print(f"Error: tim.exe failed with exit code {e.returncode}")
        except Exception as e:
            print(f"An unexpected error occurred: {e}")
        finally:
            # TextureData already copied the PNG/palette pixels into QPixmaps
            # in memory above; the on-disk export is scratch space only, and
            # leaving it around is exactly what causes the stale-leftover
            # problem this function guards against on entry.
            if specific_temp.exists():
                shutil.rmtree(specific_temp)


    def _apply_clut_alpha(self):
        """Rebuild each texture_image from the raw section-11 TIM using the
        internal decoder (FF8GameData.tim.timfile), so the alpha channel comes
        from the 16-bit CLUT word: a texel is transparent iff its word is
        0x0000, exactly like the PSX. This distinguishes transparent black
        (0x0000) from opaque black (0x8000), which the VincentTim PNG + RGB
        black-keying path cannot.

        The VincentTim files on disk are left untouched (the texture save
        path still uses them). Each rebuilt image is verified against the
        VincentTim one (RGB must match) and the whole pass is abandoned on
        any mismatch, keeping the black-keying fallback."""
        import numpy as np

        tims = (self.enemy.texture_data or {}).get('texture_data') or []
        if not self.texture_data or len(tims) != len(self.texture_data):
            return
        new_pixmaps = []
        for index, (texture, tim_entry) in enumerate(zip(self.texture_data, tims)):
            decoded = decode_tim(bytes(tim_entry['data']), 0, palette_index=0)
            if decoded is None:
                return
            # Monster faces do not enable ABE by default, so STP texels
            # (alpha 128 in the decoder) render opaque
            img = force_opaque(decoded.image)
            target = texture.texture_image
            if target is None or target.isNull():
                return
            target_w, target_h = target.width(), target.height()
            if (img.width, img.height) != (target_w, target_h):
                if self.enemy.entity_type in (EntityType.WEAPON, EntityType.WEAPON_NO_ANIM, EntityType.CHARACTER):
                    # same placement as _create_bigger_image_with_placement
                    canvas = Image.new('RGBA', (target_w, target_h), (0, 0, 0, 0))
                    canvas.paste(img, (texture.meta.imageX % 128, texture.meta.imageY % 128))
                    img = canvas
                else:
                    # same tile crop as _cut_texture_file
                    w, h = img.width, img.height
                    if h > w:
                        img = img.crop((0, index * w, w, index * w + w))
                    else:
                        img = img.crop((index * h, 0, index * h + h, h))
                if (img.width, img.height) != (target_w, target_h):
                    return
            # verify the RGB content matches the VincentTim image (tolerate
            # 5->8 bit rounding differences), else the mapping is wrong
            target_img = target.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
            ptr = target_img.bits()
            ptr.setsize(target_img.sizeInBytes())
            stride = target_img.bytesPerLine()
            rows = np.frombuffer(bytes(ptr), dtype=np.uint8).reshape(target_h, stride)
            target_rgb = rows[:, :target_w * 4].reshape(target_h, target_w, 4)[:, :, :3].astype(np.int16)
            new_rgba = np.frombuffer(img.tobytes('raw', 'RGBA'), dtype=np.uint8).reshape(target_h, target_w, 4)
            if np.abs(new_rgba[:, :, :3].astype(np.int16) - target_rgb).max() > 8:
                return
            qimg = QImage(img.tobytes('raw', 'RGBA'), img.width, img.height,
                          4 * img.width, QImage.Format.Format_RGBA8888).copy()
            new_pixmaps.append(QPixmap.fromImage(qimg))
        for texture, pixmap in zip(self.texture_data, new_pixmaps):
            texture.texture_image = pixmap
        self.texture_black_is_transparent = False

    def _cut_texture_file(self, img: Image.Image, index: int, original_path: pathlib.Path) -> None:
        width, height = img.size

        if height > width:
            # Vertical stacking: Index 0 is top, Index 1 is below it
            square_size = width
            left = 0
            top = index * square_size
            right = width
            bottom = top + square_size
        else:
            # Horizontal stacking: Index 0 is left, Index 1 is right
            square_size = height
            left = index * square_size
            top = 0
            right = left + square_size
            bottom = height

        # Perform the crop
        # Note: If the index is out of bounds for the image size,
        # this might create an empty or error-prone crop.
        # Pillow handles it, but ensure your indices match your image dimensions!
        tile = img.crop((left, top, right, bottom))

        # Save the new square image over the original filename
        # (or a new one, but here we replace the original tall/wide one)
        tile.save(original_path)

    def _create_bigger_image_with_placement(self, img: Image.Image, x: int, y: int, texture_path:pathlib.Path, target_size: int = 128) -> Image.Image:
        """
        Creates a target_size x target_size empty image and places the source image at (x, y).

        Args:
            img: Source image to place
            x: X coordinate of top-left corner for placement
            y: Y coordinate of top-left corner for placement
            target_size: Size of the output square image (default: 128)

        Returns:
            New Image with the source image placed inside

        Raises:
            ValueError: If the image doesn't fit within the bounds
        """
        # Create a transparent/black background
        result = Image.new('RGBA', (target_size, target_size), (0, 0, 0, 0))  # Transparent background

        img_width, img_height = img.size

        # Bound checking
        if x < 0 or y < 0:
            raise ValueError(f"Position ({x}, {y}) cannot be negative")

        if x + img_width > target_size:
            raise ValueError(f"Image width {img_width} at position {x} would exceed target size {target_size} (max X: {target_size - img_width})")

        if y + img_height > target_size:
            raise ValueError(f"Image height {img_height} at position {y} would exceed target size {target_size} (max Y: {target_size - img_height})")

        result.paste(img, (x, y))
        # Paste the image
        result.save(texture_path)

        return result
    def _cut_palette_file(self, img: Image.Image, temp_path:pathlib.Path) -> None:
        """
        Slices a tall palette image into multiple 1px height images.
        """
        width, height = img.size

        for y in range(height):
            # Define the 1px tall box
            box = (0, y, width, y + 1)
            row = img.crop(box)

            # Save each row
            row_path =  temp_path / f"{ temp_path.stem}_row_{y}_palette.png"
            row.save(row_path)

    def _create_tim_from_texture_data(self):
        if not self.vincent_tim_path.exists():
            raise FileNotFoundError(f"Critical Error: 'tim.exe' not found at {self.vincent_tim_path}")
        self.temp_path.mkdir(parents=True, exist_ok=True)

        # --- COUNTING LOGIC ---
        # 1. Count all .meta files
        meta_files = list(self.temp_path.glob("*.meta"))
        meta_count = len(meta_files)

        # 2. Count files ending exactly in palette.png
        palette_files = list(self.temp_path.glob("*palette.png"))
        palette_count = len(palette_files)

        # 3. Count .png files that DO NOT contain "palette" in the name
        # We filter the list of all PNGs manually for precision
        # This creates a list of Path objects that don't have "palette" in the name
        texture_files = [f for f in self.temp_path.glob("*.png") if "palette" not in f.name.lower()]
        # Now you can get the count easily
        texture_png_count = len(texture_files)

        if meta_count == palette_count == texture_png_count:
            for i in range(meta_count):
                subprocess.run([
                    str(self.vincent_tim_path),
                    "--input-format", "png",
                    "--output-format", "tim",
                    "--palette", "0",
                    "--input-path-palette",palette_files[i],
                    "--input-path-meta", meta_files[i],
                    texture_files[i],
                    str(self.temp_path)
                ], check=True, capture_output=True)

    def _build_tims_native(self):
        """Rebuild the monster TIMs from the exported texture_<i> files without re-quantizing:
        CLUT slots whose color did not change keep their exact word, texels that still show what
        the source TIM rendered keep their index (see encode_indices), and every row of a
        multi-row palette is written. None when this cannot apply (not a monster, 16bpp...),
        so the caller falls back to VincentTim. A character / weapon texture is cropped back from
        its 128 x 128 canvas (see _analyze_native) to the TIM it was drawn from."""
        placed = self.enemy.entity_type in self._PLACED_TEXTURE_TYPES
        if self.enemy.entity_type != EntityType.MONSTER and not placed:
            return None
        metas = {}
        for meta_path in self.temp_path.glob("texture_*.meta"):
            match = re.fullmatch(r'texture_(\d+)\.meta', meta_path.name)
            if match:
                metas[int(match.group(1))] = meta_path
        if not metas or sorted(metas) != list(range(len(metas))):
            return None
        tims = []
        for index in range(len(metas)):
            meta = MetaData(metas[index])
            texture_png = self.temp_path / f"texture_{index}_texture.png"
            palette_png = self.temp_path / f"texture_{index}_palette.png"
            if meta.depth not in (4, 8) or not texture_png.exists() or not palette_png.exists():
                return None
            with Image.open(texture_png) as img:
                texture = np.array(img.convert('RGBA'))
            with Image.open(palette_png) as img:
                palette = np.array(img.convert('RGBA'))
            bpp = 0 if meta.depth == 4 else 1
            if palette.shape[1] != (16 if bpp == 0 else 256):
                return None
            source = None
            if index < len(self.texture_data):
                source = getattr(self.texture_data[index], 'source_tim', None)
            if source is not None and source.bpp != bpp:
                source = None
            if placed:
                if source is None:
                    return None          # no TIM to crop back to
                x, y = self._texture_place(meta)
                texture = texture[y:y + source.height, x:x + source.width]
                if texture.shape[:2] != (source.height, source.width):
                    return None
            clut_rows = encode_clut(palette, source.clut_rows if source else None)
            height, width = texture.shape[:2]
            indices = encode_indices(texture, clut_rows[0], source)
            tims.append(PalettedTim(bpp, meta.paletteX, meta.paletteY, clut_rows,
                                    meta.imageX, meta.imageY, width, height, indices))
        return tims

    def _inject_in_com(self, tim_list: List[bytes] = None):
        if tim_list is None:
            tim_list = [tim.read_bytes() for tim in self.temp_path.glob("*.tim")]
        self.enemy.texture_data["nb_texture"] = len(tim_list)
        self.enemy.texture_data["tim_offset"] = []
        self.enemy.texture_data["texture_data"] = []
        base_offset = 4+ len(tim_list*4)+ 4
        self.enemy.texture_data["tim_offset"].append(base_offset)
        for i in range(len(tim_list)-1):
            base_offset = base_offset  + len(tim_list[i])
            self.enemy.texture_data["tim_offset"].append(base_offset)
        if  self.enemy.texture_data["tim_offset"]:
            self.enemy.texture_data["eof_texture"] =   self.enemy.texture_data["tim_offset"][-1] + len(tim_list[-1])
        else: # Should not happen, but better safe than sorry
            self.enemy.texture_data["eof_texture"] =  self.enemy.header_data['section_pos'][11]
        for i, tim in enumerate(tim_list):
            self.enemy.texture_data["texture_data"].append({'id':i, 'data': bytearray(tim)})
    def inject(self):
        tims = self._build_tims_native()
        if tims is not None:
            self._inject_in_com([tim.to_bytes() for tim in tims])
            # the saved TIMs are the reference the next save compares against
            for texture, tim in zip(self.texture_data, tims):
                texture.source_tim = tim
            return
        self._create_tim_from_texture_data()
        self._inject_in_com()

    def import_summon_texture(self, summon_tim_path):
        """Convert a summon texture file (e.g. mag184_d.dat for Shiva) for the loaded monster.

        Extracts the texture blocks/palettes the geometry references, rebuilds them as
        monster-convention TIMs in section 11 and remaps the geometry tex ids, then
        refreshes self.texture_data so the widgets show the result.
        """
        from FF8GameData.dat.summontexture import import_summon_tim
        tim_bytes = pathlib.Path(summon_tim_path).read_bytes()
        nb_tim = import_summon_tim(self.enemy, tim_bytes)

        # Refresh the widget-facing previews through the usual VincentTim pipeline:
        # dump the new TIMs to a blob and let analyze() extract png/palette/meta from it.
        src_dir = self.temp_path / "summon_src"
        src_dir.mkdir(parents=True, exist_ok=True)
        blob_path = src_dir / "summon_import.dat"
        blob = bytearray()
        for tex in self.enemy.texture_data["texture_data"]:
            blob.extend(tex["data"])
        blob_path.write_bytes(bytes(blob))
        self.texture_data = []
        self.analyze(str(blob_path))
        return nb_tim

    def set_bone_length(self, bone_idx: int, length: float):
        """Modify static bone length and recompute all animation matrices."""
        bone = self.enemy.bone_data.bones[bone_idx]
        bone.set_size(length)
        self._recompute_all_animation_matrices()

    def set_bone_length_preview(self, bone_idx: int, length: float, anim_id: int, frame_id: int):
        """Set bone length recomputing only the displayed frame — cheap enough
        to run on every mouse-move of a length drag. Call set_bone_length with
        the final value when the drag ends to rebuild every animation."""
        bone = self.enemy.bone_data.bones[bone_idx]
        bone.set_size(length)
        anims = self.enemy.animation_data.animations
        if anim_id < len(anims) and frame_id < len(anims[anim_id].frames):
            self._recompute_frame_matrices(anims[anim_id], frame_id)

    def set_bone_static_rotation(self, bone_idx: int, rot_x_deg: float, rot_y_deg: float, rot_z_deg: float):
        """Modify static bone rotation (the base pose)."""
        bone = self.enemy.bone_data.bones[bone_idx]
        # Convert degrees to raw ints (4096 = 360°)
        bone.set_rotation_deg(rot_x_deg, rot_y_deg, rot_z_deg)
        self._recompute_all_animation_matrices()

    def set_bone_parent(self, bone_idx: int, parent_idx: int):
        """Change parent of a bone."""
        self._ensure_matrices()
        bone = self.enemy.bone_data.bones[bone_idx]
        bone.parent_id = parent_idx
        self._recompute_all_animation_matrices()

    def add_bone(self, parent_id: int, length: float = -0.5) -> int:
        """Append a new bone as a child of `parent_id` and return its id.

        The new bone starts with zero rotation on every frame of every
        animation (the file stores per-bone data in each frame, so they all
        must grow by one bone). Default length follows the FF8 convention of
        negative sizes (child joint at parent + Z * size, size < 0).
        """
        self._ensure_matrices()
        bone_section = self.enemy.bone_data
        new_id = len(bone_section.bones)
        bone = Bone()
        bone.parent_id = parent_id
        bone.set_size(length)
        bone_section.bones.append(bone)
        bone_section.nb_bone = len(bone_section.bones)

        for anim in [a for section in self._animation_sections() for a in section.animations]:
            for frame in anim.frames:
                frame.rotation_vector_data.append(
                    [RotationType(True, 0, 0) for _ in range(3)])
                frame.rotation_vector_data_supp.append(RotationVectorDataSupp())
                frame.bone_matrices.append(Matrix4x4())
                frame.bone_chain_matrices.append(Matrix4x4())
                frame.bone_acc_scale.append((1.0, 1.0, 1.0))
            anim._recompute_frame_storage_types()

        self._recompute_all_animation_matrices()
        return new_id

    def reset_skeleton(self):
        """Delete every bone except the root: a clean base to build a new
        skeleton on with add_bone.

        Every mesh vertex group is re-skinned to the root so the geometry
        stays valid (and rigid) — section 2 is saved from its raw bytes, so
        they are rebuilt here too. Animations keep their frames and positions
        but only the root's rotation channel remains.
        """
        self._ensure_matrices()
        bone_section = self.enemy.bone_data
        if not bone_section.bones:
            return
        root = bone_section.bones[0]
        root.parent_id = 0xFFFF
        bone_section.bones = [root]
        bone_section.nb_bone = 1

        for anim in [a for section in self._animation_sections() for a in section.animations]:
            for frame in anim.frames:
                frame.rotation_vector_data = frame.rotation_vector_data[:1]
                frame.rotation_vector_data_supp = frame.rotation_vector_data_supp[:1]
                frame.bone_matrices = frame.bone_matrices[:1]
                frame.bone_chain_matrices = frame.bone_chain_matrices[:1]
                frame.bone_acc_scale = frame.bone_acc_scale[:1]
            anim._recompute_frame_storage_types()

        for obj in self.enemy.geometry_data.object_data:
            for vert_data in obj.vertices_data:
                vert_data.bone_id = 0
        if len(self.enemy.section_raw_data) > 2:
            self.enemy.section_raw_data[2] = self.enemy.geometry_data.get_byte()

        self._recompute_all_animation_matrices()

    ROTATION_FULL_TURN_RAW = 4096  # raw units per 360 degrees

    @classmethod
    def _wrap_rotation_raw(cls, raw: int) -> int:
        """Bring a raw rotation into [-2048, 2048) = [-180, 180) degrees.
        Lossless: rotations are modulo 4096 raw, so this is the same angle."""
        half = cls.ROTATION_FULL_TURN_RAW // 2
        return ((int(raw) + half) % cls.ROTATION_FULL_TURN_RAW) - half

    def set_animation_frame_bone_rotation_preview(self, anim_id: int, frame_id: int, bone_idx: int,
                                                  rot_x_deg: float, rot_y_deg: float, rot_z_deg: float):
        """Rotate a bone on the displayed frame only, recomputing just that
        frame's matrices — cheap enough for every mouse-move of a ring drag.

        Skips the storage types (only needed to save) and any propagation to
        the following frames (only visible once you leave this frame): the
        drag's end calls set_animation_frame_bone_rotation with the final
        value, which does both for the whole drag at once.
        """
        anim: Animation = self.enemy.animation_data.animations[anim_id]
        if frame_id >= len(anim.frames):
            return
        frame = anim.frames[frame_id]
        frame.rotation_vector_data[bone_idx][0].rotate_deg(rot_x_deg)
        frame.rotation_vector_data[bone_idx][1].rotate_deg(rot_y_deg)
        frame.rotation_vector_data[bone_idx][2].rotate_deg(rot_z_deg)
        self._recompute_frame_matrices(anim, frame_id, bone_idx)

    def set_animation_frame_bone_rotation(self, anim_id: int, frame_id: int, bone_idx: int,
                                          rot_x_deg: float, rot_y_deg: float, rot_z_deg: float,
                                          propagate_to_next_frames: bool = False):
        """Modify the rotation of a bone in a specific animation frame.

        Frames hold ABSOLUTE rotations, so by default only this frame moves
        (the following frames keep their own poses). With
        propagate_to_next_frames, the same rotation change is also added to
        every following frame of the animation, which shifts the rest of the
        animation along with the edit instead of leaving it behind.
        """
        anim:Animation = self.enemy.animation_data.animations[anim_id]
        if frame_id >= len(anim.frames):
            return
        frame = anim.frames[frame_id]

        old_raw = [int(frame.rotation_vector_data[bone_idx][axis].get_rotate_raw())
                   for axis in range(3)]

        # Update raw rotation
        frame.rotation_vector_data[bone_idx][0].rotate_deg(rot_x_deg)
        frame.rotation_vector_data[bone_idx][1].rotate_deg(rot_y_deg)
        frame.rotation_vector_data[bone_idx][2].rotate_deg(rot_z_deg)

        if propagate_to_next_frames:
            # How much this edit turned each axis, as the shortest equivalent
            # turn (so wrapping around +/-180 does not send the rest of the
            # animation the long way round)
            deltas = [self._wrap_rotation_raw(
                          int(frame.rotation_vector_data[bone_idx][axis].get_rotate_raw()) - old_raw[axis])
                      for axis in range(3)]
            if any(deltas):
                for next_frame_id in range(frame_id + 1, len(anim.frames)):
                    next_frame = anim.frames[next_frame_id]
                    if bone_idx >= len(next_frame.rotation_vector_data):
                        continue
                    for axis in range(3):
                        rotation = next_frame.rotation_vector_data[bone_idx][axis]
                        # Kept wrapped: propagated offsets accumulate, and a
                        # value beyond +/-360 would no longer fit the editor's
                        # rotation spinboxes
                        rotation.rotate_raw(self._wrap_rotation_raw(
                            int(rotation.get_rotate_raw()) + deltas[axis]))
                    self._recompute_frame_matrices(anim, next_frame_id, bone_idx)

        # The file stores each frame as a delta from the previous one, with a
        # per-value bit width and an "axis present" flag. The edit changed the
        # deltas of this frame AND of the next one: refresh the storage types,
        # otherwise the save silently drops the edit (stale absent flag) or
        # truncates it (stale bit width), corrupting every following frame.
        anim._recompute_frame_storage_types()

        # Recompute matrices for this frame, only updating the changed bone and its children
        self._recompute_frame_matrices(anim, frame_id, bone_idx)

    def get_bone_rotation_gizmo(self, anim_id: int, frame_id: int, bone_id: int):
        """Geometry for the viewer's rotation gizmo: (center, axes).

        center = the bone's joint position (its rotation pivot) in model space.
        axes = 3 unit vectors: the model-space axis around which the frame's
        X/Y/Z rotation value turns the bone at its CURRENT pose, sign matching
        +degrees. They are measured by finite differences on the bone's chain
        matrix (nudge one Euler value, rebuild this bone's matrix, extract the
        rotation axis from the relative rotation), which stays correct
        whatever the Euler composition order — including gimbal poses, where
        two rings simply align.
        """
        self._ensure_matrices()
        if not self.enemy.bone_data or not self.enemy.animation_data.nb_animations:
            return None
        anims = self.enemy.animation_data.animations
        if anim_id >= len(anims) or frame_id >= len(anims[anim_id].frames):
            return None
        frame = anims[anim_id].frames[frame_id]
        bones = self.enemy.bone_data.bones
        if bone_id >= len(bones) or bone_id >= len(frame.rotation_vector_data):
            return None
        if len(frame.rotation_vector_data[bone_id]) < 3:
            return None

        bone = bones[bone_id]
        parent_id = bone.parent_id
        parent_size = bones[parent_id].get_size() if parent_id != 0xFFFF else None

        world = frame.bone_matrices[bone_id]
        center = (world.M41, world.M42, world.M43)

        def chain3x3():
            c = frame.bone_chain_matrices[bone_id]
            return np.array([[c.M11, c.M12, c.M13],
                             [c.M21, c.M22, c.M23],
                             [c.M31, c.M32, c.M33]], dtype=np.float64)

        delta_raw = 64  # ~5.6 deg: clean finite difference, well above rounding
        m0 = chain3x3()
        axes = []
        for axis in range(3):
            rot = frame.rotation_vector_data[bone_id][axis]
            saved = int(rot.get_rotate_raw())
            rot.rotate_raw(saved + delta_raw)
            frame.set_bone_matrix(parent_id, parent_size, bone_id)
            m1 = chain3x3()
            rot.rotate_raw(saved)
            frame.set_bone_matrix(parent_id, parent_size, bone_id)

            rel = m1 @ m0.T
            # For a rotation R about unit axis a: R - R^T = 2 sin(angle) [a]x
            v = np.array([rel[2, 1] - rel[1, 2],
                          rel[0, 2] - rel[2, 0],
                          rel[1, 0] - rel[0, 1]])
            norm = np.linalg.norm(v)
            axes.append(tuple(v / norm) if norm > 1e-9 else (1.0, 0.0, 0.0))

        return center, axes

    def revert_animation_cells(self, anim_id: int, cells, reference_frames):
        """Put cells of an animation back to a reference (the timeline's "Revert").

        cells: (row, frame) pairs - row = a bone id, or animdiff.ROW_POSITION for the model position.
        reference_frames: the reference's frames of this animation, as animdiff snapshots, with the
        same frame count (the timeline only offers a revert then).
        A bone gets back its rotation and scale. A frame whose every row is reverted also gets back
        its scale mode bit; a single bone whose reference scale is not neutral turns it on (the other
        bones' scales are neutral in a frame without it, so they do not change).
        """
        anim: Animation = self.enemy.animation_data.animations[anim_id]
        if len(reference_frames) != len(anim.frames):
            raise ValueError("The reference has a different frame count")
        rows_by_frame = {}
        for row, frame_id in cells:
            rows_by_frame.setdefault(frame_id, set()).add(row)
        nb_bones = len(self.enemy.bone_data.bones)
        for frame_id, rows in rows_by_frame.items():
            frame = anim.frames[frame_id]
            ref_position, ref_rotations, ref_scales = reference_frames[frame_id]
            for row in rows:
                if row == ROW_POSITION:
                    for axis in range(3):
                        frame.position[axis].set_pos_raw(ref_position[axis])
                    continue
                if not (0 <= row < len(ref_rotations) and row < len(frame.rotation_vector_data)):
                    continue                            # a bone the reference does not have
                for axis in range(3):
                    frame.rotation_vector_data[row][axis].rotate_raw(ref_rotations[row][axis])
                scale = ref_scales[row] if ref_scales and row < len(ref_scales) else NEUTRAL_SCALE
                for axis in range(3):
                    frame.rotation_vector_data_supp[row].set_scale_raw(axis, scale[axis])
                if tuple(scale) != NEUTRAL_SCALE:
                    frame.mode_bit = 1
            if rows >= set(range(min(nb_bones, len(ref_rotations)))):
                frame.mode_bit = 1 if ref_scales else 0
        # Frames are stored as deltas from the previous one: refresh the storage types, then the
        # matrices of every frame touched
        anim._recompute_frame_storage_types()
        for frame_id in rows_by_frame:
            self._recompute_frame_matrices(anim, frame_id)

    def set_animation_frame_bone_scale(self, anim_id: int, frame_id: int, bone_idx: int,
                                       scale_x: float, scale_y: float, scale_z: float):
        """Set the squash-and-stretch scale of a bone in a specific animation frame (1.0 = neutral)."""
        self._ensure_matrices()
        anim: Animation = self.enemy.animation_data.animations[anim_id]
        if frame_id >= len(anim.frames):
            return
        frame = anim.frames[frame_id]

        if bone_idx >= len(frame.rotation_vector_data_supp):
            from FF8GameData.monsterdata import RotationVectorDataSupp
            frame.rotation_vector_data_supp.extend(
                RotationVectorDataSupp() for _ in range(bone_idx - len(frame.rotation_vector_data_supp) + 1))

        supp = frame.rotation_vector_data_supp[bone_idx]
        supp.set_scale_factor(0, scale_x)
        supp.set_scale_factor(1, scale_y)
        supp.set_scale_factor(2, scale_z)

        # Scale data is only consumed on frames whose mode bit is set
        if not supp.is_neutral():
            frame.mode_bit = 1

        # Scale is hierarchical through the whole subtree: recompute the full frame
        self._recompute_frame_matrices(anim, frame_id, None)

    def set_animation_frame_scale_mode(self, anim_id: int, frame_id: int, enabled: bool):
        """Enable/disable the frame's mode bit (whether its per-bone scale data is applied and stored)."""
        self._ensure_matrices()
        anim: Animation = self.enemy.animation_data.animations[anim_id]
        if frame_id >= len(anim.frames):
            return
        frame = anim.frames[frame_id]
        frame.mode_bit = 1 if enabled else 0
        self._recompute_frame_matrices(anim, frame_id, None)

    # ── Frame / animation authoring ───────────────────────────────────
    def create_animation_from_frame_range(self, src_anim_id: int, start_frame: int,
                                          end_frame: int) -> int:
        """Append a new animation whose frames are a copy of frames [start_frame, end_frame]
        (inclusive) of animation src_anim_id, and return its id.

        The motion is copied as-is (frames hold ABSOLUTE per-bone rotations), so the new
        animation plays exactly the sliced portion of the source. It is added at the END of
        the list (new id = old count), like the splitter does, so every existing id — and the
        sequences naming them — stay valid; no sequence plays the new animation until one is
        pointed at it. Raises ValueError if the id cap (0x7F) is reached or the range is empty.
        """
        self._ensure_matrices()
        anim_section = self.enemy.animation_data
        if src_anim_id >= len(anim_section.animations):
            raise ValueError(f"animation {src_anim_id} does not exist")
        # A bare sequence op code IS the animation id, so ids stop at MAX_ANIMATION_ID (0x7F):
        # the new id is the current count, which must stay <= that cap.
        if anim_section.nb_animations > MAX_ANIMATION_ID:
            raise ValueError(f"the file already has the maximum of {MAX_ANIMATION_ID + 1} animations")
        src = anim_section.animations[src_anim_id]
        low, high = sorted((int(start_frame), int(end_frame)))
        low = max(0, low)
        high = min(len(src.frames) - 1, high)
        if high < low:
            raise ValueError("the frame range is empty")

        new_anim = Animation()
        new_anim.frames = [copy.deepcopy(src.frames[i]) for i in range(low, high + 1)]
        new_anim.original_tail = b""
        # The slice starts a fresh delta chain (first frame decoded from 0): recompute the
        # per-value storage sizes or the save truncates the new deltas (see write_to_writer).
        new_anim._recompute_frame_storage_types()
        anim_section.animations.append(new_anim)
        new_id = anim_section.nb_animations
        anim_section.nb_animations += 1
        return new_id

    def duplicate_animation_frame(self, anim_id: int, frame_id: int) -> int:
        """Insert a copy of frame frame_id right after it in animation anim_id, and return the
        new frame's index. The copy is an identical pose/position, ready to be edited into the
        next keyframe. Raises ValueError past the format's 255-frame limit (count is one byte)."""
        self._ensure_matrices()
        anim: Animation = self.enemy.animation_data.animations[anim_id]
        if frame_id >= len(anim.frames):
            raise ValueError(f"frame {frame_id} does not exist")
        if len(anim.frames) >= MAX_ANIMATION_FRAME:
            raise ValueError(f"the animation already has the maximum of {MAX_ANIMATION_FRAME} frames")
        new_frame = copy.deepcopy(anim.frames[frame_id])
        anim.frames.insert(frame_id + 1, new_frame)
        # Deltas of the inserted frame and the one after it changed: refresh storage types.
        anim._recompute_frame_storage_types()
        return frame_id + 1

    def delete_animation_frame(self, anim_id: int, frame_id: int) -> bool:
        """Remove frame frame_id from animation anim_id, keeping at least one frame. Returns
        True if a frame was removed."""
        self._ensure_matrices()
        anim: Animation = self.enemy.animation_data.animations[anim_id]
        if frame_id >= len(anim.frames) or len(anim.frames) <= 1:
            return False
        del anim.frames[frame_id]
        # The frame now following the gap is delta-encoded from a different predecessor.
        anim._recompute_frame_storage_types()
        return True

    def copy_animation_frames(self, anim_id: int, start_frame: int, end_frame: int) -> list:
        """Return deep copies of frames [start_frame, end_frame] (inclusive) of anim_id, ready to
        be pasted into any animation. Frames hold ABSOLUTE per-bone rotations, so a copied range
        plays identically wherever it is pasted. Returns [] for an empty/invalid range."""
        self._ensure_matrices()
        anim: Animation = self.enemy.animation_data.animations[anim_id]
        low, high = sorted((int(start_frame), int(end_frame)))
        low = max(0, low)
        high = min(len(anim.frames) - 1, high)
        if high < low:
            return []
        return [copy.deepcopy(anim.frames[i]) for i in range(low, high + 1)]

    def paste_animation_frames(self, anim_id: int, at_index: int, frames: list) -> int:
        """Insert copies of `frames` right after frame at_index of anim_id (at the very start if
        at_index < 0), and return how many were inserted. Copies are taken so the same clipboard
        can be pasted repeatedly. Clamped to the format's 255-frame limit; raises ValueError only
        when the animation is already full."""
        self._ensure_matrices()
        anim: Animation = self.enemy.animation_data.animations[anim_id]
        if not frames:
            return 0
        room = MAX_ANIMATION_FRAME - len(anim.frames)
        if room <= 0:
            raise ValueError(f"the animation already has the maximum of {MAX_ANIMATION_FRAME} frames")
        to_insert = [copy.deepcopy(f) for f in frames[:room]]
        pos = max(0, min(len(anim.frames), int(at_index) + 1))
        anim.frames[pos:pos] = to_insert
        # The inserted frames and the one after them are delta-encoded from new predecessors.
        anim._recompute_frame_storage_types()
        return len(to_insert)

    def interpolate_frame_position(self, anim_id: int, axis: int, frame_a: int, frame_b: int,
                                   mode: str = interpolation.LINEAR) -> int:
        """Re-value ONE root-position axis across frames that already exist, and return how many
        frames changed.

        frame_a and frame_b are treated as keyframes: they keep their own value, and every frame
        strictly between them is rewritten to follow `mode` from one to the other. Nothing is
        inserted or deleted - the animation keeps its length and its timing, so no sequence or AI
        that names a frame is disturbed. Only the chosen axis moves; the bone rotations, the scales
        and the other two axes are untouched.

        This is what makes an up-and-down movement practical: put the bottom, the top and the
        bottom again on three frames of Pos Y, then run this on both halves with the sine curve.
        Raises ValueError if a frame is out of range or the two are not at least two frames apart
        (nothing in between to fill).
        """
        anim: Animation = self.enemy.animation_data.animations[anim_id]
        nb_frames = len(anim.frames)
        if not (0 <= frame_a < nb_frames and 0 <= frame_b < nb_frames):
            raise ValueError("frame out of range")
        if not 0 <= axis <= 2:
            raise ValueError("axis must be 0 (X), 1 (Y) or 2 (Z)")
        low, high = sorted((int(frame_a), int(frame_b)))
        if high - low < 2:
            raise ValueError("the two frames must have at least one frame between them")

        def raw_at(frame_id):
            frame = anim.frames[frame_id]
            return frame.position[axis].get_pos_raw() if len(frame.position) > axis else None

        value_a, value_b = raw_at(low), raw_at(high)
        if value_a is None or value_b is None:
            raise ValueError("those frames carry no root position")
        # Same neighbour rule as everywhere else: the frames just outside the pair, so the curves
        # that flow through the keyframes know where the motion comes from and where it goes.
        before = raw_at(low - 1) if low > 0 else None
        after = raw_at(high + 1) if high + 1 < nb_frames else None

        for frame_id in range(low + 1, high):
            step = (frame_id - low) / (high - low)
            raw_value = interpolation.interpolate_value(before, value_a, value_b, after, step, mode)
            anim.frames[frame_id].position[axis].set_pos_raw(round(raw_value))

        # Positions are delta-encoded with a per-value bit width: refresh them or the save
        # truncates the new deltas (see AnimationFrame.write_to_writer).
        anim._recompute_frame_storage_types()
        return high - low - 1

    def interpolate_between_frames(self, anim_id: int, frame_a: int, frame_b: int,
                                   nb_insert: int, mode: str = interpolation.LINEAR) -> int:
        """Insert nb_insert new frames interpolating from frame_a's pose to frame_b's pose, placed
        right after frame_a, and return how many were inserted. Rotations always take the shortest
        way round; `mode` picks the curve the values follow (FF8GameData/dat/interpolation.py), the
        same set of curves the FPS converter offers. Raises ValueError on a bad range or if it
        would exceed the 255-frame limit."""
        self._ensure_matrices()
        anim: Animation = self.enemy.animation_data.animations[anim_id]
        n = len(anim.frames)
        if not (0 <= frame_a < n and 0 <= frame_b < n):
            raise ValueError("frame out of range")
        if nb_insert <= 0:
            return 0
        if n + nb_insert > MAX_ANIMATION_FRAME:
            raise ValueError(f"that would exceed the maximum of {MAX_ANIMATION_FRAME} frames")
        bones = self.enemy.bone_data.bones
        frame_from = anim.frames[frame_a]
        frame_to = anim.frames[frame_b]
        # The frames just outside the chosen pair, so a curve that flows through the keyframes has
        # the motion's approach and follow-through to work from (None at the ends of the animation)
        before = anim.frames[frame_a - 1] if frame_a > 0 else None
        after = anim.frames[frame_b + 1] if frame_b + 1 < n else None
        new_frames = [Animation._create_frame_between(frame_from, frame_to, k / (nb_insert + 1),
                                                      bones, mode=mode, frame_before=before,
                                                      frame_after=after)
                      for k in range(1, nb_insert + 1)]
        pos = frame_a + 1
        anim.frames[pos:pos] = new_frames
        anim._recompute_frame_storage_types()
        return len(new_frames)

    def delete_animation(self, anim_id: int) -> bool:
        """Remove animation anim_id entirely, keeping at least one animation. Returns True if a
        removal happened.

        WARNING: animations are identified by their position, so deleting one shifts every LATER
        animation's id down by one. A bare sequence op code IS the animation id, so any sequence or
        AI that names a higher id will then play a different animation - deleting is only
        side-effect-free for the LAST animation. Callers warn the user before calling this.
        """
        self._ensure_matrices()
        anim_section = self.enemy.animation_data
        if anim_id < 0 or anim_id >= len(anim_section.animations):
            return False
        if anim_section.nb_animations <= 1:          # never drop the last one
            return False
        del anim_section.animations[anim_id]
        anim_section.nb_animations -= 1              # stays == len(animations), like create/dup
        return True

    def _recompute_all_animation_matrices(self):
        """Rebuild bone matrices for every frame of every animation (every block)."""
        for anim in [a for section in self._animation_sections() for a in section.animations]:
            for frame_id in range(anim.get_nb_frame()):
                self._recompute_frame_matrices(anim, frame_id, None)

    def _recompute_frame_matrices(self, anim, frame_id, changed_bone_idx=None):
        """
        Recompute bone matrices for a single frame.
        If changed_bone_idx is provided, only recompute that bone and its children.
        """
        # Every incremental recompute reads sibling/parent matrices, so the frame must be built
        # first. This is the single choke-point all rotation/length/scale edits go through, so
        # ensuring here covers them all even if the file's matrices were freed. No-op once built.
        self._ensure_matrices()
        frame = anim.frames[frame_id]
        bones = self.enemy.bone_data.bones
        nb_bones = len(bones)

        # Determine which bones need recomputation
        if changed_bone_idx is not None:
            # The whole subtree, not just direct children: grandchildren
            # chain from their parent's matrices too. FF8 skeletons store
            # children after their parent, so one forward pass collects it.
            in_subtree = {changed_bone_idx}
            for i in range(changed_bone_idx + 1, nb_bones):
                if bones[i].parent_id in in_subtree:
                    in_subtree.add(i)
            bones_to_update = sorted(in_subtree)
        else:
            # Update all bones
            bones_to_update = list(range(nb_bones))

        # Sort by index to ensure parents are processed before children
        bones_to_update.sort()

        for bone_id in bones_to_update:
            parent_id = bones[bone_id].parent_id
            if parent_id != 0xFFFF:
                parent_length = bones[parent_id].get_size()
            else:
                parent_length=0
            frame.set_bone_matrix(parent_id, parent_length, bone_id)


    def dat_to_xlsx(self, file_list, analyse_ai=False, callback_func=None):
        for monster_file in file_list:
            file_name = os.path.basename(monster_file)
            # Every monster file given gets its sheet - c0m000, c0m127 and c0m144+ included (a mod
            # puts new monsters there). Only a file that can't be read as a monster is skipped.
            monster = MonsterAnalyser(self.game_data)
            try:
                monster.load_file_data(monster_file, self.game_data)
                monster.analyse_loaded_data(self.game_data, self.decompiler)
            except GarbageFileError:
                print(f"{file_name}: not a monster file, skipped")
                continue
            if callback_func:
                callback_func(monster)
            self.add_monster_to_xlsx(monster, file_name, analyse_ai)
        self.finish_xlsx_file()

    def add_monster_to_xlsx(self, monster: MonsterAnalyser, file_name: str, analyse_ai=False):
        """Write one already-loaded monster as a sheet of the xlsx opened by create_xlsx_file
        (file_name is the .dat name the sheet refers to). Call finish_xlsx_file once at the end."""
        self._dat_xlsx_manager.export_to_xlsx(monster, file_name, self.game_data, analyse_ai)

    def finish_xlsx_file(self):
        self._dat_xlsx_manager.create_ref_data(self.game_data)
        self._dat_xlsx_manager.close_file()

    def get_xlsx_monster_id_list(self) -> list:
        """Monster ids that have a sheet in the xlsx opened by load_xlsx_file."""
        return [int(re.search(r'\d+', sheet.title).group()) for sheet in self._xlsx_to_dat_manager.workbook
                if sheet.title != xlsxmanager.REF_DATA_SHEET_TITLE]

    def xlsx_to_dat(self, file_list, monster_id_list:Tuple[int]):
        for sheet in self._xlsx_to_dat_manager.workbook:
            if sheet.title != xlsxmanager.REF_DATA_SHEET_TITLE:
                monster_index = int(re.search(r'\d+', sheet.title).group())
                if monster_index not in monster_id_list:  # Only doing the monster asked
                    continue
                else:
                    current_dat_file = [text for text in file_list if int(pathlib.Path(text).name.replace('c0m','').replace('.dat', '')) == monster_index]
                    if current_dat_file:
                        current_dat_file = current_dat_file[0]
                    else:
                        print(f"Monster dat file not found for index: {monster_index}")
                        continue
                enemy = self._xlsx_to_dat_manager.import_from_xlsx(sheet, self.game_data, pathlib.Path(current_dat_file).resolve().parent, self.decompiler)
                if enemy:
                    enemy.write_data_to_file(self.game_data, current_dat_file)

    def set_enemy_info_from_xlsx(self, enemy: MonsterAnalyser = None):
        """Set the stats and battle texts of `enemy` (default: the active enemy) from its sheet in
        the xlsx opened by load_xlsx_file. Does nothing if the xlsx has no sheet for it."""
        if enemy is None:
            enemy = self.enemy
        for sheet in self._xlsx_to_dat_manager.workbook:
            if sheet.title != xlsxmanager.REF_DATA_SHEET_TITLE:
                monster_index = int(re.search(r'\d+', sheet.title).group())
                if monster_index != enemy.id:  # Only doing the monster asked
                    continue
                else:
                    enemy.info_stat_data = self._xlsx_to_dat_manager.get_stat_info(sheet, self.game_data)
                    enemy.battle_script_data['battle_text'] = self._xlsx_to_dat_manager.get_battle_text(sheet, self.game_data)

    def get_monster_data_from_xlsx(self, load_all_data=False, load_only_first=False, load_monster_id=-1) -> dict:
        monster_list = {}
        for sheet in self._xlsx_to_dat_manager.workbook:
            if sheet.title != xlsxmanager.REF_DATA_SHEET_TITLE:

                original_file_name = self._xlsx_to_dat_manager.read_original_file(sheet)
                monster_id = int(re.search(r'\d{3}', original_file_name).group())
                if load_monster_id != -1 and load_monster_id != monster_id:
                    continue
                current_monster = MonsterAnalyser(self.game_data)
                self._xlsx_to_dat_manager.read_monster_name(self.game_data, sheet, current_monster)
                self._xlsx_to_dat_manager.read_stat(self.game_data, sheet, current_monster)
                self._xlsx_to_dat_manager.read_def(self.game_data, sheet, current_monster)
                if load_all_data:
                    self._xlsx_to_dat_manager.read_item(self.game_data, sheet, current_monster)
                    self._xlsx_to_dat_manager.read_misc(self.game_data, sheet, current_monster)
                    self._xlsx_to_dat_manager.read_ability(self.game_data, sheet, current_monster)
                    self._xlsx_to_dat_manager.read_text(self.game_data, sheet, current_monster)
                    self._xlsx_to_dat_manager.read_card(self.game_data, sheet, current_monster)
                    self._xlsx_to_dat_manager.read_devour(self.game_data, sheet, current_monster)
                    self._xlsx_to_dat_manager.read_byte_flag(self.game_data, sheet, current_monster)
                    self._xlsx_to_dat_manager.read_renzokuken(self.game_data, sheet, current_monster)
                monster_list[original_file_name] =  current_monster
                if load_only_first:
                    break
        self._xlsx_to_dat_manager.close_file()
        return monster_list


class _EntranceManagerView(IfritManager):
    """An IfritManager sharing ANOTHER manager's whole state (its very attribute dict) whose
    `enemy` is that manager's file seen through its entrance block (EntranceAnimationView).
    Every IfritManager method works unchanged on the entrance animation."""
    __slots__ = ('_enemy_view',)

    def __init__(self, manager):   # noqa - shares the manager's state instead of building one
        self.__dict__ = manager.__dict__
        self._enemy_view = None

    @property
    def enemy(self):
        monster = self.__dict__.get('enemy')
        if self._enemy_view is None or self._enemy_view.monster is not monster:
            self._enemy_view = EntranceAnimationView(monster)
        return self._enemy_view

    @enemy.setter
    def enemy(self, value):
        self.__dict__['enemy'] = getattr(value, 'monster', value)
