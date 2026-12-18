"""Drive-through screenshot generator for Mines of Moria.

Run with:  blender -b tracks/moria/moria.blend -P tracks/moria/drive_through.py

Renders screenshots at regular intervals along the driveline, simulating
a kart driving through the track. Screenshots are saved to tracks/moria/drivethrough/.
"""
import bpy
import sys
import math
from pathlib import Path
from mathutils import Vector

ROOT = Path(bpy.data.filepath).resolve().parent if bpy.data.filepath else Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

# Import track geometry functions from build_track.py
# We need to execute the module-level code to get CONTROLS, row(), sample(), etc.
# But build_track.py runs main() on import, so we extract just what we need.

import importlib.util
spec = importlib.util.spec_from_file_location("build_track", ROOT / "build_track.py")
# Don't execute the module — instead, parse out the geometry functions
# by reading the file and exec'ing only the needed parts.

# Simpler approach: re-declare the minimum needed geometry inline.
# Read CONTROLS and helper functions from build_track.py

# Actually, the cleanest approach: exec the build_track.py source but
# replace main() with a no-op, then use its functions.
source = (ROOT / "build_track.py").read_text()
# Remove the main() call at the bottom
source = source.replace('if __name__ == "__main__":\n    main()', '')

# Execute in a namespace
ns = {"__file__": str(ROOT / "build_track.py")}
exec(compile(source, "build_track.py", "exec"), ns)

row = ns["row"]
sample = ns["sample"]
N_CTRL = ns["N_CTRL"]
UP = ns["UP"]

OUT_DIR = ROOT / "drivethrough"
OUT_DIR.mkdir(exist_ok=True)

# Clean old screenshots
for f in OUT_DIR.glob("*.jpg"):
    f.unlink()


def main():
    scene = bpy.context.scene

    # Get driveline rows at fine spacing
    rows, total_length = sample(2.0)
    print(f"[drive] Track length: {total_length:.1f} m, {len(rows)} rows")

    # Camera setup: follow the driveline at kart height
    cam_data = bpy.data.cameras.new("DriveCam")
    cam_data.lens = 20.0  # wide angle for kart POV
    cam_data.clip_end = 500.0
    cam = bpy.data.objects.new("DriveCam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    # Render settings
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 16
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 4
    scene.cycles.diffuse_bounces = 2
    scene.render.resolution_x = 960
    scene.render.resolution_y = 540
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "JPEG"
    scene.render.image_settings.quality = 85

    # Add a bright sun for visibility
    sun_data = bpy.data.lights.new("DriveSun", "SUN")
    sun_data.energy = 3.0
    sun_data.angle = math.radians(15)
    sun = bpy.data.objects.new("DriveSun", sun_data)
    scene.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(45), 0, math.radians(30))

    # Increase world background for visibility
    if scene.world:
        scene.world.use_nodes = True
        bg = scene.world.node_tree.nodes.get("Background")
        if bg:
            bg.inputs["Strength"].default_value = 3.0
            bg.inputs["Color"].default_value = (0.2, 0.22, 0.3, 1)

    # Add strong point lights along the underground sections for Cycles
    underground_ranges = [(4.5, 16.5), (19.5, 37.5)]
    for t_start, t_end in underground_ranges:
        t = t_start
        while t < t_end:
            r = row(t)
            if 16.8 < t < 19.5:
                t += 2.0
                continue
            light_data = bpy.data.lights.new(f"DrivePoint_{t:.1f}", "POINT")
            light_data.energy = 8000.0
            light_data.color = (1.0, 0.9, 0.75)
            light_data.shadow_soft_size = 3.0
            light_obj = bpy.data.objects.new(f"DrivePoint_{t:.1f}", light_data)
            scene.collection.objects.link(light_obj)
            light_obj.location = r.at(0, 4.0, 0)
            t += 5.0

    # Drive through: sample every ~60m (3 seconds at 20 m/s)
    interval = 60.0
    num_shots = int(total_length / interval)
    print(f"[drive] Taking {num_shots} screenshots at {interval:.0f}m intervals")

    for i in range(num_shots):
        dist = i * interval
        # Find the row at this distance
        t = dist / total_length * N_CTRL
        t = t % N_CTRL
        r = row(t)

        # Camera at kart height, looking forward
        cam_pos = r.at(0, 1.8, -2.0)  # 1.8m up, 2m back
        look_at = row((t + 0.5) % N_CTRL).at(0, 1.2, 10.0)  # look ahead

        cam.location = cam_pos
        direction = look_at - cam_pos
        cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

        # Also add a fill light at the camera position
        filename = OUT_DIR / f"drive_{i:03d}_t{t:05.2f}.jpg"
        scene.render.filepath = str(filename)
        bpy.ops.render.render(write_still=True)
        print(f"[drive] {i:03d}: t={t:.2f} pos=({r.p.x:.0f},{r.p.y:.0f},{r.p.z:.0f}) -> {filename.name}")

    print(f"[drive] Done! {num_shots} screenshots in {OUT_DIR}")


main()
