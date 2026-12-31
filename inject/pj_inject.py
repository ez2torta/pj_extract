#!/usr/bin/env python3
"""Put Flycast texture-pack PNGs back into a Moero! Justice Gakuen GDI.

A pack file is named after Flycast's hash of the original texture, so every
PNG is located on the disc by hashing the disc data the same way.
"""
import argparse
import json
import os
import shutil
import struct
import sys

import numpy as np
import xxhash
from PIL import Image

import corpus
import lz
import tex
from disc import Track

ARCHIVES = ['XPLTEX.AFS', 'WGAME.AFS', 'WMENU.AFS', 'ODEMO.AFS', 'VSDEMO.AFS', 'MGDATA.AFS', 'SDEMO.AFS',
            'MGEDMDL.AFS', 'UGMEDMDL.AFS']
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


def locate(plain, wanted, extra=()):
    """Yield (hash, offset, size, side, vq, fmt) for every pack texture found."""
    view = memoryview(plain)
    for off in sorted({*range(0, len(plain), 0x100), *extra}):
        for size, side, vq in SHAPES:
            if off + size > len(plain):
                continue
            h = xxhash.xxh32_intdigest(view[off:off + size], 7)
            for code, fmt in tex.FORMATS.items():
                name = h ^ (vq << 30 | code << 27)   # tcw bits Flycast mixes in
                if name in wanted:
                    yield name, off, size, side, vq, fmt


def known_offsets():
    """{(archive, entry, position): offsets} from texture_index.json, if present."""
    found = {}
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'texture_index.json')
    if os.path.exists(path):
        with open(path) as f:
            for archive, entry, position, offset, *_ in json.load(f):
                found.setdefault((archive, entry, position), []).append(offset)
    return found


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


def apply(track, wanted, source=None, preview=None, progress=lambda text: None):
    """Write the wanted textures ({hash: PNG path}) into an open, writable track.

    source is the untouched Japanese track when `track` is already translated.
    Returns (set of hashes written, list of problems).
    """
    found, failed, encoded = set(), [], {}
    extra = known_offsets()
    if preview:
        os.makedirs(preview, exist_ok=True)

    def paint(data, hits, where):
        for h, pos, size, side, vq, fmt in hits:
            key = (h, size, fmt)
            if key not in encoded:
                im = Image.open(wanted[h]).convert('RGBA')
                if im.size != (side, side):
                    im = im.resize((side, side), Image.LANCZOS)
                # Flycast dumps and loads PNGs upside down
                rgba = np.asarray(im.transpose(Image.FLIP_TOP_BOTTOM))
                encoded[key] = tex.encode(rgba, fmt, vq)
                if preview:
                    for tag, blob in (('orig', bytes(data[pos:pos + size])), ('new', encoded[key])):
                        img = Image.fromarray(tex.decode(blob, side, fmt, vq))
                        img.transpose(Image.FLIP_TOP_BOTTOM).save(f'{preview}/{h:08x}_{tag}.png')
            data[pos:pos + size] = encoded[key]
            progress(f'{h:08x}  {where} +0x{pos:05x}  {side}x{side} {fmt}{" vq" if vq else ""}')

    for arc in ARCHIVES:
        if arc not in track.files:
            continue
        progress(f'revisando {arc}...')
        lba = track.files[arc][0]
        clean = {i: raw for i, *_, raw in entries(source, arc)} if source else {}
        for i, off, length, slot, base_raw in list(entries(track, arc)):
            raw = clean.get(i, base_raw)          # the data pack hashes refer to
            pieces = corpus.pieces(raw)
            for position, used, plain in pieces:
                hits = list(locate(plain, wanted, extra.get((arc, i, position), ())))
                if not hits:
                    continue
                where = f'{arc}#{i}' + (f' (bloque 0x{position:x})' if position > 0 else '')
                if position < 0:                  # stored uncompressed: touch only the textures
                    data = bytearray(base_raw)
                    paint(data, hits, where)
                    for h, pos, size, *_ in hits:
                        track.write(lba, off + pos, bytes(data[pos:pos + size]))
                        found.add(h)
                    continue
                before = []
                base = lz.decompress(base_raw[position:], 1 << 23, before, zeros=True)
                if base is None or len(base) != len(plain):
                    failed.append(f'{where}: el disco base no coincide con el original')
                    continue
                zeros = lz.decompress(base_raw[position:], 1 << 23) != base
                new = bytearray(base)
                paint(new, hits, where)
                blob = lz.compress(bytes(new), zeros)
                assert lz.decompress(blob, zeros=zeros) == bytes(new)
                if len(pieces) == 1:              # the entry is this one stream
                    room = slot
                else:                             # another stream may follow right after
                    room = max(corpus.rounded(before[0]), corpus.rounded(used))
                    # the zero padding up to the next stream is free too
                    following = min((p for p, *_ in pieces if p > position), default=len(base_raw))
                    if not any(base_raw[position + before[0]:following]):
                        room = max(room, following - position)
                    room = min(room, len(base_raw) - position)
                if len(blob) > room:
                    failed.append(f'{where}: necesita 0x{len(blob):x}, hay 0x{room:x}')
                    continue
                pad = (slot if len(pieces) == 1 else max(before[0], len(blob))) - len(blob)
                track.write(lba, off + position, blob + bytes(pad))
                # The game hangs if an entry's declared size shrinks, so the table
                # keeps the original length (the tail is zeros after the end marker).
                if len(pieces) == 1 and len(blob) > length:
                    track.write(lba, 8 + 8 * i + 4, struct.pack('<I', len(blob)))
                found.update(h for h, *_ in hits)
    return found, failed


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
    wanted = load_pack(args.pack)
    track = Track(os.path.join(args.output, 'track03.bin'), write=True)
    source = Track(os.path.join(args.original, 'track03.bin')) if args.original else None
    found, failed = apply(track, wanted, source, args.preview, print)

    print(f'\ninjected {len(found)}/{len(wanted)} textures')
    for h in sorted(set(wanted) - found):
        print('  not injected:', os.path.basename(wanted[h]))
    for line in failed:
        print('  TOO BIG ', line)


if __name__ == '__main__':
    main()
