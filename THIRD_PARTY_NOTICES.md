# Third-Party Notices

This distribution contains the following third-party components.

---

## stb_image_write

- Author: Sean Barrett
- Upstream: https://github.com/nothings/stb
- Used file: `include/stb_image_write.h` (statically included in `pj_extract.exe`)
- Purpose: PNG writer

`stb` is dual-licensed under MIT or Public Domain. This product uses it under
the MIT alternative; the original license text follows.

```
MIT License
Copyright (c) 2017 Sean Barrett

Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies
of the Software, and to permit persons to whom the Software is furnished to do
so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

---

## Blender / bpy (used by `gen_model_blend.py` only)

- Upstream: https://www.blender.org/
- License: GNU General Public License v2.0 or later (with portions GPLv3)

`python/gen_model_blend.py` imports Blender's `bpy` module and is executed in
Blender's Python interpreter as a `--background` script. Because it depends on
GPL-licensed `bpy`, `gen_model_blend.py` itself is distributed under the **GNU
General Public License v3.0 or later** — see `LICENSE-GPL.txt` and the file
header. Blender is not redistributed with this product; users must install it
separately.

`pj_extract.exe` itself does **not** link against any GPL-licensed code. It
invokes the Blender executable as a separate subprocess (process invocation,
not linking), which is not considered a derivative work under the GPL FAQ.

---

## Blender NaomiLib Addon (runtime dependency of `gen_model_blend.py`)

- Upstream: https://github.com/NaomiMod/blender-NaomiLib

`gen_model_blend.py` calls the separately-installed Blender NaomiLib addon (via
its `import_scene.naomilib` operator) at runtime to load the extracted mesh
data. The addon is **not** bundled or redistributed with this product, and none
of its source is incorporated; the user installs it into Blender themselves. If
the addon is absent, the `.blend` build step is skipped.
