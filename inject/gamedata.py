"""Characters, textures and models read straight from a GDI (no extractor needed)."""
import functools
import struct
import threading

import numpy as np
import xxhash
from PIL import Image

import lz
import tex
from disc import Track

CODES = {v: k for k, v in tex.FORMATS.items()}
NAMES = ('batsu hinata kyosuke shoma natsu roberto roy tiffany boman edge akira gan hideo kyoko kurow hyo '
         'p-akira iincyo daigo hayato ran nagare zaki momo yurika b-batsu d-hyo w-daigo vatsu edit_taiyo-m '
         'edit_taiyo-f edit_gorin-m edit_gorin-f edit_paci-m edit_paci-f edit_gedo edit_seijun edit_jus-m '
         'edit_jus-f hinata2 shoma2 boman2').split()
COLOURS = (2, 3, 4, 5, 6, 7)                 # XPLTEX slots per character, of 8
OVERRIDE = {0: 16, 4: 17, 7: 18}             # joints without a mesh, as in pj_extract


class Disc:
    def __init__(self, folder):
        self.folder = folder
        self.track = Track(folder + '/track03.bin')
        self.lock = threading.Lock()
        self._tables = {}

    def read(self, name, off=0, length=None):
        lba, size = self.track.files[name]
        with self.lock:
            return self.track.read(lba, off, size - off if length is None else length)

    def entry(self, archive, number):
        """Stored bytes of one AFS entry."""
        if archive not in self._tables:
            head = self.read(archive, 0, 8)
            count = struct.unpack_from('<I', head, 4)[0]
            table = self.read(archive, 8, 8 * count)
            self._tables[archive] = [struct.unpack_from('<II', table, 8 * i) for i in range(count)]
        return self.read(archive, *self._tables[archive][number])


class Game:
    """The base disc (what gets patched) and the untouched Japanese one."""

    def __init__(self, base, original=None):
        self.base = Disc(base)
        self.original = Disc(original) if original else self.base
        self.plain = functools.lru_cache(maxsize=48)(self._plain)
        self.model = functools.lru_cache(maxsize=8)(self._model)

    def _plain(self, disc, archive, number):
        clean = self.original.entry(archive, number)
        unpacked = lz.decompress(clean)
        if unpacked is None or len(unpacked) <= len(clean):
            return disc.entry(archive, number)        # stored as is
        return unpacked if disc is self.original else lz.decompress(disc.entry(archive, number), zeros=True)

    def _model(self, char):
        """(texture table, [(bone, offset, mesh start)], block) of character 0..41."""
        data = self.plain(self.original, 'UPLMDL.AFS', char)
        u32 = lambda o: struct.unpack_from('<I', data, o)[0]
        pointers = []
        while 0 < u32(4 + 4 * len(pointers)) < len(data) - 0x38 and u32(4 + 4 * len(pointers)) % 4 == 0:
            pointers.append(u32(4 + 4 * len(pointers)))
        table, o = [], u32(0)
        while o + 16 <= len(data):
            width, height, fmt, kind, _, offset = struct.unpack_from('<HHBBHI', data, o)
            if not width:
                break
            table.append((width, tex.FORMATS[fmt], kind == 3, offset))
            o += 16
        bones = {i: (u32(p + 4), struct.unpack_from('<3f', data, p + 8), u32(p + 0x34)) for i, p in enumerate(pointers)}
        index = {p: i for i, p in enumerate(pointers)}
        override = {c: p for c, p in OVERRIDE.items() if c in bones and p in bones}

        @functools.lru_cache(maxsize=None)
        def world(i):
            parent = override.get(i, index.get(bones[i][2]))
            t = bones[i][1]
            return t if parent is None else tuple(a + b for a, b in zip(world(parent), t))

        parts = [(i, world(i), bones[i][0]) for i in bones if bones[i][0]]
        return table, parts, data

    def texture_bytes(self, disc, char, colour, number):
        side, fmt, vq, offset = self.model(char)[0][number]
        size = 2048 + side * side // 4 if vq else side * side * 2
        data = self.plain(disc, 'XPLTEX.AFS', char * 8 + colour)[offset:offset + size]
        return data, side, fmt, vq

    def meshes(self, char):
        """[{'bone': n, 'groups': [{'tex': id, 'v': [x y z nx ny nz u v ...]}]}]"""
        _, parts, data = self.model(char)
        found = []
        for bone, at, start in parts:
            groups = []
            for tid, triangles in parse_mesh(data, start):
                flat = []
                for v in triangles:
                    flat += [round(v[0] + at[0], 3), round(v[1] + at[1], 3), round(v[2] + at[2], 3),
                             round(v[3], 3), round(v[4], 3), round(v[5], 3), round(v[6], 4), round(v[7], 4)]
                if flat:
                    groups.append({'tex': tid, 'v': flat})
            if groups:
                found.append({'bone': bone, 'groups': groups})
        return found


def parse_mesh(data, start=0):
    """NaomiLib model: yield (texture id, [(x, y, z, nx, ny, nz, u, v), ...] triangles)."""
    u32 = lambda o: struct.unpack_from('<I', data, o)[0]
    o = start + 0x18
    while o + 80 <= len(data) and u32(o):
        number = struct.unpack_from('<i', data, o + 32)[0]
        p = o + 80
        end = p + u32(o + 76)
        triangles = []
        while p < end:
            flag, count = struct.unpack_from('<II', data, p)
            p += 8
            single = flag & 8                  # separate triangles instead of a strip
            verts = []
            for _ in range(count * 3 if single else count):
                if u32(p) >> 20 == 0x5ff:      # back reference to an earlier vertex
                    at = p + 8 + struct.unpack_from('<i', data, p + 4)[0]
                    p += 8
                else:
                    at = p
                    p += 32
                verts.append(struct.unpack_from('<8f', data, at))
            step = 3 if single else 1
            for i in range(0, len(verts) - 2, step):
                triangles += verts[i:i + 3]
        yield number, triangles
        o = end


def texture_hash(data, fmt, vq):
    """The number Flycast, the texture packs and pj_inject know a texture by."""
    return '%08x' % (xxhash.xxh32_intdigest(data, 7) ^ (vq << 30 | CODES[fmt] << 27))


def picture(data, side, fmt, vq):
    """RGBA image in texture-pack orientation."""
    return Image.fromarray(np.ascontiguousarray(tex.decode(data, side, fmt, vq)[::-1]))
