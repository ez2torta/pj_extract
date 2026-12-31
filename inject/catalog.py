#!/usr/bin/env python3
"""Turn pj_extract's PNG tree into an editable tree that pj_inject understands.

For each extracted PNG the exact pixels are searched in the disc data. Found
ones go to texturas/ named <original name>_<flycast hash>.png and are listed in
catalogo.json; the rest (paletted, stitched, blank...) go to referencia/.
"""
import argparse
import functools
import hashlib
import json
import multiprocessing
import os
import pickle
import re
import shutil

import numpy as np
import xxhash
from PIL import Image

import corpus
import tex
from disc import Track

CODES = {v: k for k, v in tex.FORMATS.items()}


def size_of(side, vq):
    return 2048 + side * side // 4 if vq else side * side * 2


@functools.lru_cache(maxsize=None)
def order_of(side):
    return tex.twiddle_order(side)


def variants(img, formats):
    """(fmt, words, twiddled bytes) for both row orders of every format."""
    rgba = np.asarray(img)
    side = rgba.shape[0]
    found = []
    for fmt in formats:
        for flipped in (False, True):
            words = tex.pack(rgba[::-1] if flipped else rgba, fmt)
            out = np.zeros(side * side, np.uint16)
            out[order_of(side)] = words
            found.append((fmt, words, out.tobytes()))
    return found


def find_raw(block, raw):
    at = block.plain.find(raw)
    while at >= 0 and at % 0x20:
        at = block.plain.find(raw, at + 1)
    return at if at >= 0 else None


