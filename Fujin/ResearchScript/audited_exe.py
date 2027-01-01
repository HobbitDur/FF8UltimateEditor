"""The executable Fujin's addresses were checked on: English 2013 Steam FF8_EN.exe.

Junction VIII patches the installed exe (4 GB flag in the header, signature erased, last sections
padded) without touching its code nor its data. Such an exe is as good as the original here, so it
is recognised by the content of its sections and not by the whole file.
"""
import hashlib
import struct

AUDITED_SHA256 = "064d466b5fe2ba901fd44abf19f37c0fd6a2db40aabd95c9e5959195b6589570"
AUDITED_CONTENT_SHA256 = "3b6d97ee7d9e40f5883c2518b26740f61763456989053d49d08b9c7beabfe1f9"


def content_sha256(data):
    """Fingerprint of the sections: where each one goes, and their bytes."""
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    count, optional = struct.unpack_from("<H", data, pe + 6)[0], struct.unpack_from("<H", data, pe + 20)[0]
    digest = hashlib.sha256()
    sections = []
    for index in range(count):
        header = pe + 24 + optional + 40 * index
        virtual_size, address, _raw_size, raw_offset = struct.unpack_from("<4I", data, header + 8)
        digest.update(data[header:header + 8] + struct.pack("<3I", virtual_size, address, raw_offset))
        sections.append((raw_offset, virtual_size))
    digest.update(data[min(sections)[0]:sum(max(sections))])
    return digest.hexdigest()


def exe_sha256(data):
    """SHA-256 of an exe; the original's for the original patched by Junction VIII."""
    sha256 = hashlib.sha256(data).hexdigest()
    if sha256 != AUDITED_SHA256 and content_sha256(data) == AUDITED_CONTENT_SHA256:
        return AUDITED_SHA256
    return sha256
