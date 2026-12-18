"""QA render pass for the umbc_campus build (runs in the same Blender run).

    blender -b -P tracks/umbc_campus/build_track.py -P tools/qa_render.py

Writes JPEG frames to /tmp/opencode/qa/.  Frames are aimed at the current
feedback: the grass surface at kart height, the two road-closure barricades,
and the apartment row on the west side of Center Road (hillside foundations).
"""
import json
import math
import os

import bpy
from mathutils import Vector

HERE = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "tracks", "umbc_campus")
)
OUT = "/tmp/opencode/qa"
BLEND = "/tmp/opencode/umbc_qa.blend"
os.makedirs(OUT, exist_ok=True)

# When run as `blender -b -P tools/qa_render.py` (no build), reload the scene
# saved by the previous build+render so iterating on camera angles is cheap.
if bpy.data.objects.get("umbcgen_driveline_main") is None and os.path.exists(BLEND):
    bpy.ops.wm.open_mainfile(filepath=BLEND)


def _camera():
    cam = bpy.data.objects.get("qacam")
    if cam is None:
        cd = bpy.data.cameras.new("qacam")
        cam = bpy.data.objects.new("qacam", cd)
        bpy.context.scene.collection.objects.link(cam)
    cam.data.clip_end = 4000.0
    cam.data.clip_start = 0.05
    cam.data.lens = 24.0
    bpy.context.scene.camera = cam
    return cam


def shot(name, loc, look, lens=24.0, w=1120, h=630):
    cam = _camera()
    cam.data.lens = lens
    cam.location = Vector(loc)
    d = Vector(look) - Vector(loc)
    cam.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
    s = bpy.context.scene
    s.render.resolution_x, s.render.resolution_y = w, h
    s.render.resolution_percentage = 100
    s.render.image_settings.file_format = 'JPEG'
    s.render.image_settings.quality = 88
    s.render.filepath = os.path.join(OUT, name + ".jpg")
    bpy.ops.render.render(write_still=True)
    print("[qa] %s" % s.render.filepath)


def loop_rows():
    ob = bpy.data.objects["umbcgen_driveline_main"]
    mw = ob.matrix_world
    vs = [mw @ v.co for v in ob.data.vertices]
    return [(vs[i] + vs[i + 1]) * 0.5 for i in range(0, len(vs) - 1, 2)]


def main():
    # textures may have been regenerated since the build: reload from disk so
    # a quick `blender -b /tmp/opencode/umbc_qa.blend -P tools/qa_render.py`
    # shows the current grass
    for img in bpy.data.images:
        if img.filepath and img.source == 'FILE':
            try:
                img.reload()
            except Exception:
                pass
    rows = loop_rows()
    n = len(rows)

    def near(x, y):
        return min(range(n), key=lambda i: (rows[i].xy - Vector((x, y))).length)

    def looking(i, ahead=7, back=1.5, h=2.4, side=0.0):
        p = rows[i % n]
        d = (rows[(i + ahead) % n] - rows[(i - int(back)) % n]).xy
        f = Vector((d.x, d.y, 0.0)).normalized()
        l = Vector((-f.y, f.x, 0.0))
        loc = Vector((p.x, p.y, p.z + h)) + l * side - f * back
        return loc, f

    # ---- drive-eye through the Center Road descent, where the apartments sit
    for x, y, name in ((246.0, 293.0, "rd_apart_1"),
                       (215.0, 208.0, "rd_apart_2"),
                       (184.0, 124.0, "rd_apart_3"),
                       (163.0, 67.0, "rd_truegrit_turn")):
        i = near(x, y)
        loc, f = looking(i, ahead=9, back=1.2, h=2.3)
        shot(name, loc, loc + f * 45.0 + Vector((0, 0, 1.5)), lens=26.0)

    # ---- the apartment row itself, from just above the verge, looking west
    for x, y, name in ((224.0, 301.0, "apt_breton"),
                       (204.0, 264.0, "apt_deep_creek"),
                       (217.0, 336.0, "apt_sideling")):
        i = near(x, y)
        p = rows[i]
        d = (rows[(i + 5) % n] - p).xy
        f = Vector((d.x, d.y, 0.0)).normalized()
        l = Vector((-f.y, f.x, 0.0))
        road = Vector((p.x, p.y, p.z + 1.8)) + l * 5.0
        shot(name, road, Vector((x, y, p.z + 2.5)), lens=26.0)

    # ---- close-up of the lawn surface at kart height
    i = near(240.0, 240.0)
    p = rows[i]
    d = (rows[(i + 4) % n] - p).xy
    f = Vector((d.x, d.y, 0.0)).normalized()
    l = Vector((-f.y, f.x, 0.0))
    base = Vector((p.x, p.y, p.z))
    shot("grass_close", base + l * 12.0 + Vector((0, 0, 1.15)) - f * 2.0,
         base + l * 13.0 + f * 22.0 + Vector((0, 0, 0.2)), lens=30.0)

    # ---- wide aerial over the west lawn + apartment cluster
    shot("west_cluster_aerial", (300.0, 200.0, 150.0), (200.0, 280.0, 60.0),
         lens=30.0)
    shot("campus_aerial", (-120.0, -60.0, 330.0), (60.0, 120.0, 40.0),
         lens=30.0)

    # ---- barricades (targets written by the build)
    try:
        with open(os.path.join(HERE, "ref", "qa_points.json")) as fh:
            pts = json.load(fh)
    except OSError:
        pts = []
    for pt in pts:
        c = Vector((pt["x"], pt["y"], pt["z"]))
        t = Vector((pt["t"][0], pt["t"][1], 0.0))
        # aerial: from the racing-line side, 40 m up and 35 m back
        shot("bar_%s_aerial" % pt["name"],
             c - t * 34.0 + Vector((0, 0, 42.0)),
             c + t * 6.0, lens=30.0)
        # from the closed road, eye level
        shot("bar_%s_eye" % pt["name"], c + t * 26.0 + Vector((0, 0, 2.2)),
             c - t * 10.0, lens=26.0)
        # from the detour racing line (looks sideways at the closure)
        best = min(range(n), key=lambda i: (rows[i].xy - c.xy).length)
        p = rows[best]
        q = rows[(best + 1) % n]
        f = (p - q).normalized()
        shot("bar_%s_from_route" % pt["name"],
             p + Vector((0, 0, 3.2)) - f * 10.0, c + Vector((0, 0, 1.0)),
             lens=22.0)


main()
try:
    bpy.ops.wm.save_as_mainfile(filepath=BLEND)
    print("[qa] scene saved to %s" % BLEND)
except Exception as exc:      # a failed save must not fail the run
    print("[qa] save skipped: %s" % exc)