def find_vq(block, words, fmt):
    side = words.shape[0]
    size = size_of(side, True)
    if len(block.plain) < size:
        return None
    a8 = np.frombuffer(block.plain, np.uint8)
    a16 = np.frombuffer(block.plain, '<u2', len(block.plain) // 2)
    offs = np.arange(0, len(a8) - size + 1, 0x20)
    order = order_of(side // 2)
    for k in range(12):
        (y,), (x,) = np.nonzero(order == k)
        quad = [words[2 * y, 2 * x], words[2 * y + 1, 2 * x], words[2 * y, 2 * x + 1], words[2 * y + 1, 2 * x + 1]]
        start = (offs + a8[offs + 2048 + k].astype(np.int64) * 8) // 2
        keep = np.ones(len(offs), bool)
        for c in range(4):
            keep &= a16[start + c] == quad[c]
        offs = offs[keep]
        if not len(offs):
            return None
    for off in offs:
        rgba = tex.decode(block.plain[off:off + size], side, fmt, True)
        if np.array_equal(tex.pack(rgba, fmt), words):
            return int(off)
    return None


def locate(img, formats, blocks, raw_too=True, vq_too=True):
    side = img.size[0]
    if img.size != (side, side) or side & (side - 1) or side < 32:
        return None
    if len(img.getcolors(2) or ()) == 1:
        return None                           # blank: would match anywhere
    prepared = variants(img, formats)
    for block in (blocks if raw_too else []):  # uncompressed first: it is cheap
        for fmt, words, raw in prepared:
            at = find_raw(block, raw)
            if at is not None:
                return block, at, side, False, fmt
    for block in (blocks if vq_too else []):
        for fmt, words, _ in prepared:
            at = find_vq(block, words, fmt)
            if at is not None:
                return block, at, side, True, fmt
    return None


def hinted(mode, rel, blocks):
    """Blocks in the order most likely to hold this file."""
    first = []
    name = os.path.basename(rel)
    if mode == 'udcsdm':
        first = [int(re.match(r'tex_([0-9a-f]+)', name)[1], 16)]
        return [blocks[k] for k in first if k in blocks]
    if mode == 'model':
        char = int(re.search(r'char_(\d+)', rel)[1])
        sub = re.search(r'sub_(\d+)', rel)
        first = [(char - 1) * 8 + (int(sub[1]) if sub else 0)]
        return [blocks[k] for k in first if k in blocks]
    m = re.search(r'(?:_e|mgdata_|mgedmdl_|ugmedmdl_)(\d+)', rel)
    if m and int(m[1]) in blocks:             # the name gives the entry: look only there
        return [blocks[int(m[1])]]
    return list(blocks.values())


JOB = {}                                      # shared with the forked workers


def work(rel):
    img = Image.open(os.path.join(JOB['extracted'], rel)).convert('RGBA')
    named = [f for f in tex.FORMATS.values() if f in rel]
    if 'pal4' in rel:
        return rel, None
    name = os.path.basename(rel)
    hit = locate(img, named or ['rgb565', 'argb4444', 'argb1555'], hinted(JOB['mode'], rel, JOB['blocks']),
                 raw_too='_vq' not in name, vq_too=not re.search(r'_q\d', name))
    if hit is None:
        return rel, None
    block, at, side, vq, fmt = hit
    return rel, (block.plain[at:at + size_of(side, vq)], side, vq, fmt)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('gdi', help='folder with the original GDI')
    ap.add_argument('extracted', help='pj_extract output (one folder per mode)')
    ap.add_argument('output', help='folder to fill, e.g. textures-repo/T1221M')
    args = ap.parse_args()
    track = Track(os.path.join(args.gdi, 'track03.bin'))
    entries, everything = {}, []

    for mode in sorted(os.listdir(args.extracted)):
        top = os.path.join(args.extracted, mode)
        if not os.path.isdir(top):
            continue
        archive = {'model': 'XPLTEX.AFS', 'udcsdm': corpus.STORY}.get(mode, mode.upper() + '.AFS')
        files = sorted(os.path.relpath(os.path.join(r, f), args.extracted)
                       for r, _, fs in os.walk(top) for f in fs if f.endswith('.png'))
        offsets = {int(m[1], 16) for m in (re.match(r'tex_([0-9a-f]+)', os.path.basename(f)) for f in files) if m}
        blocks = {b.key: b for b in corpus.blocks(track, archive, offsets)}
        everything += blocks.values()
        ok = 0
        JOB.update(extracted=args.extracted, mode=mode, blocks=blocks)
        cache = os.path.join(args.output, '.%s.pickle' % mode)
        if os.path.exists(cache):
            with open(cache, 'rb') as f:
                results = pickle.load(f)
        else:
            # the initializer hands JOB over where workers are not forked (Windows, macOS)
            with multiprocessing.Pool(max(1, (os.cpu_count() or 2) - 1), JOB.update, (dict(JOB),)) as pool:
                results = pool.map(work, files, chunksize=1)
            os.makedirs(args.output, exist_ok=True)
            with open(cache, 'wb') as f:
                pickle.dump(results, f)
        for rel, hit in results:
            if hit is None:
                dst = os.path.join(args.output, 'referencia', rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(os.path.join(args.extracted, rel), dst)
                continue
            data, side, vq, fmt = hit
            h = xxhash.xxh32_intdigest(data, 7) ^ (vq << 30 | CODES[fmt] << 27)
            out = Image.fromarray(tex.decode(data, side, fmt, vq)[::-1].copy())  # pack orientation
            name = 'texturas/%s_%08x.png' % (rel[:-4], h)
            dst = os.path.join(args.output, name)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            out.save(dst)
            entries[name] = {'hash': '%08x' % h, 'side': side, 'vq': vq, 'fmt': fmt,
                             'pix': hashlib.sha1(out.tobytes()).hexdigest(), 'data': data}
            ok += 1
        print(f'{mode}: {ok}/{len(files)} editable', flush=True)

    # second pass: every other place where the same bytes appear
    wanted = {}
    for e in entries.values():
        wanted.setdefault(e['data'][:64], {})[e['data']] = e['hash']
    places = {}
    for b in everything:
        for off in range(0, len(b.plain) - 63, 0x100):
            for data, h in wanted.get(b.plain[off:off + 64], {}).items():
                if b.plain[off:off + len(data)] == data:
                    places.setdefault(h, []).append([b.archive, b.key, off])
    for e in entries.values():
        del e['data']
        e['at'] = places.get(e['hash'], [])
    missing = [n for n, e in entries.items() if not e['at']]
    if missing:
        print('without location:', len(missing), missing[:5])
    with open(os.path.join(args.output, 'catalogo.json'), 'w') as f:
        json.dump(entries, f, separators=(',', ':'), sort_keys=True)
    print('total editable', len(entries))


if __name__ == '__main__':
    main()
