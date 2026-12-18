"""Render QA gallery views of Minas Tirith in Cycles.

    blender -b tracks/minas_tirith/minas_tirith.blend -P tracks/minas_tirith/gallery.py
"""
from pathlib import Path
import runpy
import bpy

root = Path(__file__).resolve().parent
track = runpy.run_path(str(root / "build_track.py"))
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.use_denoising = True
scene.cycles.samples = 6
scene.render.resolution_x = 960
scene.render.resolution_y = 540
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "JPEG"
scene.render.image_settings.quality = 88

# Dramatic architectural & panoramic aerial views
aerials = [
    ("overview_east", (510.0, -210.0, 210.0), (20.0, 0.0, 105.0), 24.0),
    ("overview_north", (280.0, 390.0, 210.0), (40.0, 0.0, 95.0), 24.0),
    ("citadel_aerial", (145.0, -80.0, 210.0), (0.0, -5.0, 150.0), 26.0),
]
for name, loc, target, lens in aerials:
    scene.camera = track["render_camera"](name, loc, target, lens)
    scene.render.filepath = str(root / f"{name}.jpg")
    bpy.ops.render.render(write_still=True)

# Cockpit-height views of iconic moments around the 7 circles, shortcuts & cannon
cockpit = [
    ("start_great_gate", 0.1, None, 22.0),
    ("circle2_prow", 6.65, None, 22.0),
    ("circle3_lampwrights", 11.4, None, 22.0),
    ("circle5_nobles", 21.5, None, 22.0),
    ("circle7_fountain_tree", 30.5, None, 21.0),
    ("rath_dinen_overlook", 37.0, None, 21.0),
    ("cannon_launch", 42.6, None, 22.0),
    ("shortcut_prow_tunnel", 6.95, 0, 22.0),
]
for label, t, branch_idx, lens in cockpit:
    station = track["row"] if branch_idx is None else track["BRANCHES"][branch_idx].row
    r = station(t)
    ahead = station(t + 0.45) if branch_idx is None else station(min(track["BRANCHES"][branch_idx].end, t + 0.35))
    scene.camera = track["render_camera"](label, r.at(0.0, 2.8), ahead.at(0.0, 3.6), lens)
    scene.render.filepath = str(root / f"{label}.jpg")
    bpy.ops.render.render(write_still=True)
