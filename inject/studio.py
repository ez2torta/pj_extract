#!/usr/bin/env python3
"""Justice Studio: browse and mod Moero! Justice Gakuen (Dreamcast) from its GDI.

  studio.py [BASE_GDI] [--original JP_GDI] [--project DIR] [--pack DIR]...

Opens a local web page with the 3D models, the menu textures, the story
dialogues, the opening phrases and the export. Without BASE_GDI the page asks
for the folders. A project folder holds everything you change:

  project/texturas/**/<hash>.png      project/dialogos/<block>_<n>.txt|png
"""
import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from PIL import Image

import corpus
import dialogs
import gamedata
import lz
import make_line
import pj_inject
import vcdiff
from disc import Track

HERE = os.path.dirname(os.path.abspath(__file__))
SETTINGS = os.path.join(os.path.expanduser('~'), '.justice-studio.json')
JP_PROGRAM = '0b9de850e857dcb621d042bb645aa753f198202d'          # 1ST_READ.BIN of the untouched v1.004 disc
OPENING = {'line': 'a9ea33f8', 'story': '612a0a62'}
TEXTURE_NAME = re.compile(r'(?:.*_)?([0-9a-fA-F]{6,8})\.png')

with open(os.path.join(HERE, 'texture_index.json')) as f:
    TEXTURES = json.load(f)            # [archive, entry, position, offset, side, vq, fmt, label]
DIALOGUES = dialogs.dialogue_index()


