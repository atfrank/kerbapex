"""Which sound tracks of a recording a video player can see.

A recording has four: everything, game, microphone, engineer. Players are free to choose, and Windows' own Media Player takes the last one:
then you hear the engineer and no car. So only the first is left visible. The others stay in the file; in its table of contents their
entry is marked as unused space (four bytes each), which can be undone. Nothing is copied or encoded again.
"""
from __future__ import annotations

import os
import struct
from pathlib import Path
from typing import BinaryIO, Iterator


def _boxes(f: BinaryIO, at: int, end: int) -> Iterator[tuple]:
    """(kind, where it begins, where its content begins, where it ends) of each box in this part of the file."""
    while at + 8 <= end:
        f.seek(at)
        size, kind = struct.unpack(">I4s", f.read(8))
        head = 8
        if size == 1:
            size, head = struct.unpack(">Q", f.read(8))[0], 16
        elif size == 0:
            size = end - at
        if size < head or at + size > end:
            raise ValueError("not a complete MP4 file")
        yield kind, at, at + head, at + size
        at += size


def _is_sound(f: BinaryIO, start: int, end: int) -> bool:
    for kind, _, a, b in _boxes(f, start, end):
        if kind == b"mdia":
            for k, _, c, _ in _boxes(f, a, b):
                if k == b"hdlr":
                    f.seek(c + 8)
                    return f.read(4) == b"soun"
    return False


def _entries(f: BinaryIO, size: int) -> list:
    """(where, visible) of every sound track. Empty for a recording that was cut short: that one has no final table of contents."""
    found = []
    for kind, _, a, b in _boxes(f, 0, size):
        if kind != b"moov":
            continue
        inside = list(_boxes(f, a, b))
        if any(k == b"mvex" for k, *_ in inside):
            return []
        for k, at, c, d in inside:
            if k in (b"trak", b"free") and d - c > 8:
                f.seek(c + 4)
                if f.read(4) == b"tkhd" and _is_sound(f, c, d):
                    found.append((at, k == b"trak"))
    return found


def visible(path: str) -> int:
    with open(path, "rb") as f:
        return sum(on for _, on in _entries(f, os.path.getsize(path)))


def show(path: str, every: bool) -> int:
    """Leave only the first sound track visible, or show all of them again. Returns how many entries were changed; the file keeps its date."""
    st = Path(path).stat()
    with open(path, "rb") as f:
        change = [(at, every) for i, (at, on) in enumerate(_entries(f, st.st_size)) if i and on != every]
    if change:
        with open(path, "r+b") as f:
            for at, on in change:
                f.seek(at + 4)
                f.write(b"trak" if on else b"free")
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    return len(change)
