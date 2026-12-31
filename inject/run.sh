#!/bin/sh
# Linux / macOS: ./run.sh [BASE_GDI] [options of studio.py]
here=$(cd "$(dirname "$0")" && pwd)
[ -d "$here/.venv" ] || { python3 -m venv "$here/.venv" && "$here/.venv/bin/pip" install -q -r "$here/requirements.txt"; } || { rm -rf "$here/.venv"; exit 1; }
exec "$here/.venv/bin/python" -B "$here/studio.py" "$@"
