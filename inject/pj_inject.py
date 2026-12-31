#!/usr/bin/env python3
"""Put Flycast texture-pack PNGs back into a Moero! Justice Gakuen GDI.

A pack file is named after Flycast's hash of the original texture, so every
PNG is located on the disc by hashing the disc data the same way.
"""
import argparse
import os
import shutil
import struct
import sys

import numpy as np
import xxhash
from PIL import Image

import lz
import tex
from disc import Track

ARCHIVES = ['XPLTEX.AFS', 'WGAME.AFS', 'WMENU.AFS', 'ODEMO.AFS', 'VSDEMO.AFS', 'MGDATA.AFS', 'SDEMO.AFS']
# (bytes, side, vq)
SHAPES = [(0x4800, 256, True), (0x20000, 256, False), (0x8000, 128, False),
          (0x1800, 128, True), (0x2000, 64, False), (0x40800, 1024, True), (0x10800, 512, True)]


def entries(track, name):
    lba, size = track.files[name]
    data = track.read(lba, 0, size)
    count = struct.unpack_from('<I', data, 4)[0]
    table = [struct.unpack_from('<II', data, 8 + 8 * i) for i in range(count)]
    for i, (off, length) in enumerate(table):
        end = table[i + 1][0] if i + 1 < count else size
        yield i, off, length, end - off, data[off:off + length]


def locate(plain, wanted):
    """Yield (hash, offset, size, side, vq, fmt) for every pack texture found."""
    view = memoryview(plain)
    for off in range(0, len(plain), 0x100):
        for size, side, vq in SHAPES:
            if off + size > len(plain):
                continue
            h = xxhash.xxh32_intdigest(view[off:off + size], 7)
            for code, fmt in tex.FORMATS.items():
                name = h ^ (vq << 30 | code << 27)   # tcw bits Flycast mixes in
                if name in wanted:
                    yield name, off, size, side, vq, fmt


def load_pack(folders):
    wanted = {}
    for folder in folders:
        for f in sorted(os.listdir(folder)):
            stem, ext = os.path.splitext(f)
            if ext.lower() == '.png':
                try:
                    wanted[int(stem, 16)] = os.path.join(folder, f)
                except ValueError:
                    print('skipped (name is not a hash):', f)
    return wanted


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('gdi', help='folder with the original .gdi and tracks')
    ap.add_argument('output', help='folder for the patched copy')
    ap.add_argument('pack', nargs='+', help='folder(s) with <hash>.png files')
    ap.add_argument('--preview', help='also save original/new PNG pairs here')
    ap.add_argument('--original', help='untouched Japanese GDI, when gdi is already translated: '
                                       'textures are found there and written over gdi')
    args = ap.parse_args()

    if os.path.realpath(args.gdi) == os.path.realpath(args.output):
        sys.exit('output must differ from the original folder')
    os.makedirs(args.output, exist_ok=True)
    for f in os.listdir(args.gdi):
        shutil.copyfile(os.path.join(args.gdi, f), os.path.join(args.output, f))
    if args.preview:
        os.makedirs(args.preview, exist_ok=True)

    wanted = load_pack(args.pack)
    track = Track(os.path.join(args.output, 'track03.bin'), write=True)
    found, failed, encoded = set(), [], {}
    source = Track(os.path.join(args.original, 'track03.bin')) if args.original else None
    for arc in ARCHIVES:
        lba = track.files[arc][0]
        clean = {i: raw for i, *_, raw in entries(source, arc)} if source else {}
        for i, off, length, slot, base_raw in list(entries(track, arc)):
            raw = clean.get(i, base_raw)          # the data pack hashes refer to
            plain = lz.decompress(raw)
            packed = plain is not None and len(plain) > len(raw)
            if not packed:
                plain = raw
            hits = list(locate(plain, wanted))
            if not hits:
                continue
            zeros = False
            if source:
                base = base_raw
                if packed:
                    base = lz.decompress(base_raw, zeros=True)
                    zeros = lz.decompress(base_raw) != base
                if base is None or len(base) != len(plain):
                    failed.append(f'{arc}#{i}: base entry does not match the original')
                    continue
            else:
                base = plain
            new = bytearray(base)
            for h, pos, size, side, vq, fmt in hits:
                key = (h, size, fmt)
                if key not in encoded:
                    im = Image.open(wanted[h]).convert('RGBA')
                    if im.size != (side, side):
                        im = im.resize((side, side), Image.LANCZOS)
                    # Flycast dumps and loads PNGs upside down
                    rgba = np.asarray(im.transpose(Image.FLIP_TOP_BOTTOM))
                    encoded[key] = tex.encode(rgba, fmt, vq)
                    if args.preview:
                        for tag, blob in (('orig', plain[pos:pos + size]), ('new', encoded[key])):
                            img = Image.fromarray(tex.decode(blob, side, fmt, vq))
                            img.transpose(Image.FLIP_TOP_BOTTOM).save(f'{args.preview}/{h:08x}_{tag}.png')
                new[pos:pos + size] = encoded[key]
                print(f'{h:08x}  {arc}#{i:<3} +0x{pos:05x}  {side}x{side} {fmt}{" vq" if vq else ""}')
            blob = lz.compress(bytes(new), zeros) if packed else bytes(new)
            if packed:
                assert lz.decompress(blob, zeros=zeros) == bytes(new)
            if len(blob) > slot:
                failed.append(f'{arc}#{i}: needs 0x{len(blob):x}, has 0x{slot:x}')
                continue
            track.write(lba, off, blob + bytes(slot - len(blob)))
            # The game hangs if an entry's declared size shrinks, so the table
            # keeps the original length (the tail is zeros after the end marker).
            if len(blob) > length:
                track.write(lba, 8 + 8 * i + 4, struct.pack('<I', len(blob)))
            found.update(h for h, *_ in hits)

    print(f'\ninjected {len(found)}/{len(wanted)} textures')
    for h in sorted(set(wanted) - found):
        print('  not injected:', os.path.basename(wanted[h]))
    for line in failed:
        print('  TOO BIG ', line)


if __name__ == '__main__':
    main()
