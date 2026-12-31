"""Minimal VCDIFF (RFC 3284) patch writer for two files of equal size.

The patches apply with xdelta3 or any VCDIFF tool. Unchanged stretches are
copied from the source, changed ones are stored as they are.
"""
import numpy as np

WINDOW = 1 << 23


def number(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | n & 0x7F)
        n >>= 7
    return bytes(reversed(out))


def window(old, new, position):
    a, b = np.frombuffer(old, np.uint8), np.frombuffer(new, np.uint8)
    differs = np.flatnonzero(a != b)
    spans = []                                     # changed [start, end), close ones merged
    if len(differs):
        cut = np.flatnonzero(np.diff(differs) > 16)
        starts = np.r_[differs[0], differs[cut + 1]]
        ends = np.r_[differs[cut], differs[-1]] + 1
        spans = list(zip(starts.tolist(), ends.tolist()))
    data, inst, addr, at = bytearray(), bytearray(), bytearray(), 0
    for start, end in spans + [(len(new), len(new))]:
        if start > at:                             # COPY, size follows, VCD_SELF address
            inst += bytes([19]) + number(start - at)
            addr += number(at)
        if end > start:                            # ADD, size follows
            inst += bytes([1]) + number(end - start)
            data += new[start:end]
        at = end
    body = (number(len(new)) + b'\0' + number(len(data)) + number(len(inst)) + number(len(addr))
            + bytes(data) + bytes(inst) + bytes(addr))
    return b'\x01' + number(len(old)) + number(position) + number(len(body)) + body


def write(source, target, patch, progress=lambda done: None):
    """Write `patch`, which turns the file `source` into the file `target`."""
    with open(source, 'rb') as a, open(target, 'rb') as b, open(patch, 'wb') as out:
        out.write(b'\xd6\xc3\xc4\x00\x00')
        position = 0
        while True:
            old, new = a.read(WINDOW), b.read(WINDOW)
            if len(old) != len(new):
                raise ValueError('both files must have the same size')
            if not new:
                break
            out.write(window(old, new, position))
            position += len(new)
            progress(position)