class Studio:
    def __init__(self):
        self.game = self.project = None
        self.paths, self.packs = {}, []
        self.job = {'running': False, 'ok': True, 'log': []}
        self.hashes = {}

    # ---- setup
    def open(self, base, original=None, project=None):
        base, original = folder_of(base), folder_of(original) if original else None
        for folder in filter(None, (base, original)):
            if not os.path.exists(os.path.join(folder, 'track03.bin')):
                raise ValueError('no hay track03.bin en ' + folder)
        game = gamedata.Game(base, original)
        game.model(0)                  # fails early on a disc that is not this game
        if not original and hashlib.sha1(game.base.read('1ST_READ.BIN')).hexdigest() != JP_PROGRAM:
            raise ValueError('este disco no es el japonés original (¿traducido?): indica también el japonés')
        project = os.path.abspath(os.path.expanduser(project or os.path.join('~', 'JusticeStudio')))
        os.makedirs(os.path.join(project, 'texturas'), exist_ok=True)
        os.makedirs(os.path.join(project, 'dialogos'), exist_ok=True)
        self.game, self.project, self.hashes = game, project, {}
        self.paths = {'base': base, 'original': original or '', 'project': project}

    # ---- mods: every <hash>.png of the extra packs and the project (project wins)
    def mods(self):
        found = {}
        for root in self.packs + ([os.path.join(self.project, 'texturas')] if self.project else []):
            for folder, _, files in os.walk(root):
                for name in sorted(files):
                    m = TEXTURE_NAME.fullmatch(name)
                    if m:
                        found[m[1].lower().rjust(8, '0')] = os.path.join(folder, name)
        return found

    def save_mod(self, key, group, body):
        image = Image.open(io.BytesIO(body)).convert('RGBA')
        if max(image.size) > 2048:
            raise ValueError('imagen demasiado grande')
        current = self.mods().get(key)
        root = os.path.join(self.project, 'texturas')
        if current and current.startswith(root + os.sep):
            path = current
        else:
            parts = [p for p in re.split(r'[/\\]', group) if re.fullmatch(r'[\w\-]+', p)]
            path = os.path.join(root, *parts, key + '.png')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        image.save(path)

    def remove_mod(self, key):
        root = os.path.join(self.project, 'texturas') + os.sep
        path = self.mods().get(key)
        while path and path.startswith(root):
            os.remove(path)
            path = self.mods().get(key)

    # ---- characters
    def model(self, char):
        game = self.game
        table = game.model(char)[0]
        colours = {}
        for colour in gamedata.COLOURS:
            items = []
            for number in range(len(table)):
                data, side, fmt, vq = game.texture_bytes(game.original, char, colour, number)
                items.append({'hash': gamedata.texture_hash(data, fmt, vq), 'side': side})
            colours[colour] = items
        return {'parts': game.meshes(char), 'colours': colours}

    def character_texture(self, source, char, colour, number):
        disc = self.game.base if source == 'base' else self.game.original
        return gamedata.picture(*self.game.texture_bytes(disc, char, colour, number))

    # ---- other textures
    def menu_data(self, disc, item):
        archive, entry, position, offset, side, vq, fmt, _ = TEXTURES[item]
        raw = disc.entry(archive, entry)
        if position < 0:
            data = raw
        else:
            data = lz.decompress(raw[position:], 1 << 23, zeros=disc is not self.game.original)
        size = 2048 + side * side // 4 if vq else side * side * 2
        return data[offset:offset + size], side, fmt, bool(vq)

    def menu_list(self, archive):
        found = []
        for i, item in enumerate(TEXTURES):
            if item[0] != archive + '.AFS':
                continue
            if i not in self.hashes:
                data, _, fmt, vq = self.menu_data(self.game.original, i)
                self.hashes[i] = gamedata.texture_hash(data, fmt, vq)
            found.append({'id': i, 'hash': self.hashes[i], 'side': item[4], 'label': item[7]})
        return found

    # ---- dialogues
    def dialogue_path(self, off, number, ext):
        return os.path.join(self.project, 'dialogos', '%08x_%d.%s' % (off, number, ext))

    def scene(self, off):
        found = []
        for number in DIALOGUES[off]:
            text = ''
            path = self.dialogue_path(off, number, 'txt')
            if os.path.exists(path):
                with open(path, encoding='utf-8') as f:
                    text = f.read()
            found.append({'n': number, 'text': text,
                          'png': os.path.exists(self.dialogue_path(off, number, 'png'))})
        return found

    def scenes(self):
        done = {}
        folder = os.path.join(self.project, 'dialogos')
        for name in {os.path.splitext(n)[0] for n in os.listdir(folder) if n.endswith(('.txt', '.png'))}:
            m = re.fullmatch(r'([0-9a-f]{8})_(\d+)', name)
            if m:
                done[m[1]] = done.get(m[1], 0) + 1
        return [['%08x' % o, len(q), done.get('%08x' % o, 0)] for o, q in sorted(DIALOGUES.items())]

    def dialogue_box(self, source, off, number):
        disc = self.game.base if source == 'base' else self.game.original
        raw = disc.read(corpus.STORY, off, min(0x120000, disc.track.files[corpus.STORY][1] - off))
        data = lz.decompress(raw, 1 << 21, zeros=True)
        return dialogs.decode(data[number * dialogs.BYTES:(number + 1) * dialogs.BYTES])

    def fits(self, off):
        boxes = {}
        for item in self.scene(off):
            if item['text']:
                boxes[item['n']] = dialogs.render(item['text'])
            elif item['png']:
                boxes[item['n']] = Image.open(self.dialogue_path(off, item['n'], 'png')).convert('RGBA')
        if not boxes:
            return {'ok': True, 'message': 'Esta escena no tiene cambios.'}
        lba, size = self.game.base.track.files[corpus.STORY]
        raw = self.game.base.read(corpus.STORY, off, min(0x120000, size - off))
        original = self.paths['original']          # own handle: requests run in threads
        original = Track(os.path.join(original, 'track03.bin')) if original else None
        packed, before, room = dialogs.pack_block(raw, boxes, original, off)
        need = before if packed is None else len(packed)
        return {'ok': need <= room, 'message': '%s: ocupa %d de %d bytes' % (
            'Cabe' if need <= room else 'NO CABE (acorta los textos)', need, room)}

    # ---- opening phrases (drawn for the Japanese layout)
    def opening(self, line, story):
        if line.strip():
            self.save_mod(OPENING['line'], 'opening', png_bytes(make_line.render(line.strip())))
        if any(s.strip() for s in story):
            self.save_mod(OPENING['story'], 'opening', png_bytes(make_line.render_story(story)))

    # ---- export
    def export(self, kind, target):
        if self.job['running']:
            raise ValueError('ya hay una exportación en curso')
        target = os.path.abspath(os.path.expanduser(target))
        sources = {os.path.realpath(p) for p in (self.paths['base'], self.paths['original']) if p}
        if os.path.realpath(target) in sources:
            raise ValueError('elige una carpeta distinta de los discos de origen')
        if kind not in ('gdi', 'xdelta'):
            raise ValueError('tipo desconocido')
        self.job = {'running': True, 'ok': True, 'log': []}
        threading.Thread(target=self._export, args=(kind, target), daemon=True).start()

    def _export(self, kind, target):
        log = self.job['log'].append
        work = target if kind == 'gdi' else target + '.tmp'
        try:
            base, original = self.paths['base'], self.paths['original']
            need = sum(os.path.getsize(os.path.join(base, f)) for f in disc_files(base))
            parent = os.path.dirname(work) or '.'
            os.makedirs(parent, exist_ok=True)
            if not os.path.isdir(work) and shutil.disk_usage(parent).free < need + (1 << 28):
                raise ValueError('no hay espacio: se necesitan %.1f GB libres' % (need / 1e9))
            os.makedirs(work, exist_ok=True)
            log('copiando el disco...')
            for name in disc_files(base):
                shutil.copyfile(os.path.join(base, name), os.path.join(work, name))
            track = Track(os.path.join(work, 'track03.bin'), write=True)
            if os.listdir(os.path.join(self.project, 'dialogos')):
                log('diálogos...')
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    dialogs.inject(argparse.Namespace(base=work, output=work, original=original or None,
                                                      folder=os.path.join(self.project, 'dialogos'), preview=None))
                self.job['log'].extend(out.getvalue().strip().split('\n'))
                if 'TOO BIG' in out.getvalue() or 'cannot read' in out.getvalue():
                    self.job['ok'] = False
            mods = {int(k, 16): v for k, v in self.mods().items()}
            if mods:
                source = Track(os.path.join(original, 'track03.bin')) if original else None
                found, failed = pj_inject.apply(track, mods, source, progress=log)
                log('texturas escritas: %d de %d' % (len(found), len(mods)))
                for h in sorted(set(mods) - found):
                    log('  no está en el disco: ' + os.path.basename(mods[h]))
                for line in failed:
                    log('  NO CABE: ' + line)
                    self.job['ok'] = False
            if kind == 'xdelta':
                clean = os.path.join(original or base, 'track03.bin')
                patched = os.path.join(work, 'track03.bin')
                patch = target if target.endswith('.xdelta') else target + '.xdelta'
                log('creando el parche...')
                if shutil.which('xdelta3'):
                    subprocess.run(['xdelta3', '-f', '-e', '-9', '-s', clean, patched, patch], check=True)
                else:
                    vcdiff.write(clean, patched, patch)
                shutil.rmtree(work)
                log('Parche listo: %s (%.1f MB). Se aplica al track03.bin japonés.'
                    % (patch, os.path.getsize(patch) / 1e6))
            else:
                log('Disco listo en ' + work)
        except Exception as e:                      # reported in the page
            self.job['ok'] = False
            log('Falló: %s' % e)
        finally:
            self.job['running'] = False


