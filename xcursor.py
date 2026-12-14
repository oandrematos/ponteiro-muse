#!/usr/bin/env python3
"""
Xcursor parser & system cursor theme discovery for Linux.
Scans /usr/share/icons, ~/.icons, and ~/.local/share/icons for themes with cursors/.
"""

import struct
from pathlib import Path

import cairo

XCURSOR_MAGIC = b"Xcur"
XCURSOR_IMAGE_TYPE = 0xFFFD0002

ICON_SEARCH_DIRS = [
    Path.home() / ".local" / "share" / "icons",
    Path.home() / ".icons",
    Path("/usr/share/icons"),
]


def list_cursor_themes() -> list[tuple[str, Path]]:
    """Return sorted list of (theme_name, cursor_file_path) for installed Xcursor themes."""
    found: dict[str, Path] = {}
    for base in ICON_SEARCH_DIRS:
        if not base.is_dir():
            continue
        try:
            for entry in base.iterdir():
                if not entry.is_dir():
                    continue
                cdir = entry / "cursors"
                if not cdir.is_dir():
                    continue
                for candidate in ("left_ptr", "default", "arrow"):
                    cfile = cdir / candidate
                    if cfile.exists():
                        if entry.name not in found:
                            found[entry.name] = cfile.resolve()
                        break
        except OSError:
            continue
    return sorted(found.items(), key=lambda kv: kv[0].lower())


def load_xcursor_image(path: Path) -> tuple[cairo.ImageSurface, int, int, int, int] | None:
    """
    Parse an Xcursor file and return (cairo.ImageSurface, width, height, xhot, yhot)
    for the largest available cursor size.
    """
    try:
        data = path.read_bytes()
    except OSError:
        return None

    if len(data) < 16 or data[:4] != XCURSOR_MAGIC:
        return None

    header_size, _version, ntoc = struct.unpack_from("<III", data, 4)
    toc_offset = header_size
    best_offset = None
    best_size = -1

    for i in range(ntoc):
        off = toc_offset + i * 12
        if off + 12 > len(data):
            break
        ctype, subtype, pos = struct.unpack_from("<III", data, off)
        if ctype == XCURSOR_IMAGE_TYPE and subtype > best_size:
            best_size = subtype
            best_offset = pos

    if best_offset is None or best_offset + 36 > len(data):
        return None

    chunk_hdr, _ctype, _subtype, _cver, w, h, xhot, yhot, _delay = struct.unpack_from("<IIIIIIIII", data, best_offset)
    px_offset = best_offset + chunk_hdr
    px_bytes = w * h * 4
    if w <= 0 or h <= 0 or px_offset + px_bytes > len(data):
        return None

    buf = bytearray(data[px_offset : px_offset + px_bytes])
    surf = cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, w, h, w * 4)
    return surf, w, h, xhot, yhot
