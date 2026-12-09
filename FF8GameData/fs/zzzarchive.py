"""FF8 Remastered's .zzz archives (main.zzz, other.zzz).

Layout, little-endian:
    u32 file count
    per file: u32 name length, the name (path with backslashes, no terminator), u64 offset, u32 size
    then the files themselves, stored as they are (no compression) at their offset

The game's archives (battle.fs/.fi/.fl, field.fs, ...) are files inside them, one set per language
(data/lang-en/battle.fs), so after extracting they open like the 2013 version's.
"""
import os
import struct
from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import Callable, List, Optional

_COPY_CHUNK = 4 * 1024 * 1024


@dataclass(frozen=True)
class ZzzEntry:
    name: str  # as stored: data\lang-en\battle.fs
    offset: int
    size: int

    def relative_path(self) -> str:
        """The entry's path under an output folder; refuses names that would leave it."""
        parts = PureWindowsPath(self.name.replace("/", "\\")).parts
        if not parts or PureWindowsPath(self.name).anchor or any(part in ("", ".", "..") for part in parts):
            raise ValueError(f"unsafe file name in the archive: {self.name!r}")
        return os.path.join(*parts)


def read_entries(zzz_path: str) -> List[ZzzEntry]:
    """The archive's file table, checked against the archive's size."""
    archive_size = os.path.getsize(zzz_path)
    entries = []
    with open(zzz_path, "rb") as archive:
        header = archive.read(4)
        if len(header) < 4:
            raise ValueError("not a .zzz archive: the file is too small")
        count = struct.unpack("<I", header)[0]
        for index in range(count):
            raw = archive.read(4)
            if len(raw) < 4:
                raise ValueError(f"not a .zzz archive: the file table ends at entry {index} of {count}")
            name_length = struct.unpack("<I", raw)[0]
            if name_length == 0 or name_length > 1024:
                raise ValueError(f"not a .zzz archive: entry {index} has a name of {name_length} bytes")
            name = archive.read(name_length)
            raw = archive.read(12)
            if len(name) < name_length or len(raw) < 12:
                raise ValueError(f"not a .zzz archive: the file table ends at entry {index} of {count}")
            offset, size = struct.unpack("<QI", raw)
            if offset + size > archive_size:
                raise ValueError(f"not a .zzz archive: entry {index} goes past the end of the file")
            entries.append(ZzzEntry(name.decode("latin1"), offset, size))
    return entries


def extract(zzz_path: str, dest_folder: str, progress: Optional[Callable[[int, int], None]] = None) -> int:
    """Writes every file of the archive under dest_folder, keeping its path; returns how many.
    progress(bytes written, bytes in all) is called as it goes."""
    entries = read_entries(zzz_path)
    targets = [os.path.join(dest_folder, entry.relative_path()) for entry in entries]
    total = sum(entry.size for entry in entries)
    written = 0
    if progress:
        progress(written, total)
    with open(zzz_path, "rb") as archive:
        for entry, target in zip(entries, targets):
            os.makedirs(os.path.dirname(target) or dest_folder, exist_ok=True)
            archive.seek(entry.offset)
            left = entry.size
            with open(target, "wb") as out:
                while left:
                    chunk = archive.read(min(left, _COPY_CHUNK))
                    if not chunk:
                        raise ValueError(f"{entry.name}: the archive ends before the file does")
                    out.write(chunk)
                    left -= len(chunk)
                    written += len(chunk)
                    if progress:
                        progress(written, total)
    return len(entries)


def write(zzz_path: str, source_folder: str, names: List[str]) -> None:
    """Builds a .zzz from files of source_folder; names are the archive paths (data\\lang-en\\battle.fs),
    in the order they are stored."""
    encoded = [name.replace("/", "\\").encode("latin1") for name in names]
    sizes = [os.path.getsize(os.path.join(source_folder, ZzzEntry(name, 0, 0).relative_path())) for name in names]
    offset = 4 + sum(4 + len(name) + 12 for name in encoded)
    with open(zzz_path, "wb") as archive:
        archive.write(struct.pack("<I", len(names)))
        for name, size in zip(encoded, sizes):
            archive.write(struct.pack("<I", len(name)) + name + struct.pack("<QI", offset, size))
            offset += size
        for name in names:
            with open(os.path.join(source_folder, ZzzEntry(name, 0, 0).relative_path()), "rb") as source:
                while chunk := source.read(_COPY_CHUNK):
                    archive.write(chunk)