def folder_of(path):
    """A GDI given as its folder, its .gdi file or its track03.bin."""
    path = os.path.abspath(os.path.expanduser(path.strip().strip('"')))
    return os.path.dirname(path) if os.path.isfile(path) else path


def disc_files(folder):
    return sorted(f for f in os.listdir(folder)
                  if f.lower().endswith(('.gdi', '.bin', '.raw')) and os.path.isfile(os.path.join(folder, f)))


def png_bytes(image):
    out = io.BytesIO()
    image.save(out, 'PNG')
    return out.getvalue()


def obj_zip(studio, char, colour):
    """The character with its current textures as OBJ + MTL, for Blender and friends."""
    model = studio.model(char)
    name = gamedata.NAMES[char]
    mods = studio.mods()
    obj, mtl, count = ['mtllib %s.mtl' % name], [], 0
    for part in model['parts']:
        obj.append('o bone_%02d' % part['bone'])
        for group in part['groups']:
            obj.append('usemtl tex_%02d' % group['tex'])
            v = group['v']
            for i in range(0, len(v), 8):
                obj.append('v %s %s %s\nvn %s %s %s\nvt %s %s' % (*v[i:i + 6], v[i + 6], v[i + 7]))
            for i in range(0, len(v) // 8, 3):
                a, b, c = count + i + 1, count + i + 2, count + i + 3
                obj.append('f %d/%d/%d %d/%d/%d %d/%d/%d' % (a, a, a, b, b, b, c, c, c))
            count += len(v) // 8
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for number, item in enumerate(model['colours'][colour]):
            mtl.append('newmtl tex_%02d\nKd 1 1 1\nmap_Kd %s.png\nmap_d %s.png' % (number, item['hash'], item['hash']))
            path = mods.get(item['hash'])
            image = Image.open(path) if path else studio.character_texture('original', char, colour, number)
            z.writestr(item['hash'] + '.png', png_bytes(image))
        z.writestr(name + '.obj', '\n'.join(obj))
        z.writestr(name + '.mtl', '\n'.join(mtl))
    return out.getvalue()


STUDIO = Studio()
ARGS = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, body, kind='application/json', status=200, filename=None):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        if filename:
            self.send_header('Content-Disposition', 'attachment; filename="%s"' % filename)
        self.end_headers()
        self.wfile.write(body)

    def png(self, image):
        self.send(png_bytes(image), 'image/png')

    def local_only(self):
        """When serving this computer only, refuse other host names (DNS rebinding)."""
        host = (self.headers.get('Host') or '').rsplit(':', 1)[0]
        return ARGS.host != '127.0.0.1' or host in ('localhost', '127.0.0.1')

    def may_setup(self):
        return ARGS.host == '127.0.0.1'      # folders are picked from this computer only

    def do_GET(self):
        url = urlparse(self.path)
        path, query = url.path, {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if not self.local_only():
                return self.send({'message': 'host no permitido'}, status=403)
            if path == '/':
                with open(os.path.join(HERE, 'studio.html'), 'rb') as f:
                    return self.send(f.read(), 'text/html; charset=utf-8')
            if path == '/api/state':
                saved = {}
                with contextlib.suppress(OSError, ValueError):
                    with open(SETTINGS) as f:
                        saved = json.load(f)
                return self.send({'open': bool(STUDIO.game), 'paths': STUDIO.paths or saved,
                                  'canSetup': self.may_setup(), 'characters': gamedata.NAMES})
            if path == '/api/browse':
                return self.send(self.browse(query.get('path') or os.path.expanduser('~')))
            if STUDIO.game is None:
                return self.send({'message': 'primero abre un disco'}, status=409)
            if path == '/api/mods':
                return self.send({k: os.path.getmtime(v) for k, v in STUDIO.mods().items()})
            m = re.fullmatch(r'/mod/([0-9a-f]{8})\.png', path)
            if m:
                with open(STUDIO.mods()[m[1]], 'rb') as f:
                    return self.send(f.read(), 'image/png')
            m = re.fullmatch(r'/api/model/(\d+)', path)
            if m:
                return self.send(STUDIO.model(int(m[1])))
            m = re.fullmatch(r'/tex/char/(base|original)/(\d+)/(\d+)/(\d+)\.png', path)
            if m:
                return self.png(STUDIO.character_texture(m[1], int(m[2]), int(m[3]), int(m[4])))
            m = re.fullmatch(r'/api/textures/(\w+)', path)
            if m:
                return self.send(STUDIO.menu_list(m[1]))
            m = re.fullmatch(r'/tex/menu/(base|original)/(\d+)\.png', path)
            if m:
                disc = STUDIO.game.base if m[1] == 'base' else STUDIO.game.original
                return self.png(gamedata.picture(*STUDIO.menu_data(disc, int(m[2]))))
            m = re.fullmatch(r'/api/obj/(\d+)/(\d+)\.zip', path)
            if m:
                char = int(m[1])
                return self.send(obj_zip(STUDIO, char, int(m[2])), 'application/zip',
                                 filename=gamedata.NAMES[char] + '.zip')
            if path == '/api/scenes':
                return self.send({'scenes': STUDIO.scenes(), 'original': bool(STUDIO.paths['original'])})
            m = re.fullmatch(r'/api/scene/([0-9a-f]{8})', path)
            if m:
                return self.send(STUDIO.scene(int(m[1], 16)))
            m = re.fullmatch(r'/box/(base|original|png)/([0-9a-f]{8})_(\d+)\.png', path)
            if m:
                off, number = int(m[2], 16), int(m[3])
                if m[1] == 'png':
                    with open(STUDIO.dialogue_path(off, number, 'png'), 'rb') as f:
                        return self.send(f.read(), 'image/png')
                return self.png(STUDIO.dialogue_box(m[1], off, number))
            if path == '/api/job':
                return self.send(STUDIO.job)
            self.send({'message': 'no existe'}, status=404)
        except (OSError, KeyError, IndexError, TypeError, ValueError) as e:
            self.send({'message': str(e)}, status=400)

    def browse(self, path):
        if not self.may_setup():
            raise ValueError('desactivado')
        path = os.path.abspath(os.path.expanduser(path))
        folders = []
        with contextlib.suppress(OSError):
            folders = sorted((n for n in os.listdir(path)
                              if not n.startswith('.') and os.path.isdir(os.path.join(path, n))), key=str.lower)
        return {'path': path, 'parent': os.path.dirname(path), 'folders': folders,
                'gdi': os.path.exists(os.path.join(path, 'track03.bin'))}

    def do_POST(self):
        # Other web pages cannot send these content types without a preflight, never granted.
        kind = self.headers.get('Content-Type')
        try:
            if not self.local_only() or kind not in ('application/json', 'image/png'):
                return self.send({'message': 'petición no permitida'}, status=403)
            length = int(self.headers['Content-Length'])
            if length > 16 << 20:
                raise ValueError('demasiado grande')
            body = self.rfile.read(length)
            url = urlparse(self.path)
            if kind == 'image/png':
                m = re.fullmatch(r'/api/mod/([0-9a-f]{8})', url.path)
                if not m or STUDIO.game is None:
                    raise ValueError('petición desconocida')
                STUDIO.save_mod(m[1], unquote(parse_qs(url.query).get('group', [''])[0]), body)
                return self.send({'ok': True})
            data = json.loads(body)
            if url.path == '/api/open':
                if not self.may_setup():
                    raise ValueError('las carpetas se fijan al arrancar el programa')
                STUDIO.open(data['base'], data.get('original') or None, data.get('project') or None)
                with contextlib.suppress(OSError):
                    with open(SETTINGS, 'w') as f:
                        json.dump(STUDIO.paths, f)
                return self.send({'ok': True})
            if STUDIO.game is None:
                raise ValueError('primero abre un disco')
            if url.path == '/api/preview':
                return self.png(dialogs.render(data['text']))
            if url.path == '/api/remove':
                STUDIO.remove_mod(str(data['hash']))
                return self.send({'ok': True})
            if url.path == '/api/opening':
                STUDIO.opening(data.get('line', ''), [str(s) for s in data.get('story', [''] * 5)][:5])
                return self.send({'ok': True})
            if url.path == '/api/export':
                if not self.may_setup():          # choosing where to write is setup too
                    data['target'] = os.path.join(STUDIO.project, 'export',
                                                  'gdi' if data['kind'] == 'gdi' else 'mi-parche.xdelta')
                STUDIO.export(data['kind'], data['target'])
                return self.send({'ok': True})
            off = int(data['block'], 16)
            if off not in DIALOGUES:
                raise ValueError('bloque desconocido')
            if url.path == '/api/check':
                return self.send(STUDIO.fits(off))
            if url.path == '/api/save':
                number = int(data['n'])
                if number not in DIALOGUES[off]:
                    raise ValueError('diálogo desconocido')
                path = STUDIO.dialogue_path(off, number, 'txt')
                if data['text'].strip():
                    with open(path, 'w', encoding='utf-8') as f:
                        f.write(data['text'])
                elif os.path.exists(path):
                    os.remove(path)
                return self.send({'ok': True})
            self.send({'message': 'no existe'}, status=404)
        except Exception as e:              # a bad file or path: tell the page
            self.send({'ok': False, 'message': str(e)}, status=400)


def main():
    global ARGS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('base', nargs='?')
    ap.add_argument('--original')
    ap.add_argument('--project')
    ap.add_argument('--pack', action='append', default=[], help='extra read-only folder of <hash>.png')
    ap.add_argument('--port', type=int, default=8770)
    ap.add_argument('--host', default='127.0.0.1', help='0.0.0.0 lets other machines in your network in')
    ap.add_argument('--no-browser', action='store_true')
    ARGS = ap.parse_args()
    STUDIO.packs = [os.path.abspath(p) for p in ARGS.pack]
    if ARGS.base:
        STUDIO.open(ARGS.base, ARGS.original, ARGS.project)
    server = ThreadingHTTPServer((ARGS.host, ARGS.port), Handler)
    url = 'http://localhost:%d/' % ARGS.port
    print('Justice Studio en', url, '- cierra esta ventana para salir', flush=True)
    if not ARGS.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()


if __name__ == '__main__':
    main()
