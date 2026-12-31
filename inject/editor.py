#!/usr/bin/env python3
"""Local web editor for the story-mode dialogues.

  editor.py BASE_GDI [--original JP_GDI] [--edits DIR] [--out DIR] [--viewer DIR]

BASE_GDI is the disc to build on (Japanese, or already translated; then give the
Japanese one too with --original). Texts are saved as <block>_<n>.txt in
--edits, the same files `dialogs.py inject` reads. "Armar disco" writes a
patched copy to --out. --viewer also serves a folder made by viewer/build.py.
"""
import argparse
import contextlib
import functools
import io
import json
import mimetypes
import os
import re
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import corpus
import dialogs
import lz
from disc import Track

ARGS = None
INDEX = dialogs.dialogue_index()
LOCK, BUILD = threading.Lock(), threading.Lock()


def read_block(folder, off):
    with LOCK:
        track = Track(os.path.join(folder, 'track03.bin'))
        lba, size = track.files[corpus.STORY]
        return track.read(lba, off, min(0x120000, size - off))


@functools.lru_cache(maxsize=24)
def plain_block(folder, off):
    return lz.decompress(read_block(folder, off), 1 << 21, zeros=True)


def edit_path(off, q, ext):
    return os.path.join(ARGS.edits, '%08x_%d.%s' % (off, q, ext))


def scene(off):
    found = []
    for q in INDEX[off]:
        text = ''
        if os.path.exists(edit_path(off, q, 'txt')):
            with open(edit_path(off, q, 'txt'), encoding='utf-8') as f:
                text = f.read()
        found.append({'n': q, 'text': text, 'png': os.path.exists(edit_path(off, q, 'png'))})
    return found


def edited():
    """{block: number of edited dialogues}"""
    count = {}
    for name in {os.path.splitext(n)[0] for n in os.listdir(ARGS.edits) if n.endswith(('.txt', '.png'))}:
        m = re.fullmatch(r'([0-9a-f]{8})_(\d+)', name)
        if m:
            count[m[1]] = count.get(m[1], 0) + 1
    return count


def boxes_of(off):
    from PIL import Image
    boxes = {}
    for item in scene(off):
        if item['text']:
            boxes[item['n']] = dialogs.render(item['text'])
        elif item['png']:
            boxes[item['n']] = Image.open(edit_path(off, item['n'], 'png')).convert('RGBA')
    return boxes


def check(off):
    boxes = boxes_of(off)
    if not boxes:
        return {'message': 'Esta escena no tiene cambios.', 'ok': True}
    original = Track(os.path.join(ARGS.original, 'track03.bin')) if ARGS.original else None
    packed, before, room = dialogs.pack_block(read_block(ARGS.base, off), boxes, original, off)
    need = before if packed is None else len(packed)
    return {'ok': need <= room, 'message': '%s: ocupa %d de %d bytes' % (
        'Cabe' if need <= room else 'NO CABE (acorta los textos)', need, room)}


