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
