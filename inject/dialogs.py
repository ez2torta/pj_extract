#!/usr/bin/env python3
"""Story-mode dialogue boxes (UDCSDM.AFS): export to PNG, edit, put back.

  dialogs.py export GDI NAMES OUT
      NAMES is the udcsdm folder written by pj_extract (from the Japanese disc):
      its file names say where the dialogue textures are.
  dialogs.py inject BASE_GDI OUT_GDI FOLDER [--original JP_GDI] [--preview DIR]
      FOLDER holds <offset>_<n>.png (384x112, as exported) and/or
      <offset>_<n>.txt (plain text, {word} is drawn in blue). A .txt wins.

A dialogue texture is 256x256, 4 bits per pixel, twiddled, fixed palette. On
screen it is a 384x112 box (the balloon shows the first 352 columns): rows 0-111 are its left 256 columns, rows 112-223
hold the remaining 128.
"""
import argparse
import glob
import os
import re
import shutil

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import corpus
import lz
import tex
from disc import Track

PALETTE = np.array([
    (0, 0, 0, 0), (148, 140, 222, 255), (189, 189, 239, 255), (0, 0, 173, 255),
    (74, 74, 198, 255), (222, 222, 247, 255), (247, 247, 255, 255), (239, 239, 247, 255),
    (49, 49, 49, 255), (90, 90, 90, 255), (231, 231, 231, 255), (206, 198, 198, 255),
    (123, 123, 123, 255), (247, 247, 247, 255), (165, 165, 165, 255), (0, 0, 0, 255)],
    np.uint8)
BYTES = 256 * 256 // 2
WIDTH, HEIGHT = 384, 112
VISIBLE = 352                          # the balloon cuts off beyond this
FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
BLUE, BLACK, WHITE = (0, 0, 173), (0, 0, 0), (247, 247, 247)


def decode(data):
    nib = np.frombuffer(data, np.uint8)
    nib = np.stack([nib & 15, nib >> 4], 1).reshape(-1)
    sheet = PALETTE[nib[tex.twiddle_order(256)]][::-1]      # upright
    box = np.concatenate([sheet[0:HEIGHT, 0:256], sheet[HEIGHT:2 * HEIGHT, 0:128]], 1)
    return Image.fromarray(box.copy())


def encode(box, old):
    """4bpp data for a 384x112 box; unused parts of the old texture are cleared."""
    if box.size != (WIDTH, HEIGHT):
        raise ValueError('dialogue PNG must be %dx%d, not %dx%d' % ((WIDTH, HEIGHT) + box.size))
    rgba = np.asarray(box.convert('RGBA')).astype(np.int32)
    diff = ((rgba[:, :, None, :3] - PALETTE[1:, :3].astype(np.int32)) ** 2).sum(3)
    index = np.where(rgba[:, :, 3] < 128, 0, diff.argmin(2) + 1).astype(np.uint8)
    sheet = np.zeros((256, 256), np.uint8)
    sheet[0:HEIGHT, 0:256] = index[:, 0:256]
    sheet[HEIGHT:2 * HEIGHT, 0:128] = index[:, 256:]
    nib = np.zeros(256 * 256, np.uint8)
    nib[tex.twiddle_order(256)] = sheet[::-1]
    return (nib[0::2] | nib[1::2] << 4).tobytes()


def flatten(box):
    """Few tones only: rendered text must compress into the original space."""
    rgba = np.asarray(box).astype(np.int32)
    tones = PALETTE[[0, 15, 12, 13, 3, 1]].astype(np.int32)
    diff = ((rgba[:, :, None, :3] - tones[1:, :3]) ** 2).sum(3)
    index = np.where(rgba[:, :, 3] < 128, 0, diff.argmin(2) + 1)
    return Image.fromarray(tones[index].astype(np.uint8))


