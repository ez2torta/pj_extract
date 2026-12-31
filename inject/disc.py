"""Minimal GDI data-track access: ISO9660 lookup and MODE1/2352 patching."""
import struct

BASE_LBA = 45000

_F = [0] * 256
_B = [0] * 256
_EDC = [0] * 256
for _i in range(256):
    _j = (_i << 1) ^ (0x11D if _i & 0x80 else 0)
    _F[_i] = _j & 0xFF
    _B[_i ^ _j] = _i
    _e = _i
    for _ in range(8):
        _e = (_e >> 1) ^ (0xD8018001 if _e & 1 else 0)
    _EDC[_i] = _e


def _ecc(sector, major, minor, mult, inc, dest):
    size = major * minor
    for m in range(major):
        idx = (m >> 1) * mult + (m & 1)
        a = b = 0
        for _ in range(minor):
            v = sector[12 + idx]
            idx += inc
            if idx >= size:
                idx -= size
            a = _F[a ^ v]
            b ^= v
        a = _B[_F[a] ^ b]
        sector[dest + m] = a
        sector[dest + major + m] = a ^ b


def fix_sector(sector):
    """Recompute EDC and P/Q parity of a MODE1 raw sector (bytearray, 2352)."""
    edc = 0
    for v in sector[:2064]:
        edc = (edc >> 8) ^ _EDC[(edc ^ v) & 0xFF]
    sector[2064:2068] = struct.pack('<I', edc)
    sector[2068:2076] = bytes(8)
    _ecc(sector, 86, 24, 2, 86, 2076)
    _ecc(sector, 52, 43, 86, 88, 2248)


class Track:
    def __init__(self, path, write=False):
        self.f = open(path, 'r+b' if write else 'rb')
        self.files = {}
        pvd = self.sector(BASE_LBA + 16)
        if pvd[1:6] != b'CD001':
            raise SystemExit('track03 is not a MODE1/2352 ISO9660 data track')
        self._walk(struct.unpack_from('<I', pvd, 158)[0], struct.unpack_from('<I', pvd, 166)[0])

    def sector(self, lba):
        self.f.seek((lba - BASE_LBA) * 2352 + 16)
        return self.f.read(2048)

    def _walk(self, lba, size):
        data = self.read(lba, 0, size)
        p = 0
        while p < size:
            n = data[p]
            if not n:
                p = (p // 2048 + 1) * 2048
                continue
            r = data[p:p + n]
            p += n
            name = r[33:33 + r[32]].decode('ascii', 'replace').split(';')[0]
            if not r[25] & 2:                 # root files are all we need
                self.files[name] = (struct.unpack_from('<I', r, 2)[0], struct.unpack_from('<I', r, 10)[0])

    def read(self, lba, offset, length):
        first, last = offset // 2048, (offset + length + 2047) // 2048
        buf = b''.join(self.sector(lba + i) for i in range(first, last))
        return buf[offset % 2048:offset % 2048 + length]

    def write(self, lba, offset, data):
        pos = 0
        while pos < len(data):
            s, o = divmod(offset + pos, 2048)
            n = min(2048 - o, len(data) - pos)
            at = (lba + s - BASE_LBA) * 2352
            self.f.seek(at)
            raw = bytearray(self.f.read(2352))
            if raw[16 + o:16 + o + n] != data[pos:pos + n]:
                raw[16 + o:16 + o + n] = data[pos:pos + n]
                fix_sector(raw)
                self.f.seek(at)
                self.f.write(raw)
            pos += n