def build():
    if not BUILD.acquire(blocking=False):
        return {'ok': False, 'message': 'Ya se está armando.'}
    try:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            dialogs.inject(argparse.Namespace(base=ARGS.base, output=ARGS.out, folder=ARGS.edits,
                                              original=ARGS.original, preview=None))
        report = out.getvalue().strip()
        return {'ok': 'TOO BIG' not in report and 'cannot read' not in report,
                'message': report + '\nDisco listo en ' + os.path.abspath(ARGS.out)}
    finally:
        BUILD.release()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, body, kind='application/json', status=200):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def png(self, image):
        buf = io.BytesIO()
        image.save(buf, 'PNG')
        self.send(buf.getvalue(), 'image/png')

    def do_GET(self):
        path = self.path.split('?')[0]
        try:
            if path == '/':
                with open(os.path.join(dialogs.HERE, 'editor.html'), 'rb') as f:
                    return self.send(f.read(), 'text/html; charset=utf-8')
            if path == '/api/scenes':
                done = edited()
                return self.send({'scenes': [['%08x' % o, len(q), done.get('%08x' % o, 0)]
                                             for o, q in sorted(INDEX.items())],
                                  'original': bool(ARGS.original), 'viewer': bool(ARGS.viewer)})
            m = re.fullmatch(r'/api/scene/([0-9a-f]{8})', path)
            if m:
                return self.send(scene(int(m[1], 16)))
            m = re.fullmatch(r'/box/(base|original)/([0-9a-f]{8})_(\d+)\.png', path)
            if m:
                folder = ARGS.base if m[1] == 'base' else ARGS.original
                off, q = int(m[2], 16), int(m[3])
                data = plain_block(folder, off)[q * dialogs.BYTES:(q + 1) * dialogs.BYTES]
                return self.png(dialogs.decode(data))
            m = re.fullmatch(r'/box/png/([0-9a-f]{8})_(\d+)\.png', path)
            if m:
                with open(edit_path(int(m[1], 16), int(m[2]), 'png'), 'rb') as f:
                    return self.send(f.read(), 'image/png')
            if ARGS.viewer and path.startswith('/visor'):
                if path == '/visor':
                    self.send_response(301)
                    self.send_header('Location', '/visor/')
                    return self.end_headers()
                root = os.path.realpath(ARGS.viewer)
                wanted = os.path.realpath(os.path.join(root, path[len('/visor/'):] or 'index.html'))
                if wanted.startswith(root + os.sep):
                    with open(wanted, 'rb') as f:
                        return self.send(f.read(), mimetypes.guess_type(wanted)[0] or 'application/octet-stream')
            self.send({'message': 'no existe'}, status=404)
        except (OSError, KeyError, TypeError, ValueError) as e:
            self.send({'message': str(e)}, status=404)

    def do_POST(self):
        # other web pages cannot send JSON here without a preflight, which is never granted
        if self.headers.get('Content-Type') != 'application/json':
            return self.send({'message': 'se espera JSON'}, status=415)
        try:
            data = json.loads(self.rfile.read(min(int(self.headers['Content-Length']), 20000)))
            if self.path == '/api/preview':
                return self.png(dialogs.render(data['text']))
            if self.path == '/api/build':
                return self.send(build())
            off = int(data['block'], 16)
            if off not in INDEX:
                raise ValueError('bloque desconocido')
            if self.path == '/api/check':
                return self.send(check(off))
            if self.path == '/api/save':
                q = int(data['n'])
                if q not in INDEX[off]:
                    raise ValueError('diálogo desconocido')
                path = edit_path(off, q, 'txt')
                if data['text'].strip():
                    with open(path, 'w', encoding='utf-8') as f:
                        f.write(data['text'])
                elif os.path.exists(path):
                    os.remove(path)
                return self.send({'ok': True})
            self.send({'message': 'no existe'}, status=404)
        except (OSError, KeyError, TypeError, ValueError) as e:
            self.send({'ok': False, 'message': str(e)}, status=400)


def main():
    global ARGS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('base')
    ap.add_argument('--original')
    ap.add_argument('--edits', default='mis_dialogos')
    ap.add_argument('--out', default='disco_con_dialogos')
    ap.add_argument('--viewer')
    ap.add_argument('--port', type=int, default=8770)
    ap.add_argument('--host', default='127.0.0.1', help='0.0.0.0 lets other machines in your network in')
    ap.add_argument('--no-browser', action='store_true')
    ARGS = ap.parse_args()
    for folder in filter(None, (ARGS.base, ARGS.original)):
        if not os.path.exists(os.path.join(folder, 'track03.bin')):
            raise SystemExit('no track03.bin in ' + folder)
    if os.path.realpath(ARGS.out) in {os.path.realpath(f) for f in (ARGS.base, ARGS.original) if f}:
        raise SystemExit('--out must not be one of the source discs')
    os.makedirs(ARGS.edits, exist_ok=True)
    server = ThreadingHTTPServer((ARGS.host, ARGS.port), Handler)
    url = 'http://localhost:%d/' % ARGS.port
    print('Editor listo en', url, '(Ctrl+C para cerrar)', flush=True)
    if not ARGS.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    with contextlib.suppress(KeyboardInterrupt):
        server.serve_forever()


if __name__ == '__main__':
    main()
