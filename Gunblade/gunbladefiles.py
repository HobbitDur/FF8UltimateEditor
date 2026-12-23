"""The game files Gunblade uses, found by name in one folder (extracted game files): nobody has to know which
of the ten files shows what, nor open them one by one."""
import os
import re

MAX_FILES = 200000          # a whole disk picked by mistake: stop looking there
MAX_DEPTH = 8
MONSTER_FILE = re.compile(r"^c0m\d{3}\.dat$", re.IGNORECASE)
EFFECT_TEXTURE = re.compile(r"^mag\d{3}.*\.tim$", re.IGNORECASE)
SKIPPED_FOLDERS = {".git", ".venv", "node_modules", "__pycache__"}


def find_game_files(folder, names, max_files=MAX_FILES):
    """({lower-case name: path} of `names` found under `folder`, [monster paths], the folder holding the most
    effect textures or ""). The file nearest to `folder` wins; the FF8 exe is any FF8_XX.exe."""
    wanted = {name.lower() for name in names}
    found, monsters, textures = {}, {}, {}
    seen = 0
    root_depth = os.path.abspath(folder).count(os.sep)
    for current, folders, files in os.walk(folder):
        depth = os.path.abspath(current).count(os.sep) - root_depth
        folders[:] = sorted(name for name in folders if name.lower() not in SKIPPED_FOLDERS) if depth < MAX_DEPTH else []
        for name in files:
            lower = name.lower()
            path = os.path.join(current, name)
            if lower in wanted:
                _nearest(found, lower, path, depth)
            if MONSTER_FILE.match(name):
                _nearest(monsters, lower, path, depth)
            elif EFFECT_TEXTURE.match(name):
                textures[current] = textures.get(current, 0) + 1
        seen += len(files)
        if seen > max_files:
            break
    return ({name: path for name, (_depth, path) in found.items()},
            [path for _name, (_depth, path) in sorted(monsters.items())],
            max(textures, key=textures.get) if textures else "")


def _nearest(found, name, path, depth):
    if name not in found or depth < found[name][0]:
        found[name] = (depth, path)
