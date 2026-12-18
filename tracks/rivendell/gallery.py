"""Render driving overview and showcase views for Rivendell.
Usage: blender -b tracks/rivendell/rivendell.blend -P tracks/rivendell/gallery.py
"""
from pathlib import Path
import runpy
import bpy
from mathutils import Vector

root = Path(__file__).resolve().parent
track = runpy.run_path(str(root / "build_track.py"))
N_SEG = track["N_SEG"]
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.use_denoising = True
scene.render.use_persistent_data = True

# 1. 24-tile driving overview strip around the entire lap
gallery_dir = root / "gallery"
gallery_dir.mkdir(exist_ok=True)
scene.cycles.samples = 2
scene.render.resolution_x = 480
scene.render.resolution_y = 270
scene.render.resolution_percentage = 100

for i in range(24):
    t = i * N_SEG / 24
    r = track["row"](t)
    target = track["row"]((t + 0.35) % N_SEG)
    scene.camera = track["render_camera"](f"Drive_{i:02}", r.at(0, 2.8), target.at(0, 3.6), 21)
    scene.render.filepath = str(gallery_dir / f"{i:02}.jpg")
    bpy.ops.render.render(write_still=True)

# Stitch 24 tiles into 4x6 overview.jpg using numpy/PIL if available or Blender image API
try:
    from PIL import Image

    tiles = [Image.open(gallery_dir / f"{i:02}.jpg") for i in range(24)]
    w, h = tiles[0].size
    sheet = Image.new("RGB", (w * 4, h * 6))
    for i, im in enumerate(tiles):
        sheet.paste(im, ((i % 4) * w, (i // 4) * h))
    sheet.save(root / "overview.jpg", quality=90)
except Exception as exc:
    print("[gallery] PIL stitch skipped:", exc)

# 2. High-res showcase renders of signature features
scene.render.resolution_x = 960
scene.render.resolution_y = 540
scene.cycles.samples = 6

hero_shots = [
    # Iconic Tolkien watercolor angle: foreground stepped falls -> single-arch bridge -> Homely House -> Misty Mountains
    ("tolkien_vista", (58, -125, 48), (-18, 220, 42), 26),
    # Last Homely House & Courtyard close-up
    ("homely_house", (-14, 18, 52), (-98, 138, 36), 28),
    # High Cloister Skyline & Gorge Skybridge
    ("skybridge", (-165, 575, 138), (40, 485, 86), 24),
    # Ochre Cliff Switchbacks & Carved Stone Stairs
    ("switchbacks", (185, 220, 96), (370, 330, 52), 26),
]
for name, loc, tgt, lens in hero_shots:
    scene.camera = track["render_camera"](name, loc, tgt, lens)
    scene.render.filepath = str(root / f"{name}.jpg")
    bpy.ops.render.render(write_still=True)

# On-track driver-perspective shots of signature moments
driver_shots = [
    ("waterfall_entry", 17.15, 0.45, None, 22),   # Approaching the drive-through waterfall curtain!
    ("grotto_inside",   17.90, 0.45, None, 20),   # Inside the wet stone grotto + boost pad + exit curtain!
    ("bridge_approach",  1.25, 0.70, None, 24),   # Sweeping out of courtyard onto Bruinen Single-Arch Bridge!
    ("ford_shortcut",    4.10, 0.45, 0,    22),   # Splashing across Bruinen Ford stepping-stone shortcut!
    ("cascade_shortcut", 19.95, 0.45, 1,   22),   # Ducking toward Cascade Ledge waterfall veil!
]
for name, t, dt, branch_idx, lens in driver_shots:
    fn = track["row"] if branch_idx is None else track["BRANCHES"][branch_idx].row
    r0 = fn(t)
    r1 = fn(t + dt)
    scene.camera = track["render_camera"](name, r0.at(0, 2.8), r1.at(0, 3.8), lens)
    scene.render.filepath = str(root / f"{name}.jpg")
    bpy.ops.render.render(write_still=True)