def render(text, size=16):
    """Draw plain text; {word} comes out blue. Wraps to at most four lines."""
    font = ImageFont.truetype(FONT, size)
    words, blue = [], False
    for paragraph in text.strip().split('\n'):
        for raw in paragraph.split():
            blue = blue or raw.startswith('{')
            words.append((raw.replace('{', '').replace('}', ''), blue))
            blue = blue and '}' not in raw
        words.append(None)
    lines, line = [], []
    for word in words:
        if word is None:
            lines.append(line)
            line = []
        elif line and font.getlength(' '.join(w for w, _ in line + [word])) > VISIBLE - 4:
            lines.append(line)
            line = [word]
        else:
            line.append(word)
    while lines and not lines[-1]:
        lines.pop()
    if len(lines) > 4 or any(font.getlength(' '.join(w for w, _ in l)) > VISIBLE - 4 for l in lines):
        if size <= 12:
            raise ValueError('text does not fit in four lines: %r' % text)
        return render(text, size - 1)
    box = Image.new('RGBA', (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(box)
    for n, line in enumerate(lines):
        x = 2
        for word, is_blue in line:
            draw.text((x, 6 + 22 * n), word, font=font, stroke_width=1,
                      fill=BLUE if is_blue else BLACK, stroke_fill=WHITE)
            x += font.getlength(word + ' ')
    return flatten(box)


def dialogue_names(folder):
    """{stream offset: [texture number]} from pj_extract's *_pal4.png names."""
    found = {}
    for path in glob.glob(os.path.join(folder, '**', '*_pal4.png'), recursive=True):
        m = re.match(r'tex_([0-9a-f]+)_q(\d+)_256_pal4', os.path.basename(path))
        if m:
            found.setdefault(int(m[1], 16), []).append(int(m[2]))
    return found


def export(args):
    names = dialogue_names(args.names)
    track = Track(os.path.join(args.gdi, 'track03.bin'))
    lba, size = track.files[corpus.STORY]
    view = memoryview(track.read(lba, 0, size))
    os.makedirs(args.out, exist_ok=True)
    count, bad = 0, []
    for off, numbers in sorted(names.items()):
        plain = lz.decompress(view[off:off + 0x120000], 1 << 21, zeros=True)
        if plain is None or len(plain) < (max(numbers) + 1) * BYTES:
            bad.append(off)
            continue
        for q in numbers:
            decode(plain[q * BYTES:(q + 1) * BYTES]).save(os.path.join(args.out, '%08x_%d.png' % (off, q)))
            count += 1
    print('exported', count, 'dialogues;', len(bad), 'blocks could not be read',
          ['%08x' % o for o in bad[:8]])


def inject(args):
    edits = {}
    for name in sorted(os.listdir(args.folder), key=lambda n: (n.endswith('.txt'), n)):
        m = re.match(r'([0-9a-f]{8})_(\d+)\.(png|txt)$', name)
        if not m:
            continue
        path = os.path.join(args.folder, name)
        if m[3] == 'txt':
            with open(path, encoding='utf-8') as f:
                box = render(f.read())
        else:
            box = Image.open(path).convert('RGBA')
        edits.setdefault(int(m[1], 16), {})[int(m[2])] = box
    if os.path.abspath(args.base) != os.path.abspath(args.output):
        shutil.copytree(args.base, args.output, dirs_exist_ok=True)
    track = Track(os.path.join(args.output, 'track03.bin'), write=True)
    lba, size = track.files[corpus.STORY]
    original = Track(os.path.join(args.original, 'track03.bin')) if args.original else None
    done = failed = 0
    for off, boxes in sorted(edits.items()):
        raw = track.read(lba, off, min(0x120000, size - off))
        used = []
        plain = lz.decompress(raw, 1 << 21, used, zeros=True)
        if plain is None or len(plain) < (max(boxes) + 1) * BYTES:
            print('%08x: cannot read this block' % off)
            failed += len(boxes)
            continue
        new = bytearray(plain)
        for q, box in boxes.items():
            new[q * BYTES:(q + 1) * BYTES] = encode(box, plain[q * BYTES:(q + 1) * BYTES])
            if args.preview:
                os.makedirs(args.preview, exist_ok=True)
                decode(bytes(new[q * BYTES:(q + 1) * BYTES])).save(
                    os.path.join(args.preview, '%08x_%d.png' % (off, q)))
        if bytes(new) == plain:
            continue
        zeros = lz.decompress(raw, 1 << 21) != plain  # base disc was retranslated
        packed = lz.compress(bytes(new), zeros)
        assert lz.decompress(packed, 1 << 22, zeros=True) == bytes(new)
        longest = used[0]
        if original:                                  # the untouched block may be bigger
            olba, osize = original.files[corpus.STORY]
            first = []
            lz.decompress(original.read(olba, off, min(0x120000, osize - off)), 1 << 21, first)
            longest = max(longest, first[0] if first else 0)
        room = (longest + 0x7FF) // 0x800 * 0x800     # never past the original sectors
        if len(packed) > room:
            print('%08x: TOO BIG (%d > %d bytes), not written' % (off, len(packed), room))
            failed += len(boxes)
            continue
        track.write(lba, off, packed + bytes(max(0, used[0] - len(packed))))
        print('%08x: %d dialogue(s), %d -> %d of %d bytes' % (off, len(boxes), used[0], len(packed), room))
        done += len(boxes)
    print('written', done, '/ failed', failed)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)
    e = sub.add_parser('export')
    e.add_argument('gdi'), e.add_argument('names'), e.add_argument('out')
    e.set_defaults(run=export)
    i = sub.add_parser('inject')
    i.add_argument('base'), i.add_argument('output'), i.add_argument('folder')
    i.add_argument('--preview')
    i.add_argument('--original', help='untouched Japanese GDI, when BASE is already translated')
    i.set_defaults(run=inject)
    args = ap.parse_args()
    args.run(args)


if __name__ == '__main__':
    main()
