"""Every block of game data that can hold textures, decompressed."""
import struct

import lz

AFS = ['XPLTEX', 'WGAME', 'WMENU', 'ODEMO', 'VSDEMO', 'MGDATA', 'SDEMO', 'MGEDMDL', 'UGMEDMDL']
STORY = 'UDCSDM.AFS'                          # not an AFS: LZ streams back to back


class Block:
    def __init__(self, archive, key, offset, slot, length, packed, plain):
        self.archive, self.key = archive, key         # key: entry number or file offset
        self.offset, self.slot, self.length = offset, slot, length
        self.packed, self.plain = packed, plain


def _story(track, offsets):
    """Streams at the given file offsets (pj_extract names its files after them)."""
    lba, size = track.files[STORY]
    view = memoryview(track.read(lba, 0, size))
    offsets = sorted(offsets)
    for off, nxt in zip(offsets, offsets[1:] + [size]):
        used = []
        plain = lz.decompress(view[off:off + 0x120000], 1 << 21, used)
        if plain and used:
            slot = min(nxt - off, (used[0] + 0x7FF) // 0x800 * 0x800)
            yield Block(STORY, off, off, slot, used[0], True, plain)


def blocks(track, archive, offsets=()):
    if archive == STORY:
        yield from _story(track, offsets)
        return
    lba, size = track.files[archive]
    data = track.read(lba, 0, size)
    count = struct.unpack_from('<I', data, 4)[0]
    table = [struct.unpack_from('<II', data, 8 + 8 * i) for i in range(count)]
    for i, (off, length) in enumerate(table):
        end = table[i + 1][0] if i + 1 < count else size
        raw = data[off:off + length]
        plain = lz.decompress(raw)
        packed = plain is not None and len(plain) > len(raw)
        yield Block(archive, i, off, end - off, length, packed, plain if packed else raw)
