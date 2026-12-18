# =============================================================================
# Retrievers on the Hilltop (umbc_campus) — SuperTuxKart track build script
#
# Single source of truth for the track. Deterministic + idempotent:
#   headless:   blender -b -P build_track.py
#   live MCP:   python3 tools/bmcp.py exec "exec(open('.../build_track.py').read())"
#
# Everything is generated from the constants/control points below. Re-running
# deletes previously generated objects (prefix 'umbcgen_') and rebuilds.
#
# Coordinate system: Blender Z-up, +X east, +Y north, 1 unit ~ 1 m.
# The exporter converts axes automatically — never hand-swap Y/Z anywhere.
# =============================================================================

import bpy
import math
import os
import json
import shutil
import tempfile
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import delaunay_2d_cdt

# ----------------------------------------------------------------------------- config
TRACK_ID    = "umbc_campus"
PREFIX      = "umbcgen_"
TRACK_NAME  = "Retrievers on the Hilltop"
DESIGNER    = "Hamza Nasher-Alneam"

try:
    HERE = os.path.dirname(os.path.abspath(__file__))
except NameError:  # exec'd through the MCP socket
    HERE = os.path.abspath(os.path.join("tracks", "umbc_campus"))

# Shared stk-assets textures are read from the installed game's data dir.
ASSETS      = "/usr/share/supertuxkart/data"
# Export goes to the project folder; install = copy to the game's addons dir.
EXPORT_DIR  = os.path.join(HERE, "export")
INSTALL_DIR = os.path.expanduser(
    "~/.local/share/supertuxkart/addons/tracks/" + TRACK_ID)
TEXTURE_DIR = os.path.join(HERE, "textures")

GROUND_Z    = -0.95         # campus ground plane (kept in sync with BASE_Z)
# Row spacing.  The campus has 8 m hairpins, and a 4 m chord on an 8 m radius
# is coarse enough to show as a faceted, stepped kerb, so sample the road at
# 2 m (STK handles 1500 driveline quads fine and it doubles the rescue nodes).
ROAD_DS     = 2.0

# ----------------------------------------------------------------------------- cleanup
def clean_scene():
    """Delete all generated objects + startup junk; purge orphaned datablocks."""
    global SURFACE
    removed = 0
    SURFACE = None
    _MAT_CACHE.clear()
    _IMG_CACHE.clear()
    _OCC.clear()
    _BLOCK_GRID.clear()
    GEO.clear()
    ROUTES.clear()
    _EXTRA_PTS.clear()
    _WATER.clear()
    _ROUTE_PTS[:] = 0.0
    del _LAST_ROWS[:]
    del _BLOCK[:]
    del _FLOATERS[:]
    del _CLIFFS[:]
    del _BUILDING_QA[:]
    _DECAL_GRID.clear()
    _ROUTE_GRID.clear()
    scene = bpy.context.scene
    for name in ("Cube", "Light", "Camera"):
        ob = scene.objects.get(name)
        if ob is not None:
            bpy.data.objects.remove(ob, do_unlink=True)
            removed += 1
    for ob in list(scene.objects):
        if ob.name.startswith(PREFIX):
            bpy.data.objects.remove(ob, do_unlink=True)
            removed += 1
    for blocks in (bpy.data.meshes, bpy.data.materials, bpy.data.images,
                   bpy.data.curves, bpy.data.armatures):
        for block in list(blocks):
            if block.name.startswith(PREFIX) and block.users == 0:
                blocks.remove(block)
    print("[clean] removed %d objects" % removed)

# ----------------------------------------------------------------------------- scene properties
def set_scene_properties():
    s = bpy.context.scene
    props = {
        "is_stk_track": "true",
        "name": TRACK_NAME,
        "code": TRACK_ID,
        "track_version": 7,            # int — read directly by writeTrackFile
        "groups": "standard",
        "designer": DESIGNER,
        "music": "kart_grand_prix.music",
        "screenshot": "screenshot.jpg",
        "sky_type": "box",
        # sky_texture1=north 2=top 3=bottom 4=east 5=west 6=south
        "sky_texture1": "generic_lightblue_skybox_north.png",
        "sky_texture2": "generic_lightblue_skybox_top.png",
        "sky_texture3": "generic_lightblue_skybox_bottom.png",
        "sky_texture4": "generic_lightblue_skybox_east.png",
        "sky_texture5": "generic_lightblue_skybox_west.png",
        "sky_texture6": "generic_lightblue_skybox_south.png",
        "camera_far": "3200.0",
        "smooth_normals": "false",
        "default_num_laps": 2,
        "shadows": "true",
        "duringday": "day",
        "fog": "false",
        "is_wip_track": "false",
        "arena": "false",
        "soccer": "false",
        "ctf": "false",
        "cutscene": "false",
        "reverse": "false",
        "precalculate_tangents": "false",
        "start_karts_per_row": "3",
        "start_forwards_distance": "1.5",
        "start_sidewards_distance": "1.8",
        "start_upwards_distance": "0.1",
    }
    for k, v in props.items():
        s[k] = v
    print("[props] scene properties set")

# ----------------------------------------------------------------------------- materials
_MAT_CACHE = {}
_IMG_CACHE = {}

def _load_image(path):
    key = os.path.abspath(path)
    if key in _IMG_CACHE:
        return _IMG_CACHE[key]
    # Reuse an already-loaded datablock for the same file (prevents
    # .001/.002 duplicates piling up across rebuilds in the live session).
    for im in bpy.data.images:
        try:
            if im.filepath and os.path.abspath(bpy.path.abspath(im.filepath)) == key:
                _IMG_CACHE[key] = im
                return im
        except Exception:
            pass
    img = bpy.data.images.load(key)
    _IMG_CACHE[key] = img
    return img

