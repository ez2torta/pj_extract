#!/usr/bin/env python3
"""Build the data for the web model viewer from pj_extract's `model` output.

  build.py EXTRACTED/model OUT [--catalog CATALOG/texturas/model] [--pack FOLDER]
  python -m http.server -d OUT            # then open http://localhost:8000

OUT gets index.html, index.json, one JSON mesh per character and its textures,
stored in the same orientation as a Flycast texture pack. With --catalog (made
by catalog.py) every texture also carries the hash pj_inject expects.
"""
import argparse
import glob
import json
import os
import re
import shutil
import struct

from PIL import Image

BASE_OVERRIDE = {0: 16, 4: 17, 7: 18}       # as in pj_extract's gen_model_blend.py


def parse_mesh(data):
    """NaomiLib model: yield (texture id, [(x, y, z, nx, ny, nz, u, v), ...] triangles)."""
    u32 = lambda o: struct.unpack_from('<I', data, o)[0]
    o = 0x18
    while o + 80 <= len(data) and u32(o):
        tex = struct.unpack_from('<i', data, o + 32)[0]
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
        yield tex, triangles
        o = end


def bone_positions(path):
    bones = {b['idx']: b for b in json.load(open(path))['bones'] if 'error' not in b}
    override = {c: p for c, p in BASE_OVERRIDE.items() if c in bones and p in bones}
    cache = {}

    def world(i):
        if i not in cache:
            parent = override.get(i, bones[i]['parent_idx'])
            t = bones[i]['translation']
            cache[i] = t if parent not in bones else [a + b for a, b in zip(world(parent), t)]
        return cache[i]

    return {i: world(i) for i in bones}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('models')
    ap.add_argument('out')
    ap.add_argument('--catalog')
    ap.add_argument('--pack', action='append', default=[], help='folder of <hash>.png textures to preload (repeatable)')
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    shutil.copyfile(os.path.join(os.path.dirname(__file__), 'index.html'), os.path.join(args.out, 'index.html'))
    index = []
    for name in sorted(os.listdir(args.models)):
        src = os.path.join(args.models, name)
        bones = os.path.join(src, 'bones.json')
        if not os.path.exists(bones):
            continue
        where = bone_positions(bones)
        parts = []
        for path in sorted(glob.glob(os.path.join(src, 'mesh_*.bin'))):
            bone = int(re.search(r'mesh_(\d+)', os.path.basename(path))[1])
            offset = where.get(bone, [0, 0, 0])
            groups = []
            with open(path, 'rb') as f:
                for tex, triangles in parse_mesh(f.read()):
                    flat = []
                    for v in triangles:
                        flat += [round(v[0] + offset[0], 3), round(v[1] + offset[1], 3), round(v[2] + offset[2], 3),
                                 round(v[3], 3), round(v[4], 3), round(v[5], 3), round(v[6], 4), round(v[7], 4)]
                    groups.append({'tex': tex, 'v': flat})
            parts.append({'bone': bone, 'groups': groups})

        variants = {}
        # with colour folders, the loose files are just a copy of the first one
        colours = sorted(os.path.basename(d) for d in glob.glob(os.path.join(src, 'Textures', 'sub_*')))
        for folder in colours or ['.']:
            found = {}
            for png in sorted(glob.glob(os.path.join(src, 'Textures', folder, 'TexID_*.png'))):
                number = int(re.search(r'TexID_(\d+)', os.path.basename(png))[1])
                rel = 'tex/%s/%s/%d.png' % (name, 'base' if folder == '.' else folder, number)
                dst = os.path.join(args.out, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                Image.open(png).transpose(Image.FLIP_TOP_BOTTOM).save(dst)
                item = {'file': rel}
                if args.catalog:
                    for hit in glob.glob(os.path.join(args.catalog, name, 'Textures', folder,
                                                      'TexID_%03d_*.png' % number)):
                        item['hash'] = hit.rsplit('_', 1)[1][:-4]
                found[number] = item
            if found:
                variants['base' if folder == '.' else folder] = found
        with open(os.path.join(args.out, name + '.json'), 'w') as f:
            json.dump({'parts': parts, 'variants': variants}, f, separators=(',', ':'))
        index.append(name)
        print(name, len(parts), 'parts', len(variants), 'colours', flush=True)
    mods = []
    os.makedirs(os.path.join(args.out, 'pack'), exist_ok=True)
    for folder in args.pack:
        for f in sorted(os.listdir(folder)):
            if re.fullmatch(r'[0-9a-fA-F]{6,8}\.png', f):
                key = f[:-4].lower().rjust(8, '0')
                shutil.copyfile(os.path.join(folder, f), os.path.join(args.out, 'pack', key + '.png'))
                mods.append(key)
    with open(os.path.join(args.out, 'pack.json'), 'w') as f:
        json.dump(sorted(set(mods)), f)
    with open(os.path.join(args.out, 'index.json'), 'w') as f:
        json.dump(index, f)


if __name__ == '__main__':
    main()
