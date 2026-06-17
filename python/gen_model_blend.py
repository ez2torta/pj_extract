"""Assembled .blend builder for pj_extract.

Copyright (c) 2026 pomegd

This file is part of the pj_extract distribution but is licensed separately
from the C source tree due to its dependency on Blender's `bpy` module.

This program is free software: you can redistribute it and/or modify it under
the terms of the GNU General Public License as published by the Free Software
Foundation, either version 3 of the License, or (at your option) any later
version.

This program is distributed in the hope that it will be useful, but WITHOUT ANY
WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A
PARTICULAR PURPOSE. See the GNU General Public License for more details.

You should have received a copy of the GNU General Public License along with
this program. If not, see <https://www.gnu.org/licenses/>.
See `LICENSE-GPL.txt` in the distribution root.
"""
import bpy, json, re, ast, sys
from pathlib import Path

try:
    import addon_utils
except Exception:
    addon_utils = None

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
if not argv:
    print("usage: blender -b -P gen_model_blend.py -- <model_dir> [out.blend]")
    sys.exit(1)
CHAR = Path(argv[0]).resolve()    # absolute so the addon resolves Textures/ correctly
OUT_BLEND = (Path(argv[1]).resolve() if len(argv) > 1 and argv[1] else (CHAR / "model.blend"))
MODE = (argv[2] if len(argv) > 2 else "principled").lower()   # default principled; mtoon is hidden

BASE_OVERRIDE = {0: 16, 4: 17, 7: 18}   # mesh-less joints 16/17/18 = head / left shoulder / right shoulder


def enable_addon(key):
    if addon_utils is None:
        return None
    for m in addon_utils.modules():
        if key in m.__name__.lower():
            try:
                addon_utils.enable(m.__name__, default_set=True, persistent=True)
                return m.__name__
            except Exception as e:
                print(f"[gen_model_blend] enable {m.__name__} failed: {e}")
    return None


naomi = enable_addon("naomi")
if not naomi or not hasattr(bpy.ops.import_scene, "naomilib"):
    print("ERROR: NaomiLib addon (NaomiMod/blender-NaomiLib) not found.\n"
          "       It is required to open the extracted models. Install it into Blender and retry.\n"
          "       https://github.com/NaomiMod/blender-NaomiLib")
    sys.exit(2)
print(f"[gen_model_blend] NaomiLib addon: {naomi}")

vrm = enable_addon("vrm") if MODE == "mtoon" else None
if MODE == "mtoon" and not vrm:
    print("[gen_model_blend] VRM addon not found; falling back to principled")
    MODE = "principled"
print(f"[gen_model_blend] material mode = {MODE}" + (f" (vrm: {vrm})" if vrm else ""))

# bones.json present -> character (reparent + skin); absent -> static assembly (stages etc.).
bj = CHAR / "bones.json"
STATIC = not bj.exists()
bb = {}
OVR = {}
_cache = {}
if STATIC:
    print("[gen_model_blend] no bones.json -> static assembly mode "
          "(stages etc.: import + texture only; keep each mesh's centroid placement)")
else:
    info = json.loads(bj.read_text(encoding="utf-8"))
    bb = {b["idx"]: b for b in info["bones"] if "error" not in b}
    OVR = {c: p for c, p in BASE_OVERRIDE.items() if c in bb and p in bb}


def parent_of(i):
    return OVR.get(i, bb[i]["parent_idx"])


def wp(i):
    if i in _cache:
        return _cache[i]
    b = bb[i]; t = b["translation"]; p = parent_of(i)
    _cache[i] = tuple(t) if (p == -1 or p not in bb) else tuple(a + b2 for a, b2 in zip(wp(p), t))
    return _cache[i]
for i in bb:
    wp(i)

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)

