"""Drive-along screenshot renderer for the live umbc_campus scene.

Run through Blender MCP:
    python3 tools/bmcp.py exec "exec(open('tools/shots.py').read())"

Then: shots_at([...]) with fractions of the lap (0..1), or shots_random(n).
PNGs land in /tmp/opencode/shots/<name>.png
"""
import bpy
import math
import os
import random
from mathutils import Vector

OUT = "/tmp/opencode/shots"
os.makedirs(OUT, exist_ok=True)

DL_NAME = "umbcgen_driveline_main"


def _rows():
    ob = bpy.data.objects[DL_NAME]
    mw = ob.matrix_world
    vs = [mw @ v.co for v in ob.data.vertices]
    # ladder mesh: rows of 2 vertices, sequential
    return [(vs[i] + vs[i + 1]) * 0.5 for i in range(0, len(vs) - 1, 2)]


def _cam():
    cam = bpy.data.objects.get("shotcam")
    if cam is None:
        cd = bpy.data.cameras.new("shotcam")
        cam = bpy.data.objects.new("shotcam", cd)
        bpy.context.collection.objects.link(cam)
    cam.data.lens = 26.0
    cam.data.clip_end = 3000.0
    bpy.data.scenes[0].camera = cam
    return cam


def shoot(frac, name, height=2.6, back=0.0, pitch=-0.04, lens=26.0,
          w=1120, h=630):
    pts = _rows()
    n = len(pts)
    i = int(frac * n) % n
    p = pts[i].copy()
    up = pts[(i + 1) % n] - pts[(i - 1) % n]
    if up.length < 1e-6:
        up = pts[(i + 1) % n] - p
    up.normalize()
    # camera slightly behind the point, eye height above the road
    p = p - up * back + Vector((0, 0, height))
    cam = _cam()
    cam.data.lens = lens
    cam.location = p
    # aim along route: blender camera looks down -Z
    fwd = up.copy()
    fwd.z += math.tan(pitch)
    look = p + fwd
    d = look - p
    cam.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
    s = bpy.data.scenes[0]
    s.render.resolution_x, s.render.resolution_y = w, h
    s.render.resolution_percentage = 100
    s.render.image_settings.file_format = 'PNG'
    s.render.filepath = os.path.join(OUT, name + ".png")
    bpy.ops.render.render(write_still=True)
    print("[shot] %s frac=%.3f" % (name, frac))
    return s.render.filepath


def shoot_top(frac, name, height=55.0, side=30.0, lens=32.0):
    """Oblique aerial look at the track around frac (for lot/curb inspection)."""
    pts = _rows()
    n = len(pts)
    i = int(frac * n) % n
    p = pts[i]
    up = pts[(i + 1) % n] - pts[(i - 1) % n]
    up.normalize()
    left = Vector((-up.y, up.x, 0.0))
    cam = _cam()
    cam.data.lens = lens
    cam.location = p + left * side + Vector((0, 0, height))
    look = p + up * 6.0
    d = look - cam.location
    cam.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
    s = bpy.data.scenes[0]
    s.render.resolution_x, s.render.resolution_y = 1120, 630
    s.render.filepath = os.path.join(OUT, name + ".png")
    bpy.ops.render.render(write_still=True)
    print("[top] %s frac=%.3f" % (name, frac))
    return s.render.filepath


def shots_at(fracs, prefix="s", **kw):
    out = []
    for f in fracs:
        out.append(shoot(f, "%s_%03d" % (prefix, int(round(f * 1000))), **kw))
    return out


def sequence(speed_mps=20.0, dt=3.0, prefix="seq", **kw):
    """One frame per `dt` seconds of driving at `speed_mps` along the loop."""
    pts = _rows()
    n = len(pts)
    lap = sum((pts[(i + 1) % n] - pts[i]).length for i in range(n))
    step_m = speed_mps * dt
    count = int(round(lap / step_m))
    for k in range(count):
        s = k * step_m
        shoot((s / lap) % 1.0, "%s_%03d" % (prefix, k), **kw)
    print("[seq] %d frames, %.0f m lap, %.0f m per frame"
          % (count, lap, step_m))
    return count


def shots_random(count=8, seed=7, **kw):
    rnd = random.Random(seed)
    fracs = sorted(rnd.random() for _ in range(count))
    return shots_at(fracs, prefix="r", **kw)
