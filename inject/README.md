# inject: put a Flycast texture pack into the GDI

Takes `<flycast hash>.png` files and writes them into a **copy** of the
Japanese GDI (product T1221M). The originals are never modified.

```sh
docker build -t pj-inject inject/
docker run --rm -v /path/to/work:/w -v "$PWD/inject":/inject:ro pj-inject \
  python -B /inject/pj_inject.py /w/gdi_orig /w/gdi_mod /w/pack [/w/more_packs...] \
  [--preview /w/preview]
```

## How it works
* A PNG is found on the disc by computing Flycast's hash over the AFS data.
* Entries are decompressed (`lz.py`), textures re-encoded in the original
  format (`tex.py`), recompressed, and written back with EDC/ECC fixed.
* A shrunk entry keeps its original declared size: the game hangs otherwise.

## Limits
* Textures keep their original size and format; VQ is lossy (256 2x2 blocks).
* An entry that no longer fits its slot is reported as `TOO BIG` and skipped.
* Square twiddled textures only (16bpp or VQ); no paletted textures.
* The hash must match the disc data byte for byte. To put a PNG on a texture
  whose hash differs (e.g. the Japanese opening text, `a9ea33f8`, instead of
  the English `f7775bd7`), copy it under that name into an extra pack folder.

## Captions for the Japanese opening
The opening line is drawn from three 256x64 rows of texture `a9ea33f8`, shown
side by side (288x24 pixels on a 640x480 screen). `make_line.py` lays a phrase
out that way; put the result in an extra pack folder:

```sh
python -B /inject/make_line.py "YOUR PHRASE" -o /w/pack_opening/a9ea33f8.png
python -B /inject/make_line.py --story "LINE 1" "LINE 2" "LINE 3" "LINE 4" "LINE 5" \
  -o /w/pack_opening/612a0a62.png
```

## Story dialogues (`dialogs.py`)

Dialogue boxes are 384x112 pictures (the balloon shows the first 352 columns).

```sh
# all dialogues of a disc as PNGs (NAMES: udcsdm folder from pj_extract, Japanese disc)
python dialogs.py export /w/gdi /x/udcsdm /w/dialogs

# FOLDER: <offset>_<n>.png and/or <offset>_<n>.txt; {word} comes out blue
python dialogs.py inject /w/gdi /w/out /w/my_dialogs
```

## Building on top of another translation

Apply its patch first, then inject over that disc, passing the untouched
Japanese one with `--original` (textures are located there, and it gives each
block its full space):

```sh
python dialogs.py inject /w/translated /w/step1 /w/my_dialogs --original /w/japanese
python pj_inject.py /w/step1 /w/final /w/pack --original /w/japanese
xdelta3 -e -s /w/japanese/track03.bin /w/final/track03.bin our-patch.xdelta
```

## Web model viewer (`viewer/`)

```sh
python viewer/build.py /x/model /w/visor --catalog /w/catalog/texturas/model --pack /w/pack
python -m http.server -d /w/visor   # http://localhost:8000
```

Turn characters around, switch colours, drop a PNG on a texture to try it on.

## Dialogue editor (`editor.py`), no Docker needed

Needs Python 3.9 or newer. The launcher installs numpy, pillow and xxhash into
a local `.venv` the first time.

```sh
./run.sh /path/to/translated-gdi --original /path/to/japanese-gdi            # Linux, macOS
run.bat C:\games\translated-gdi --original C:\games\japanese-gdi             # Windows
```

It opens http://localhost:8770. Edits are saved in `mis_dialogos/`, and "Armar
disco" writes the patched GDI to `disco_con_dialogos/` (about 1.2 GB). Add
`--viewer FOLDER` to serve the 3D model viewer too.

Only the viewer's data needs pj_extract's output; `pj_extract.exe` is a Windows
program, so on Linux and macOS run it with Wine, or copy an already built viewer
folder from another machine.