# --- import meshes (cleanup off so multiple imports accumulate) ---
# rigged (character) = mesh_NN.bin; bidx maps to a bone.
# static (stage / mgedmdl / ugmedmdl / mgdata etc.) = import every *.bin in the folder
# (works for mesh_NN.bin and <prefix>_mNN.bin alike).
bin_files = sorted(CHAR.glob("mesh_*.bin")) if not STATIC else sorted(CHAR.glob("*.bin"))
imported = {}
for k, mf in enumerate(bin_files):
    if STATIC:
        bidx = k
    else:
        m = re.match(r"mesh_(\d+)", mf.name)
        if not m:
            continue
        bidx = int(m.group(1))
    before = set(bpy.data.objects.keys())
    try:
        bpy.ops.import_scene.naomilib(filepath=str(mf), setting_cleanup=False)
    except Exception as e:
        print(f"  import {mf.name} err: {e}")
        continue
    objs = [bpy.data.objects[n] for n in (set(bpy.data.objects.keys()) - before)
            if bpy.data.objects[n].type == "MESH"]
    imported.setdefault(bidx, []).extend(objs)


def tex_png(mat):
    """TexID path from the tail of naomi_params_id -> actual PNG path (None if absent)."""
    pid = mat.get("naomi_params_id")
    if not pid:
        return None
    try:
        texpath = ast.literal_eval(pid)[3]
    except Exception:
        mm = re.search(r"TexID_\d+", str(pid)); texpath = mm.group(0) if mm else None
    if not texpath:
        return None
    mm = re.search(r"TexID_\d+", texpath)
    if not mm:
        return None
    png = CHAR / "Textures" / (mm.group(0) + ".png")
    return png if png.exists() else None


def setup_principled(mat):
    png = tex_png(mat)
    if not png:
        return False
    img = bpy.data.images.load(str(png), check_existing=True)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if not bsdf:
        return False
    tex = nt.nodes.new("ShaderNodeTexImage"); tex.image = img; tex.location = (-400, 0)
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    if "Alpha" in bsdf.inputs:
        nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
    try:
        mat.blend_method = "HASHED"
    except Exception:
        pass
    return True


def setup_mtoon(mat):
    png = tex_png(mat)
    try:
        bpy.ops.vrm.convert_material_to_mtoon1(material_name=mat.name)
    except Exception as e:
        print(f"  mtoon convert err {mat.name}: {e}")
        return False
    try:
        m1 = mat.vrm_addon_extension.mtoon1
        m1.enabled = True   # turn on "Enable VRM MToon Material"
        if png:
            img = bpy.data.images.load(str(png), check_existing=True)
            m1.pbr_metallic_roughness.base_color_texture.index.source = img
            m1.alpha_mode = "MASK"
            try:
                m1.alpha_cutoff = 0.5
            except Exception:
                pass
    except Exception as e:
        print(f"  mtoon setup err {mat.name}: {e}")
        return False
    return True


setup = setup_mtoon if MODE == "mtoon" else setup_principled
done = sum(1 for mat in list(bpy.data.materials) if setup(mat))

# --- armature + placement + skinning (character only; static keeps the addon's centroid placement) ---
if not STATIC:
    bpy.ops.object.armature_add(enter_editmode=True, location=(0, 0, 0))
    arm_obj = bpy.context.object; arm_obj.name = f"{CHAR.name}_arm"
    arm = arm_obj.data
    for eb in list(arm.edit_bones):
        arm.edit_bones.remove(eb)
    ebi = {}
    for i in bb:
        eb = arm.edit_bones.new(f"bone_{i:02d}")
        x, y, z = wp(i)
        eb.head = (-x, z, y); eb.tail = (-x, z, y + 1.0)   # map (-x,z,y)
        ebi[i] = eb
    for i in bb:
        p = parent_of(i)
        if p in ebi:
            ebi[i].parent = ebi[p]
    bpy.ops.object.mode_set(mode="OBJECT")

    for bidx, objs in imported.items():
        x, y, z = wp(bidx)
        for o in objs:
            o.location.x += -x; o.location.y += z; o.location.z += y
            o.parent = arm_obj
            vg = o.vertex_groups.new(name=f"bone_{bidx:02d}")
            vg.add(list(range(len(o.data.vertices))), 1.0, "REPLACE")
            o.modifiers.new("Armature", "ARMATURE").object = arm_obj
bpy.context.view_layer.update()

OUT_BLEND.parent.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=str(OUT_BLEND))
print(f"[gen_model_blend] {CHAR.name}: {len(imported)} mesh-groups, {done} {MODE} mats, "
      f"{'static' if STATIC else 'rigged'} -> {OUT_BLEND}")