def stk_material(name, image_path, zipper=False, water=False):
    """Material the STK exporters understand: node named 'Principled BSDF'
    with an Image Texture linked to Base Color. The image *basename* is what
    ends up in the .spm / materials.xml."""
    if name in _MAT_CACHE:
        return _MAT_CACHE[name]
    mat = bpy.data.materials.new(PREFIX + name)
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (400, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.name = "Principled BSDF"
    bsdf.location = (100, 0)
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.location = (-250, 0)
    tex.image = _load_image(image_path)
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    if zipper:
        mat["zipper"] = "yes"
        mat["zipper_duration"] = 2.5
        mat["zipper_max_speed_increase"] = 12.0
        mat["zipper_fade_out_time"] = 2.5
        mat["zipper_speed_gain"] = 4.5
        mat["zipper_min_speed"] = -1.0
    if water:
        mat["water_splash"] = "yes"
    _MAT_CACHE[name] = mat
    return mat

def _water_reset_material(image_path):
    """Pond surface: driving on it rescues the kart (<reset/>) instead of
    leaving it stuck at the bottom of the bowl."""
    key = "water_reset"
    if key in _MAT_CACHE:
        return _MAT_CACHE[key]
    mat = stk_material(key, image_path, water=True)
    mat["reset"] = "yes"
    mat["falling_effect"] = "yes"
    mat["water_splash"] = "yes"
    return mat

def build_materials():
    T = lambda f: os.path.join(ASSETS, "textures", f)
    G = lambda f: os.path.join(TEXTURE_DIR, f)
    gen_procedural_textures()
    gen_sign_textures()
    gen_campus_textures()
    mats = {
        "road":     stk_material("road", G("asphalt.png")),
        "road2":    stk_material("road2", G("asphalt.png")),
        "zipper":   stk_material("zipper", G("zipper_pad.png"), zipper=True),
        "grass":    stk_material("grass", G("grass_lawn.png")),
        "grass2":   stk_material("grass2", G("grass_dry.png")),
        "grass_meadow": stk_material("grass_meadow", G("grass_meadow.png")),
        "litter":   stk_material("litter", G("grass_litter.png")),
        "grass_field": stk_material("grass_field", G("grass_field.png")),
        "dirt":     stk_material("dirt", T("dirt2sand.png")),
        "water":    stk_material("water", T("oasis-water.png"), water=True),
        "water_reset": _water_reset_material(G("water_pond.png")),
        "shoulder": stk_material("shoulder", T("city_concrete.png")),
        "deck":     stk_material("deck", T("concrete_plain.png")),
        "field":    stk_material("field", G("grass_field.png")),
        "path":     stk_material("path", T("dirt.jpg")),
        "stripes":  stk_material("stripes", G("roadblock_stripes.png")),
        "cone":     stk_material("cone", G("traffic_cone.png")),
        # architecture
        "brick":    stk_material("brick", T("city_bricks.png")),
        "tan":      stk_material("tan", T("beige_bricks.jpg")),
        "concrete": stk_material("concrete", T("concrete_plain.png")),
        "glass":    stk_material("glass", G("curtain_glass.png")),
        "silver":   stk_material("silver", G("metal_panel.png")),
        "roof":     stk_material("roof", G("roof_gravel.png")),
        "white":    stk_material("white", G("plain_white.png")),
        "dark":     stk_material("dark", G("dark_metal.png")),
        "bark":     stk_material("bark", G("bark_gen.png")),
        "leaf":     stk_material("leaf", G("leaf_gen.png")),
        # signs / banners (PIL-drawn text)
        "sign_roadblock":  stk_material("sign_roadblock", G("sign_roadblock.png")),
        "sign_serious":    stk_material("sign_serious", G("sign_serious.png")),
        "sign_detour":     stk_material("sign_detour", G("sign_detour.png")),
        "sign_parking":    stk_material("sign_parking", G("sign_parking.png")),
        "sign_geese":      stk_material("sign_geese", G("sign_geese.png")),
        "sign_busstop":    stk_material("sign_busstop", G("sign_busstop.png")),
        "sign_banner":     stk_material("sign_banner", G("sign_banner.png")),
        "sign_scoreboard": stk_material("sign_scoreboard", G("sign_scoreboard.png")),
        "sign_shortcut":   stk_material("sign_shortcut", G("sign_shortcut.png")),
        # ---- campus detail pass (tools/gentex.py) -------------------------
        # facades are one storey = 8 m x 4 m, so v = z / 4 aligns the floors
        "fac_brick_red":   stk_material("fac_brick_red", G("fac_brick_red.png")),
        "fac_brick_tan":   stk_material("fac_brick_tan", G("fac_brick_tan.png")),
        "fac_brick_dark":  stk_material("fac_brick_dark", G("fac_brick_dark.png")),
        "fac_concrete":    stk_material("fac_concrete", G("fac_concrete.png")),
        "fac_glass":       stk_material("fac_glass", G("fac_glass.png")),
        "fac_panel":       stk_material("fac_panel", G("fac_panel.png")),
        "fac_white":       stk_material("fac_white", G("fac_white.png")),
        "fac_metal_rib":   stk_material("fac_metal_rib", G("fac_metal_rib.png")),
        "fac_ground":      stk_material("fac_ground", G("fac_ground.png")),
        "base_dark":       stk_material("base_dark", G("base_dark.png")),
        "roof_membrane":   stk_material("roof_membrane", G("roof_membrane.png")),
        "roof_green":      stk_material("roof_green", G("roof_green.png")),
        "roof_metal":      stk_material("roof_metal", G("roof_metal.png")),
        "pav_concrete":    stk_material("pav_concrete", G("pav_concrete.png")),
        "pav_brick":       stk_material("pav_brick", G("pav_brick.png")),
        "pav_asphalt":     stk_material("pav_asphalt", G("pav_asphalt.png")),
        "pav_court":       stk_material("pav_court", G("pav_court.png")),
        "leaf_green":      stk_material("leaf_green", G("leaf_green.png")),
        "leaf_dark":       stk_material("leaf_dark", G("leaf_dark.png")),
        "leaf_autumn":     stk_material("leaf_autumn", G("leaf_autumn.png")),
        "leaf_gold":       stk_material("leaf_gold", G("leaf_gold.png")),
        "leaf_blossom":    stk_material("leaf_blossom", G("leaf_blossom.png")),
        "needles":         stk_material("needles", G("needles.png")),
        "bark_birch":      stk_material("bark_birch", G("bark_birch.png")),
        "bronze":          stk_material("bronze", G("bronze.png")),
        "sign_names":      stk_material("sign_names", G("sign_names.png")),
        "sign_sheet":      stk_material("sign_sheet", G("sign_sheet.png")),
        "car_white":       stk_material("car_white", G("car_white.png")),
        "car_silver":      stk_material("car_silver", G("car_silver.png")),
        "car_dark":        stk_material("car_dark", G("car_dark.png")),
        "car_red":         stk_material("car_red", G("car_red.png")),
        "car_blue":        stk_material("car_blue", G("car_blue.png")),
        # traffic signal lamps (the junction that is signalised on campus)
        "lamp_red":        stk_material("lamp_red", G("lamp_red.png")),
        "lamp_amber":      stk_material("lamp_amber", G("lamp_amber.png")),
        "lamp_green":      stk_material("lamp_green", G("lamp_green.png")),
    }
    print("[mats] %d materials" % len(mats))
    return mats

# ----------------------------------------------------------------------------- procedural textures
def _hash2(x, y):
    v = math.sin(x * 12.9898 + y * 78.233) * 43758.5453
    return v - math.floor(v)


def _noise2(x, y, cell):
    """Smooth 0..1 value noise in world space (used for lawn patch masks)."""
    ix, iy = math.floor(x / cell), math.floor(y / cell)
    fx, fy = _smooth(x / cell - ix), _smooth(y / cell - iy)
    a = _hash2(ix, iy); b = _hash2(ix + 1, iy)
    c = _hash2(ix, iy + 1); d = _hash2(ix + 1, iy + 1)
    return (a + (b - a) * fx) * (1 - fy) + (c + (d - c) * fx) * fy

def gen_texture(name, w, h, fn):
    """Generate a texture procedurally (fn(x, y) -> (r,g,b,a)); save as PNG."""
    path = os.path.join(TEXTURE_DIR, name)
    if os.path.exists(path):
        return path
    os.makedirs(TEXTURE_DIR, exist_ok=True)
    img = bpy.data.images.new(PREFIX + name, w, h, alpha=True)
    px = []
    for y in range(h):
        for x in range(w):
            px.extend(fn(x, y))
    img.pixels.foreach_set(px)
    img.filepath_raw = path
    img.file_format = 'PNG'
    img.save()
    bpy.data.images.remove(img)
    return path

def gen_procedural_textures():
    # NOTE: image basenames must match the file names (they become STK
    # material names). World-scale UVs assume ~4 m per texture tile.
    def stripes(x, y):
        band = ((x + y) // 32) % 2
        return (0.95, 0.45, 0.05, 1.0) if band else (0.92, 0.92, 0.92, 1.0)

    def cone(x, y):
        if 96 <= y <= 128:
            return (0.95, 0.95, 0.95, 1.0)
        return (0.95, 0.42, 0.03, 1.0)

    def curtain(x, y):
        # glass curtain wall: blue panes with dark mullions, some lit
        mx, my = x % 32, y % 32
        if mx < 3 or my < 3:
            return (0.20, 0.22, 0.24, 1.0)
        lit = _hash2(x // 32, y // 32)
        if lit > 0.82:
            return (0.85, 0.80, 0.55, 1.0)
        b = 0.42 + 0.10 * _hash2(x, y)
        return (b - 0.12, b + 0.02, b + 0.22, 1.0)

    def panel(x, y):
        # ribbed silvery metal (stadium / Peake cladding)
        s = 0.62 + 0.22 * math.sin(x * math.pi / 8.0)
        s += 0.04 * _hash2(x, y)
        return (s, s + 0.01, s + 0.03, 1.0)

    def gravel(x, y):
        g = 0.24 + 0.12 * _hash2(x * 1.3, y * 1.7)
        return (g, g, g - 0.01, 1.0)

    def white(x, y):
        w = 0.86 + 0.05 * _hash2(x, y)
        return (w, w, w, 1.0)

    def darkm(x, y):
        g = 0.13 + 0.05 * _hash2(x, y)
        return (g, g, g + 0.01, 1.0)

    def bark(x, y):
        g = 0.30 + 0.14 * math.sin(y * 0.7 + 4.0 * _hash2(x // 6, 0)) \
            + 0.06 * _hash2(x, y)
        return (g + 0.08, g * 0.72, g * 0.45, 1.0)

    def leaf(x, y):
        h = _hash2(x * 0.9, y * 1.1)
        h2 = _hash2(x * 2.3 + 5.0, y * 1.7 + 9.0)
        if h < 0.62:
            g = 0.34 + 0.10 * h2
            return (0.16 + 0.06 * h2, g, 0.11, 1.0)     # green canopy
        if h < 0.88:
            g = 0.42 + 0.08 * h2
            return (0.22, g, 0.13, 1.0)                 # lighter crown
        return (0.36, 0.40, 0.14, 1.0)                  # sun-bleached tips

    gen_texture("roadblock_stripes.png", 256, 256, stripes)
    gen_texture("traffic_cone.png", 256, 256, cone)
    gen_texture("curtain_glass.png", 256, 256, curtain)
    gen_texture("metal_panel.png", 256, 256, panel)
    gen_texture("roof_gravel.png", 256, 256, gravel)
    gen_texture("plain_white.png", 64, 64, white)
    gen_texture("dark_metal.png", 64, 64, darkm)
    gen_texture("bark_gen.png", 128, 128, bark)
    gen_texture("leaf_gen.png", 128, 128, leaf)

    def lamp(r, g, b):
        def fn(x, y):
            k = 0.90 + 0.10 * _hash2(x, y)
            return (min(1.0, r * k), min(1.0, g * k), min(1.0, b * k), 1.0)
        return fn

    gen_texture("lamp_red.png", 32, 32, lamp(0.98, 0.10, 0.07))
    gen_texture("lamp_amber.png", 32, 32, lamp(1.00, 0.62, 0.06))
    gen_texture("lamp_green.png", 32, 32, lamp(0.16, 0.94, 0.34))
    print("[tex] procedural textures ready in %s" % TEXTURE_DIR)

# Sign textures are drawn with PIL by the system python (Blender's python
# has no PIL). Deterministic: created once, skipped when present.
_SIGNS = {
    "sign_roadblock.png": (512, 192, "#c8102e", "#ffffff",
                           ["STADIUM CLOSED", "GAME DAY",
                            "DETOUR: CAMPUS TOUR ROUTE \u2192"]),
    "sign_serious.png":   (512, 128, "#c8102e", "#ffffff",
                           ["seriously, it's closed."]),
    "sign_detour.png":    (256, 256, "#11801d", "#ffffff", ["\u2192", "DETOUR"]),
    "sign_parking.png":   (256, 192, "#0466c8", "#ffffff", ["P", "PARKING \u2192"]),
    "sign_geese.png":     (512, 128, "#d9a404", "#202020",
                           ["CAUTION: GEESE", "OWN THIS POND"]),
    "sign_busstop.png":   (512, 160, "#ffffff", "#202020",
                           ["CATONSVILLE", "NEXT BUS: NEVER", "(GAME DAY)"]),
    "sign_banner.png":    (512, 128, "#ffd100", "#202020",
                           ["16 > 1", "NEVER FORGET 2018"]),
    "sign_scoreboard.png": (512, 128, "#101010", "#ffd100",
                            ["RETRIEVERS 16 - OPPONENT 1"]),
    "sign_shortcut.png": (320, 160, "#ffd100", "#202020",
                          ["SHORTCUT", ">>"]),
}

def gen_campus_textures():
    """Call tools/gentex.py once to draw the whole campus texture set."""
    need = ["fac_brick_red.png", "sign_names.png", "leaf_autumn.png",
            "bronze.png", "car_white.png"]
    if all(os.path.exists(os.path.join(TEXTURE_DIR, n)) for n in need):
        return
    import subprocess
    tool = os.path.join(os.path.dirname(HERE), "..", "tools", "gentex.py")
    tool = os.path.abspath(tool)
    r = subprocess.run(["/usr/bin/python3", tool], capture_output=True, text=True)
    if r.returncode != 0:
        print("[tex] gentex FAILED: %s" % r.stderr[-800:])
    else:
        print("[tex] campus textures generated")


def gen_sign_textures():
    missing = [n for n in _SIGNS if not os.path.exists(os.path.join(TEXTURE_DIR, n))]
    if not missing:
        return
    os.makedirs(TEXTURE_DIR, exist_ok=True)
    code = (
        "import sys\nglob=__import__('glob')\n"
        "from PIL import Image, ImageDraw, ImageFont\n"
        "import json\n"
        "specs=json.loads(sys.argv[1]); outdir=sys.argv[2]\n"
        "cands=glob.glob('/usr/share/fonts/**/DejaVuSans-Bold.ttf',recursive=True)\n"
        "def font(sz):\n"
        "    for c in cands:\n"
        "        try: return ImageFont.truetype(c,sz)\n"
        "        except Exception: pass\n"
        "    return ImageFont.load_default()\n"
        "for name,w,h,bg,fg,lines in specs:\n"
        "    im=Image.new('RGB',(w,h),bg); d=ImageDraw.Draw(im)\n"
        "    n=len(lines); lh=h//(n+1)\n"
        "    for i,t in enumerate(lines):\n"
        "        f=font(int(lh*0.62 if len(t)>10 else lh*1.0))\n"
        "        bb=d.textbbox((0,0),t,font=f)\n"
        "        d.text(((w-(bb[2]-bb[0]))/2,(i+0.5)*lh+2),t,font=f,fill=fg)\n"
        "    im.save(outdir+'/'+name)\n"
    )
    import subprocess
    payload = json.dumps([[n] + list(_SIGNS[n]) for n in missing])
    r = subprocess.run(["/usr/bin/python3", "-c", code, payload, TEXTURE_DIR],
                       capture_output=True, text=True)
    if r.returncode != 0:
        print("[signs] PIL generation FAILED: %s" % r.stderr)
    else:
        print("[signs] generated %d sign textures" % len(missing))

# ----------------------------------------------------------------------------- centerline math
def catmull_rom(points, closed, subdiv=24):
    """Densely sample a Catmull-Rom spline through `points` (list of Vector).

    closed=True samples all n segments (including the wrap last->first);
    closed=False samples n-1 segments. Keeps `subdiv` points per segment so
    callers can map dense index -> control-point segment exactly.
    """
    n = len(points)
    out = []
    last = n if closed else n - 1
    for i in range(last):
        if closed:
            p0 = points[(i - 1) % n]; p1 = points[i]
            p2 = points[(i + 1) % n]; p3 = points[(i + 2) % n]
        else:
            p0 = points[max(i - 1, 0)]; p1 = points[i]
            p2 = points[min(i + 1, n - 1)]; p3 = points[min(i + 2, n - 1)]
        for j in range(subdiv):
            t = j / subdiv
            t2 = t * t; t3 = t2 * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t +
                              (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 +
                              (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    return out

def resample(dense, meta, ds):
    """Resample a dense polyline to uniform arc-length spacing `ds`.
    `meta` is a parallel list of (width, bank_rad). Returns list of
    dicts: p (Vector), w (full width), bank (rad), s (arc length)."""
    cum = [0.0]
    for i in range(1, len(dense)):
        cum.append(cum[-1] + (dense[i] - dense[i - 1]).length)
    total = cum[-1]
    out = []
    idx = 0
    s = 0.0
    n = len(dense) - 1
    while s <= total - 1e-6:
        # advance idx to bracket s
        while idx < n and cum[idx + 1] < s:
            idx += 1
        seg = cum[idx + 1] - cum[idx]
        f = (s - cum[idx]) / seg if seg > 1e-9 else 0.0
        p = dense[idx].lerp(dense[min(idx + 1, n)], f)
        w = meta[idx][0] * (1 - f) + meta[min(idx + 1, n)][0] * f
        b = meta[idx][1] * (1 - f) + meta[min(idx + 1, n)][1] * f
        out.append({"p": p, "w": w, "bank": b, "s": s})
        s += ds
    return out

def add_frames(samples, closed=False):
    """Attach tangent/left/edge-z to each sample."""
    n = len(samples)
    for i, sm in enumerate(samples):
        if closed:
            t = samples[(i + 1) % n]["p"] - samples[i - 1]["p"]
        elif i == 0:
            t = samples[1]["p"] - sm["p"]
        elif i == n - 1:
            t = sm["p"] - samples[i - 1]["p"]
        else:
            t = samples[i + 1]["p"] - samples[i - 1]["p"]
        t.z = 0.0
        t.normalize()
        sm["t"] = t
        sm["l"] = Vector((-t.y, t.x, 0.0))
        sm["edge_z"] = math.tan(sm["bank"]) * (sm["w"] * 0.5)
    return samples

def sample_route(cps, ds=ROAD_DS, closed=False):
    """cps: list of (x, y, z, width, bank_deg). Returns framed samples."""
    pts = [Vector((x, y, z)) for (x, y, z, w, b) in cps]
    meta = [(w, math.radians(b)) for (x, y, z, w, b) in cps]
    # dense position curve + dense meta (same parameterisation)
    dense = catmull_rom(pts, closed)
    n_seg = len(pts) if closed else len(pts) - 1
    sub = len(dense) // max(n_seg, 1)
    dmeta = []
    for i in range(len(dense)):
        seg = min(i // sub, n_seg - 1)
        f = (i % sub) / sub
        w0, b0 = meta[seg]
        w1, b1 = meta[(seg + 1) % len(meta)]
        dmeta.append((w0 * (1 - f) + w1 * f, b0 * (1 - f) + b1 * f))
    if closed:
        dense.append(dense[0])
        dmeta.append(dmeta[0])
    else:
        dense.append(pts[-1])
        dmeta.append(meta[-1])
    rows = resample(dense, dmeta, ds)
    if not closed:
        rows.append({"p": dense[-1], "w": meta[-1][0], "bank": meta[-1][1]})
    return add_frames(rows, closed)

def nearest_sample(samples, x, y):
    best, bi = None, -1
    for i, sm in enumerate(samples):
        d = (sm["p"].x - x) ** 2 + (sm["p"].y - y) ** 2
        if best is None or d < best:
            best, bi = d, i
    return bi

def place_on_samples(samples, x, y, lateral=None, dz=0.0):
    """Snap world (x, y) onto the nearest sample, keeping the intended
    lateral offset from the centerline. Returns the world position."""
    i = nearest_sample(samples, x, y)
    sm = samples[i]
    if lateral is None:
        # preserve the original offset from the centerline, laterally only
        v = Vector((x - sm["p"].x, y - sm["p"].y, 0.0))
        lateral = v.dot(sm["l"])
    return sm["p"] + sm["l"] * lateral + Vector((0, 0, dz))

# ----------------------------------------------------------------------------- object helpers
def link_object(name, mesh):
    ob = bpy.data.objects.new(PREFIX + name, mesh)
    bpy.context.scene.collection.objects.link(ob)
    ob["stkgen"] = True
    return ob

def mesh_from(name, verts, edges, faces):
    me = bpy.data.meshes.new(PREFIX + name)
    me.from_pydata([tuple(v) for v in verts], edges, faces)
    me.update()
    return me

# ----------------------------------------------------------------------------- driveline
def build_driveline(name, rows, halfw, stktype, extra_props=None):
    """Wireframe quad-strip ('ladder') driveline.

    rows: list of samples (p, l, edge_z, w...). Row 0 has NO rung edge ->
    its two vertices each have exactly one neighbour = the 'antennae' the
    exporter requires. Rungs at every row >= 1. Faces only between rows
    1..N-1 (keeps the antenna gap clean). Lap line = first rung (row 1).

    halfw may be a float or a per-sample callable: STK turns each driveline
    row into one rescue/graph node, and a kart is only "on road" while its
    centre is inside the quad.  A fixed half width narrower than the asphalt
    meant an outside racing line was off-road, so the last valid rescue node
    could be hundreds of metres behind the kart.
    """
    verts, edges, faces = [], [], []
    for sm in rows:
        p = sm["p"] + Vector((0, 0, 0.06))
        l = sm["l"]
        hw = halfw(sm) if callable(halfw) else halfw
        off = l * hw
        ez = sm["edge_z"] * (hw / (sm["w"] * 0.5)) if sm["w"] > 0 else 0.0
        verts.append(p + off + Vector((0, 0, ez)))
        verts.append(p - off + Vector((0, 0, -ez)))
    n = len(rows)
    for i in range(n - 1):
        edges.append((2 * i, 2 * i + 2))       # left rail
        edges.append((2 * i + 1, 2 * i + 3))   # right rail
    for i in range(1, n):
        edges.append((2 * i, 2 * i + 1))       # rung (skipped at row 0!)
    for i in range(1, n - 1):
        faces.append((2 * i, 2 * i + 1, 2 * i + 3, 2 * i + 2))
    ob = link_object(name, mesh_from(name, verts, edges, faces))
    ob["type"] = stktype
    if extra_props:
        for k, v in extra_props.items():
            ob[k] = v
    return ob

def check_antennae(ob):
    """Self-check: exactly two vertices with a single neighbour."""
    deg = {}
    for e in ob.data.edges:
        a, b = e.vertices
        deg[a] = deg.get(a, 0) + 1
        deg[b] = deg.get(b, 0) + 1
    ants = [v for v, d in deg.items() if d == 1]
    ok = len(ants) == 2
    print("[dl] %s: %d rows, %d vertices, antennae=%d %s"
          % (ob.name, len(ob.data.vertices) // 2, len(ob.data.vertices),
             len(ants), "OK" if ok else "!! BAD !!"))
    return ok

# ----------------------------------------------------------------------------- checklines
# How much drivable verge every gate must span on both sides of the carried
# road width.  The verge is deliberately drivable (see the ground rule), so a
# gate that only covers the asphalt turns "ran a bit wide" into "lost a lap".
GATE_VERGE = 12.0

def _strip_gate_offsets(a, b, origin, lat, tan):
    """Lateral offsets (along `lat`) where the pavement strip a->b crosses the
    gate plane through `origin` with normal `tan`.

    The paving surface is the union of the route strips, so the cross-section
    of the drivable tarmac at a gate is the union of these intervals."""
    da = (a["p"].x - origin.x) * tan.x + (a["p"].y - origin.y) * tan.y
    db = (b["p"].x - origin.x) * tan.x + (b["p"].y - origin.y) * tan.y
    if (da > 0.0) == (db > 0.0):
        return None
    t = da / (da - db)
    lx = a["l"].x + (b["l"].x - a["l"].x) * t
    ly = a["l"].y + (b["l"].y - a["l"].y) * t
    ln = math.hypot(lx, ly) or 1.0
    lx /= ln
    ly /= ln
    hw = (a["w"] + (b["w"] - a["w"]) * t) * 0.5
    cx = a["p"].x + (b["p"].x - a["p"].x) * t
    cy = a["p"].y + (b["p"].y - a["p"].y) * t
    o = (cx - origin.x) * lat.x + (cy - origin.y) * lat.y
    s = lx * lat.x + ly * lat.y
    return (o + s * hw, o - s * hw)


def asphalt_gate_extent(sm, routes, extra=1.2, cap=30.0,
                        step=0.25, gap_max=0.75):
    """Lateral extent [lo, hi] of the tarmac at the gate row `sm`.

    `sm["w"] * 0.5 + extra` is enough for a road in isolation, but at a
    junction the paved surface is the union of two or three strips: the dip
    entry/exit (Center Road meeting Hilltop Circle), the shortcut fork and
    merge, and the roundabout approaches are 20-30 m of asphalt while a
    single strip is 7-16 m.  A gate sized from one strip leaves metres of
    drivable tarmac outside the segment, so a kart on a normal wide line
    misses the gate, never advances its checkpoint group, and is scored a lap
    down - even though it never cut the course.

    Two independent measurements, unioned:

    * the pavement strips that cross the gate plane (exact, but blind to the
      junction triangles where three roads meet);
    * the finished surface, walked sideways from the road centre until the
      asphalt ends (catches the triangles, side-street mouths and parking
      aprons - anything contiguous a kart could physically be sitting on).

    The walk is asymmetric and stops at a gap, so a gate on a narrow section
    next to a wide one does not grow on the wrong side, and only the asphalt
    that is actually joined to this section is included.
    """
    origin, lat, tan = sm["p"], sm["l"], sm["t"]
    lo = -sm["w"] * 0.5
    hi = sm["w"] * 0.5
    for rr, closed in routes:
        n = len(rr)
        for i in range(n if closed else n - 1):
            seg = _strip_gate_offsets(rr[i], rr[(i + 1) % n], origin, lat, tan)
            if seg is None:
                continue
            # the plane is infinite: the loop crosses it on the far side too,
            # which is not part of this gate section
            mid = (seg[0] + seg[1]) * 0.5
            if mid > cap or mid < -cap:
                continue
            lo = min(lo, seg[0], seg[1])
            hi = max(hi, seg[0], seg[1])
    for sgn in (-1.0, 1.0):
        s = 0.0
        gap = 0.0
        reach = 0.0
        while s < cap:
            s += step
            if ground_material(origin.x + lat.x * sgn * s,
                               origin.y + lat.y * sgn * s) == 2:
                reach = s
                gap = 0.0
            else:
                gap += step
                if gap > gap_max:
                    break
        if sgn < 0.0:
            lo = min(lo, -reach)
        else:
            hi = max(hi, reach)
    # ... but the tarmac is not the whole story either: the ground rule makes
    # the verge drivable on purpose (16 m of 30 cm drop) so that a kart can
    # always steer back on.  A gate that stops at the paint therefore punishes
    # a normal wide line with a lost lap - on the 7 m one-lane dip, 3.6 m off
    # centre is all it takes.  Every gate also spans GATE_VERGE metres of
    # verge, so only a kart that is properly off in the grass can miss one.
    hw = sm["w"] * 0.5
    lo = min(lo, -(hw + GATE_VERGE))
    hi = max(hi, hw + GATE_VERGE)
    return (max(-cap, lo - extra), min(cap, hi + extra))


def make_checkline(name, group, activate, sm, extra_half=1.5, dz=0.12,
                   extent=None):
    """2-vertex checkline crossing the road at sample sm.

    `extent=(lo, hi)` places the two ends at those lateral offsets instead of
    the symmetric +-half: at a junction the asphalt is lopsided, and the gate
    should cover it without reaching an equal distance into the verge on the
    other side."""
    if extent is None:
        half = sm["w"] * 0.5 + extra_half
        lo, hi = -half, half
    else:
        lo, hi = extent
    p1 = sm["p"] + sm["l"] * hi + Vector((0, 0, dz))
    p2 = sm["p"] + sm["l"] * lo + Vector((0, 0, dz))
    ob = link_object(name, mesh_from(name, [p1, p2], [(0, 1)], []))
    ob["type"] = "CHECK"
    ob["name"] = group
    ob["activate"] = activate
    return ob

# ----------------------------------------------------------------------------- sun light
def build_sun():
    ld = bpy.data.lights.new(PREFIX + "sun", 'SUN')
    ld.energy = 3.0
    ld.angle = math.radians(2.0)
    ob = bpy.data.objects.new(PREFIX + "sun", ld)
    bpy.context.scene.collection.objects.link(ob)
    ob["stkgen"] = True
    ob["type"] = "SUN"
    ob.rotation_euler = (math.radians(48), 0.0, math.radians(-140))
    ob.location = (0, 0, 50)
    print("[sun] added")

# ----------------------------------------------------------------------------- geometry toolkit
# All static dressing accumulates into one vertex/face pool per material key
# and is emitted as a single type-NONE mesh per material -> merged into the
# track SPM. Keeps object count low and the build deterministic.
GEO = {}   # matkey -> {'v': [Vector], 'f': [int tuple], 'uv': [(u,v) per loop]}

def _g(mat):
    return GEO.setdefault(mat, {"v": [], "f": [], "uv": []})

def _uv_flat(g, f):
    for vi in f:
        p = g["v"][vi]
        g["uv"].append((p.x / 4.0, p.y / 4.0))

def _uv_side(g, f, ax):
    for vi in f:
        p = g["v"][vi]
        g["uv"].append(((p.x if ax == 'x' else p.y) / 4.0, p.z / 4.0))

def geo_box(mat, x0, x1, y0, y1, z0, z1, roof_mat=None, uv_s=4.0):
    """Axis-aligned box. Side faces use `mat` (facade UVs, one texture tile
    per uv_s metres), top face `roof_mat` (default `mat`)."""
    g = _g(mat)
    b = len(g["v"])
    g["v"].extend([Vector((x0, y0, z0)), Vector((x1, y0, z0)),
                   Vector((x1, y1, z0)), Vector((x0, y1, z0)),
                   Vector((x0, y0, z1)), Vector((x1, y0, z1)),
                   Vector((x1, y1, z1)), Vector((x0, y1, z1))])
    for (idx, ax) in (((0, 1, 5, 4), 'x'), ((1, 2, 6, 5), 'y'),
                      ((2, 3, 7, 6), 'x'), ((3, 0, 4, 7), 'y')):
        f = tuple(b + i for i in idx)
        g["f"].append(f)
        for vi in f:
            p = g["v"][vi]
            g["uv"].append(((p.x if ax == 'x' else p.y) / uv_s, p.z / uv_s))
    f = (b + 0, b + 3, b + 2, b + 1)          # bottom (down)
    g["f"].append(f)
    _uv_flat(g, f)
    if roof_mat and roof_mat != mat:
        t = _g(roof_mat)
        ro = len(t["v"])
        t["v"].extend(g["v"][b + 4:b + 8])
        f = tuple(ro + i for i in range(4))
        t["f"].append(f)
        _uv_flat(t, f)
    else:
        f = (b + 4, b + 5, b + 6, b + 7)      # top (up)
        g["f"].append(f)
        _uv_flat(g, f)

def geo_box_r(mat, cx, cy, z0, z1, w, d, yaw, roof_mat=None, uv_s=4.0):
    """Box rotated yaw about its center. Local +x = panel width."""
    c, s = math.cos(yaw), math.sin(yaw)
    def P(lx, ly, lz):
        return Vector((cx + lx * c - ly * s, cy + lx * s + ly * c, z0 + lz))
    hs, hd = w * 0.5, d * 0.5
    g = _g(mat)
    b = len(g["v"])
    vs = [P(-hs, -hd, 0), P(hs, -hd, 0), P(hs, hd, 0), P(-hs, hd, 0),
          P(-hs, -hd, z1 - z0), P(hs, -hd, z1 - z0), P(hs, hd, z1 - z0),
          P(-hs, hd, z1 - z0)]
    g["v"].extend(vs)
    def uvrot(f):
        # normalized so a uv_s == w panel maps one texture tile to the face
        for vi in f:
            p = g["v"][vi]
            lx = (p.x - cx) * c + (p.y - cy) * s
            ly = -(p.x - cx) * s + (p.y - cy) * c
            hu = (ly + hd) if abs(ly) > abs(lx) else (lx + hs)
            g["uv"].append((hu / uv_s, (p.z - z0) / uv_s))
    for idx in ((0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        f = tuple(b + i for i in idx)
        g["f"].append(f)
        uvrot(f)
    f = (b, b + 3, b + 2, b + 1)
    g["f"].append(f)
    _uv_flat(g, f)
    if roof_mat and roof_mat != mat:
        t = _g(roof_mat)
        ro = len(t["v"])
        t["v"].extend(g["v"][b + 4:b + 8])
        f = tuple(ro + i for i in range(4))
        t["f"].append(f)
        _uv_flat(t, f)
    else:
        f = (b + 4, b + 5, b + 6, b + 7)
        g["f"].append(f)
        _uv_flat(g, f)

def geo_cone(mat, cx, cy, z0, r, h, seg=9, cap=True, phase=0.0):
    g = _g(mat)
    b = len(g["v"])
    g["v"].append(Vector((cx, cy, z0 + h)))
    for i in range(seg):
        a = 2 * math.pi * i / seg + phase
        g["v"].append(Vector((cx + r * math.cos(a), cy + r * math.sin(a), z0)))
    circ = max(1.0, 2 * math.pi * r / 3.0)
    for i in range(seg):
        f = (b, b + 1 + i, b + 1 + (i + 1) % seg)
        g["f"].append(f)
        u0 = (i / seg) * circ
        u1 = ((i + 1) / seg) * circ
        g["uv"].extend(((0.5 * (u0 + u1), 1.0), (u0, 0.0), (u1, 0.0)))
    if cap:
        f = tuple(b + seg - i for i in range(seg))
        g["f"].append(f)
        _uv_flat(g, f)


def geo_trunk(mat, cx, cy, z0, z1, r0, r1, seg=7, phase=0.0):
    """Tapered trunk with bark UVs (u around, v up)."""
    g = _g(mat)
    b = len(g["v"])
    for i in range(seg):
        a = 2 * math.pi * i / seg + phase
        g["v"].append(Vector((cx + r0 * math.cos(a), cy + r0 * math.sin(a), z0)))
        g["v"].append(Vector((cx + r1 * math.cos(a), cy + r1 * math.sin(a), z1)))
    for i in range(seg):
        j = (i + 1) % seg
        f = (b + 2 * i, b + 2 * j, b + 2 * j + 1, b + 2 * i + 1)
        g["f"].append(f)
        for vi in f:
            p = g["v"][vi]
            a = math.atan2(p.y - cy, p.x - cx)
            g["uv"].append((a * max(r0, 0.2) / 1.2, (p.z - z0) / 2.5))

def geo_limb(mat, p0, p1, r0, r1, seg=6):
    """Tapered branch/limb between two world points (bark UVs).

    Trunks that just end inside a canopy read as poles stuck into a green
    blob; a few limbs fanning out of the trunk into the lobes give the tree a
    silhouette at kart height without a real branch skeleton."""
    d = p1 - p0
    L = d.length
    if L < 1e-4:
        return
    d = d / L
    ref = Vector((0.0, 0.0, 1.0)) if abs(d.z) < 0.9 else Vector((1.0, 0.0, 0.0))
    u = d.cross(ref).normalized()
    v = d.cross(u).normalized()
    g = _g(mat)
    b = len(g["v"])
    for i in range(seg):
        a = 2 * math.pi * i / seg
        off = u * math.cos(a) + v * math.sin(a)
        g["v"].append(p0 + off * r0)
        g["v"].append(p1 + off * r1)
    for i in range(seg):
        j = (i + 1) % seg
        f = (b + 2 * i, b + 2 * j, b + 2 * j + 1, b + 2 * i + 1)
        g["f"].append(f)
        for k, vi in enumerate(f):
            g["uv"].append((i / float(seg) * 0.5, 0.0 if k in (0, 1) else L / 2.5))


def geo_cyl(mat, cx, cy, z0, z1, r, seg=8):
    g = _g(mat)
    b = len(g["v"])
    for i in range(seg):
        a = 2 * math.pi * i / seg
        g["v"].append(Vector((cx + r * math.cos(a), cy + r * math.sin(a), z0)))
        g["v"].append(Vector((cx + r * math.cos(a), cy + r * math.sin(a), z1)))
    if z1 - z0 < 0.05:                       # disc: flat cap only (water, pads)
        f = tuple(b + 2 * i for i in range(seg))   # cap faces up (CCW)
        g["f"].append(f)
        _uv_flat(g, f)
        return
    for i in range(seg):
        j = (i + 1) % seg
        f = (b + 2 * i, b + 2 * j, b + 2 * j + 1, b + 2 * i + 1)
        g["f"].append(f)
        for vi in f:
            p = g["v"][vi]
            a = math.atan2(p.y - cy, p.x - cx)
            g["uv"].append((a * r / 4.0, p.z / 4.0))

def geo_emit(mats):
    n = 0
    for matkey, g in GEO.items():
        if not g["f"]:
            continue
        me = mesh_from("geo_" + matkey, g["v"], [], g["f"])
        me.uv_layers.new(name="UVMap")
        for poly in me.polygons:
            poly.use_smooth = (matkey.startswith("leaf_")
                                or matkey == "needles")
            for li in poly.loop_indices:
                me.uv_layers.active.data[li].uv = g["uv"][li]
        ob = link_object("props_" + matkey, me)
        ob["type"] = "NONE"
        if matkey in mats:
            me.materials.append(mats[matkey])
        else:
            print("[props] !! no material for %s" % matkey)
        n += len(g["f"])
    print("[props] %d faces in %d material meshes" % (n, len(GEO)))

def dist_to_routes(x, y):
    return nearest_route_dist(x, y)

# =============================================================================
# v3 build: reference-driven campus layout
#
# The layout is NOT hand-authored here any more.  `tools/mapref.py` digitises
# the marked-up campus map, fits it to OpenStreetMap and writes
#   ref/route.json      main loop + 2 shortcuts (metres, +X east, +Y north)
#   ref/buildings.json  real OSM footprints with names and heights
#   ref/features.json   parking / water / pitches / campus road decals
#   ref/meta.json       georeference + QA numbers
# This file turns that reference into the playable track.  Everything below is
# still deterministic: no randomness that is not seeded by geometry.
# =============================================================================

# ----------------------------------------------------------------------------- terrain
# Flush-ground rule (the fix for "you can fall off anywhere and can't get back"):
#   inside the road corridor the ground sits 6 cm BELOW the road surface, so the
#   road slab is never pierced and its skirt seals the 6 cm lip;
#   for the next 16 m the ground falls away by only 30 cm -> a drivable grass
#   verge you can simply drive back onto;
#   beyond that it blends into the campus base plane over 22 m.
# The only real drop on the whole track is the pond, and its water material is
# exported with <reset/> so karts that end up in it are rescued (birded) instead
# of being stuck at the bottom of a hole.
import numpy as np
ROUTES = []          # sample-row lists the ground follows
_ROUTE_PTS = np.zeros((0, 2))   # flat array of every route sample (2 m grid search)
_EXTRA_PTS = []                 # (x, y) of buildings/features -> terrain must cover them
_LAST_ROWS = []                 # main-loop rows of the last build (debug/render)
_BLOCK = []                     # (bbox, poly) footprints: no trees inside these
_FLOATERS = []                  # footprints whose plinth used to hang off a slope
_CLIFFS = []                    # footprints skipped: map-edge DEM cliff
_BUILDING_QA = []               # per-building ground/foundation record (QA json)
_DECAL_GRID = {}                # 12 m cell -> campus road-decal points
_WATER = []          # [(poly Nx2, surface_z)] ponds carved into the ground
_ROUTE_GRID = {}
_GRID_CELL = 12.0
GRADE_REACH = 24.0
TERRAIN_PAD = 210.0
BASE_Z = -0.95
SURFACE = None
GROUND_MATERIALS = []
GROUND_EXTENT = None  # (x0, x1, y0, y1) of the baked campus ground texture
LOOP = None          # LoopIndex of the racing corridor (set in main)
LOOP_PTS = None      # (N,2) array of racing-loop samples
ROUNDS = []          # roundabout centres/radii (dressing stays clear)

def register_terrain_routes(routes):
    """Index each continuous road segment in the cells its grading can reach."""
    global _ROUTE_PTS
    ROUTES[:] = [rows for rows, _closed, _priority in routes]
    _ROUTE_PTS = np.array([(sm["p"].x, sm["p"].y) for rows in ROUTES
                          for sm in rows], dtype=np.float64)
    _ROUTE_GRID.clear()
    for rows, closed, priority in routes:
        for i in range(len(rows) if closed else len(rows) - 1):
            a, b = rows[i], rows[(i + 1) % len(rows)]
            ax, ay, az = a["p"]
            bx, by, bz = b["p"]
            dx, dy = bx - ax, by - ay
            inv_len2 = 1.0 / max(1e-9, dx * dx + dy * dy)
            hw = a["w"] * 0.5
            dhw = b["w"] * 0.5 - hw
            segment = (ax, ay, az, dx, dy, bz - az, hw, dhw, inv_len2, priority)
            reach = GRADE_REACH + max(hw, hw + dhw)
            for gx in range(math.floor((min(ax, bx) - reach) / _GRID_CELL),
                            math.floor((max(ax, bx) + reach) / _GRID_CELL) + 1):
                for gy in range(math.floor((min(ay, by) - reach) / _GRID_CELL),
                                math.floor((max(ay, by) + reach) / _GRID_CELL) + 1):
                    _ROUTE_GRID.setdefault((gx, gy), []).append(segment)


def register_water(polys):
    _WATER[:] = polys

def _smooth(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)

# ------------------------------------------------------------------ elevation
DEM = None           # float32 (H, W), north-up, from ref/dem.npy
DEM_META = None      # {"x0","y0","cell","nx","ny"}
DEM_BASE = 0.0       # world z of the DEM's minimum (STK likes small numbers)


def load_dem(feats):
    """USGS 3DEP bare-earth DEM shipped with the reference data."""
    global DEM, DEM_META, DEM_BASE
    path = os.path.join(HERE, "ref", "dem.npy")
    DEM = np.load(path).astype(np.float64)
    DEM_META = dict(feats["dem"])
    x0, y0 = DEM_META["x0"], DEM_META["y0"]
    cell, nx, ny = DEM_META["cell"], DEM_META["nx"], DEM_META["ny"]
    # a little smoothing takes the LiDAR stubble off the terrain mesh
    k = np.array([1.0, 2.0, 3.0, 2.0, 1.0]) / 9.0
    for ax in (0, 1):
        for _ in range(2):
            DEM = np.apply_along_axis(
                lambda v: np.convolve(v, k, "same"), ax, DEM)
    DEM_BASE = float(DEM.min()) - 1.0
    print("[dem] %dx%d @ %.2f m/px  z %.1f..%.1f m, x0 %.0f y0 %.0f"
          % (nx, ny, cell, DEM.min(), DEM.max(), x0, y0))


def dem_at(x, y):
    """Bilinear elevation lookup (metres above sea level -> world z)."""
    if DEM is None:
        return BASE_Z
    m = DEM_META
    gx = (x - m["x0"]) / m["cell"]
    gy = (m["ny"] - 1) - (y - m["y0"]) / m["cell"]
    nx, ny = m["nx"], m["ny"]
    gx = min(max(gx, 0.0), nx - 1.001)
    gy = min(max(gy, 0.0), ny - 1.001)
    x0, y0 = int(gx), int(gy)
    fx, fy = gx - x0, gy - y0
    h = (DEM[y0, x0] * (1 - fx) + DEM[y0, x0 + 1] * fx) * (1 - fy) + \
        (DEM[y0 + 1, x0] * (1 - fx) + DEM[y0 + 1, x0 + 1] * fx) * fy
    return float(h) - DEM_BASE


def _ground_noise(x, y):
    """Tiny undulation on top of the DEM so lawns are not glassy flat."""
    ix, iy = math.floor(x / 90.0), math.floor(y / 90.0)
    fx, fy = _smooth(x / 90.0 - ix), _smooth(y / 90.0 - iy)
    a = _hash2(ix, iy); b = _hash2(ix + 1, iy)
    c = _hash2(ix, iy + 1); d = _hash2(ix + 1, iy + 1)
    v = (a + (b - a) * fx) * (1 - fy) + (c + (d - c) * fx) * fy
    return dem_at(x, y) + 0.18 * (v - 0.5)

def nearest_route_dist(x, y):
    """True distance to the nearest route sample (metres)."""
    if len(_ROUTE_PTS) == 0:
        return 1e9
    d = _ROUTE_PTS - np.array([x, y])
    return float(np.sqrt((d * d).sum(1)).min())

def _in_poly(poly, x, y):
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y):
            if x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                inside = not inside
        j = i
    return inside

def surface_at(x, y):
    if SURFACE is not None:
        hit, _normal, face, _distance = SURFACE.ray_cast((x, y, 300), (0, 0, -1))
        if hit is not None:
            return hit.z, face
    return graded_ground(x, y), None


def ground_at(x, y):
    return surface_at(x, y)[0]


def ground_material(x, y):
    _, face = surface_at(x, y)
    return GROUND_MATERIALS[face] if face is not None else 0



def graded_ground(x, y):
    """Carry the local road grade onto the verge, then blend back to the DEM."""
    base = _ground_noise(x, y)
    key = (math.floor(x / _GRID_CELL), math.floor(y / _GRID_CELL))
    near = {}
    for ax, ay, az, dx, dy, dz, hw, dhw, inv_len2, priority in _ROUTE_GRID.get(key, ()):
        ox, oy = x - ax, y - ay
        t = max(0.0, min(1.0, (ox * dx + oy * dy) * inv_len2))
        d2 = (ox - t * dx) ** 2 + (oy - t * dy) ** 2
        best = near.get(priority)
        if best is None or d2 < best[0]:
            near[priority] = (d2, hw + t * dhw, az + t * dz)
    h = base
    for priority in sorted(near):
        d2, hw, z = near[priority]
        verge = max(0.0, math.sqrt(d2) - hw)
        drop = 0.18 * _smooth(verge / 5.0)
        mix = 1.0 - _smooth((verge - 5.0) / (GRADE_REACH - 5.0))
        h += (z - drop - h) * mix
    for poly, wz in _WATER:
        if _in_poly(poly, x, y):
            h = min(h, wz - 0.55)
    return h


def terrain_bounds():
    """Ground slab: the circuit plus the campus around it.

    `ref/features.json["ground"]` declares the exact extent the baked campus
    texture covers, so the terrain mesh and the texture can never drift apart.
    """
    if GROUND_EXTENT is not None:
        return GROUND_EXTENT
    xs = [sm["p"].x for rows in ROUTES for sm in rows]
    ys = [sm["p"].y for rows in ROUTES for sm in rows]
    return (min(xs) - TERRAIN_PAD, max(xs) + TERRAIN_PAD,
            min(ys) - TERRAIN_PAD, max(ys) + TERRAIN_PAD)

def build_terrain(mats, routes, feats, rings):
    """Tessellate roads, parking and terrain together with shared edges."""
    global SURFACE, GROUND_MATERIALS
    x0, x1, y0, y1 = terrain_bounds()
    nx = math.ceil((x1 - x0) / 8.0)
    ny = math.ceil((y1 - y0) / 8.0)
    coords = [Vector((x0 + (x1 - x0) * ix / nx, y0 + (y1 - y0) * iy / ny))
              for iy in range(ny + 1) for ix in range(nx + 1)]
    edges = set()
    polygons = {}

    def constrain(indices, strip):
        for a, b in zip(indices, indices[1:] + indices[:1]):
            edges.add((min(a, b), max(a, b)))
        poly = tuple(coords[v] for v in indices)
        xs, ys = zip(*poly)
        for gx in range(math.floor(min(xs) / _GRID_CELL), math.floor(max(xs) / _GRID_CELL) + 1):
            for gy in range(math.floor(min(ys) / _GRID_CELL), math.floor(max(ys) / _GRID_CELL) + 1):
                polygons.setdefault((gx, gy), []).append((poly, strip))

    for ft in feats["features"]:
        poly = ft["poly"]
        if ft["kind"] not in ("parking", "pitch") or len(poly) < 3 or not all(
                x0 < x < x1 and y0 < y < y1 for x, y in poly):
            continue
        start = len(coords)
        coords.extend(Vector(pt) for pt in poly)
        constrain(tuple(range(start, len(coords))), None if ft["kind"] == "parking" else 6)
    for rows, closed, priority in routes:
        start = len(coords)
        for sm in rows:
            center = sm["p"]
            off = sm["l"] * (sm["w"] * 0.5)
            coords.extend(Vector((p.x, p.y)) for p in (center + off, center, center - off))
        for i in range(len(rows) if closed else len(rows) - 1):
            j = (i + 1) % len(rows)
            a, b = start + 3 * i, start + 3 * j
            edges.add((a + 1, b + 1) if a < b else (b + 1, a + 1))
            constrain((a, a + 1, a + 2, b + 2, b + 1, b), (priority, rows[i], rows[j]))
    for ring in rings:
        # Insert both edges of the low kerb into the same surface as the road.
        inner = ring["r"] - ring["w"] * 0.5
        for offset, material in ((0, 5), (-0.48, 6)):
            start = len(coords)
            n = len(ring["rows"])
            coords.extend(Vector(circle_point(ring["c"], inner + offset, j * 360.0 / n))
                          for j in range(n))
            constrain(tuple(range(start, len(coords))), material)
    print(f"[terrain] tessellating {len(coords)} points and {len(edges)} grade constraints", flush=True)
    xy, _, faces, _, _, _ = delaunay_2d_cdt(coords, sorted(edges), [], 0, 0.003, False)

    # Pick the racing grade at intersections. Adjacent triangles all use the
    # same vertex heights, including along the asphalt-to-grass boundary.
    best = [None] * len(xy)
    material_ids = []
    for face in faces:
        x = sum(xy[v].x for v in face) / 3
        y = sum(xy[v].y for v in face) / 3
        key = (math.floor(x / _GRID_CELL), math.floor(y / _GRID_CELL))
        material = 0
        for poly, strip in polygons.get(key, ()):
            if not _in_poly(poly, x, y):
                continue
            if strip is None:
                if material == 0:
                    material = 3
                continue
            if isinstance(strip, int):
                if material != 2:
                    material = max(material, strip)
                continue
            material = 2
            priority, a, b = strip
            pa, pb = a["p"], b["p"]
            for v in face:
                pt = xy[v]
                da = (pt.x - pa.x) * a["t"].x + (pt.y - pa.y) * a["t"].y
                db = (pb.x - pt.x) * b["t"].x + (pb.y - pt.y) * b["t"].y
                t = max(0.0, min(1.0, da / (da + db))) if da + db > 1e-6 else 0.0
                d2 = (pt.x - (pa.x + (pb.x - pa.x) * t)) ** 2 + (
                      pt.y - (pa.y + (pb.y - pa.y) * t)) ** 2
                score = (priority, -d2)
                if best[v] is None or score > best[v][0]:
                    best[v] = (score, pa.z + (pb.z - pa.z) * t)
        material_ids.append(material)
    def elevation(pt, hit):
        if hit:
            return hit[1]
        for ring in rings:
            inner = ring["r"] - ring["w"] * 0.5
            inset = inner - math.dist(pt, ring["c"])
            if inset > 0:
                return ring["z"] + 0.16 * _smooth(inset / 0.48)
        return graded_ground(pt.x, pt.y)

    verts = [Vector((pt.x, pt.y, elevation(pt, hit))) for pt, hit in zip(xy, best)]
    SURFACE = BVHTree.FromPolygons(verts, faces, all_triangles=True)

    me = mesh_from("ground_and_roads", verts, [], faces)
    for key in ("grass", "grass2", "road", "pav_asphalt", "grass_meadow", "shoulder", "field"):
        me.materials.append(mats[key])
    uv = me.uv_layers.new(name="UVMap").data
    meadow_faces = 0
    for face in me.polygons:
        material = material_ids[face.index]
        if material == 0:
            a, b, c = (verts[v] for v in face.vertices)
            n = (b - a).cross(c - a)
            x = sum(verts[v].x for v in face.vertices) / 3.0
            y = sum(verts[v].y for v in face.vertices) / 3.0
            if n.length_squared and abs(n.z) / n.length < 0.90:
                material = 1                       # steep bank: dry grass
            elif _noise2(x, y, 86.0) > 0.60:
                material = 4                       # broad rough meadow lawn
                meadow_faces += 1
        face.material_index = material
        # world-scale tiles: the road/parking asphalt is a 4 m texture, the
        # grass set is 1024 px, so ~7 m per tile keeps blades visible without
        # an obvious repeat every few metres
        if material in (2, 3):
            scale = 9.0
        elif material == 6:
            scale = 11.0
        elif material == 5:
            scale = 6.0
        else:
            scale = 7.0
        for li in face.loop_indices:
            pt = verts[me.loops[li].vertex_index]
            uv[li].uv = (pt.x / scale, pt.y / scale)
    GROUND_MATERIALS = material_ids
    print("[terrain] %d meadow-lawn triangles" % meadow_faces)
    ob = link_object("ground_and_roads", me)
    ob["type"] = "NONE"
    # water surfaces (exported with <reset/> so falling in = rescue)
    nw = 0
    for poly, wz in _WATER:
        if len(poly) < 3:
            continue
        g = {"v": [], "f": [], "uv": []}
        for (x, y) in poly:
            g["v"].append(Vector((x, y, wz)))
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        c = len(g["v"])
        g["v"].append(Vector((cx, cy, wz)))
        for i in range(len(poly)):
            j = (i + 1) % len(poly)
            g["f"].append((i, j, c))
            g["uv"].extend([(poly[i][0] / 8.0, poly[i][1] / 8.0),
                            (poly[j][0] / 8.0, poly[j][1] / 8.0),
                            (cx / 8.0, cy / 8.0)])
        wme = mesh_from("water_%d" % nw, g["v"], [], g["f"])
        wme.uv_layers.new(name="UVMap")
        for poly2 in wme.polygons:
            pass
        for li in range(len(wme.loops)):
            wme.uv_layers.active.data[li].uv = g["uv"][li]
        wob = link_object("water_%d" % nw, wme)
        wob["type"] = "NONE"
        wme.materials.append(mats["water_reset"])
        nw += 1
    print(f"[terrain] {len(verts)} vertices, {len(faces)} shared-surface triangles, {nw} ponds")
    return ob

# ----------------------------------------------------------------------------- items
def make_item(name, itype, loc):
    ob = bpy.data.objects.new(PREFIX + name, None)
    bpy.context.scene.collection.objects.link(ob)
    ob["stkgen"] = True
    ob.empty_display_type = 'PLAIN_AXES'
    ob.empty_display_size = 0.6
    ob.location = loc
    ob["type"] = itype
    return ob

# ----------------------------------------------------------------------------- footprint geometry
def _signed_area(poly):
    a = 0.0
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        a += x0 * y1 - x1 * y0
    return 0.5 * a

def _wall_band(g, poly, zlo, zhi, tu=8.0, tv=4.0, uv0=0.0):
    """Two rings of vertices + one quad per edge, UVs following the perimeter.

    Facade textures are one storey (8 m x 4 m), so v = z / 4 makes the floor
    lines line up on every building regardless of its height."""
    b = len(g["v"])
    n = len(poly)
    for (x, y) in poly:
        g["v"].append(Vector((x, y, zlo)))
        g["v"].append(Vector((x, y, zhi)))
    s = uv0
    for i in range(n):
        j = (i + 1) % n
        e = math.dist(poly[i], poly[j])
        g["f"].append((b + 2 * i, b + 2 * j, b + 2 * j + 1, b + 2 * i + 1))
        g["uv"].extend([(s / tu, zlo / tv), ((s + e) / tu, zlo / tv),
                        ((s + e) / tu, zhi / tv), (s / tu, zhi / tv)])
        s += e
    return s


def _cap(g, poly, z, tile=8.0, up=True, inset=0.0):
    """Polygon cap (roof deck / water / paving) as a triangle fan."""
    if len(poly) < 3:
        return
    if _signed_area(poly) < 0:
        poly = poly[::-1]
    b = len(g["v"])
    for (x, y) in poly:
        g["v"].append(Vector((x, y, z)))
    cx = sum(p[0] for p in poly) / len(poly)
    cy = sum(p[1] for p in poly) / len(poly)
    c = len(g["v"])
    g["v"].append(Vector((cx, cy, z)))
    n = len(poly)
    for i in range(n):
        j = (i + 1) % n
        if up:
            g["f"].append((b + i, b + j, c))
        else:
            g["f"].append((b + j, b + i, c))
        g["uv"].extend([(poly[i][0] / tile, poly[i][1] / tile),
                        (poly[j][0] / tile, poly[j][1] / tile),
                        (cx / tile, cy / tile)])


def _edge_offset(poly, i, d):
    """Point d metres outside edge i (to the right of the winding)."""
    import math as _m
    x0, y0 = poly[i]
    x1, y1 = poly[(i + 1) % len(poly)]
    L = _m.hypot(x1 - x0, y1 - y0) or 1.0
    return (x0 + (x1 - x0) * 0.5 - (y1 - y0) / L * d,
            y0 + (y1 - y0) * 0.5 + (x1 - x0) / L * d)


def _sign_uv(idx, cols=4, rows=8):
    col, row = idx % cols, idx // cols
    u0, u1 = col / cols, (col + 1) / cols
    v0, v1 = 1.0 - (row + 1) / rows, 1.0 - row / rows
    return (u0, v0, u1, v1)


def geo_sign(mat, cx, cy, z, w, h, yaw, u0, v0, u1, v1, depth=0.06):
    """Vertical sign plate facing along `yaw`, UVs from an atlas cell."""
    g = _g(mat)
    c, sn = math.cos(yaw), math.sin(yaw)
    hw = w * 0.5

    def P(lx, lz):
        return Vector((cx + lx * c, cy + lx * sn, z + lz))
    b = len(g["v"])
    g["v"].extend([P(-hw, 0), P(hw, 0), P(hw, h), P(-hw, h)])
    g["f"].append((b, b + 1, b + 2, b + 3))
    g["uv"].extend([(u0, v0), (u1, v0), (u1, v1), (u0, v1)])


def geo_blob(mat, cx, cy, cz, rx, ry, rz, seg=7, rings=4, seed=0, flat=0.30,
             rough=0.15):
    """Low-poly ellipsoid canopy with a flattened underside."""
    g = _g(mat)
    b = len(g["v"])
    r = _hash2(seed * 3.1 + 1.7, seed * 1.3 + 0.4)
    g["v"].append(Vector((cx, cy, cz + rz)))
    for k in range(1, rings):
        phi = math.pi * k / rings
        sp, cp = math.sin(phi), math.cos(phi)
        for i in range(seg):
            a = 2 * math.pi * i / seg + 0.13 * seed
            j = 1.0 - rough + 2.0 * rough * _hash2(seed * 7 + i * 1.7, k * 2.3)
            g["v"].append(Vector((cx + rx * sp * math.cos(a) * j,
                                  cy + ry * sp * math.sin(a) * j,
                                  cz + rz * cp)))
    bot = len(g["v"])
    g["v"].append(Vector((cx, cy, cz - rz * flat)))
    top = b
    row = lambda k, i: b + 1 + (k - 1) * seg + (i % seg)
    for i in range(seg):
        g["f"].append((top, row(1, i), row(1, i + 1)))
        g["uv"].append((0.5, 1.0))
        for vi in (row(1, i), row(1, i + 1)):
            p = g["v"][vi]
            g["uv"].append((p.x * 0.30, p.y * 0.30))
    for k in range(1, rings - 1):
        for i in range(seg):
            g["f"].append((row(k, i), row(k + 1, i), row(k + 1, i + 1), row(k, i + 1)))
            for vi in (row(k, i), row(k + 1, i), row(k + 1, i + 1), row(k, i + 1)):
                p = g["v"][vi]
                g["uv"].append((p.x * 0.30, p.z * 0.30))
    for i in range(seg):
        g["f"].append((row(rings - 1, i + 1), row(rings - 1, i), bot))
        g["uv"].append((0.5, 0.0))
        for vi in (row(rings - 1, i + 1), row(rings - 1, i)):
            p = g["v"][vi]
            g["uv"].append((p.x * 0.30, p.y * 0.30))


def geo_ribbon(mat, pts, width, lift=0.06, tile=4.0, closed=False, zfn=None):
    """Ground-following ribbon (sidewalks, paths, painted lines)."""
    if len(pts) < 2:
        return
    g = _g(mat)
    hw = width * 0.5
    b = len(g["v"])
    n = len(pts)
    if closed:
        pts = list(pts) + [pts[0]]
        n += 1
    for i in range(n):
        if i == 0:
            dx, dy = pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]
        elif i == n - 1:
            dx, dy = pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1]
        else:
            dx, dy = pts[i + 1][0] - pts[i - 1][0], pts[i + 1][1] - pts[i - 1][1]
        L = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / L, dx / L
        for s in (-1.0, 1.0):
            x = pts[i][0] + nx * hw * s
            y = pts[i][1] + ny * hw * s
            z = (zfn(x, y) if zfn else ground_at(x, y)) + lift
            g["v"].append(Vector((x, y, z)))
    for i in range(n - 1):
        g["f"].append((b + 2 * i, b + 2 * i + 2, b + 2 * i + 3, b + 2 * i + 1))
        for k in (0, 2, 3, 1):
            p = g["v"][b + 2 * i + k]
            g["uv"].append((p.x / tile, p.y / tile))


def geo_quad(mat, q, uv=None, tile=4.0):
    """One flat quad (painted markings, lawns, decals)."""
    g = _g(mat)
    b = len(g["v"])
    for (x, y, z) in q:
        g["v"].append(Vector((x, y, z)))
    g["f"].append((b, b + 1, b + 2, b + 3))
    if uv:
        g["uv"].extend(uv)
    else:
        for (x, y, z) in q:
            g["uv"].append((x / tile, y / tile))


def geo_disc(mat, cx, cy, z, r, seg=24, tile=6.0):
    g = _g(mat)
    b = len(g["v"])
    g["v"].append(Vector((cx, cy, z)))
    for i in range(seg):
        a = 2 * math.pi * i / seg
        g["v"].append(Vector((cx + r * math.cos(a), cy + r * math.sin(a), z)))
    for i in range(seg):
        g["f"].append((b, b + 1 + i, b + 1 + (i + 1) % seg))
        g["uv"].append((cx / tile, cy / tile))
        for k in (0, 1):
            q = g["v"][b + 1 + (i + k) % seg]
            g["uv"].append((q.x / tile, q.y / tile))


def geo_ring(mat, cx, cy, r0, r1, z, seg=24):
    g = _g(mat)
    b = len(g["v"])
    for i in range(seg):
        a = 2 * math.pi * i / seg
        g["v"].append(Vector((cx + r1 * math.cos(a), cy + r1 * math.sin(a), z)))
        g["v"].append(Vector((cx + r0 * math.cos(a), cy + r0 * math.sin(a), z)))
    for i in range(seg):
        j = (i + 1) % seg
        f = (b + 2 * i, b + 2 * j, b + 2 * j + 1, b + 2 * i + 1)
        g["f"].append(f)
        for vi in f:
            q = g["v"][vi]
            g["uv"].append((q.x / 4.0, q.y / 4.0))


def geo_box_line(mat, x0, y0, x1, y1, w, h, z0, roof_mat=None):
    """Wall/beam following a segment (fences, guard rails, benches)."""
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy)
    if L < 0.05:
        return
    yaw = math.atan2(dy, dx)
    geo_box_r(mat, (x0 + x1) * 0.5, (y0 + y1) * 0.5, z0, z0 + h, L, w, yaw,
              roof_mat=roof_mat)


# ----------------------------------------------------------------------------- buildings
BUILD_RANGE = 900.0      # keep buildings this close to the racing line
BUILD_MIN_AREA = 30.0
BUILD_MAX = 600

def _loop_dist(poly):
    """Metres from the nearest polygon vertex to the racing centreline."""
    P = np.asarray(poly, float)
    d = LOOP_PTS[None, :, :] - P[:, None, :]
    return float(np.sqrt((d * d).sum(2)).min())


def nearest_route_vec(x, y):
    """Distance to the nearest route sample plus a unit vector away from it."""
    if len(_ROUTE_PTS) == 0:
        return 1e9, 0.0, 0.0
    d = _ROUTE_PTS - np.array([x, y])
    L = np.sqrt((d * d).sum(1))
    i = int(L.argmin())
    if L[i] < 1e-6:
        return 0.0, 0.0, 0.0
    return float(L[i]), float(-d[i, 0] / L[i]), float(-d[i, 1] / L[i])


def _push_off_route(poly, clear=13.0, max_push=13.0, step=0.5):
    """Slide a footprint away from the racing line until it clears it.

    Artwork footprints that touch the drawn line are real campus buildings
    (the red pen was drawn over them), so moving them a few metres beats
    deleting them: the campus keeps its density along the road.
    """
    pts = [[float(x), float(y)] for x, y in poly]
    moved = 0.0
    for _ in range(int(max_push / step) + 1):
        best, bx, by = 1e9, 0.0, 0.0
        n = len(pts)
        for i in range(n):
            x0, y0 = pts[i]
            x1, y1 = pts[(i + 1) % n]
            seg = math.hypot(x1 - x0, y1 - y0)
            k = max(1, int(seg / 5.0))
            for j in range(k + 1):
                t = j / k
                d, ux, uy = nearest_route_vec(x0 + (x1 - x0) * t,
                                              y0 + (y1 - y0) * t)
                if d < best:
                    best, bx, by = d, ux, uy
        if best >= clear:
            return [(p[0], p[1]) for p in pts], moved, True
        if bx == 0.0 and by == 0.0:
            return [(p[0], p[1]) for p in pts], moved, False
        pts = [[p[0] + bx * step, p[1] + by * step] for p in pts]
        moved += step
    return [(p[0], p[1]) for p in pts], moved, False


def _poly_route_dist(poly, step=6.0):
    """Shortest distance from a footprint (edges sampled) to the racing line.
    A centroid test is not enough: a big building can have its middle 25 m
    away and still overhang the road."""
    best = 1e9
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        L = math.hypot(x1 - x0, y1 - y0)
        k = max(1, int(L / step))
        for j in range(k + 1):
            t = j / k
            best = min(best, dist_to_routes(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
            if best < 2.0:
                return best
    return best

# ---- building families: the real campus is brick + concrete + glass, with
#      the library in limestone, PAHB in dimpled stainless, the arena in metal.
GFX = {
    "Albin O. Kuhn Library and Gallery": "fac_concrete",
    "Administration": "fac_white",
    "The Commons": "fac_glass",
    "University Center": "fac_brick_tan",
    "True Grit's": "fac_brick_red",
    "Fine Arts": "fac_brick_tan",
    "Performing Arts & Humanities": "fac_panel",
    "Information Technology/Engineering": "fac_glass",
    "Interdisciplinary Life Sciences Building": "fac_brick_red",
    "Physics": "fac_brick_red",
    "Meyerhoff Hall": "fac_brick_red",
    "Chemistry Lecture Hall": "fac_brick_red",
    "Mathematics & Psychology": "fac_brick_red",
    "Engineering": "fac_brick_tan",
    "Sherman Hall": "fac_brick_tan",
    "Sondheim Hall": "fac_brick_tan",
    "Public Policy": "fac_brick_tan",
    "Retriever Activities Center": "fac_brick_red",
    "Chesapeake Employers Insurance Arena": "fac_metal_rib",
    "Alumni House": "fac_brick_dark",
    "Campus Police": "fac_brick_dark",
    "Central Plant": "fac_brick_tan",
    "Chesapeake Hall": "fac_brick_dark",
    "Susquehanna Hall": "fac_brick_dark",
    "Patapsco Hall": "fac_brick_dark",
    "Harbor Hall": "fac_brick_dark",
    "Potomac Hall": "fac_brick_dark",
    "Erickson Hall": "fac_brick_dark",
    "Walker Avenue Apartments I": "fac_brick_dark",
    "Walker Avenue Apartments II": "fac_brick_dark",
    "Walker Avenue Apartments III": "fac_brick_dark",
    "Walker Avenue Garage": "fac_concrete",
    "Administration Drive Garage": "fac_concrete",
    "Warehouse Central Receiving": "fac_metal_rib",
    "Facilities Management": "fac_brick_tan",
}
GREEN_ROOF = {"Interdisciplinary Life Sciences Building": "roof_green"}
METAL_ROOF = {"Chesapeake Employers Insurance Arena": "roof_metal",
              "Warehouse Central Receiving": "roof_metal",
              "Walker Avenue Garage": "roof_metal"}
TOWERS = {"Albin O. Kuhn Library and Gallery": 1.0,
          "Administration": 0.85,
          "The Commons": 0.7}

SIGN_NAMES = [
    "ALBIN O. KUHN LIBRARY", "THE COMMONS", "TRUE GRIT'S",
    "UNIVERSITY CENTER", "ADMINISTRATION", "RETRIEVER ACTIVITIES CENTER",
    "PERFORMING ARTS & HUMANITIES", "FINE ARTS", "PHYSICS",
    "MEYERHOFF CHEMISTRY", "MATH & PSYCHOLOGY", "ENGINEERING",
    "INFORMATION TECHNOLOGY", "INTERDISCIPLINARY SCIENCES",
    "PUBLIC POLICY", "SHERMAN HALL", "SONDHEIM HALL", "CHESAPEAKE HALL",
    "SUSQUEHANNA HALL", "PATAPSCO HALL", "HARBOR HALL", "ERICKSON HALL",
    "CHESAPEAKE ARENA", "STADIUM", "WALKER APARTMENTS", "CENTRAL PLANT",
    "CAMPUS POLICE", "FACILITIES", "ALUMNI HOUSE", "PARKING",
    "UMBC EVENTS CENTER", "BIOLOGICAL SCIENCES",
]
SIGN_INDEX = {n: i for i, n in enumerate(SIGN_NAMES)}
SIGN_FOR = {
    "Albin O. Kuhn Library and Gallery": "ALBIN O. KUHN LIBRARY",
    "The Commons": "THE COMMONS",
    "True Grit's": "TRUE GRIT'S",
    "University Center": "UNIVERSITY CENTER",
    "Administration": "ADMINISTRATION",
    "Retriever Activities Center": "RETRIEVER ACTIVITIES CENTER",
    "Performing Arts & Humanities": "PERFORMING ARTS & HUMANITIES",
    "Fine Arts": "FINE ARTS",
    "Physics": "PHYSICS",
    "Meyerhoff Hall": "MEYERHOFF CHEMISTRY",
    "Mathematics & Psychology": "MATH & PSYCHOLOGY",
    "Engineering": "ENGINEERING",
    "Information Technology/Engineering": "INFORMATION TECHNOLOGY",
    "Interdisciplinary Life Sciences Building": "INTERDISCIPLINARY SCIENCES",
    "Public Policy": "PUBLIC POLICY",
    "Sherman Hall": "SHERMAN HALL",
    "Sondheim Hall": "SONDHEIM HALL",
    "Chesapeake Hall": "CHESAPEAKE HALL",
    "Susquehanna Hall": "SUSQUEHANNA HALL",
    "Patapsco Hall": "PATAPSCO HALL",
    "Harbor Hall": "HARBOR HALL",
    "Erickson Hall": "ERICKSON HALL",
    "Chesapeake Employers Insurance Arena": "CHESAPEAKE ARENA",
    "Walker Avenue Apartments I": "WALKER APARTMENTS",
    "Walker Avenue Apartments II": "WALKER APARTMENTS",
    "Walker Avenue Apartments III": "WALKER APARTMENTS",
    "Central Plant": "CENTRAL PLANT",
    "Campus Police": "CAMPUS POLICE",
    "Facilities Management": "FACILITIES",
    "Alumni House": "ALUMNI HOUSE",
}


def _poly_inset(poly, d):
    """Offset a simple polygon inward by d (averaged edge normals)."""
    n = len(poly)
    if n < 3:
        return list(poly)
    area = _signed_area(poly)
    sgn = 1.0 if area > 0 else -1.0
    out = []
    for i in range(n):
        x0, y0 = poly[i - 1]
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        ax, ay = x1 - x0, y1 - y0
        bx, by = x2 - x1, y2 - y1
        la = math.hypot(ax, ay) or 1.0
        lb = math.hypot(bx, by) or 1.0
        # inward normal of a CCW polygon is (-dy, dx)
        n1 = (-ay / la * sgn, ax / la * sgn)
        n2 = (-by / lb * sgn, bx / lb * sgn)
        nx, ny = n1[0] + n2[0], n1[1] + n2[1]
        nl = math.hypot(nx, ny) or 1.0
        out.append((x1 + nx / nl * d, y1 + ny / nl * d))
    return out


def _roof_props(poly, zg, h, name, seed):
    """Mechanical penthouse, fans and vents: roofs read as roofs."""
    cx = sum(p[0] for p in poly) / len(poly)
    cy = sum(p[1] for p in poly) / len(poly)
    h1 = _hash2(seed * 1.7, 3.1)
    h2 = _hash2(seed * 2.3 + 4, 7.7)
    h3 = _hash2(seed * 3.1 + 9, 1.9)
    # largest safe offset inside the footprint (search a shrinking ring)
    def inside(x, y, pad=2.0):
        if not _in_poly(poly, x, y):
            return False
        for dx, dy in ((pad, 0), (-pad, 0), (0, pad), (0, -pad)):
            if not _in_poly(poly, x + dx, y + dy):
                return False
        return True

    spots = []
    for k in range(10):
        a = 2 * math.pi * k / 10 + 0.7
        rr = 0.10 + 0.22 * ((k * 3) % 7) / 7.0
        x = cx + math.cos(a) * rr * 40.0
        y = cy + math.sin(a) * rr * 40.0
        if inside(x, y):
            spots.append((x, y))
    if not spots:
        spots = [(cx, cy)]
    zt = zg + h
    # stair / mechanical penthouse
    px, py = spots[0]
    geo_box_r("roof_metal", px, py, zt - 0.2, zt + 2.4,
              4.0 + 3.0 * h1, 3.2 + 2.4 * h2, h3 * math.pi, roof_mat="roof_metal")
    n = 0
    for (x, y) in spots[1:4]:
        if n >= 3:
            break
        s = 0.9 + 1.1 * _hash2(seed + n * 5, 2.2)
        geo_box_r("roof_membrane", x, y, zt - 0.2, zt + 0.9, s * 2.2, s * 1.6,
                  (h1 + n * 0.37) * math.pi, roof_mat="roof_membrane")
        n += 1
    for k in range(2):
        x, y = spots[min(len(spots) - 1, 4 + k)]
        geo_cyl("dark", x, y, zt, zt + 0.6, 0.35, seg=8)


def _footprint_ground(poly):
    """Lowest ground along a footprint boundary (and under its centroid).

    Buildings used to take the ground height at the centroid only and bury the
    plinth 2.5 m, so on a slope the downhill wall could stop in mid-air.  The
    foundation is now measured from the lowest point the walls stand on.  Points
    outside the terrain slab are ignored (the DEM is clamped at its edge, which
    used to read as a 40 m cliff under the perimeter buildings)."""
    tx0, tx1, ty0, ty1 = terrain_bounds()
    pts = list(poly)
    n = len(poly)
    pts.append((sum(p[0] for p in poly) / n, sum(p[1] for p in poly) / n))
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        pts.append(((x0 + x1) * 0.5, (y0 + y1) * 0.5))
        pts.append((x0 * 0.75 + x1 * 0.25, y0 * 0.75 + y1 * 0.25))
        pts.append((x0 * 0.25 + x1 * 0.75, y0 * 0.25 + y1 * 0.75))
    pts = [(x, y) for x, y in pts if tx0 < x < tx1 and ty0 < y < ty1]
    if not pts:
        return None
    return min(ground_at(x, y) for x, y in pts)


def geo_building(poly, zg, h, name, kind, seed, glass_ground=False):
    """A campus building: plinth, ground floor, facade, parapet, roof, plant,
    entrance canopy + steps and (for named buildings) a real name sign."""
    if len(poly) < 3:
        return
    if _signed_area(poly) < 0:
        poly = poly[::-1]
    wall = GFX.get(name) or ("fac_brick_dark" if kind == "residence"
                             else "fac_brick_tan")
    roof = GREEN_ROOF.get(name) or METAL_ROOF.get(name)
    if not roof:
        hh = _hash2(seed * 3.7 + 1.3, 9.1)
        roof = ("roof_membrane", "roof", "roof_membrane",
                "roof_metal")[int(hh * 4) % 4]
        if kind == "residence":
            roof = "roof_membrane" if hh < 0.7 else "roof"
    cxb = sum(p[0] for p in poly) / len(poly)
    cyb = sum(p[1] for p in poly) / len(poly)
    gmin = _footprint_ground(poly)
    if gmin is None:
        _CLIFFS.append((99.0, name or "unnamed %s" % kind, cxb, cyb))
        return
    drop = zg - gmin
    # The map edge carries DEM artefacts (a 40 m step inside 5 m), so a handful
    # of perimeter footprints read as standing on a cliff.  They are far off
    # the circuit and never visible; a 40 m plinth would be worse than no
    # building, so skip those and record the rest for the QA pass.
    if drop > 14.0:
        _CLIFFS.append((drop, name or "unnamed %s" % kind, cxb, cyb))
        return
    if drop > 0.25:
        _FLOATERS.append((drop, name or "unnamed %s" % kind, cxb, cyb))
    _BUILDING_QA.append({"name": name, "kind": kind, "x": cxb, "y": cyb,
                         "zg": zg, "gmin": gmin, "drop": drop,
                         "z0": min(zg - 2.5, gmin - 1.8)})
    z0 = min(zg - 2.5, gmin - 1.8)
    z1 = zg + 1.0
    ztop = zg + h
    g = _g("base_dark")
    _wall_band(g, poly, z0, z1, tu=8.0, tv=2.0)
    zz = z1
    public = name in GFX and (kind == "hero" or name in (
        "The Commons", "University Center", "True Grit's",
        "Retriever Activities Center", "Albin O. Kuhn Library and Gallery",
        "Administration", "Fine Arts", "Performing Arts & Humanities",
        "Information Technology/Engineering",
        "Interdisciplinary Life Sciences Building",
        "Chesapeake Employers Insurance Arena"))
    if h >= 7.0 and public:
        _wall_band(_g("fac_ground"), poly, z1, z1 + 3.8, tu=8.0, tv=4.0)
        zz = z1 + 3.8
    _wall_band(_g(wall), poly, zz, ztop, tu=8.0, tv=4.0)
    # parapet + roof deck (inset so it never z-fights the facade)
    ins = _poly_inset(poly, 0.18)
    _wall_band(_g("base_dark"), ins, ztop - 0.25, ztop + 0.65, tu=8.0, tv=2.0)
    _cap(_g(roof), ins, ztop - 0.25, tile=6.0)
    if h >= 6.0 and abs(_signed_area(poly)) > 120.0:
        _roof_props(ins, zg, h, name, seed)

    # ---- entrance: the side facing the nearest road, with canopy + steps
    cx = sum(p[0] for p in poly) / len(poly)
    cy = sum(p[1] for p in poly) / len(poly)
    d, ux, uy = nearest_route_vec(cx, cy)
    if d > 400:
        return
    # closest edge midpoint to the road-facing point
    best = None
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        mx, my = (x0 + x1) * 0.5, (y0 + y1) * 0.5
        L = math.hypot(x1 - x0, y1 - y0)
        sc = math.hypot(mx - (cx + ux * 60), my - (cy + uy * 60))
        if best is None or sc < best[0]:
            best = (sc, i, mx, my, L, x0, y0, x1, y1)
    _, i, mx, my, L, x0, y0, x1, y1 = best
    if L < 3.5:
        return
    ex, ey = (x1 - x0) / L, (y1 - y0) / L        # along the wall
    nx, ny = -ey, ex
    if nx * ux + ny * uy < 0:                    # make it point at the road
        nx, ny = -nx, -ny
    yaw = math.atan2(ey, ex)                     # width axis along the wall
    zgb = ground_at(mx + nx * 1.0, my + ny * 1.0)
    # steps (3 treads down to the ground)
    for k in range(3):
        geo_box_r("pav_concrete", mx + nx * (1.3 + k * 0.45),
                  my + ny * (1.3 + k * 0.45), zgb - 0.45 + k * 0.15,
                  zgb + 0.02 + k * 0.15, min(7.0, L * 0.8), 0.55, yaw,
                  uv_s=2.0)
    # canopy
    geo_box_r("fac_white", mx + nx * 1.7, my + ny * 1.7,
              z1 + 3.5, z1 + 3.85, min(8.0, L * 0.85), 3.0, yaw,
              roof_mat="fac_white", uv_s=4.0)
    for s2 in (-1.0, 1.0):
        px = mx + nx * 2.9 + ex * s2 * min(3.0, L * 0.3)
        py = my + ny * 2.9 + ey * s2 * min(3.0, L * 0.3)
        geo_cyl("dark", px, py, zgb, z1 + 3.5, 0.12, seg=6)
    # glass door on the wall
    geo_quad("fac_glass",
             [Vector((mx - ex * 2.0, my - ey * 2.0, zgb + 0.1)),
              Vector((mx + ex * 2.0, my + ey * 2.0, zgb + 0.1)),
              Vector((mx + ex * 2.0, my + ey * 2.0, z1 + 2.9)),
              Vector((mx - ex * 2.0, my - ey * 2.0, z1 + 2.9))],
             uv=[(0, 0), (1, 0), (1, 1), (0, 1)])
    # building name sign
    sname = SIGN_FOR.get(name)
    if sname and sname in SIGN_INDEX:
        u0, v0, u1, v1 = _sign_uv(SIGN_INDEX[sname])
        sw = min(9.0, L * 0.9)
        geo_sign("sign_names", mx + nx * 0.30, my + ny * 0.30, z1 + 3.9,
                 sw, min(1.6, max(1.0, h * 0.16)), yaw, u0, v0, u1, v1)
    # tower / setback massing for the signature buildings
    tw = TOWERS.get(name)
    if tw and h > 10:
        # rectangle aligned with the longest edge, over the centroid
        al = max(range(len(poly)),
                 key=lambda i2: math.hypot(poly[(i2 + 1) % len(poly)][0] - poly[i2][0],
                                           poly[(i2 + 1) % len(poly)][1] - poly[i2][1]))
        x0, y0 = poly[al]
        x1, y1 = poly[(al + 1) % len(poly)]
        L2 = math.hypot(x1 - x0, y1 - y0) or 1.0
        ya = math.atan2(y1 - y0, x1 - x0)
        w2 = 14.0 + 10.0 * tw
        d2 = 11.0 + 6.0 * tw
        geo_box_r("fac_glass", cx, cy, ztop - 0.3, ztop + h * 0.28,
                  min(w2, L2 * 0.8), d2, ya, roof_mat="roof_metal", uv_s=8.0)


def build_buildings(mats, blds):
    keep = []
    for b in blds:
        poly = b["poly"]
        if b["area"] < BUILD_MIN_AREA:
            continue
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        if LOOP_PTS is None:
            d = min(_poly_route_dist(poly), dist_to_routes(cx, cy))
        else:
            # distance to the *racing* corridor only: a building may sit right
            # beside a side street (real campus), it may not block the circuit
            d = _loop_dist(poly)
        if d > BUILD_RANGE:
            continue
        tx0, tx1, ty0, ty1 = terrain_bounds()
        if not (tx0 < cx < tx1 and ty0 < cy < ty1):
            continue
        # never build on (or overhang) the racing line itself
        if d < 12.0:
            if b.get("src") == "osm":      # real footprint on the corridor: skip
                continue
            fixed = None
            for scale in (1.0, 0.85, 0.72, 0.6, 0.5):
                cx0 = sum(p[0] for p in poly) / len(poly)
                cy0 = sum(p[1] for p in poly) / len(poly)
                trial = [(cx0 + (p[0] - cx0) * scale, cy0 + (p[1] - cy0) * scale)
                         for p in poly]
                trial, moved, ok = _push_off_route(trial, clear=12.5)
                if ok:
                    fixed = (trial, moved, scale)
                    break
            if fixed is None:
                print("[buildings] dropped %s at %.1f m (campus core is full)"
                      % (b.get("name", "?"), d))
                continue
            poly, _, scale = fixed
            d = 12.5
            b = dict(b, poly=poly)
        keep.append((d, b))
    keep.sort(key=lambda t: t[0])
    keep = keep[:BUILD_MAX]
    for d, b in keep:
        poly = [(float(x), float(y)) for x, y in b["poly"]]
        _EXTRA_PTS.extend(poly)
        _BLOCK.append(((min(p[0] for p in poly), max(p[0] for p in poly),
                        min(p[1] for p in poly), max(p[1] for p in poly)), poly))

    kinds = {}
    for k, (d, b) in enumerate(keep):
        poly = [(float(x), float(y)) for x, y in b["poly"]]
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        zg = ground_at(cx, cy)
        h = float(b["h"])
        geo_building(poly, zg, h, b.get("name", ""), b["kind"], k)
        kinds[b["kind"]] = kinds.get(b["kind"], 0) + 1
    print("[buildings] %d footprints kept (of %d loaded): %s"
          % (len(keep), len(blds), kinds))
    _FLOATERS.sort(reverse=True)
    if _FLOATERS:
        print("[buildings] foundation fix: %d hillside footprints had a plinth"
              " gap; worst:" % len(_FLOATERS))
        for gap, name, x, y in _FLOATERS[:8]:
            print("    %-38s %5.2f m at (%.0f, %.0f)" % (name, gap, x, y))
    else:
        print("[buildings] foundation check: every plinth is buried")
    if _CLIFFS:
        print("[buildings] %d footprints skipped on map-edge terrain cliffs"
              % len(_CLIFFS))
    try:
        with open(os.path.join(HERE, "ref", "qa_buildings.json"), "w") as fh:
            json.dump(_BUILDING_QA, fh)
    except OSError:
        pass


# ----------------------------------------------------------------------------- features
def register_road_avoid(rows_list):
    """Seed the tree-avoidance grid with every road centreline."""
    n = 0
    for rows in rows_list:
        for sm in rows:
            _DECAL_GRID.setdefault(
                (int(sm["p"].x // 12.0), int(sm["p"].y // 12.0)),
                []).append((sm["p"].x, sm["p"].y))
            n += 1
    print("[features] %d road points in the tree-avoidance grid" % n)


def register_paved(paved):
    """Seed the 12 m decal grid with the artwork's paved cells.

    The ground texture carries the road network, but the dressing code still
    needs to know where tarmac is so trees do not grow out of it.
    """
    if not paved:
        return
    n = 0
    for x, y in paved["pts"]:
        _DECAL_GRID.setdefault((int(x // 12.0), int(y // 12.0)), []).append(
            (float(x), float(y)))
        n += 1
    print("[features] %d paved cells from the map artwork" % n)


def _flat_poly(mat, poly, lift=0.05):
    """Flat polygon that follows the terrain at its vertices."""
    g = _g(mat)
    b = len(g["v"])
    for (x, y) in poly:
        g["v"].append(Vector((x, y, ground_at(x, y) + lift)))
    cx = sum(p[0] for p in poly) / len(poly)
    cy = sum(p[1] for p in poly) / len(poly)
    c = len(g["v"])
    g["v"].append(Vector((cx, cy, ground_at(cx, cy) + lift)))
    for i in range(len(poly)):
        j = (i + 1) % len(poly)
        g["f"].append((b + i, b + j, c))
        g["uv"].extend([(poly[i][0] / 8.0, poly[i][1] / 8.0),
                        (poly[j][0] / 8.0, poly[j][1] / 8.0),
                        (cx / 8.0, cy / 8.0)])

def build_road_decals(feats, skip=24.0, tile=8.0):
    """Flatten the OSM campus road network into the ground so the world reads
    as a campus, not a ribbon on a lawn.  Segments inside the racing corridor
    are skipped (the track has its own road there)."""
    n_quads = 0
    tx0, tx1, ty0, ty1 = terrain_bounds()
    for dec in feats.get("road_decals", []):
        pts = [(float(a), float(b)) for a, b in dec["pts"]]
        w = float(dec.get("width", 6.0))
        g = _g("deck" if w >= 5.5 else "path")
        hw = w * 0.5
        for i in range(len(pts) - 1):
            (px0, py0), (px1, py1) = pts[i], pts[i + 1]
            dx, dy = px1 - px0, py1 - py0
            L = math.hypot(dx, dy)
            if L < 0.5:
                continue
            # cut the decal into ~6 m pieces so the ribbon ends cleanly at the
            # exclusion ring instead of one ragged quad-stub per OSM way
            nseg = max(1, int(math.ceil(L / 6.0)))
            for k in range(nseg):
                t0, t1 = k / nseg, (k + 1) / nseg
                x0, y0 = px0 + dx * t0, py0 + dy * t0
                x1, y1 = px0 + dx * t1, py0 + dy * t1
                mx, my = (x0 + x1) * 0.5, (y0 + y1) * 0.5
                # only the campus core: near the circuit, and on the ground slab
                if not (tx0 + 10.0 < mx < tx1 - 10.0 and ty0 + 10.0 < my < ty1 - 10.0):
                    continue
                if dist_to_routes(mx, my) < skip:
                    continue
                nx, ny = -dy / L * hw, dx / L * hw
                quad = [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny),
                        (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]
                b = len(g["v"])
                for (x, y) in quad:
                    g["v"].append(Vector((x, y, ground_at(x, y) + 0.035)))
                g["f"].append((b, b + 1, b + 2, b + 3))
                for (x, y) in quad:
                    g["uv"].append((x / tile, y / tile))
                for (x, y) in quad:
                    _DECAL_GRID.setdefault((int(x // 12.0), int(y // 12.0)), []).append((x, y))
                n_quads += 1
    print("[features] %d road-decal quads" % n_quads)

def build_features(mats, feats):
    n_park = 0
    n_pitch = 0
    for f in feats["features"]:
        poly = [(float(x), float(y)) for x, y in f["poly"]]
        if len(poly) < 3:
            continue
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        d = dist_to_routes(cx, cy)
        if d > 470.0:
            continue
        _EXTRA_PTS.extend(poly)
        if f["kind"] in ("parking", "pitch") and len(poly) > 2:
            _BLOCK.append(((min(p[0] for p in poly), max(p[0] for p in poly),
                            min(p[1] for p in poly), max(p[1] for p in poly)),
                           poly))
        if f["kind"] == "pitch" and 200.0 < abs(_signed_area(poly)) < 40000.0:
            n_pitch += 1
            continue
        if f["kind"] == "parking":
            n_park += 1
    build_road_decals(feats)
    print("[features] %d parking lots, %d pitches" % (n_park, n_pitch))

# ----------------------------------------------------------------------------- dressing
# Campus detail pass: species-varied trees, street furniture, parking, fields,
# plazas, the True Grit statue and the entrance monument.  Every placement is
# hash-seeded by position, so rebuilds are identical.

TREE_KINDS = [
    # name, leaf, bark, trunk h, canopy rx, canopy rz, blobs, style
    ("maple",    "leaf_autumn",  "bark",       2.4, 2.9, 3.2, 3, "round"),
    ("oak",      "leaf_green",   "bark",       2.2, 3.5, 3.6, 3, "round"),
    ("elm",      "leaf_gold",    "bark",       3.0, 3.1, 3.4, 3, "round"),
    ("beech",    "leaf_dark",    "bark",       2.6, 3.3, 3.3, 3, "round"),
    ("birch",    "leaf_green",   "bark_birch", 3.4, 2.3, 2.8, 3, "round"),
    ("blossom",  "leaf_blossom", "bark_birch", 2.2, 1.8, 2.0, 3, "round"),
    ("pine",     "needles",      "bark",       1.2, 2.6, 4.6, 0, "conifer"),
    ("spruce",   "needles",      "bark",       1.0, 2.0, 5.6, 0, "conifer"),
]
_TREE_BY_NAME = {t[0]: t for t in TREE_KINDS}

_OCC = {}
_BLOCK_GRID = {}


def _occ_free(x, y, r):
    kx, ky = int(x // 4.0), int(y // 4.0)
    rad = int((r + 2.5) // 4.0) + 1
    for dx in range(-rad, rad + 1):
        for dy in range(-rad, rad + 1):
            for (ox, oy, orr) in _OCC.get((kx + dx, ky + dy), ()):
                if (ox - x) ** 2 + (oy - y) ** 2 < (r + orr) ** 2:
                    return False
    return True


def _occ_add(x, y, r):
    _OCC.setdefault((int(x // 4.0), int(y // 4.0)), []).append((x, y, r))


def _in_block(x, y, pad=1.0):
    kx, ky = int(x // 16.0), int(y // 16.0)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for (bx0, bx1, by0, by1) in _BLOCK_GRID.get((kx + dx, ky + dy), ()):
                if bx0 - pad < x < bx1 + pad and by0 - pad < y < by1 + pad:
                    return True
    return False


def _clear_verge(x, y, pad=0.5):
    if not race_clear(x, y, pad):
        return False
    return all(ground_material(x + dx * pad, y + dy * pad) in (0, 4)
               for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)))


def _in_water(x, y):
    for poly, wz in _WATER:
        if _in_poly(poly, x, y):
            return True
    return False


def _litter_patch(x, y, zg, r, seed):
    """A drift of fallen leaves on the lawn under a tree."""
    n = 9
    poly = [circle_point((x, y), r * (0.58 + 0.55 * _hash2(seed, i)),
                         i * 360.0 / n + 22.0 * _hash2(i, seed))
            for i in range(n)]
    _flat_poly("litter", poly, lift=0.035)


def _tuft(x, y, zg, scale=1.0, seed=0):
    """Clump of tall grass: five thin 3-sided blades, no bushes."""
    for k in range(5):
        a = 2 * math.pi * (k / 5.0) + seed * 0.7
        d = 0.10 + 0.18 * _hash2(seed + k, 4.1)
        h = (0.26 + 0.30 * _hash2(seed, k + 3.0)) * scale
        geo_cone("grass_meadow", x + math.cos(a) * d * scale,
                 y + math.sin(a) * d * scale, zg - 0.05, 0.085 * scale, h,
                 seg=3, cap=False, phase=a)


def _tree(x, y, zg, kind, scale=1.0, seed=0):
    name, leaf, bark, th, rx, rz, blobs, style = kind
    s = scale
    lean = (_hash2(seed, 3.1) - 0.5) * 0.5
    # fallen-leaf drift under the deciduous trees: the lawns read as mown
    # carpet without it, and the theme is an October afternoon
    if style != "conifer" and leaf in ("leaf_gold", "leaf_autumn", "leaf_green") \
            and _hash2(seed, 7.7) < 0.55 and _clear_verge(x, y, 1.2):
        _litter_patch(x, y, zg, 1.3 + 1.6 * _hash2(seed, 2.2), seed)
    if style == "conifer":
        # Root flare, then a tapered trunk that overlaps the lowest tier: the
        # old cones started above the trunk, leaving a visible gap under the
        # skirt.
        # seven tightly overlapping tiers: widely spaced cones read as a
        # stepped pyramid with a dark disk under every skirt
        tiers = 7
        tier_h = rz * s * 0.46
        base0 = zg + max(0.55, th * s * 0.55)
        trunk_top = base0 + tier_h * 0.30 * (tiers - 1) + tier_h * 0.60
        geo_trunk(bark, x, y, zg - 0.25, zg + 0.50 * s,
                  0.42 * s, 0.24 * s, seg=8, phase=seed * 0.9)
        geo_trunk(bark, x, y, zg + 0.42 * s, trunk_top,
                  0.24 * s, 0.09 * s, seg=8, phase=seed * 0.9)
        for k in range(tiers):
            f = 1.0 - 0.132 * k
            # a little azimuth wobble per tier so the silhouette is not a
            # perfect stack of cones
            ox = 0.12 * rx * s * math.sin(seed * 1.3 + k * 1.9)
            oy = 0.12 * rx * s * math.cos(seed * 0.7 + k * 2.3)
            geo_cone(leaf, x + lean * 0.24 * k + ox, y + lean * 0.17 * k + oy,
                     base0 + tier_h * 0.30 * k, rx * s * f,
                     tier_h * (1.12 - 0.04 * k), seg=12,
                     phase=seed * 0.7 + k * 0.55)
        return
    # Broadleaf: root flare, trunk running up into the crown, four or five
    # limbs fanning into separate lobes, then the lobes themselves plus a
    # couple of crown clumps.  One big ellipsoid read as a smooth green ball;
    # a cluster of overlapping, individually-roughened lobes gives the ragged
    # silhouette a real tree has, and the limbs show through the gaps at the
    # underside instead of ending invisible inside the mass.
    big = rz * s >= 2.8
    seg = 10 if big else 8
    rings = 5 if big else 4
    cz = zg + th * s * 0.90 + rz * s * 0.76
    unders = cz - rz * s * 0.66
    trunk_top = max(zg + th * s, unders + 0.70 * s)
    geo_trunk(bark, x, y, zg - 0.22, zg + 0.58 * s,
              0.46 * s, 0.28 * s, seg=8, phase=seed * 0.8)
    geo_trunk(bark, x, y, zg + 0.50 * s, trunk_top,
              0.28 * s, 0.12 * s, seg=8, phase=seed * 0.8)
    # lobes: alternate high/low so the outline is scalloped rather than domed
    nlobe = 4 + (1 if big else 0) + (1 if _hash2(seed, 4.4) < 0.5 else 0)
    for k in range(nlobe):
        a = 2 * math.pi * k / nlobe + 0.9 * _hash2(seed * 5 + k, 1.7)
        rr = rx * s * (0.40 + 0.13 * _hash2(seed, k + 2.0))
        liftz = rz * s * (-0.14 + 0.40 * ((k * 7) % 5) / 4.0 +
                          0.16 * _hash2(seed + k, 3.3))
        lr = rx * s * (0.38 + 0.10 * _hash2(k, seed + 5.0))
        lz = cz + liftz
        # limb ends just inside its lobe, never poking out of the foliage
        p0 = Vector((x + 0.10 * s * math.cos(a), y + 0.10 * s * math.sin(a),
                     trunk_top - 0.85 * s))
        p1 = Vector((x + math.cos(a) * (rr - lr * 0.90),
                     y + math.sin(a) * (rr - lr * 0.90),
                     lz - rz * s * 0.04))
        geo_limb(bark, p0, p1, 0.17 * s, 0.055 * s, seg=5)
        geo_blob(leaf, x + lean * 0.4 + math.cos(a) * rr,
                 y + lean * 0.28 + math.sin(a) * rr, lz,
                 lr, lr * (0.86 + 0.18 * _hash2(seed, k + 9.0)),
                 rz * s * (0.34 + 0.10 * _hash2(k + 1, seed)),
                 seg=max(6, seg - 3), rings=4,
                 seed=seed * 7 + 5 + k, flat=0.58, rough=0.19)
    # the crown mass tying the lobes together, slightly flattened
    geo_blob(leaf, x + lean * 0.5, y + lean * 0.35, cz,
             rx * s * 0.74, rx * s * 0.70, rz * s * 0.80, seg=seg, rings=rings,
             seed=seed * 7 + 1, flat=0.55, rough=0.16)
    # two small crown clumps: the top of a canopy is rarely a smooth dome
    for k in range(2):
        a = 2 * math.pi * (0.11 + 0.5 * k) + 0.9 * _hash2(seed, k + 11.0)
        rr = rx * s * (0.26 + 0.07 * k)
        geo_blob(leaf, x + math.cos(a) * rx * s * 0.34,
                 y + math.sin(a) * rx * s * 0.34,
                 cz + rz * s * (0.56 + 0.14 * k),
                 rr, rr * 0.9, rz * s * 0.24,
                 seg=6, rings=3, seed=seed * 11 + k, flat=0.45, rough=0.20)


def _shrub(x, y, zg, scale=1.0, leaf="leaf_dark", seed=0):
    geo_blob(leaf, x, y, zg + 0.55 * scale, 0.85 * scale, 0.75 * scale,
             0.70 * scale, seg=9, rings=4, seed=seed, flat=0.55)
    for i in range(2):
        a = seed * 0.77 + i * math.pi
        geo_blob(leaf, x + 0.48 * scale * math.cos(a), y + 0.43 * scale * math.sin(a),
                 zg + 0.47 * scale, 0.48 * scale, 0.40 * scale, 0.52 * scale,
                 seg=7, rings=4, seed=seed + i + 1, flat=0.68)


def _lamp(x, y, zg, yaw=0.0, h=7.6, banner=False):
    geo_cyl("dark", x, y, zg, zg + h, 0.13, seg=6)
    geo_box_line("dark", x, y, x + math.cos(yaw) * 1.3,
                 y + math.sin(yaw) * 1.3, 0.12, 0.12, zg + h - 0.15)
    hx, hy = x + math.cos(yaw) * 1.3, y + math.sin(yaw) * 1.3
    geo_box_r("white", hx, hy, zg + h - 0.28, zg + h - 0.10, 0.55, 0.34, yaw)
    if banner:
        geo_box_r("sign_banner", x + math.cos(yaw + 1.57) * 0.0,
                  y + math.sin(yaw + 1.57) * 0.0, zg + h - 2.6, zg + h - 1.2,
                  0.06, 0.72, yaw, roof_mat="sign_banner", uv_s=1.4)


def _bench(x, y, zg, yaw):
    geo_box_r("bark", x, y, zg + 0.40, zg + 0.47, 1.7, 0.45, yaw)
    geo_box_r("bark", x - math.sin(yaw) * 0.26, y + math.cos(yaw) * 0.26,
              zg + 0.47, zg + 0.92, 1.7, 0.08, yaw)
    for s2 in (-1, 1):
        px = x + math.cos(yaw) * s2 * 0.7
        py = y + math.sin(yaw) * s2 * 0.7
        geo_box_r("dark", px, py, zg, zg + 0.42, 0.10, 0.42, yaw)


def _bin(x, y, zg):
    geo_cyl("dark", x, y, zg, zg + 0.85, 0.30, seg=8)
    geo_cyl("roof_metal", x, y, zg + 0.85, zg + 0.93, 0.33, seg=8)


def _bike_rack(x, y, zg, yaw):
    for s2 in (-0.35, 0.0, 0.35):
        px = x + math.cos(yaw) * s2
        py = y + math.sin(yaw) * s2
        geo_box_line("roof_metal", px - math.sin(yaw) * 0.45,
                     py + math.cos(yaw) * 0.45, px + math.sin(yaw) * 0.45,
                     py - math.cos(yaw) * 0.45, 0.07, 0.62, zg)


def _bollard(x, y, zg):
    geo_cyl("dark", x, y, zg, zg + 0.85, 0.10, seg=6)


def _hydrant(x, y, zg):
    geo_cyl("sign_roadblock", x, y, zg, zg + 0.70, 0.14, seg=7)
    geo_cyl("sign_roadblock", x, y, zg + 0.70, zg + 0.80, 0.09, seg=7)


def _blue_light(x, y, zg):
    geo_cyl("dark", x, y, zg, zg + 2.9, 0.08, seg=6)
    geo_box_r("car_blue", x, y, zg + 2.9, zg + 3.35, 0.42, 0.42, 0.0)
    geo_cyl("white", x, y, zg + 3.35, zg + 3.55, 0.10, seg=6)


def _picnic(x, y, zg, yaw):
    geo_box_r("bark", x, y, zg + 0.72, zg + 0.79, 1.8, 0.8, yaw)
    for s2 in (-0.85, 0.85):
        geo_box_r("bark", x + math.sin(yaw) * s2, y - math.cos(yaw) * s2,
                  zg + 0.44, zg + 0.50, 1.8, 0.30, yaw)
    for s2 in (-1, 1):
        geo_box_r("bark", x + math.cos(yaw) * s2 * 0.7,
                  y + math.sin(yaw) * s2 * 0.7, zg, zg + 0.72, 0.12, 0.7, yaw)


def _car(x, y, zg, yaw, mat):
    geo_box_r(mat, x, y, zg + 0.28, zg + 0.86, 4.3, 1.78, yaw)
    geo_box_r(mat, x - math.sin(yaw) * 0.0, y + math.cos(yaw) * 0.0,
              zg + 0.86, zg + 1.40, 2.3, 1.66, yaw)
    geo_box_r("fac_glass", x, y, zg + 0.98, zg + 1.36, 2.0, 1.70, yaw)
    for sx in (-1.35, 1.35):
        for sy in (-0.86, 0.86):
            px = x + math.cos(yaw) * sx - math.sin(yaw) * sy
            py = y + math.sin(yaw) * sx + math.cos(yaw) * sy
            geo_box_r("dark", px, py, zg, zg + 0.56, 0.62, 0.22, yaw)


def _stop_sign(x, y, zg, yaw):
    geo_cyl("dark", x, y, zg, zg + 2.1, 0.06, seg=5)
    u0, v0, u1, v1 = _sign_uv(0, 4, 4)
    geo_sign("sign_sheet", x, y, zg + 1.75, 0.75, 0.75, yaw, u0, v0, u1, v1)


def _signal_head(x, y, zg, yaw):
    """US three-lamp signal head on the end of a mast arm.

    The head is aimed so its lamp face looks at the traffic approaching the
    signal (karts / cars driving along the route's +t direction)."""
    s, c = math.sin(yaw), math.cos(yaw)
    z0 = zg + 4.55
    geo_box_r("dark", x, y, z0, z0 + 1.50, 0.56, 0.34, yaw)
    # visor hood over the top of the head
    geo_box_r("dark", x, y, z0 + 1.50, z0 + 1.60, 0.62, 0.42, yaw)
    for k, m in enumerate(("lamp_red", "lamp_amber", "lamp_green")):
        lz = z0 + 1.26 - k * 0.52
        # local -Y is the face the traffic sees
        px = x + s * 0.20
        py = y - c * 0.20
        geo_box_r(m, px, py, lz, lz + 0.30, 0.30, 0.07, yaw)


def _signal_pole(x, y, zg, yaw_face, arm_dir, arm_len):
    """Pole + mast arm + head.  arm_dir is the horizontal unit vector the arm
    points along (towards the carriageway)."""
    geo_cyl("dark", x, y, zg, zg + 6.55, 0.13, seg=8)
    geo_cyl("dark", x, y, zg, zg + 0.40, 0.20, seg=8)
    arm_yaw = math.atan2(arm_dir[1], arm_dir[0])
    hx = x + arm_dir[0] * arm_len
    hy = y + arm_dir[1] * arm_len
    geo_box_r("dark", (x + hx) * 0.5, (y + hy) * 0.5, zg + 6.10, zg + 6.32,
              arm_len, 0.16, arm_yaw)
    _signal_head(hx, hy, zg, yaw_face)


def _speed_sign(x, y, zg, yaw):
    geo_cyl("dark", x, y, zg, zg + 2.2, 0.06, seg=5)
    u0, v0, u1, v1 = _sign_uv(1, 4, 4)
    geo_sign("sign_sheet", x, y, zg + 1.70, 0.75, 0.75, yaw, u0, v0, u1, v1)


def _sheet_sign(x, y, zg, yaw, idx, w=0.75, h=0.75, hz=1.8):
    geo_cyl("dark", x, y, zg, zg + hz, 0.06, seg=5)
    u0, v0, u1, v1 = _sign_uv(idx, 4, 4)
    geo_sign("sign_sheet", x, y, zg + hz - h * 0.5 - 0.05, w, h, yaw,
             u0, v0, u1, v1)


def _bus_shelter(x, y, zg, yaw):
    # glass shelter, bench, route sign
    for s2 in (-1.6, 1.6):
        px = x + math.cos(yaw) * s2
        py = y + math.sin(yaw) * s2
        geo_box_r("dark", px, py, zg, zg + 2.6, 0.10, 0.10, yaw)
    geo_box_r("glass", x, y, zg + 0.15, zg + 2.45, 3.4, 0.06, yaw,
              uv_s=2.0)
    geo_box_r("roof_metal", x, y, zg + 2.45, zg + 2.62, 3.9, 1.7, yaw)
    _bench(x + math.sin(yaw) * 0.45, y - math.cos(yaw) * 0.45, zg, yaw)
    _sheet_sign(x + math.cos(yaw) * 2.3, y + math.sin(yaw) * 2.3, zg,
                yaw + math.pi / 2, 4)


def _goal(x, y, zg, yaw, w=7.3):
    for s2 in (-1, 1):
        px = x + math.cos(yaw) * s2 * w * 0.5
        py = y + math.sin(yaw) * s2 * w * 0.5
        geo_cyl("white", px, py, zg, zg + 2.44, 0.08, seg=5)
    geo_cyl("white", x, y, zg + 2.40, zg + 2.50, 0.80, seg=8)


def _bleacher(x, y, zg, yaw, rows=5, length=12.0):
    for k in range(rows):
        geo_box_r("roof_metal", x + math.sin(yaw) * k * 0.75,
                  y - math.cos(yaw) * k * 0.75, zg + k * 0.36,
                  zg + k * 0.36 + 0.36, length, 0.75, yaw)
    for s2 in (-1, 1):
        px = x + math.cos(yaw) * s2 * length * 0.5
        py = y + math.sin(yaw) * s2 * length * 0.5
        geo_box_r("dark", px, py, zg, zg + rows * 0.36 + 1.6, 0.12, 0.12, yaw)


def _lamp_far(x, y, zg):
    geo_cyl("dark", x, y, zg, zg + 12.0, 0.18, seg=6)
    geo_box_r("roof_metal", x, y, zg + 11.8, zg + 12.4, 1.2, 0.8, 0.0)
    geo_box_r("white", x, y, zg + 12.4, zg + 12.55, 2.4, 0.15, 0.0)


def _paint_line(x0, y0, x1, y1, w=0.12, z=None):
    dx, dy = x1 - x0, y1 - y0
    L = math.hypot(dx, dy)
    if L < 0.2:
        return
    nx, ny = -dy / L * w * 0.5, dx / L * w * 0.5
    corners = [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny),
               (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]
    geo_quad("white", [(x, y, z if z is not None else ground_at(x, y) + 0.036)
                       for x, y in corners], uv=[(0, 0), (1, 0), (1, 1), (0, 1)])


def _side_crosswalk(sm, nstripe=6):
    """Zebra across a side road (never across the racing surface)."""
    span = max(1.2, sm["w"] * 0.5 - 0.35)
    for k in range(nstripe):
        off = (k - (nstripe - 1) / 2.0) * 0.85
        p = sm["p"] + sm["t"] * off
        _paint_line(p.x - sm["l"].x * span, p.y - sm["l"].y * span,
                    p.x + sm["l"].x * span, p.y + sm["l"].y * span,
                    0.42)


def _tree_species_at(x, y, seed):
    """Local species mix: conifers on the wooded edges, blossom near quads."""
    h = _hash2(x * 0.021 + 3.1, y * 0.017 + 7.7)
    if h > 0.962:
        return _TREE_BY_NAME["blossom"]
    if h > 0.72:
        return _TREE_BY_NAME["pine"] if (h > 0.82) else _TREE_BY_NAME["spruce"]
    order = ["maple", "oak", "elm", "beech", "birch"]
    return _TREE_BY_NAME[order[int(h * len(order)) % len(order)]]


def build_dressing(mats, rows, net=None):
    net = net or []
    for (bx0, bx1, by0, by1), _bp in _BLOCK:
        _BLOCK_GRID.setdefault((int((bx0 + bx1) * 0.5 // 16.0),
                                int((by0 + by1) * 0.5 // 16.0)), []).append(
            (bx0, bx1, by0, by1))
    # widen the block grid: a big building can spill into a neighbour cell
    grid2 = {}
    for (kx, ky), items in _BLOCK_GRID.items():
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                grid2.setdefault((kx + dx, ky + dy), []).extend(items)
    _BLOCK_GRID.clear()
    _BLOCK_GRID.update(grid2)

    trees = {"street": 0, "lawn": 0, "wood": 0}
    shrubs = 0
    lamps = 0

    # ---- 1. street trees along the racing loop, both sides, mixed species
    n = len(rows)
    step = max(1, int(round(15.0 / ROAD_DS)))
    for i in range(0, n, step):
        sm = rows[i]
        for side in (-1.0, 1.0):
            if _hash2(i * 1.7, side * 3.1) < 0.22:
                continue
            lat = side * (sm["w"] * 0.5 + 5.5 + 7.0 * _hash2(i, side + 4))
            p = sm["p"] + sm["l"] * lat
            if _in_block(p.x, p.y, 3.0) or _in_water(p.x, p.y):
                continue
            if not _clear_verge(p.x, p.y, 2.4) or not _occ_free(p.x, p.y, 2.4):
                continue
            kind = _tree_species_at(p.x, p.y, i)
            zg = ground_at(p.x, p.y)
            _tree(p.x, p.y, zg, kind, 0.80 + 0.35 * _hash2(i, 9), seed=i * 3 + int(side))
            _occ_add(p.x, p.y, 2.2)
            trees["street"] += 1

    # ---- 2. formal rows along the network roads
    for rd in net:
        rr = rd["rows"]
        if len(rr) < 3:
            continue
        d_loop = min((sm["p"] - Vector((0, 0, 0))).length for sm in rr[:1])
        for j in range(0, len(rr), max(1, int(round(22.0 / ROAD_DS)))):
            sm = rr[j]
            if dist_to_routes(sm["p"].x, sm["p"].y) < 30.0:
                continue
            side = 1.0 if (j // 3) % 2 == 0 else -1.0
            p = sm["p"] + sm["l"] * side * (sm["w"] * 0.5 + 3.6)
            if _in_block(p.x, p.y, 2.0) or _in_water(p.x, p.y):
                continue
            if not _clear_verge(p.x, p.y, 2.0) or not _occ_free(p.x, p.y, 2.0):
                continue
            kind = _tree_species_at(p.x, p.y, j)
            zg = ground_at(p.x, p.y)
            _tree(p.x, p.y, zg, kind, 0.8 + 0.4 * _hash2(j, 2), seed=j * 5)
            _occ_add(p.x, p.y, 1.8)
            trees["street"] += 1

    # ---- 3. lawns and woods: denser the farther from the circuit
    tx0, tx1, ty0, ty1 = terrain_bounds()
    tx0 += 26.0; tx1 -= 26.0; ty0 += 26.0; ty1 -= 26.0
    step2 = 19.0
    gy = ty0
    row_k = 0
    while gy < ty1:
        gx = tx0
        col_k = 0
        while gx < tx1:
            h1 = _hash2(int(gx * 0.37), int(gy * 0.71))
            h2 = _hash2(int(gy * 0.53) + 11, int(gx * 0.29) + 7)
            x = gx + (h1 - 0.5) * step2 * 1.5
            y = gy + (h2 - 0.5) * step2 * 1.5
            gx += step2
            col_k += 1
            if dist_to_routes(x, y) < 26.0:
                continue
            d = math.hypot(x, y)
            far = min(1.0, max(0.0, (dist_to_routes(x, y) - 60.0) / 260.0))
            p = 0.30 + 0.42 * far
            if h1 > p:
                continue
            if _in_block(x, y, 3.0) or _in_water(x, y):
                continue
            if not _occ_free(x, y, 2.6):
                continue
            # keep sight lines open around the track: no woods right on it
            kind = _tree_species_at(x, y, row_k * 31 + col_k)
            zg = ground_at(x, y)
            sc = 0.75 + 0.55 * h2
            _tree(x, y, zg, kind, sc, seed=row_k * 97 + col_k * 13)
            _occ_add(x, y, 2.4)
            trees["wood" if far > 0.45 else "lawn"] += 1
        gy += step2
        row_k += 1
    print("[dress] trees: %s" % trees)

    # ---- 4. shrubs and hedges hugging the buildings
    for (bbox, poly) in _BLOCK:
        cx = (bbox[0] + bbox[1]) * 0.5
        cy = (bbox[2] + bbox[3]) * 0.5
        if dist_to_routes(cx, cy) > 320.0:
            continue
        k = int((bbox[1] - bbox[0] + bbox[3] - bbox[2]) / 6.0)
        for i in range(min(14, max(3, k))):
            a = 2 * math.pi * i / max(3, min(14, k)) + 0.6
            # point on the bbox ring, then nudge inward to the footprint edge
            x = cx + math.cos(a) * (bbox[1] - bbox[0]) * 0.55
            y = cy + math.sin(a) * (bbox[3] - bbox[2]) * 0.55
            if _in_poly(poly, x, y):
                continue
            if dist_to_routes(x, y) < 13.0:
                continue
            if not _occ_free(x, y, 1.0):
                continue
            zg = ground_at(x, y)
            _shrub(x, y, zg, 0.7 + 0.5 * _hash2(i, cx), seed=i + int(cx))
            _occ_add(x, y, 0.9)
            shrubs += 1
    print("[dress] %d shrubs" % shrubs)

    # ---- 5. street furniture along the loop
    step = max(1, int(round(26.0 / ROAD_DS)))
    for i in range(0, n, step):
        sm = rows[i]
        side = 1.0 if (i // step) % 2 == 0 else -1.0
        lat = sm["w"] * 0.5 + 2.6
        p = sm["p"] + sm["l"] * side * lat
        if not _clear_verge(p.x, p.y) or not _occ_free(p.x, p.y, 0.4):
            continue
        zg = ground_at(p.x, p.y)
        yaw = math.atan2(sm["t"].y, sm["t"].x) + math.pi / 2 * side
        if i % (step * 2) == 0:
            _lamp(p.x, p.y, zg, yaw, banner=(i % (step * 12) == 0))
            lamps += 1
        elif i % (step * 3) == step:
            _bench(p.x, p.y, zg, yaw + math.pi)
        elif i % (step * 3) == 2 * step:
            _bin(p.x, p.y, zg)
        _occ_add(p.x, p.y, 0.4)

    # ---- 6. sidewalk furniture + blue lights + hydrants
    for i in range(0, n, max(1, int(round(70.0 / ROAD_DS)))):
        sm = rows[i]
        side = -1.0 if (i // 7) % 2 == 0 else 1.0
        p = sm["p"] + sm["l"] * side * (sm["w"] * 0.5 + 3.2)
        zg = ground_at(p.x, p.y)
        if not _clear_verge(p.x, p.y) or not _occ_free(p.x, p.y, 0.5):
            continue
        style = (i // 7) % 5
        yaw = math.atan2(sm["t"].y, sm["t"].x)
        if style == 0:
            _blue_light(p.x, p.y, zg)
        elif style == 1:
            _hydrant(p.x, p.y, zg)
        elif style == 2:
            _bike_rack(p.x, p.y, zg, yaw)
        elif style == 3:
            _picnic(p.x, p.y, zg, yaw)
        else:
            _bollard(p.x, p.y, zg)
        _occ_add(p.x, p.y, 0.5)

    # ---- 7. crosswalks, stop signs and speed signs at the junctions
    gates = 0
    for rd in net:
        rr = rd["rows"]
        if not rr:
            continue
        for sm_side in (rr[0], rr[-1]):
            sm, d = LOOP.nearest(sm_side["p"].x, sm_side["p"].y)
            if sm is None or d > sm["w"] * 0.5 + 18.0:
                continue
            if any(math.hypot(sm["p"].x - cx, sm["p"].y - cy) < rr + 26.0
                   for (cx, cy), rr in ROUNDS):
                continue
            if not _occ_free(sm["p"].x, sm["p"].y, 0.1):
                continue
            side_sm = rr[0] if math.hypot(rr[0]["p"].x - sm["p"].x,
                                          rr[0]["p"].y - sm["p"].y) < \
                math.hypot(rr[-1]["p"].x - sm["p"].x,
                           rr[-1]["p"].y - sm["p"].y) else rr[-1]
            # the side road now meets the racing edge, so paint the zebra on
            # the sidewalk line 2.4 m out instead of on the tarmac
            if side_sm is rr[0]:
                out = rr[1]["p"] - rr[0]["p"] if len(rr) > 1 else sm["t"]
            else:
                out = rr[-2]["p"] - rr[-1]["p"] if len(rr) > 1 else -sm["t"]
            out = Vector((out.x, out.y, 0.0))
            if out.length < 1e-6:
                out = -sm["t"]
            out.normalize()
            cw = dict(side_sm)
            cw["p"] = side_sm["p"] + out * 2.4
            _side_crosswalk(cw)
            # sign on the verge, facing the side road
            side = 1.0 if _hash2(gates, 3.0) > 0.5 else -1.0
            px = sm["p"].x + sm["l"].x * side * (sm["w"] * 0.5 + 2.0)
            py = sm["p"].y + sm["l"].y * side * (sm["w"] * 0.5 + 2.0)
            if not _clear_verge(px, py):
                continue
            zg = ground_at(px, py)
            # face the sign down the side road (towards the traffic that has
            # to stop), not across the racing line
            yaw_face = math.atan2(out.x, -out.y)
            _stop_sign(px, py, zg, yaw_face)
            gates += 1
            break
    print("[dress] %d lamps, %d junction gates" % (lamps, gates))

    # ---- 8. bus shelters at four stops around the campus loop
    for k, frac in enumerate((0.10, 0.36, 0.61, 0.84)):
        i = int(frac * n)
        sm = rows[i]
        side = 1.0 if k % 2 == 0 else -1.0
        p = sm["p"] + sm["l"] * side * (sm["w"] * 0.5 + 3.8)
        zg = ground_at(p.x, p.y)
        if _clear_verge(p.x, p.y, 2.6) and _occ_free(p.x, p.y, 2.6):
            _bus_shelter(p.x, p.y, zg, math.atan2(sm["t"].y, sm["t"].x))
            _occ_add(p.x, p.y, 2.5)

    # ---- 9. speed limit signs near the start and the campus entrance
    for k in (int(0.02 * n), int(0.52 * n)):
        sm = rows[k]
        p = sm["p"] + sm["l"] * (sm["w"] * 0.5 + 2.2)
        _speed_sign(p.x, p.y, ground_at(p.x, p.y),
                    math.atan2(sm["t"].y, sm["t"].x) + math.pi)
    return trees, shrubs, lamps


def build_planting(rows):
    """Give the open verge pockets low planting beds and fallen leaf patches."""
    beds = 0
    for i in range(18, len(rows), 13):
        sm = rows[i]
        side = -1 if (i // 13) % 2 else 1
        p = sm["p"] + sm["l"] * (side * (sm["w"] * 0.5 + 9.0))
        if not _clear_verge(p.x, p.y, 3.2) or _in_block(p.x, p.y, 3.0):
            continue
        if _in_water(p.x, p.y) or not _occ_free(p.x, p.y, 2.8):
            continue
        # Follow the grade even over a crowned verge.
        edge = [circle_point((p.x, p.y), 1.75 + 0.9 * _hash2(i, j), j * 36)
                for j in range(10)]
        _flat_poly("path", edge, lift=0.024)
        for j in range(5):
            x, y = circle_point((p.x, p.y), 0.55 + 0.92 * _hash2(j, i), j * 137.5)
            leaf = ("leaf_green", "leaf_gold", "leaf_autumn")[j % 3]
            _shrub(x, y, ground_at(x, y), 0.42 + 0.44 * _hash2(i + 1, j), leaf, i + j)
        _occ_add(p.x, p.y, 2.8)
        beds += 1
    print(f"[dress] {beds} planted verge beds")


def build_grass_detail(rows):
    """Tall-grass tufts along the verges.

    The ground is one flat-shaded surface; tufts give the lawn relief at kart
    height (and break up the tiling), while staying clear of the tarmac, props
    and driveways.
    """
    n = len(rows)
    step = max(1, int(round(4.0 / ROAD_DS)))
    tufts = 0
    for i in range(0, n, step):
        sm = rows[i]
        for side in (-1.0, 1.0):
            if _hash2(i * 1.9, side + 6.0) < 0.18:
                continue
            lat = sm["w"] * 0.5 + 3.0 + 7.5 * _hash2(i * 1.3, side + 2.0)
            p = sm["p"] + sm["l"] * side * lat
            if _in_water(p.x, p.y) or _in_block(p.x, p.y, 0.4):
                continue
            if not _clear_verge(p.x, p.y, 0.5) or not _occ_free(p.x, p.y, 0.8):
                continue
            zg = ground_at(p.x, p.y)
            _tuft(p.x, p.y, zg, 0.8 + 0.7 * _hash2(i, side + 5.0),
                  seed=i * 2 + int(side))
            _occ_add(p.x, p.y, 0.8)
            tufts += 1
    print("[dress] %d grass tufts on the verges" % tufts)


# OSM has exactly four pedestrian crossings tagged crossing=traffic_signals
# around the campus core.  They all sit at the one signalised junction where
# Hilltop Circle meets Hilltop Road (two of them cross the circuit itself, one
# on each carriageway).  Signal the track there, not at the plain T junctions.
SIGNAL_CROSSINGS = ((-450.0, 82.0), (-442.0, 101.0))


def build_stoplights(mats, rows):
    """Mast-arm traffic signals at the real signalised campus junction."""
    npole = 0
    for jx, jy in SIGNAL_CROSSINGS:
        sm, d = LOOP.nearest(jx, jy)
        if sm is None or sm["t"].length < 1e-6:
            continue
        a = math.atan2(sm["t"].y, sm["t"].x)
        hw = sm["w"] * 0.5
        for side in (-1.0, 1.0):
            px = sm["p"].x + sm["l"].x * side * (hw + 2.5)
            py = sm["p"].y + sm["l"].y * side * (hw + 2.5)
            # if a lamp post / tree already owns that spot, slide along the road
            for k in (0.0, 2.5, -2.5, 5.0, -5.0):
                tx = px + sm["t"].x * k
                ty = py + sm["t"].y * k
                if _occ_free(tx, ty, 0.7):
                    px, py = tx, ty
                    break
            zg = ground_at(px, py)
            arm_dir = (-sm["l"].x * side, -sm["l"].y * side)
            _signal_pole(px, py, zg, a - math.pi / 2, arm_dir, 5.2)
            _occ_add(px, py, 1.0)
            npole += 1
    print("[signals] %d signal poles at the Hilltop Circle junction" % npole)


def build_shortcut_sign(mats, rows, sc):
    """Yellow SHORTCUT -> board on the right verge before the fork."""
    i = (sc["branch_i"] - 4) % len(rows)
    sm = rows[i]
    hw = sm["w"] * 0.5
    px = sm["p"].x - sm["l"].x * (hw + 2.8)
    py = sm["p"].y - sm["l"].y * (hw + 2.8)
    zg = ground_at(px, py)
    yaw = math.atan2(-sm["t"].x, sm["t"].y)
    for s2 in (-1.05, 1.05):
        geo_cyl("dark", px + math.cos(yaw) * s2, py + math.sin(yaw) * s2,
                zg, zg + 2.8, 0.07, seg=5)
    geo_sign("sign_shortcut", px, py, zg + 2.05, 2.5, 1.1, yaw,
             0.0, 0.0, 1.0, 1.0)
    _occ_add(px, py, 2.0)
    print("[sign] shortcut board at s=%.0f" % (i * ROAD_DS))


def build_parking_detail(mats, feats):
    """Stall stripes and rows of parked cars in every campus lot.

    The old layout used an axis-aligned 2.3 x 2.6 m stall grid, so on a
    diagonal lot every car was rotated 45 degrees to the aisle, and a 4.3 m
    car overhung its 2.6 m stall into the row behind it and into whatever
    curb was next to the lot.  Now:

    * rows follow the lot's longest edge (the aisle direction), so cars are
      square to the lot instead of to the world axes;
    * a stall is 2.7 m wide and 5.4 m deep, which actually holds a 4.3 m car
      with a little clearance at each bumper;
    * the car footprint (not a point) is tested against the lot boundary and
      the racing surface, so nothing parks on grass, sidewalk or tarmac;
    * rows start 0.35 m off the lot edge: cars sit against the curb, never
      inside it.
    """
    STALL_W, STALL_D = 2.7, 5.4
    CAR_LEN, CAR_W = 4.3, 1.78
    ROW_PITCH = 6.4          # 5.4 m stall + a 1.0 m nose-to-nose gap
    PER_LOT = 40
    lots = cars = 0
    for f in feats["features"]:
        if f["kind"] != "parking":
            continue
        poly = [(float(x), float(y)) for x, y in f["poly"]]
        if len(poly) < 3:
            continue
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        if dist_to_routes(cx, cy) > 460.0:
            continue
        area = abs(_signed_area(poly))
        if area < 200.0:
            continue
        # aisle direction = longest edge of the footprint
        ang = 0.0
        best = 0.0
        n = len(poly)
        for i in range(n):
            x0, y0 = poly[i]
            x1, y1 = poly[(i + 1) % n]
            L = math.hypot(x1 - x0, y1 - y0)
            if L > best:
                best = L
                ang = math.atan2(y1 - y0, x1 - x0)
        ca, sa = math.cos(ang), math.sin(ang)

        def W(uu, vv):
            return (uu * ca - vv * sa, uu * sa + vv * ca)

        us = [x * ca + y * sa for x, y in poly]
        vs = [-x * sa + y * ca for x, y in poly]
        umin, umax = min(us), max(us)
        vmin, vmax = min(vs), max(vs)
        if (umax - umin) < STALL_W or (vmax - vmin) < CAR_LEN:
            continue

        # every stall that fits inside the lot, painted or not
        stalls = []
        v = vmin + STALL_D * 0.5
        while v + STALL_D * 0.5 <= vmax + 1e-6:
            ncols = int((umax - umin) // STALL_W)
            if ncols < 1:
                break
            u0 = umin + (umax - umin - ncols * STALL_W) * 0.5 + STALL_W * 0.5
            for iu in range(ncols):
                u = u0 + iu * STALL_W
                # stall corners must be inside the lot ...
                sc = [W(u + du, v + dv) for du in (-STALL_W * 0.5, STALL_W * 0.5)
                      for dv in (-STALL_D * 0.5, STALL_D * 0.5)]
                if not all(_in_poly(poly, qx, qy) for qx, qy in sc):
                    continue
                # ... and so must the whole car, so a bumper can never hang
                # over the curb / lawn at the edge of the lot
                cc = [W(u + du, v + dv) for du in (-CAR_W * 0.5, CAR_W * 0.5)
                      for dv in (-CAR_LEN * 0.5, CAR_LEN * 0.5)]
                if not all(_in_poly(poly, qx, qy) for qx, qy in cc):
                    continue
                if _in_water(u * ca - v * sa, u * sa + v * ca):
                    continue
                # OSM lots often touch the carriageway: keep the whole car
                # clear of the racing surface and the shortcuts
                if not all(race_clear(qx, qy, 0.8) and ground_material(qx, qy) == 3
                           for qx, qy in sc + cc):
                    continue
                stalls.append((u, v))
            v += ROW_PITCH
        if not stalls:
            continue

        # painted dividers on every stall that fits, so the lot reads as a lot
        for u, v in stalls:
            x0, y0 = W(u - STALL_W * 0.5, v - STALL_D * 0.5)
            x1, y1 = W(u - STALL_W * 0.5, v + STALL_D * 0.5)
            _paint_line(x0, y0, x1, y1, 0.09,
                        z=ground_at(x0, y0) + 0.05)

        # occupied stalls: deterministic hash, spread over the whole lot and
        # capped so a giant deck cannot eat the triangle budget
        occ = [(u, v) for (u, v) in stalls
               if _hash2(round(u * 3.3) + 7, round(v * 5.1) + 2) < 0.60]
        if len(occ) > PER_LOT:
            step = len(occ) / float(PER_LOT)
            occ = [occ[int(k * step)] for k in range(PER_LOT)]
        for u, v in occ:
            px, py = W(u, v)
            hh = _hash2(round(px * 3.3) + 7, round(py * 5.1) + 2)
            mat = ("car_white", "car_silver", "car_dark",
                   "car_red", "car_blue")[int(hh * 37) % 5]
            _car(px, py, ground_at(px, py), ang + math.pi / 2, mat)
            cars += 1
        lots += 1
    print("[parking] %d lots striped, %d parked cars" % (lots, cars))


def build_athletics(mats, feats):
    """Goals, boundary lines, bleachers, tennis nets and stadium lights."""
    nfield = ncrt = 0
    for f in feats["features"]:
        if f["kind"] != "pitch":
            continue
        poly = [(float(x), float(y)) for x, y in f["poly"]]
        if len(poly) < 3:
            continue
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        if dist_to_routes(cx, cy) > 420.0:
            continue
        area = abs(_signed_area(poly))
        xs = [p[0] for p in poly]; ys = [p[1] for p in poly]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        if area > 1400.0:
            # field: border, halfway line, centre circle, two goals
            z = min(ground_at(x, y) for x, y in poly) + 0.08
            P = poly + [poly[0]]
            for i in range(len(poly)):
                _paint_line(P[i][0], P[i][1], P[i + 1][0], P[i + 1][1], 0.12, z=z)
            ang = 0.0 if w >= h else math.pi / 2
            ca, sa = math.cos(ang), math.sin(ang)
            _paint_line(cx - ca * w * 0.5, cy - sa * w * 0.5,
                        cx + ca * w * 0.5, cy + sa * w * 0.5, 0.12, z=z)
            geo_ring("white", cx, cy, 8.6, 8.85, z, seg=24)
            _goal(cx - ca * (w * 0.5 - 2.0), cy - sa * (w * 0.5 - 2.0),
                  z, ang + math.pi / 2)
            _goal(cx + ca * (w * 0.5 - 2.0), cy + sa * (w * 0.5 - 2.0), z, ang)
            _bleacher(cx + sa * (h * 0.5 + 3.0), cy - ca * (h * 0.5 + 3.0),
                      ground_at(cx + sa * (h * 0.5 + 3.0), cy - ca * (h * 0.5 + 3.0)),
                      ang, rows=5, length=min(18.0, w * 0.7))
            for s2 in (-1, 1):
                px = cx + ca * s2 * w * 0.62
                py = cy + sa * s2 * w * 0.62
                _lamp_far(px, py, ground_at(px, py))
            nfield += 1
        elif 120.0 < area < 700.0:
            # small court: coloured slab, white lines, a net
            z = min(ground_at(x, y) for x, y in poly) + 0.05
            _cap(_g("pav_court"), poly, z, tile=4.0)
            ang = 0.0 if w >= h else math.pi / 2
            ca, sa = math.cos(ang), math.sin(ang)
            for s2 in (-1, 1):
                _paint_line(cx + ca * s2 * w * 0.42 - sa * h * 0.38,
                            cy + sa * s2 * w * 0.42 + ca * h * 0.38,
                            cx + ca * s2 * w * 0.42 + sa * h * 0.38,
                            cy + sa * s2 * w * 0.42 - ca * h * 0.38, 0.10, z=z + 0.02)
            for s2 in (-1, 1):
                _paint_line(cx - ca * w * 0.43 + sa * s2 * h * 0.34,
                            cy - sa * w * 0.43 - ca * s2 * h * 0.34,
                            cx + ca * w * 0.43 + sa * s2 * h * 0.34,
                            cy + sa * w * 0.43 - ca * s2 * h * 0.34, 0.10, z=z + 0.02)
            _paint_line(cx - sa * h * 0.40, cy + ca * h * 0.40,
                        cx + sa * h * 0.40, cy - ca * h * 0.40, 0.10, z=z + 0.02)
            # net posts
            for s2 in (-1, 1):
                px = cx + sa * s2 * h * 0.44
                py = cy - ca * s2 * h * 0.44
                geo_cyl("white", px, py, z, z + 1.1, 0.07, seg=5)
            ncrt += 1
    print("[athletics] %d fields, %d courts" % (nfield, ncrt))


def build_sidewalks(mats, rows, net):
    """Concrete sidewalks along the campus roads (not service lanes, and not
    inside roundabouts: a dozen radial paths around a circle read as a mess)."""
    n = 0

    def near_round(x, y):
        return any(math.hypot(x - cx, y - cy) < rr + 14.0 for (cx, cy), rr in ROUNDS)

    allr = [(rr, True) for rr in [rows]] + [(rd["rows"], rd["name"] == "Hilltop Circle")
                                            for rd in net]
    for rr, is_main in allr:
        if len(rr) < 4:
            continue
        if not is_main and max(sm["w"] for sm in rr) < 5.5:
            continue
        for side in (-1.0, 1.0):
            pts = []
            min_pts = 4 if is_main else 8

            def flush(p):
                nonlocal n
                if len(p) >= min_pts:
                    geo_ribbon("pav_concrete", p, 1.8, lift=0.05, tile=4.0)
                    n += 1
                return []

            for sm in rr:
                w = sm["w"]
                p = sm["p"] + sm["l"] * side * (w * 0.5 + 2.3)
                if near_round(p.x, p.y):
                    pts = flush(pts)
                    continue
                if not _clear_verge(p.x, p.y, 1.0):
                    pts = flush(pts)
                    continue
                pts.append((p.x, p.y))
            pts = flush(pts)
    print("[walks] %d sidewalk ribbons" % n)


def build_plazas(mats):
    """Brick aprons around the hero buildings and the Commons quad."""
    npv = 0
    for (bbox, poly) in _BLOCK:
        cx = (bbox[0] + bbox[1]) * 0.5
        cy = (bbox[2] + bbox[3]) * 0.5
        if dist_to_routes(cx, cy) > 320.0:
            continue
        if abs(_signed_area(poly)) < 500.0:
            continue
        ring = []
        n = len(poly)
        for i in range(n):
            x0, y0 = poly[i]
            x1, y1 = poly[(i + 1) % n]
            dx, dy = x1 - x0, y1 - y0
            L = math.hypot(dx, dy) or 1.0
            nx, ny = dy / L, -dx / L
            ring.append((x0 + nx * 3.4, y0 + ny * 3.4))
        # never let a building apron cross a race surface (the shortcut runs
        # close enough to one building that its brick apron was a 0.5 m step
        # across the tarmac)
        if any(dist_to_routes(qx, qy) < 9.0 for qx, qy in ring):
            continue
        geo_ribbon("pav_brick", ring, 3.0, lift=0.045, tile=4.0, closed=True)
        npv += 1
    print("[plaza] %d building aprons" % npv)


def build_landmarks(mats, rows, feats):
    """True Grit, the campus entrance sign, the Commons fountain, reeds/rocks."""
    # ---- True Grit bronze statue between Administration and the RAC
    # free lawn spot between the Administration building and the RAC
    spot = None
    for gx in range(-235, -130, 5):
        for gy in range(-330, -215, 5):
            if _in_block(gx, gy, 6.0) or _in_water(gx, gy):
                continue
            if dist_to_routes(gx, gy) < 16.0:
                continue
            if not _occ_free(gx, gy, 3.0):
                continue
            d = math.hypot(gx + 185, gy + 258)
            if spot is None or d < spot[0]:
                spot = (d, gx, gy)
    if spot:
        px, py = spot[1], spot[2]
        zg = ground_at(px, py)
        geo_box_r("pav_concrete", px, py, zg - 0.1, zg + 0.9, 3.0, 2.2, 0.0)
        # body, head, legs, tail (a very stylised sitting retriever)
        geo_box_r("bronze", px, py, zg + 0.9, zg + 2.2, 1.7, 0.85, 0.0)
        geo_box_r("bronze", px, py - 0.55, zg + 2.0, zg + 2.9, 0.75, 0.65, 0.0)
        geo_box_r("bronze", px, py - 0.75, zg + 2.7, zg + 2.95, 0.5, 0.35, 0.0)
        for s2 in (-0.55, 0.55):
            geo_box_r("bronze", px + s2, py + 0.35, zg + 0.9, zg + 2.1,
                      0.22, 0.22, 0.0)
        _bench(px + 2.0, py + 1.0, zg, 0.0)
        print("[landmark] True Grit statue at (%.0f, %.0f)" % (px, py))

    # ---- the Commons fountain: find an open lawn near the Commons
    spots = []
    for fx in range(-140, 160, 6):
        for fy in range(-200, 40, 6):
            if _in_block(fx, fy, 9.0) or _in_water(fx, fy):
                continue
            if dist_to_routes(fx, fy) < 22.0:
                continue
            if not _occ_free(fx, fy, 4.0):
                continue
            # near the Commons and visible from the loop
            d = math.hypot(fx - 24, fy + 53)
            if d < 60.0:
                spots.append((d, fx, fy))
    if spots:
        _, fx, fy = min(spots)
        zg = ground_at(fx, fy)
        for r0, r1, zz, mat in ((0, 7.2, 0.10, "pav_brick"),
                                (6.6, 7.2, 0.55, "pav_concrete")):
            geo_ring(mat, fx, fy, r0, r1, zg + zz, seg=28)
        geo_cyl("pav_concrete", fx, fy, zg, zg + 0.55, 3.2, seg=20)
        geo_cyl("water", fx, fy, zg + 0.50, zg + 0.62, 2.7, seg=20)
        geo_cyl("pav_concrete", fx, fy, zg + 0.55, zg + 2.2, 0.55, seg=12)
        geo_cyl("water", fx, fy, zg + 2.2, zg + 2.5, 0.45, seg=12)
        for k in range(6):
            a = 2 * math.pi * k / 6
            _bench(fx + math.cos(a) * 5.4, fy + math.sin(a) * 5.4, zg, a + math.pi / 2)
        _occ_add(fx, fy, 8.0)
        print("[landmark] Commons fountain at (%.0f, %.0f)" % (fx, fy))

    # ---- pond edges: reeds and rocks
    nr = 0
    for poly, wz in _WATER:
        P = poly + [poly[0]]
        for i in range(len(poly)):
            x0, y0 = poly[i]
            x1, y1 = P[i + 1]
            L = math.hypot(x1 - x0, y1 - y0)
            dx, dy = (x1 - x0) / (L or 1.0), (y1 - y0) / (L or 1.0)
            nx, ny = dy, -dx
            for u in (0.2, 0.5, 0.8):
                x = x0 + (x1 - x0) * u + nx * 0.8
                y = y0 + (y1 - y0) * u + ny * 0.8
                h = _hash2(x, y)
                if h < 0.55:
                    zg = ground_at(x, y)
                    _shrub(x, y, zg, 0.8, "needles", seed=int(h * 99))
                else:
                    geo_box_r("pav_concrete", x, y, wz - 0.4, wz + 0.5,
                              0.9 + h, 0.7 + h * 0.5, h * 3.0)
                nr += 1
    print("[water] %d reed/rock clumps" % nr)


# ----------------------------------------------------------------------------- road detail
def _road_quad(mat, a, b, la, lb, width, lift=0.05, tile=6.0):
    """Paint quad between two samples at given lateral offsets.

    Each end uses its own lateral frame: on a curve a single normal twists
    the quad into a bow-tie (which is what made the booster pads look like
    arrow heads)."""
    hw = width * 0.5
    q = []
    for sm, lat in ((a, la), (b, lb)):
        p = sm["p"] + sm["l"] * lat
        for side in (-1, 1):
            x = p.x + side * sm["l"].x * hw
            y = p.y + side * sm["l"].y * hw
            q.append((x, y, ground_at(x, y) + lift))
    geo_quad(mat, [q[0], q[2], q[3], q[1]],
             uv=[(0, 0), (0, 1), (1, 1), (1, 0)])


def build_alt_detail(rows):
    """Edge lines + centre dashes on a shortcut so it reads as a real road.

    The markings are suppressed wherever the shortcut's shoulder is *asphalt*:
    at both junction throats the shortcut strip lies inside the main
    carriageway, and a painted edge there was a lane line drawn through the
    middle of the main road (what made the fork look wrong).  A line is only
    painted where its outside is genuinely verge, exactly like the loop's own
    edge lines.
    """
    n = len(rows)
    edge_quads = 0

    def on_main(sm, side):
        # the painted line sits 0.45 m inside the strip edge; look at the
        # tarmac just *outside* it - if that is asphalt too, this line is
        # being drawn across a junction, not along a verge
        for off in (0.0, 0.35, 0.75, 1.4):
            verge = sm["p"] + sm["l"] * (side * (sm["w"] * 0.5 + off))
            if ground_material(verge.x, verge.y) == 2:
                return True
        if LOOP is not None:
            lsm, d = LOOP.nearest(sm["p"].x, sm["p"].y)
            if lsm is not None and d < lsm["w"] * 0.5 + 1.0:
                return True
        return False

    for side in (-1.0, 1.0):
        for i in range(4, n - 5):
            a, b = rows[i], rows[i + 1]
            if on_main(a, side) or on_main(b, side):
                continue
            _road_quad("white", a, b, side * (a["w"] * 0.5 - 0.45),
                       side * (b["w"] * 0.5 - 0.45), 0.18, lift=0.045)
            edge_quads += 1
    # centre dashes only where the shortcut is clear of the main carriageway
    dashes = 0
    for i in range(4, n - 5):
        sm = rows[i]
        if LOOP is not None:
            lsm, d = LOOP.nearest(sm["p"].x, sm["p"].y)
            if lsm is not None and d < lsm["w"] * 0.5 + 2.0:
                continue
        if ((i * ROAD_DS) % 14.0) < 4.0:
            _road_quad("white", sm, rows[i + 1], 0.0, 0.0, 0.14,
                       lift=0.045)
            dashes += 1
    print("[marks] shortcut: %d edge segments, %d centre dashes (junction"
          " seams suppressed)" % (edge_quads, dashes))


def build_road_detail(mats, rows, net):
    n = len(rows)
    # ---- edge lines (continuous, inside the tarmac edge)
    for side in (-1.0, 1.0):
        for i in range(n):
            j = (i + 1) % n
            a, b = rows[i], rows[j]
            off = side * (a["w"] * 0.5 - 0.45)
            verge = a["p"] + a["l"] * (side * (a["w"] * 0.5 + 0.75))
            if ground_material(verge.x, verge.y) != 2:
                _road_quad("white", a, b, off, side * (b["w"] * 0.5 - 0.45), 0.18)
    # ---- centre dashes on the loop (4 m on, 10 m off).  Center Road and
    # Poplar Avenue through the dip are one-lane, one-way streets: a centre
    # line there would read as a two-way boulevard.
    period = 14.0
    for i in range(n):
        j = (i + 1) % n
        s0 = i * ROAD_DS
        p = rows[i]["p"]
        if (s0 % period) < 4.0 and rows[i]["w"] >= 12.0 and not any(
                abs(math.dist((p.x, p.y), center) - radius) < 11.0 for center, radius in ROUNDS):
            _road_quad("white", rows[i], rows[j], 0.0, 0.0, 0.14)
    # ---- manholes and tar repair seams (thin and road-aligned: the old
    # big rectangular "asphalt patch" quads read as holes in the road)
    for k in range(28):
        i = int(_hash2(k * 7.1, 3.3) * n) % n
        sm = rows[i]
        lat = (_hash2(k, 9.1) - 0.5) * (sm["w"] - 3.0)
        p = sm["p"] + sm["l"] * lat
        geo_disc("dark", p.x, p.y, p.z + 0.035, 0.42, seg=10)
    for k in range(40):
        i = int(_hash2(k * 3.7 + 5, 1.7) * n) % n
        j = (i + 3) % n
        sm = rows[i]
        lat = (_hash2(k + 11, 4.4) - 0.5) * (sm["w"] - 4.0)
        _road_quad("dark", sm, rows[j], lat, lat, 0.12 + 0.06 * _hash2(k, 2.0),
                   lift=0.045)
    # ---- start/finish checker band
    sm = rows[1]
    half = sm["w"] * 0.5
    for k in range(14):
        for j2 in (0, 1):
            lat = -half + k * (sm["w"] / 14.0)
            c0 = sm["p"] + sm["l"] * lat + sm["t"] * (0.9 * j2)
            c1 = sm["p"] + sm["l"] * (lat + sm["w"] / 14.0) + sm["t"] * (0.9 * j2)
            c2 = c1 + sm["t"] * 0.9
            c3 = c0 + sm["t"] * 0.9
            mat = "white" if (k + j2) % 2 == 0 else "dark"
            geo_quad(mat, [(p.x, p.y, ground_at(p.x, p.y) + 0.047)
                           for p in (c0, c1, c2, c3)],
                     uv=[(0, 0), (1, 0), (1, 1), (0, 1)])
    # ---- centre dashes on network roads
    for rd in net:
        rr = rd["rows"]
        for i in range(2, len(rr) - 3):
            p = rr[i]["p"]
            if ((i * ROAD_DS) % 12.0) < 3.0 and race_clear(p.x, p.y, 0.35) and not any(
                    math.dist((p.x, p.y), center) < radius + 4 for center, radius in ROUNDS):
                _road_quad("white", rr[i], rr[i + 1], 0.0, 0.0, 0.10, lift=0.045)
    print("[marks] edge lines, dashes, manholes, tar seams, start grid")


# ----------------------------------------------------------------------------- start gantry
def build_gantry(mats, rows):
    """Start/finish gantry over the lap line (row 1).  Purely visual: the
    beam sits 5.2 m above the *road* (it used to be at absolute z=5 m, i.e.
    buried 70 m underground in the real DEM world)."""
    sm = rows[1]
    zr = sm["p"].z
    half = sm["w"] * 0.5
    yaw = math.atan2(sm["l"].y, sm["l"].x)
    span = half + 2.2
    for s in (-1.0, 1.0):
        px = sm["p"].x + sm["l"].x * span * s
        py = sm["p"].y + sm["l"].y * span * s
        zg = min(ground_at(px, py), zr) - 0.2
        geo_cyl("dark", px, py, zg, zr + 6.2, 0.34, seg=8)
        geo_box_r("white", px, py, zr + 5.9, zr + 6.6, 0.9, 0.9, yaw)
    geo_box_r("sign_banner", sm["p"].x, sm["p"].y, zr + 5.15, zr + 6.05,
              span * 2.0, 0.35, yaw, roof_mat="white", uv_s=6.0)
    geo_box_r("dark", sm["p"].x, sm["p"].y, zr + 4.95, zr + 5.15,
              span * 2.0, 0.42, yaw)
    print("[gantry] start/finish banner at row 1")

# ----------------------------------------------------------------------------- game-day detour
def build_detour(mats, rows, at_m=60.0, side=1.0):
    """Road-closed scene on the verge: barricade, cones and detour signs.
    Decoration only -- it sits ~11 m off the centreline, so nobody can hit it
    while racing, but it tells the story of why the campus is closed."""
    n = len(rows)
    i = int(round((at_m % (n * ROAD_DS)) / ROAD_DS)) % n
    sm = rows[i]
    half = sm["w"] * 0.5
    base = sm["p"] + sm["l"] * side * (half + 9.0)
    yaw = math.atan2(sm["t"].y, sm["t"].x)
    zg = ground_at(base.x, base.y)
    # striped barricade across the verge
    geo_box_r("stripes", base.x, base.y, zg, zg + 1.15, 4.6, 0.25, yaw + math.pi / 2,
              roof_mat="stripes", uv_s=3.0)
    for s2 in (-1.9, 1.9):
        px = base.x + math.cos(yaw) * 0.0 + math.sin(yaw) * s2
        py = base.y + math.cos(yaw) * s2 - math.sin(yaw) * 0.0
        geo_box_r("dark", px, py, zg, zg + 1.15, 0.18, 0.18, yaw)
    # cones in front of it
    for k in range(4):
        t = -1.7 + k * 1.15
        cx = base.x + math.cos(yaw) * t + math.sin(yaw) * (half * 0.0 + 1.1)
        cy = base.y + math.sin(yaw) * t - math.cos(yaw) * (half * 0.0 + 1.1)
        geo_cone("cone", cx, cy, ground_at(cx, cy), 0.28, 0.75, seg=7)
    # two signs on posts, facing the racing line
    for k, (mat, off) in enumerate((("sign_roadblock", -2.6), ("sign_detour", 2.4))):
        sx = base.x + math.cos(yaw) * off + math.sin(yaw) * 6.5
        sy = base.y + math.sin(yaw) * off - math.cos(yaw) * 6.5
        szg = ground_at(sx, sy)
        geo_cyl("dark", sx, sy, szg, szg + 2.5, 0.09, seg=5)
        geo_box_r(mat, sx, sy, szg + 2.05, szg + 3.15, 2.4, 0.10,
                  yaw + math.pi, roof_mat=mat, uv_s=2.4)
    print("[detour] road-closed dressing at s=%.0f m" % (i * ROAD_DS))

# ----------------------------------------------------------------------------- reference data
REF_DIR = os.path.join(HERE, "ref")
ROAD_W_MAIN = 16.0       # base width; corners widen automatically
ROAD_W_ALT = 10.0
EXTRA_CORNER_W = 6.0

def _load(name):
    with open(os.path.join(REF_DIR, name)) as f:
        return json.load(f)

def _curvature(pts, closed=True):
    """Signed curvature (1/m) at each point of a dense polyline."""
    n = len(pts)
    out = [0.0] * n
    for i in range(n):
        a = pts[(i - 2) % n] if closed else pts[max(i - 2, 0)]
        b = pts[i]
        c = pts[(i + 2) % n] if closed else pts[min(i + 2, n - 1)]
        ab = Vector((b[0] - a[0], b[1] - a[1]))
        bc = Vector((c[0] - b[0], c[1] - b[1]))
        ca = Vector((a[0] - c[0], a[1] - c[1]))
        cross = ab.x * bc.y - ab.y * bc.x
        la, lb, lc = ab.length, bc.length, ca.length
        area2 = abs(cross)
        if la * lb * lc < 1e-6 or area2 < 1e-9:
            out[i] = 0.0
        else:
            r = la * lb * lc / (2.0 * area2)
            out[i] = math.copysign(1.0 / r, cross)
    return out

def _smooth_list(vals, passes=6):
    v = list(vals)
    n = len(v)
    for _ in range(passes):
        v = [(v[(i - 1) % n] + 2.0 * v[i] + v[(i + 1) % n]) / 4.0
             for i in range(n)]
    return v


def _limit_gradient(vals, max_delta):
    """Clamp the per-row change of a closed value list (road width): the
    ribbon edge then curves instead of stepping."""
    v = list(vals)
    n = len(v)
    if n < 3:
        return v
    for _ in range(400):
        worst = 0.0
        for i in range(n):
            j = (i + 1) % n
            d = v[j] - v[i]
            if abs(d) > max_delta:
                push = (abs(d) - max_delta) * 0.5
                s = 1.0 if d > 0 else -1.0
                v[i] += s * push
                v[j] -= s * push
                worst = max(worst, abs(d))
        if worst <= max_delta:
            break
    return v

def _smooth_xy(pts, passes=3, closed=True):
    """Binomial smoothing on a closed 2D polyline.  The reference route comes
    from pixel tracing + road snapping, so its samples carry ~0.5 m of lateral
    noise; framing the ribbon directly on that produced a saw-toothed edge."""
    n = len(pts)
    x = [p[0] for p in pts]
    y = [p[1] for p in pts]
    for _ in range(passes):
        x = [(x[(i - 1) % n] + 2.0 * x[i] + x[(i + 1) % n]) / 4.0 for i in range(n)]
        y = [(y[(i - 1) % n] + 2.0 * y[i] + y[(i + 1) % n]) / 4.0 for i in range(n)]
    return list(zip(x, y))

def _min_radius(pts):
    n = len(pts)
    best = 1e9
    for i in range(n):
        a, b, c = pts[(i - 2) % n], pts[i], pts[(i + 2) % n]
        ab = (b[0] - a[0], b[1] - a[1]); bc = (c[0] - b[0], c[1] - b[1])
        ca = (a[0] - c[0], a[1] - c[1])
        cross = abs(ab[0] * bc[1] - ab[1] * bc[0])
        la = math.hypot(*ab); lb = math.hypot(*bc); lc = math.hypot(*ca)
        if la * lb * lc > 1e-6 and cross > 1e-9:
            best = min(best, la * lb * lc / (2.0 * cross))
    return best

def circle_point(center, radius, angle):
    angle = math.radians(angle)
    return center[0] + radius * math.cos(angle), center[1] + radius * math.sin(angle)


def entrance_loop(pts, zs, widths, entrance):
    """Replace the cut across the entrance island with its northeast arc."""
    center, radius, width, level = entrance["c"], entrance["r"], entrance["w"], entrance["z"]
    first = min(range(len(pts)), key=lambda i: math.dist(pts[i], (-223, -415)))
    last = min(range(len(pts)), key=lambda i: math.dist(pts[i], (-275, -346)))
    arc = [circle_point(center, radius, angle) for angle in range(4, 83, 6)]
    approach = [circle_point((-220.0, -400.0), 16.0, angle)
                for angle in (-122, -144, -168)]
    controls = [pts[first - 2], pts[first]] + approach + arc + [
        (-267, -370), (-272, -363), pts[last], pts[last + 2]]
    curved = catmull_rom([Vector(pt) for pt in controls], False, subdiv=4)[4:-4]
    inserted = [(p.x, p.y) for p in curved]
    widths_new, zs_new = [], []
    for pt in inserted:
        edge = math.dist(pt, center) - radius
        mix = _smooth((edge - 3.0) / 25.0)
        widths_new.append(width + (ROAD_W_MAIN - width) * mix)
        zs_new.append(level + (dem_at(*pt) - level) * mix)
    return (pts[:first] + inserted + pts[last:],
            zs[:first] + zs_new + zs[last:],
            widths[:first] + widths_new + widths[last:])


def build_loop_rows(route, entrance):
    pts = [(float(x), float(y)) for x, y in route["points"]]
    zs = route.get("z") or [0.0] * len(pts)
    closed = route.get("closed", True)
    r0 = _min_radius(pts)
    pts = _smooth_xy(pts, 3, closed)
    base_w = route.get("widths") or [route.get("width", ROAD_W_MAIN)] * len(pts)
    pts, zs, base_w = entrance_loop(pts, zs, base_w, entrance)
    print("[route] smoothing: min radius %.1f -> %.1f m" % (r0, _min_radius(pts)))
    kap = _smooth_list(_curvature(pts, closed), 10)
    widths, banks = [], []
    for i, k in enumerate(kap):
        extra = EXTRA_CORNER_W * min(1.0, max(0.0, (abs(k) - 0.012) / 0.03))
        if base_w[i] < 16.0:                 # campus dip: keep the street narrow
            extra *= 0.30
        extra = min(extra, 2.0)              # a 20 m boulevard needs no more
        w0 = base_w[i] + extra
        # do not let the ribbon fold through itself at a tight corner: the
        # inner edge needs a positive radius, so cap the width at the turn
        # radius (soft minimum, so the edge does not jump at the cap)
        cap = max(9.0, 1.55 / max(abs(k), 1e-6))
        widths.append((w0 ** -6 + cap ** -6) ** (-1.0 / 6.0))
        banks.append(0.0)
    # A hard width cap plus 0.25 m quantisation made adjacent rows differ by up
    # to 1 m, which read as a staircase along the kerb.  Smooth, then limit the
    # width gradient so the tarmac edge is a clean curve.  The limit is loose
    # enough (0.3 m per 2 m row) that the deliberate 16 m -> 7 m drop into
    # Center Road / Poplar Avenue stays a ~30 m junction taper instead of
    # smearing the one-lane road back out over half the dip.
    widths = _smooth_list(widths, 40)
    widths = _limit_gradient(widths, 0.30)
    widths = _smooth_list(widths, 4)
    widths = _limit_gradient(widths, 0.32)
    # Keep the main ribbon on the same circular carriageway by the island.
    for i, pt in enumerate(pts):
        d = math.dist(pt, entrance["c"])
        t = _smooth((d - entrance["r"] - 3.0) / 22.0)
        widths[i] = min(widths[i], (entrance["w"] - 0.6) * (1.0 - t) + widths[i] * t)
    widths = [round(w * 20.0) / 20.0 for w in widths]
    rows = samples_from_points(pts, widths, banks, closed, zs)
    for i, sm in enumerate(rows):
        sm["i"] = i
    print("[route] main loop %d rows, %.0f m" % (len(rows), len(rows) * ROAD_DS))
    return rows

# Alternate routes share a grafted driveline and checkline groups with the main loop.
_ALT_GRID = {}


def register_alts(alts):
    """Cache the alternate routes for fast clearance queries."""
    _ALT_GRID.clear()
    for a in alts:
        hw = a["width"] * 0.5
        for sm in a["rows"]:
            k = (int(sm["p"].x // 16.0), int(sm["p"].y // 16.0))
            _ALT_GRID.setdefault(k, []).append((sm["p"].x, sm["p"].y, hw))


def race_clear(x, y, pad=0.8):
    """False when (x, y) is on the main loop or any alternate route."""
    if LOOP is not None:
        sm, d = LOOP.nearest(x, y)
        if sm is not None and d < sm["w"] * 0.5 + pad:
            return False
    kx, ky = int(x // 16.0), int(y // 16.0)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for (ax, ay, hw) in _ALT_GRID.get((kx + dx, ky + dy), ()):
                if (ax - x) ** 2 + (ay - y) ** 2 < (hw + pad) ** 2:
                    return False
    return True


def approach_grade(x, y, loop, rings=()):
    """Fade between the nearby racing grade and local terrain."""
    z = dem_at(x, y)
    for ring in rings:
        d = abs(math.dist((x, y), ring["c"]) - ring["r"]) - ring["w"] * 0.5
        mix = 1.0 - _smooth((d - 1.0) / 20.0)
        z += (ring["z"] - z) * mix
    sm, d = loop.nearest(x, y)
    if sm is not None:
        forward = (x - sm["p"].x) * sm["t"].x + (y - sm["p"].y) * sm["t"].y
        other = loop.rows[(sm["i"] + (1 if forward >= 0 else -1)) % len(loop.rows)]
        grade = sm["p"].z + (other["p"].z - sm["p"].z) * min(
            1.0, abs(forward) / max(0.01, (other["p"] - sm["p"]).length))
        mix = 1.0 - _smooth((d - sm["w"] * 0.5 - 1.0) / 23.0)
        z += (grade - z) * mix
    return z


def build_alt(rows, loop, name, points, width, rings=()):
    """Blend a narrower road into the main line at both ends.

    The alt centreline starts and ends *on* the main line, so the first and
    last ~25 m of the strip lie inside the main carriageway.  Building it at
    full width there stamped a second, narrower road across the middle of the
    main road (the fork read as a lane line running down the centre of the
    boulevard).  The width therefore ramps up out of the mouth: ~30 % at the
    very first row, full width once the strip is clear of the main
    carriageway.  The paving surface is the union of both strips, so the
    taper is the junction throat.
    """
    i0 = min(range(len(rows)), key=lambda i: math.dist(rows[i]["p"].xy, points[0]))
    i1 = min(range(len(rows)), key=lambda i: math.dist(rows[i]["p"].xy, points[-1]))
    controls = [rows[i0 - 3]["p"].xy, rows[i0]["p"].xy]
    controls.extend(Vector(pt) for pt in points[1:-1])
    controls.extend((rows[i1]["p"].xy, rows[i1 + 3]["p"].xy))
    cps = [(x, y, approach_grade(x, y, loop, rings), width, 0.0)
           for x, y in controls]
    alt = sample_route(cps, ROAD_DS)
    n = len(alt)
    ramp = max(3.0, 26.0 / ROAD_DS)      # ~26 m throat at either end
    for i, sm in enumerate(alt):
        t = min(1.0, (i + 1.0) / ramp, (n - i) / ramp)
        sm["w"] = width * (0.30 + 0.70 * _smooth(t))
    return {"id": name, "rows": alt, "branch_s": i0 * ROAD_DS,
            "rejoin_s": i1 * ROAD_DS, "width": width,
            "branch_i": i0, "rejoin_i": i1}


def build_roundabout_bypass(rows, loop, entrance):
    center, radius = entrance["c"], entrance["r"]
    arc = [circle_point(center, radius, angle) for angle in range(-54, -251, -9)]
    # From the shared approaches the alternate follows the southwest arc.
    points = [(-225, -415), (-230, -417), (-238, -422)] + arc + [
        (-274, -367), (-275, -349)]
    return build_alt(rows, loop, "rb", points, entrance["w"] - 0.8, (entrance,))


def samples_from_points(pts, widths, banks_deg, closed, zs=None):
    if zs is None:
        zs = [0.0] * len(pts)
    dense = [Vector((x, y, float(z))) for (x, y), z in zip(pts, zs)]
    meta = [(w, math.radians(b)) for w, b in zip(widths, banks_deg)]
    if closed:
        dense.append(dense[0])
        meta.append(meta[0])
    rows = resample(dense, meta, ROAD_DS)
    if not closed:
        rows.append({"p": dense[-1], "w": meta[-1][0], "bank": meta[-1][1]})
    return add_frames(rows, closed)

# ----------------------------------------------------------------------------- checklines
def build_checklines(rows, alt_specs, spacing=60.0, first_m=70.0,
                     gate_rings=(), gate_roads=()):
    """One checkline group every `spacing` metres + a paired group member on
    every shortcut (parallel-route rule: same group name).

    The first group must sit *ahead of the lap line*: if it is on the start
    line, the lap line activates it in the same frame the kart crosses it, so
    the crossing is ignored and every lap needs two circuits.
    """
    n = len(rows)
    step = max(1, int(round(spacing / ROAD_DS)))
    first = max(3, int(round(first_m / ROAD_DS)))
    pos = list(range(first, n, step))
    groups = []
    for k, i in enumerate(pos):
        groups.append({"name": "c%03d" % k, "main": i, "alts": []})

    for a in alt_specs:
        jb = int(round(a["branch_s"] / ROAD_DS)) % n
        jr = int(round(a["rejoin_s"] / ROAD_DS)) % n
        span = (jr - jb) % n
        # EVERY group the shortcut bypasses needs a member on the shortcut,
        # otherwise the activation chain stops at the first bypassed group and
        # no lap can ever be counted for a kart that takes the shortcut.
        inside = [k for k, g in enumerate(groups)
                  if 1 < ((g["main"] - jb) % n) < span - 1]
        if not inside:
            # the bypass skips no gate: no parallel members needed (adding one
            # to an unrelated group would break the activation chain)
            continue
        m = len(inside)
        nrow = len(a["rows"]) - 1
        for j, k in enumerate(inside):
            frac = 0.10 + 0.80 * ((j + 0.5) / m)
            groups[k]["alts"].append({"spec": a,
                                      "row": int(round(frac * nrow))})

    # The union of every paved strip, used to size gates at junctions: a kart
    # on any of the tarmac at that section must register (the junction
    # triangles at the dip entry, the shortcut fork/merge and the roundabout
    # are far wider than the racing strip there).
    pavement = [(rows, True)] + [(a["rows"], False) for a in alt_specs]
    pavement += [(r["rows"], True) for r in gate_rings]
    pavement += [(rd["rows"], False) for rd in gate_roads]
    racing = pavement
    widened = []
    for k, g in enumerate(groups):
        act = groups[k + 1]["name"] if k + 1 < len(groups) else "lap"
        members = [(g["name"], rows[g["main"]])]
        for pa in g["alts"]:
            members.append(("%s_%s" % (g["name"], pa["spec"]["id"]),
                            pa["spec"]["rows"][pa["row"]]))
        for tag, sm in members:
            ext = asphalt_gate_extent(sm, racing)
            hw = sm["w"] * 0.5
            if max(abs(ext[0]), abs(ext[1])) > hw + GATE_VERGE + 1.6:
                widened.append((tag, hw, max(abs(ext[0]), abs(ext[1]))))
            make_checkline("check_%s" % tag, g["name"], act, sm,
                           extra_half=1.5, extent=ext)
    print("[checks] %d groups (%d checklines); every gate covers %.0f m of "
          "drivable verge beyond the road edge"
          % (len(groups), len(groups) + sum(len(g["alts"]) for g in groups),
             GATE_VERGE))
    if widened:
        print("[checks] gates reaching further than the verge, over junction "
              "tarmac: %s"
              % ", ".join("%s %.1f->%.1f m" % (n, a, b)
                          for n, a, b in widened))
    return groups

# ----------------------------------------------------------------------------- OSM world
class LoopIndex:
    """Nearest sample on the racing loop: used to meet side roads seamlessly."""

    def __init__(self, rows, cell=16.0):
        self.rows = rows
        self.cell = cell
        self.grid = {}
        self.half = rows[0]["w"] * 0.5
        for sm in rows:
            k = (int(sm["p"].x // cell), int(sm["p"].y // cell))
            self.grid.setdefault(k, []).append(sm)

    def _near(self, x, y, r=3):
        kx, ky = int(x // self.cell), int(y // self.cell)
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                yield from self.grid.get((kx + dx, ky + dy), ())

    def nearest(self, x, y):
        best, bs = 1e18, None
        for sm in self._near(x, y):
            d = (sm["p"].x - x) ** 2 + (sm["p"].y - y) ** 2
            if d < best:
                best, bs = d, sm
        if bs is None:
            return None, 1e9
        return bs, math.sqrt(best)

    def half_width_at(self, x, y):
        """Half width of the loop at the nearest sample (it varies a lot:
        6.5 m through the campus dip, 12 m on widened corners)."""
        sm, d = self.nearest(x, y)
        return (sm["w"] * 0.5 if sm is not None else self.half), d

    def inside(self, x, y, pad=1.0, extra=0.0):
        hw, d = self.half_width_at(x, y)
        return d < hw + extra + pad


def _trim_corridor(pts, loop, extra=0.0):
    """Cut a side road back to the edge of the racing surface.

    `extra` is the side road's own half width (negative = let the mouth reach
    into the racing ribbon so it is hidden under it).  The old version snapped
    to the nearest OSM node, which on a 20-40 m segment left the side road
    stopping up to 20 m short; the exact crossing is interpolated here so the
    real road visibly meets the track."""
    def inside(x, y):
        return loop.inside(x, y, pad=0.0, extra=extra)

    def crossing(a, b):
        lo, hi = 0.0, 1.0
        for _ in range(22):
            m = (lo + hi) * 0.5
            if inside(a[0] + (b[0] - a[0]) * m, a[1] + (b[1] - a[1]) * m):
                lo = m
            else:
                hi = m
        return (a[0] + (b[0] - a[0]) * hi, a[1] + (b[1] - a[1]) * hi)

    n = len(pts)
    if n < 2:
        return []
    i = 0
    while i < n and inside(*pts[i]):
        i += 1
    if i >= n:
        return []
    j = n
    while j > i and inside(*pts[j - 1]):
        j -= 1
    out = []
    if i > 0:
        out.append(crossing(pts[i - 1], pts[i]))
    out.extend(pts[i:j])
    if j < n:
        a, b = pts[j - 1], pts[j]
        lo, hi = 0.0, 1.0
        for _ in range(22):
            m = (lo + hi) * 0.5
            if inside(a[0] + (b[0] - a[0]) * m, a[1] + (b[1] - a[1]) * m):
                hi = m
            else:
                lo = m
        out.append((a[0] + (b[0] - a[0]) * lo, a[1] + (b[1] - a[1]) * lo))
    return out


def road_rows(pts, width, loop, rounds):
    """Keep mapped endpoints at junctions so carriageways meet the rings."""
    # Entire traces of the parallel Hilltop Circle carriageways are omitted
    # inside the race ribbon. A joining road keeps its last metre of overlap,
    # so the mouth is hidden under the tarmac edge instead of leaving a gap.
    pts = _trim_corridor([(float(x), float(y)) for x, y in pts], loop, extra=-1.0)
    if len(pts) < 2 or sum(math.dist(a, b) for a, b in zip(pts, pts[1:])) < 2.5:
        return None
    if math.dist(pts[0], pts[-1]) < 0.01:
        pts.pop()
    if len(pts) < 2:
        return None
    # A connected OSM way can finish a few metres short of the fitted circle.
    for end in (0, -1):
        pt = pts[end]
        for ring in rounds:
            d = math.dist(pt, ring["c"])
            if d < 1.0 or abs(d - ring["r"]) > 6.5:
                continue
            if d > ring["r"] + 0.75:
                cx, cy = ring["c"]
                scale = (ring["r"] + 0.75) / d
                pts[end] = (cx + (pt[0] - cx) * scale, cy + (pt[1] - cy) * scale)
            break
    rows = samples_from_points(pts, [width] * len(pts), [0.0] * len(pts), False)
    for i, sm in enumerate(rows):
        sm["p"].z = approach_grade(sm["p"].x, sm["p"].y, loop, rounds)
        sm["i"] = i
    return rows


def roundabout_rows(ring):
    n = max(36, math.ceil(2 * math.pi * ring["r"] / 1.5))
    return add_frames([
        {"p": Vector((*circle_point(ring["c"], ring["r"], i * 360.0 / n), ring["z"])),
         "w": ring["w"], "bank": 0.0} for i in range(n)
    ], closed=True)


def build_roundabouts(rings, entrance, main_rows):
    """Dress the island and mark the inner edge of every full carriageway."""
    for ring in rings:
        cx, cy = ring["c"]
        z = ring["z"]
        rows = ring["rows"]
        inner = ring["r"] - ring["w"] * 0.5
        seg = len(rows)
        for i, sm in enumerate(rows):
            # The inside boundary is clear of the joining carriageways.
            offset = ring["w"] * 0.5 - 0.36
            _road_quad("white", sm, rows[(i + 1) % seg], offset, offset, 0.13)
        if inner < 4.0:
            continue
        for i in range(max(6, int(inner))):
            x, y = circle_point((cx, cy), inner * 0.73, i * 137.5)
            scale = 0.65 + 0.65 * _hash2(i, cx)
            _shrub(x, y, z + 0.15, scale, ("leaf_dark", "leaf_gold", "leaf_green")[i % 3],
                   seed=i)
        if ring is entrance:
            yaw = -0.55
            geo_box_r("pav_brick", cx, cy, z + 0.16, z + 0.66, 9.0, 3.0, yaw)
            for offset in (-3.65, 3.65):
                geo_box_r("pav_concrete", cx + math.cos(yaw) * offset,
                          cy + math.sin(yaw) * offset, z + 0.66, z + 2.30,
                          0.6, 0.6, yaw)
            geo_sign("sign_sheet", cx, cy, z + 0.66, 8.0, 2.0, yaw, *_sign_uv(5, 4, 4))
    # Yield teeth at the two race approaches, just before the circulating lane.
    for anchor, outer in (((-239, -421), (-218, -417)), ((-272, -368), (-276, -344))):
        sm = min(main_rows, key=lambda row: math.dist(row["p"].xy, outer))
        inward = (Vector(anchor) - sm["p"].xy).normalized()
        across = Vector((-inward.y, inward.x))
        location = sm["p"].xy + inward * 5.0
        for k in range(5):
            p = location + across * (k - 2) * 0.83
            corners = (p - across * 0.27, p + inward * 0.66, p + across * 0.27)
            if all(ground_material(x, y) == 2 for x, y in corners):
                g = _g("white")
                v = len(g["v"])
                g["v"].extend(Vector((x, y, ground_at(x, y) + 0.035)) for x, y in corners)
                g["f"].append((v, v + 1, v + 2))
                _uv_flat(g, g["f"][-1])
    print(f"[roundabouts] {len(rings)} complete carriageway rings")


# ----------------------------------------------------------------------------- items
def build_items(rows, zip_starts=None):
    """Stock-style pickups: rows of three across the road, evenly spaced, and
    nitro in the gaps (never stacked on an item box)."""
    n = len(rows)
    zips = set()
    for st in (zip_starts or ()):
        for k in range(10):
            zips.add((st + k) % n)
    boxes = nitros = 0
    nrows = 12
    for k in range(nrows):
        i = int(round(n * (k + 0.5) / nrows)) % n
        if any((i + d) % n in zips for d in (-2, -1, 0, 1, 2)):
            continue
        sm = rows[i]
        frac = (-0.32, 0.0, 0.32) if sm["w"] > 15.0 else (-0.24, 0.24)
        for f in frac:
            p = sm["p"] + sm["l"] * (sm["w"] * f)
            make_item("item_%03d_%d" % (i, int(f * 100)), "item",
                      p + Vector((0, 0, 1.0)))
            boxes += 1
    for k in range(6):
        i = int(round(n * (k + 0.5) / 6.0)) % n
        if any((i + d) % n in zips for d in (-2, -1, 0, 1, 2)):
            continue
        sm = rows[i]
        fr = (-0.22, 0.22) if sm["w"] > 15.0 else (0.0,)
        for f in fr:
            p = sm["p"] + sm["l"] * (sm["w"] * f)
            make_item("nitro_%03d_%d" % (i, int(f * 100)), "nitro-big",
                      p + Vector((0, 0, 1.0)))
            nitros += 1
    return boxes, nitros


# ----------------------------------------------------------------------------- dip road block
def _barricade(sm, width, z, name, away=1.0):
    """Linked striped barricades across the *whole* closed corridor.

    The old version laid one 8.5 m board along a single 6.5 m carriageway of a
    13-20 m racing surface, and with its width rotated 90 degrees it ran along
    the road instead of across it -- karts could see straight past either end.
    This spans the full corridor with a line of Type-III barricades (three
    striped rails on legs), a cone taper on the closed side and the
    ROAD CLOSED / DETOUR boards at each end.
    """
    p = sm["p"]
    t = Vector((sm["t"].x, sm["t"].y))
    l = Vector((sm["l"].x, sm["l"].y))
    if t.length < 1e-9:
        t = Vector((1.0, 0.0))
    if l.length < 1e-9:
        l = Vector((-t.y, t.x))
    t.normalize(); l.normalize()
    yaw = math.atan2(l.y, l.x)            # local +x runs across the road
    nseg = max(1, int(math.ceil(width / 3.2)))
    seg = width / nseg
    for k in range(nseg + 1):
        ox = (k - nseg * 0.5) * seg
        px = p.x + l.x * ox
        py = p.y + l.y * ox
        gz = min(ground_at(px, py), z) - 0.06
        geo_box_r("dark", px, py, gz, z + 1.95, 0.14, 0.14, yaw)
    for k in range(nseg):
        ox = (k + 0.5 - nseg * 0.5) * seg
        cx = p.x + l.x * ox
        cy = p.y + l.y * ox
        for za, zb in ((0.46, 0.80), (1.02, 1.36), (1.58, 1.92)):
            geo_box_r("stripes", cx, cy, z + za, z + zb, seg - 0.10, 0.17, yaw,
                      roof_mat="stripes", uv_s=1.6)
    # cone taper on the closed side of the line (never on the racing line)
    ncone = max(3, int(width / 4.5))
    for k in range(ncone):
        ox = (k + 0.5 - ncone * 0.5) * (width / ncone)
        back = 1.5 + 0.9 * (k % 2)
        cx = p.x + l.x * ox + t.x * away * back
        cy = p.y + l.y * ox + t.y * away * back
        geo_cone("cone", cx, cy, ground_at(cx, cy), 0.28, 0.75, seg=7)
    # ROAD CLOSED / DETOUR boards at the two ends, readable from the approach
    for s2, mat in ((-1.0, "sign_roadblock"), (1.0, "sign_detour")):
        sx = p.x + l.x * s2 * (width * 0.5 + 1.5) + t.x * away * 1.2
        sy = p.y + l.y * s2 * (width * 0.5 + 1.5) + t.y * away * 1.2
        zz = ground_at(sx, sy)
        geo_cyl("dark", sx, sy, zz, zz + 2.1, 0.09, seg=5)
        geo_box_r(mat, sx, sy, zz + 1.50, zz + 2.55, 2.4, 0.10, yaw,
                  roof_mat=mat, uv_s=2.4)
    lsm, dl = LOOP.nearest(p.x, p.y) if LOOP is not None else (None, 99.0)
    print("[dip] %s barricade: %.1f m wide, %d panels, centred (%.1f, %.1f),"
          " loop %.1f m away" % (name, width, nseg, p.x, p.y, dl))


def build_dip_blocks(mats, rows, net):
    """The NE corner of Hilltop Circle is closed for the event: barricades at
    both ends of the cut, so the route has to dive in past True Grit's."""
    qa = []
    for label, target in (("north", (282.0, 354.0)),
                          ("south", (445.0, -87.0))):
        best = None
        for rd in net:
            if rd.get("name") != "Hilltop Circle" or not rd["rows"]:
                continue
            rr = rd["rows"]
            for idx in (0, len(rr) - 1):
                d = math.hypot(rr[idx]["p"].x - target[0],
                               rr[idx]["p"].y - target[1])
                if best is None or d < best[0]:
                    best = (d, rr, idx)
        if best is None or best[0] > 40.0:
            print("[dip] %s: no closed Hilltop Circle end within 40 m" % label)
            continue
        _, rr, idx = best
        # 16 m inside the closed corner: clear of the racing line, still at
        # the mouth so the closure reads from the detour
        step = 8 if idx == 0 else -8
        sm = rr[max(0, min(len(rr) - 1, idx + step))]
        away = 1.0 if idx == 0 else -1.0
        t = Vector((sm["t"].x, sm["t"].y)).normalized()
        l = Vector((-t.y, t.x))
        # every carriageway of the closed corridor, measured across the frame
        lo = hi = 0.0
        for rd2 in net:
            if rd2.get("name") != "Hilltop Circle":
                continue
            for r2 in rd2["rows"]:
                if math.dist(r2["p"].xy, sm["p"].xy) > 42.0:
                    continue
                o = ((r2["p"].x - sm["p"].x) * l.x +
                     (r2["p"].y - sm["p"].y) * l.y)
                lo = min(lo, o - r2["w"] * 0.5)
                hi = max(hi, o + r2["w"] * 0.5)
        width = (hi - lo) + 6.0          # reaches the verges past both sidewalks
        centre = Vector((sm["p"].x + l.x * (lo + hi) * 0.5,
                         sm["p"].y + l.y * (lo + hi) * 0.5, 0.0))
        lsm, _dl = LOOP.nearest(centre.x, centre.y) if LOOP is not None else (None, 0.0)
        z = max(sm["p"].z, lsm["p"].z if lsm is not None else sm["p"].z) + 0.02
        centre.z = z
        fake = {"p": centre, "t": t, "l": l, "w": width}
        _barricade(fake, width, z, label, away)
        qa.append({"name": label, "x": centre.x, "y": centre.y, "z": z,
                   "width": width, "t": [t.x, t.y], "l": [l.x, l.y],
                   "loop_m": _dl})
    try:
        with open(os.path.join(HERE, "ref", "qa_points.json"), "w") as fh:
            json.dump(qa, fh, indent=1)
    except OSError:
        pass


# ----------------------------------------------------------------------------- build
def main():
    clean_scene()
    set_scene_properties()
    mats = build_materials()

    loop_ref = _load("loop.json")
    roads = _load("roads.json")
    rounds = _load("roundabouts.json")
    blds = _load("buildings.json")
    feats = _load("features.json")
    for b in blds:
        b["src"] = "osm"

    load_dem(feats)
    # one vertical datum: world z = elevation above sea level - DEM_BASE
    if loop_ref.get("z"):
        loop_ref["z"] = [z - DEM_BASE for z in loop_ref["z"]]
    d = feats["dem"]
    global GROUND_EXTENT
    GROUND_EXTENT = (d["x0"], d["x0"] + d["nx"] * d["cell"],
                     d["y0"], d["y0"] + d["ny"] * d["cell"])

    global _LAST_ROWS, LOOP, LOOP_PTS, ROUNDS
    entrance = next(roundabout for roundabout in rounds if roundabout["id"] == 481490250)
    for ring in rounds:
        ring["z"] = dem_at(*ring["c"])
        if ring is entrance:
            ring["z"] = dem_at(*circle_point(ring["c"], ring["r"], 35))
            ring["w"] = 10.0
        ring["rows"] = roundabout_rows(ring)
    ROUNDS = [(tuple(r["c"]), r["r"] + r["w"] * 0.5) for r in rounds]
    rows = build_loop_rows(loop_ref, entrance)
    _LAST_ROWS = rows
    loop = LoopIndex(rows)
    LOOP = loop
    LOOP_PTS = np.array([(sm["p"].x, sm["p"].y) for sm in rows])

    east = build_alt(rows, loop, "east", [
        (344, -50), (366, -60), (372, -79), (365, -109), (352, -143),
        (346, -176), (351, -201), (349, -222), (336, -235),
    ], 10.0)
    rb = build_roundabout_bypass(rows, loop, entrance)
    alts = [east, rb]
    register_alts(alts)
    for a in alts:
        print("[alt] %s: %d rows, branch s=%.0f rejoin s=%.0f"
              % (a["id"], len(a["rows"]), a["branch_s"], a["rejoin_s"]))

    net = []
    net_dropped = []
    net_short = []
    tx0, tx1, ty0, ty1 = GROUND_EXTENT
    for r in roads:
        if not all(tx0 + 60 < x < tx1 - 60 and ty0 + 60 < y < ty1 - 60
                   for x, y in r["pts"]):
            net_dropped.append((r.get("name", ""), r["id"], "outside"))
            continue
        rr = road_rows(r["pts"], r["w"], loop, rounds)
        if rr is not None:
            L = sum((rr[i + 1]["p"] - rr[i]["p"]).length
                    for i in range(len(rr) - 1))
            if L < 6.0:
                net_short.append((r.get("name", ""), r["id"], round(L, 1)))
            net.append({"id": r["id"], "name": r.get("name", ""), "rows": rr})
        else:
            net_dropped.append((r.get("name", ""), r["id"], "covered"))
    print("[net] %d joining roads, %d dropped (%s), %d under 6 m"
          % (len(net), len(net_dropped),
             ", ".join("%s#%s" % (n or "unnamed", i) for n, i, _ in net_dropped[:8]),
             len(net_short)))
    for n, i, L in net_short:
        print("[net] short mouth: %s#%s %.1f m" % (n or "unnamed", i, L))

    pavement = [(rows, True, 4)] + [(a["rows"], False, 2) for a in alts]
    pavement += [(r["rows"], True, 3) for r in rounds]
    pavement += [(r["rows"], False, 1) for r in net]
    register_terrain_routes(pavement)
    register_road_avoid(ROUTES)

    # ---- ponds: water polygons, sunk below the surrounding ground
    water = []
    for f in feats["features"]:
        if f["kind"] != "water":
            continue
        poly = [(float(x), float(y)) for x, y in f["poly"]]
        if len(poly) < 3 or abs(_signed_area(poly)) < 180.0:
            continue
        tx0, tx1, ty0, ty1 = terrain_bounds()
        cx = sum(p[0] for p in poly) / len(poly)
        cy = sum(p[1] for p in poly) / len(poly)
        if not (tx0 < cx < tx1 and ty0 < cy < ty1):
            continue
        zg = min(ground_at(x, y) for x, y in poly)
        water.append((poly, zg - 1.2))
    register_water(water)
    print("[water] %d ponds" % len(water))

    build_terrain(mats, pavement, feats, rounds)
    build_buildings(mats, blds)
    build_features(mats, feats)

    # ---- racing line
    # The driveline is also STK's rescue map: one graph node per row, and a
    # kart is "on road" only while its centre is inside that quad.  Cover the
    # whole asphalt plus ~4 m of the drivable verge so an outside line or a
    # detour onto the shoulder never strands the last valid rescue node far
    # behind the kart.
    main_dl = build_driveline("driveline_main", rows,
                              lambda sm: min(sm["w"] * 0.5 + 1.2, 12.8),
                              "MAIN-DRIVELINE")
    ok = check_antennae(main_dl)

    groups = build_checklines(rows, alts, spacing=60.0,
                              gate_rings=rounds, gate_roads=net)
    main_dl["activate"] = groups[0]["name"]

    # ---- surfaces
    zips = place_zippers(rows)
    # booster pads: opaque chevrons painted on the road (the zipper material
    # itself carries the physics, so only the pad boosts)
    for start in sorted(zips):
        for k in range(2):
            i0 = (start + 2 + 4 * k) % len(rows)
            i1 = (i0 + 3) % len(rows)
            # curb-to-curb, stopping just inside the painted edge line: a
            # booster only in the middle of the road forced a choice between
            # driving over it and giving up the racing line
            wpad = min(rows[i0]["w"], rows[i1]["w"]) - 1.6
            _road_quad("zipper", rows[i0], rows[i1], 0.0, 0.0, wpad, lift=0.035)
    # ---- alt surfaces + their drivelines (shortcut and roundabout far side)
    for a in alts:
        # the driveline keeps the *nominal* half width through the tapered
        # mouth: the mouth is fused with the main carriageway, so a
        # driveline that followed the taper there would call the junction
        # throat "off road" and rescue a kart that is on tarmac
        alt_half = min(a["width"] * 0.5 + 1.0, 6.2)
        adl = build_driveline("driveline_%s" % a["id"], a["rows"],
                              lambda sm: alt_half, "DRIVELINE")
        ok = check_antennae(adl) and ok
        if a["id"] == "east":
            build_alt_detail(a["rows"])
    build_roundabouts(rounds, entrance, rows)
    build_road_detail(mats, rows, net)
    build_sidewalks(mats, rows, net)
    build_plazas(mats)
    build_parking_detail(mats, feats)
    build_athletics(mats, feats)
    build_shortcut_sign(mats, rows, east)
    build_dressing(mats, rows, net)
    build_planting(rows)
    build_grass_detail(rows)
    build_stoplights(mats, rows)
    build_landmarks(mats, rows, feats)
    build_gantry(mats, rows)
    build_detour(mats, rows)
    build_dip_blocks(mats, rows, net)
    geo_emit(mats)

    boxes, nitros = build_items(rows, zips)
    print("[items] %d item boxes, %d nitro" % (boxes, nitros))

    build_sun()

    lap_len = sum((rows[i + 1]["p"] - rows[i]["p"]).length
                  for i in range(len(rows) - 1))
    zmin = min(sm["p"].z for sm in rows)
    zmax = max(sm["p"].z for sm in rows)
    print("[report] rows=%d lap=%.0f m climb=%.1f m roads=%d objects=%d"
          % (len(rows), lap_len, zmax - zmin, len(net),
             len(bpy.data.objects)))
    assert ok, "driveline antenna check failed"

    do_export()
    for obj in bpy.context.scene.objects:
        if obj.name.startswith(PREFIX) and obj.get("type") in ("MAIN-DRIVELINE", "DRIVELINE"):
            obj.hide_render = True


def place_zippers(rows):
    """Pick 6 zipper stretches on the straightest parts of the loop."""
    n = len(rows)
    span = int(round(26.0 / ROAD_DS))
    best = []
    for i in range(0, n, span):
        idx = [(i + j) % n for j in range(span)]
        p0 = rows[idx[0]]["p"]
        p1 = rows[idx[-1]]["p"]
        if any(math.dist(p1.xy, center) < radius + 64.0 for center, radius in ROUNDS):
            continue
        straight = (p1 - p0).length / max(1e-6, sum(
            (rows[idx[j + 1]]["p"] - rows[idx[j]]["p"]).length
            for j in range(len(idx) - 1)))
        best.append((straight, i))
    best.sort(reverse=True)
    zips = set()
    chosen = []
    for st, i in best:
        if st < 0.97:
            break
        if any(abs(((i - c + n // 2) % n) - n // 2) < n // 8 for c in chosen):
            continue
        chosen.append(i)
        for j in range(span):
            zips.add((i + j) % n)
        if len(chosen) >= 6:
            break
    # never put a booster on the start/finish checker band
    starts = sorted(i for i in zips if ((i - 1) % n) not in zips
                    and 12 < i < n - 12)
    print("[zipper] %d zones, %d rows" % (len(starts), len(zips)))
    return set(starts)

def _tools_module(name):
    """Import a shared helper from ../../tools (checkqa, stkexport, ...)."""
    import sys
    tools = os.path.normpath(os.path.join(HERE, "..", "..", "tools"))
    if tools not in sys.path:
        sys.path.insert(0, tools)
    return __import__(name)


def thicken_check_chain(scene_xml, ahead=2):
    """Let every checkline arm the next `ahead` groups, not just the next one.

    Implementation lives in tools/stkexport.py so every track uses the same
    post-process; see its docstring for why this is needed.
    """
    ring = _tools_module("stkexport").check_chain(scene_xml, ahead=ahead)
    print("[checks] chain thickened: %d groups, each gate arms the next %d"
          % (len(ring), ahead))


def verify_checks():
    """Fail the build if any plausible line loses a lap (tools/checkqa.py)."""
    checkqa = _tools_module("checkqa")
    if checkqa.main(["checkqa", EXPORT_DIR], verge=GATE_VERGE) != 0:
        raise RuntimeError("checkqa: a sloppy line loses a lap - not exporting")


def do_export():
    import addon_utils
    addon_utils.enable("io_antarctica_scene", default_set=True)
    addon_utils.enable("io_scene_spm", default_set=True)
    with tempfile.TemporaryDirectory(prefix=".umbc-export-", dir=HERE) as staged:
        print(f"[export] Building {TRACK_ID}")
        result = bpy.ops.screen.stk_track_export(filepath=os.path.join(staged, TRACK_ID))
        required = ("track.xml", "scene.xml", "quads.xml", "graph.xml",
                    "materials.xml", f"{TRACK_ID}_track.spm")
        missing = [name for name in required if not os.path.isfile(os.path.join(staged, name))]
        if "FINISHED" not in result or missing:
            raise RuntimeError(f"Track export failed ({result}), missing {missing}")
        shutil.copy(os.path.join(HERE, "screenshot.jpg"), staged)
        shutil.copytree(TEXTURE_DIR, staged, dirs_exist_ok=True)
        os.makedirs(EXPORT_DIR, exist_ok=True)
        for name in sorted(os.listdir(staged)):
            os.replace(os.path.join(staged, name), os.path.join(EXPORT_DIR, name))
    thicken_check_chain(os.path.join(EXPORT_DIR, "scene.xml"))
    verify_checks()
    print(f"[export] Track files ready in {EXPORT_DIR}")

if globals().get("__name__", "__main__") == "__main__":
    main()
