"""Drive-through visual QA: capture a cockpit screenshot every ~5 seconds (~125 m)
around the entire Minas Tirith lap, plus all 4 shortcuts and panoramic vistas.

    blender -b tracks/minas_tirith/minas_tirith.blend -P tracks/minas_tirith/drive_qa.py
"""
from pathlib import Path
import runpy
import bpy

root = Path(__file__).resolve().parent
out = root / "drive_qa"
out.mkdir(exist_ok=True)

track = runpy.run_path(str(root / "build_track.py"))
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.use_denoising = True
scene.cycles.samples = 4
scene.render.resolution_x = 800
scene.render.resolution_y = 450
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "JPEG"
scene.render.image_settings.quality = 86

rows, total_len = track["sample"](5.0)
# ~25 m/s -> every 3 seconds = ~75 m (~37 frames around the 2,800 m lap)
step_m = 75.0
n_frames = int(total_len // step_m)
print(f"[drive_qa] Rendering {n_frames} 3-second cockpit frames over {total_len:.0f} m...")

for f in out.glob("drive_*.jpg"):
    f.unlink()

for k in range(n_frames):
    idx = min(len(rows) - 2, int(k * len(rows) / n_frames))
    nxt = (idx + 6) % (len(rows) - 1)
    r = rows[idx]
    target = rows[nxt]
    sec = k * 3
    cam = track["render_camera"](f"drive_{sec:03d}s", r.at(0.0, 2.7), target.at(0.0, 3.2), lens=22.0)
    scene.camera = cam
    scene.render.filepath = str(out / f"drive_{k:02d}_{sec:03d}s_t{r.t:.1f}.jpg")
    bpy.ops.render.render(write_still=True)

# 4 shortcut cockpit views (showing junction & interior)
for idx, branch in enumerate(track["BRANCHES"]):
    mid_t = 0.5 * (branch.start + branch.end)
    r = branch.row(mid_t)
    ahead = branch.row(min(branch.end, mid_t + 0.35))
    cam = track["render_camera"](f"sc_{idx+1}", r.at(0.0, 2.5), ahead.at(0.0, 3.0), lens=21.0)
    scene.camera = cam
    scene.render.filepath = str(out / f"shortcut_{idx+1}_{branch.style}.jpg")
    bpy.ops.render.render(write_still=True)

# Panoramic vista looking East from the Citadel Prow Overlook across Pelennor Fields & River Anduin
vista_shots = [
    ("vista_citadel_east", (78.0, 0.0, 146.0), (650.0, 0.0, 12.0), 22.0),
    ("vista_citadel_closeup", (135.0, -75.0, 220.0), (-2.0, -4.0, 168.0), 26.0),
    ("vista_pelennor_fields", (385.0, -60.0, 48.0), (540.0, 40.0, 6.0), 24.0),
]
for name, loc, tgt, lens in vista_shots:
    scene.camera = track["render_camera"](name, loc, tgt, lens)
    scene.render.filepath = str(out / f"{name}.jpg")
    bpy.ops.render.render(write_still=True)

print(f"[drive_qa] Done! Wrote frames to {out}")
