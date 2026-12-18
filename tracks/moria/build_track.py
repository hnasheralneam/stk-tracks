"""Build and export Mines of Moria — Khazad-dûm in Blender 5.3.

Run headlessly from the repository root:
    blender -b --python-exit-code 1 -P tracks/moria/build_track.py
"""
from bisect import bisect_left
from dataclasses import dataclass
from math import atan2, cos, pi, radians, sin, sqrt
from pathlib import Path
import random
import shutil
import struct
import sys
import tempfile
import zlib

import addon_utils
import bpy
from mathutils import Vector
import numpy as np


ROOT = Path(__file__).resolve().parent
TOOLS = ROOT.parent.parent / "tools"
CODE = "moria"
PREFIX = "Moria - "
ASSETS = Path("/usr/share/supertuxkart/data")
RNG = random.Random(3019)  # Year of the War of the Ring
UP = Vector((0, 0, 1))

# Checkline verge & chain thickening (passes tools/checkqa.py).
# Underground track: walls constrain the drivable area, so a modest verge.
GATE_VERGE = 5.0
CHAIN_AHEAD = 2

# ---------------------------------------------------------------------------
# Centerline control points: (x, y, elevation, road half-width)
#
# Layout (top-down, +X = East, +Y = North):
#
#   The start/finish straight runs along y=0 from x=-200 to x=400 (heading
#   east).  Every other section stays at |y| > 50 or |x| > 400, so no gate
#   ever reaches the start straight and the lap line is only crossed on the
#   straight itself.  The track leaves the straight at (400,0), climbs north
#   through the descent and Grand Stair, sweeps west through the Twenty-first
#   Hall and Hall of Fire, crosses to the far west for the Bridge of
#   Khazad-dûm (x ~ -340, well clear of the start straight), winds through
#   the southern Lower Galleries and lava falls, passes Balin's Tomb in the
#   south-east, ascends the Deeping Wall on the east side, and returns via
#   the northern East-gate ascent, merging onto the start straight at
#   (-240, 0) from the west.
#
#   Section markers (control point indices):
#     0-3   Start/finish straight            z: 45
#     4-5   East-gate descent tunnel         z: 44 -> 34
#     6-8   The Grand Stair                  z: 27 -> 12
#     9-12  Twenty-first Hall (pillared)     z: 6  -> -3
#     13-16 Hall of Fire (lava channels)     z: -5 -> -8
#     17-19 Bridge of Khazad-dûm             z: -8 (narrow!)
#     20-23 Lower Galleries                  z: -11 -> -14
#     24-26 Lava Falls                       z: -12 -> -8
#     27-29 Balin's Tomb                     z: -6 -> -2
#     30-32 Deeping Wall ascent              z: 2  -> 15
#     33-38 East-gate Ascent                 z: 24 -> 45
#     39-42 Return & merge                   z: 45
# ---------------------------------------------------------------------------

N_CTRL = 43

# Scale factor: the raw layout above is ~4400 m; scale X/Y by 0.5 for ~2200 m.
_S = 0.5


def _s(x, y, z, w):
    return (x * _S, y * _S, z, w)


CONTROLS = (
    # --- Start/finish straight (0-3): isolated along y=0 ---
    _s(-200.0, 0.0,   45.0, 7.0),    # 0: Grid / start straight begin
    _s(0.0,    0.0,   45.0, 7.0),    # 1: Start/finish line
    _s(200.0,  0.0,   45.0, 7.0),    # 2: Start straight
    _s(400.0,  0.0,   44.0, 6.5),    # 3: End of straight, turning north
    # --- East-gate descent (4-5): heading north, x > 400 ---
    _s(500.0,  40.0,  40.0, 6.0),    # 4: East-gate, descending
    _s(550.0,  120.0, 34.0, 6.0),    # 5: Descent tunnel
    # --- The Grand Stair (6-8): banked descent, y > 50 ---
    _s(550.0,  220.0, 27.0, 6.5),    # 6: Stair top
    _s(500.0,  300.0, 20.0, 7.0),    # 7: Mid-stair sweeper
    _s(420.0,  360.0, 12.0, 7.5),    # 8: Stair bottom
    # --- Twenty-first Hall (9-12): vast pillared chamber, y > 50 ---
    _s(320.0,  400.0, 6.0,  8.0),    # 9: Hall entry (heading west)
    _s(200.0,  420.0, 3.0,  8.5),    # 10: Pillared nave
    _s(80.0,   420.0, 0.0,  8.5),    # 11: Column forest
    _s(-40.0,  400.0, -3.0, 8.0),    # 12: Hall exit
    # --- Hall of Fire (13-16): lava channels, heading southwest ---
    _s(-140.0, 350.0, -5.0, 6.5),    # 13: Fire hall entry
    _s(-220.0, 280.0, -6.0, 6.0),    # 14: Between lava falls (x < -200)
    _s(-280.0, 200.0, -8.0, 5.5),    # 15: Fire hall
    _s(-320.0, 120.0, -8.0, 5.0),    # 16: Bridge approach (x < -200)
    # --- Bridge of Khazad-dûm (17-19): NARROW, far west (x ~ -340) ---
    _s(-340.0, 40.0,  -8.0, 3.5),    # 17: Onto the bridge
    _s(-340.0, -40.0, -8.0, 3.5),    # 18: Bridge mid-span (heading south)
    _s(-320.0, -120.0, -9.0, 4.0),   # 19: Bridge end
    # --- Lower Galleries (20-23): winding tunnels, y < -50 ---
    _s(-280.0, -200.0, -11.0, 5.5),  # 20: Gallery entry (heading southeast)
    _s(-220.0, -280.0, -13.0, 6.0),  # 21: Gallery bend
    _s(-140.0, -340.0, -15.0, 6.0),  # 22: Deepest point
    _s(-40.0,  -380.0, -14.0, 5.5),  # 23: Gallery exit
    # --- Lava Falls (24-26): crossing behind falls, y < -50 ---
    _s(60.0,   -400.0, -12.0, 5.5),  # 24: Behind first fall (heading east)
    _s(180.0,  -400.0, -10.0, 5.5),  # 25: Between the falls
    _s(300.0,  -380.0, -8.0, 6.0),   # 26: Falls exit
    # --- Balin's Tomb (27-29): circular chamber, x > 400 ---
    _s(400.0,  -340.0, -6.0, 7.0),   # 27: Tomb chamber entry
    _s(480.0,  -280.0, -4.0, 7.5),   # 28: Around the tomb monument
    _s(520.0,  -200.0, -2.0, 7.0),   # 29: Tomb exit
    # --- Deeping Wall ascent (30-32): defensive wall, x > 400 ---
    _s(540.0,  -120.0, 2.0,  6.5),   # 30: Wall base
    _s(540.0,  -40.0,  8.0,  6.0),   # 31: Wall ramp (heading north)
    _s(520.0,  40.0,   15.0, 6.0),   # 32: Wall top
    # --- East-gate Ascent (33-38): spiral back, y > 50 ---
    _s(480.0,  100.0,  24.0, 6.0),   # 33: Ascent tunnel
    _s(420.0,  140.0,  33.0, 6.0),   # 34: Spiraling up
    _s(340.0,  160.0,  40.0, 6.0),   # 35: Near surface (heading west)
    _s(250.0,  160.0,  44.0, 6.5),   # 36: Upper ascent
    _s(150.0,  140.0,  45.0, 6.5),   # 37: Final curve
    _s(50.0,   120.0,  45.0, 7.0),   # 38: Approach (y > 50)
    # --- Return & merge (39-42): back to start straight from the west ---
    _s(-50.0,  100.0,  45.0, 7.0),   # 39: Crossing x=0 at y~110 (clear)
    _s(-150.0, 80.0,   45.0, 7.0),   # 40: Heading west (y > 50)
    _s(-220.0, 50.0,   45.0, 7.0),   # 41: Curving south (x < -200)
    _s(-240.0, 0.0,    45.0, 7.0),   # 42: Merge point (west of start straight)
)

# Shortcut branch definitions are defined after the Branch class below.


def blend(a, b, t):
    return a + (b - a) * t


def fade(a, b, x):
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def point(t):
    """Catmull-Rom spline through control points."""
    t %= N_CTRL
    i = int(t)
    q = t - i
    a, b, c, d = (Vector(CONTROLS[(i + j) % N_CTRL][:3]) for j in (-1, 0, 1, 2))
    return (2 * b + (-a + c) * q + (2 * a - 5 * b + 4 * c - d) * q * q
            + (-a + 3 * b - 3 * c + d) * q * q * q) / 2.0


@dataclass
class Row:
    t: float
    p: Vector
    forward: Vector
    left: Vector
    width: float
    crossfall: float

    def at(self, lateral=0.0, height=0.0, along=0.0):
        return self.p + self.left * lateral + self.forward * along + UP * (
            height + lateral * self.crossfall
        )

    @property
    def yaw(self):
        return atan2(self.forward.y, self.forward.x)


def row(t):
    t %= N_CTRL
    p = point(t)
    direction = point(t + 0.001) - point(t - 0.001)
    direction.z = 0.0
    direction.normalize()
    i = int(t)
    width = blend(CONTROLS[i][3], CONTROLS[(i + 1) % N_CTRL][3], t - i)
    # Banking on the Grand Stair sweepers and the Twenty-first Hall curve
    bank = 0.0
    if 6.2 < t < 8.5:
        bank = 0.04 * sin(pi * (t - 6.2) / 2.3) ** 2
    elif 10.5 < t < 12.5:
        bank = 0.03 * sin(pi * (t - 10.5) / 2.0) ** 2
    return Row(t, p, direction, UP.cross(direction), width, bank)


@dataclass(frozen=True)
class Branch:
    """An alternate route branching from and rejoining the main driveline."""
    name: str
    start: float       # t on main line where branch diverges
    end: float         # t on main line where branch rejoins
    width: float       # road half-width on the branch
    hidden: bool       # hidden from minimap / AI ignores
    style: str         # "mithril" | "aqueduct"
    waypoints: tuple = ()  # ((t, (x,y,z)), ...) intermediate control points

    def point(self, t):
        knots = [(self.start, point(self.start)),
                 *[(s, Vector(p)) for s, p in self.waypoints],
                 (self.end, point(self.end))]
        for i, ((a, p), (b, q)) in enumerate(zip(knots, knots[1:])):
            if t <= b or i == len(knots) - 2:
                g = (t - a) / max(1e-6, (b - a))

                def tangent(j):
                    if j == 0 or j == len(knots) - 1:
                        st = knots[j][0]
                        return (point(st + 0.001) - point(st - 0.001)) / 0.002
                    lk, rk = knots[j - 1], knots[j + 1]
                    return (rk[1] - lk[1]) / max(1e-6, (rk[0] - lk[0]))

                d = tangent(i) * (b - a)
                e = tangent(i + 1) * (b - a)
                chord = (q - p).length
                if d.length > chord * 0.95:
                    d *= (chord * 0.95) / d.length
                if e.length > chord * 0.95:
                    e *= (chord * 0.95) / e.length
                return ((2 * g ** 3 - 3 * g * g + 1) * p
                        + (g ** 3 - 2 * g * g + g) * d
                        + (-2 * g ** 3 + 3 * g * g) * q
                        + (g ** 3 - g * g) * e)
        raise ValueError(t)

    def row(self, t):
        p = self.point(t)
        direction = self.point(min(self.end, t + 0.001)) - self.point(max(self.start, t - 0.001))
        direction.z = 0.0
        direction.normalize()
        return Row(t, p, direction, UP.cross(direction), self.width, 0.0)

    def rows(self, spacing):
        ts = [blend(self.start, self.end, i / 240) for i in range(241)]
        pts = [self.point(t) for t in ts]
        dists = [0.0]
        for a, b in zip(pts, pts[1:]):
            dists.append(dists[-1] + (b - a).length)
        count = max(2, round(dists[-1] / spacing))
        out = [self.row(self.start)]
        for i in range(1, count):
            s = i * dists[-1] / count
            j = bisect_left(dists, s)
            f = (s - dists[j - 1]) / max(1e-6, dists[j] - dists[j - 1])
            out.append(self.row(blend(ts[j - 1], ts[j], f)))
        out.append(self.row(self.end))
        return out


# Shortcut routes.  Each branch gets a fully enclosed tunnel (road + walls +
# ceiling) so the geometry never floats in empty space outside the cavern.

BRANCHES = (
    # Mithril Vein: crystal tunnel shortcut through the Lower Galleries.
    # Branches at t=21 and rejoins at t=24. cuts inside the southern dip.
    Branch(
        "Mithril Vein", 21.0, 24.0, 4.0, True, "mithril",
        waypoints=(
            (22.5, (-50.0, -160.0, -12.0)),
        ),
    ),
    # Dwarven Aqueduct: covered upper ledge bypassing the Hall of Fire.
    # Branches at t=13.5 and rejoins at t=16.5. Hidden from AI to prevent
    # karts getting stuck in the narrow tunnel.
    Branch(
        "Dwarven Aqueduct", 13.5, 16.5, 4.0, True, "aqueduct",
        waypoints=(
            (15.0, (-125.0, 100.0, -3.0)),
        ),
    ),
)


def sample(step):
    """Sample by arc length while preserving exact integer control stations."""
    samples = [0.0]
    length = [0.0]
    previous = point(0.0)
    steps_per_seg = 120
    total_steps = N_CTRL * steps_per_seg
    for i in range(1, total_steps + 1):
        t = i / steps_per_seg
        p = point(t)
        samples.append(t)
        length.append(length[-1] + (p - previous).length)
        previous = p
    result = {float(i) for i in range(N_CTRL + 1)}
    count = round(length[-1] / step)
    for i in range(1, count):
        distance = i * length[-1] / count
        k = bisect_left(length, distance)
        t = blend(samples[k - 1], samples[k],
                  (distance - length[k - 1]) / max(1e-6, length[k] - length[k - 1]))
        if all(abs(t - special) > 0.012 for special in range(N_CTRL + 1)):
            result.add(t)
    out = [row(t) if t < N_CTRL else Row(float(N_CTRL), point(0.0),
           row(0.0).forward, row(0.0).left, CONTROLS[0][3], 0.0)
           for t in sorted(result)]
    return out, length[-1]


# ---------------------------------------------------------------------------
# Object helpers
# ---------------------------------------------------------------------------

def link(name, data=None, kind="NONE"):
    obj = bpy.data.objects.new(PREFIX + name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj["moria_generated"] = True
    obj["type"] = kind
    return obj


def edge_mesh(name, vertices, edges, kind):
    data = bpy.data.meshes.new(PREFIX + name)
    data.from_pydata(vertices, edges, [])
    data.update()
    obj = link(name, data, kind)
    obj.hide_render = False
    obj.display_type = "WIRE"
    return obj


def make_ladder(name, rows, kind):
    """Build a driveline ladder mesh with proper antenna topology.

    Row 0 has no rung -> its two vertices each have exactly one neighbour
    (the antennae). The lap line is the first rung (row 1).
    """
    line_rows = [rows[0], *rows]
    vertices = [r.at(side * (r.width - 0.18), 0.10) for r in line_rows for side in (1, -1)]
    vertices[0] -= rows[0].forward * 1.5
    vertices[1] -= rows[0].forward * 1.5
    edges = [(2 * i + s, 2 * (i + 1) + s) for i in range(len(line_rows) - 1) for s in range(2)]
    edges.extend((2 * i, 2 * i + 1) for i in range(1, len(line_rows)))
    degree = [0] * len(vertices)
    for a, b in edges:
        degree[a] += 1
        degree[b] += 1
    assert [i for i, count in enumerate(degree) if count == 1] == [0, 1]
    return edge_mesh(name, vertices, edges, kind)


# ---------------------------------------------------------------------------
# Checklines and driveline
# ---------------------------------------------------------------------------

# (group_name, t_station) — t is in control-point units (0..N_CTRL)
CHECK_STATIONS = (
    ("west_gate",      0.5),   # Start/finish line
    ("start_straight", 2.0),   # Mid start straight
    ("east_descent",   4.5),   # East-gate descent tunnel
    ("stair_top",      6.3),   # Top of Grand Stair
    ("stair_bottom",   8.2),   # Bottom of Grand Stair
    ("hall_entry",     9.5),   # Entering Twenty-first Hall
    ("hall_mid",       11.0),  # Middle of pillared hall
    ("hall_exit",      12.3),  # Leaving pillared hall
    ("fire_entry",     13.5),  # Hall of Fire entry
    ("fire_mid",       15.0),  # Between lava falls
    ("bridge_approach", 16.5), # Before the bridge
    ("bridge_start",   17.5),  # Onto the Bridge
    ("bridge_end",     19.0),  # Off the Bridge
    ("galleries",      21.5),  # Lower Galleries
    ("lava_falls",     25.0),  # Behind lava falls
    ("balins_tomb",    28.0),  # Circular chamber
    ("deeping_wall",   31.0),  # Base of Deeping Wall
    ("east_ascent",    34.0),  # Mid-ascent
    ("east_gate",      37.0),  # Final straight
)


def checks_and_driveline(rows):
    line_rows = rows[:-1]
    drive = make_ladder("Main driveline", line_rows, "MAIN-DRIVELINE")
    drive["activate"] = CHECK_STATIONS[0][0]

    # Build branch drivelines
    for branch in BRANCHES:
        samples = branch.rows(3.9)
        bdrive = make_ladder(branch.name + " driveline", samples, "DRIVELINE")
        if branch.hidden:
            bdrive["invisible"] = "true"
            bdrive["ai_ignore"] = "true"
        base_len = sum((b.p - a.p).length for a, b in zip(
            [row(r.t) for r in samples], [row(r.t) for r in samples[1:]]))
        b_len = sum((b.p - a.p).length for a, b in zip(samples, samples[1:]))
        print(f"[branch] {branch.name}: {b_len:.1f} m vs {base_len:.1f} m on main "
              f"(saves {base_len - b_len:.1f} m)")

    for index, (name, t) in enumerate(CHECK_STATIONS):
        next_group = CHECK_STATIONS[index + 1][0] if index + 1 < len(CHECK_STATIONS) else "lap"
        main_row = row(t)
        check_rows = [(name, main_row, main_row.width)]
        # Add paired checklines on branch routes
        for branch in BRANCHES:
            if branch.start < t < branch.end:
                alt = branch.row(t)
                offset = abs((alt.p - main_row.p).dot(main_row.left))
                if offset > main_row.width * 0.85:
                    # Gate spans the wider of main/branch road + verge
                    gate_width = max(main_row.width, alt.width)
                    check_rows.append((f"{name} via {branch.name}", alt, gate_width))
        for label, r, gw in check_rows:
            check = edge_mesh(label, [r.at(s * (gw + GATE_VERGE), 0.06)
                                     for s in (1, -1)], [(0, 1)], "CHECK")
            check["name"], check["activate"] = name, next_group


# ---------------------------------------------------------------------------
# Geometry builder (textured face collector)
# ---------------------------------------------------------------------------

class Geometry:
    """Collect textured faces for one static section or animated prop."""

    def __init__(self):
        self.vertices = []
        self.faces = []
        self.materials = []
        self.uv = []

    def face(self, points, material, uv=None):
        points = [Vector(p) for p in points]
        start = len(self.vertices)
        self.vertices.extend(points)
        self.faces.append(tuple(range(start, start + len(points))))
        self.materials.append(material)
        if uv is None:
            normal = (points[1] - points[0]).cross(points[2] - points[0])
            axis = max(range(3), key=lambda i: abs(normal[i]))
            a, b = ((1, 2), (0, 2), (0, 1))[axis]
            uv = [(p[a] / 4, p[b] / 4) for p in points]
        self.uv.append(uv)

    def prism(self, lower, upper, mat, top=None):
        self.face(list(reversed(lower)), mat)
        self.face(upper, top or mat)
        for i in range(len(lower)):
            j = (i + 1) % len(lower)
            self.face([lower[i], lower[j], upper[j], upper[i]], mat)

    def box(self, center, size, mat, yaw=0, top=None, bevel=0):
        sx, sy, sz = (s / 2 for s in size)
        origin = Vector(center)
        x = Vector((cos(yaw), sin(yaw), 0))
        y = UP.cross(x)
        bevel = min(bevel, sx * .35, sy * .35, sz * .35)
        if bevel <= 0:
            base = [origin + x * a + y * b for a, b in ((-sx, -sy), (sx, -sy), (sx, sy), (-sx, sy))]
            self.prism([p - UP * sz for p in base], [p + UP * sz for p in base], mat, top)
            return

        def ring(height, inset):
            w, d = sx - inset, sy - inset
            corner = bevel - inset * .66
            points = [(-w + corner, -d), (w - corner, -d), (w, -d + corner), (w, d - corner),
                      (w - corner, d), (-w + corner, d), (-w, d - corner), (-w, -d + corner)]
            return [origin + x * a + y * b + UP * height for a, b in points]

        rings = (ring(-sz, bevel), ring(-sz + bevel, 0), ring(sz - bevel, 0), ring(sz, bevel))
        self.face(rings[0][::-1], mat)
        for lower, upper in zip(rings, rings[1:]):
            for i in range(8):
                j = (i + 1) % 8
                self.face([lower[i], lower[j], upper[j], upper[i]], mat)
        self.face(rings[-1], top or mat)

    def cylinder(self, center, radius, depth, material, segments=10, axis=UP, cap=None):
        center = Vector(center)
        segments = segments if segments <= 4 else max(12, round(segments * 1.6))
        axis = Vector(axis).normalized()
        x = axis.cross((0, 1, 0)).normalized()
        if x.length < .1:
            x = axis.cross((1, 0, 0)).normalized()
        y = axis.cross(x)
        ring = [center + radius * (x * cos(2 * pi * i / segments) + y * sin(2 * pi * i / segments))
                for i in range(segments)]
        self.prism([p - axis * depth * .5 for p in ring], [p + axis * depth * .5 for p in ring], material, cap)

    def beam(self, a, b, width, mat):
        a, b = Vector(a), Vector(b)
        direction = (b - a).normalized()
        x = direction.cross(UP).normalized()
        if x.length < .1:
            x = Vector((1, 0, 0))
        y = direction.cross(x)
        offsets = [(x * i + y * j) * width / 2 for i, j in [(-1, -1), (1, -1), (1, 1), (-1, 1)]]
        self.prism([a + v for v in offsets], [b + v for v in offsets], mat)

    def build(self, name, kind="NONE"):
        data = bpy.data.meshes.new(PREFIX + name)
        data.from_pydata(self.vertices, [], self.faces)
        slots = {mat: index for index, mat in enumerate(dict.fromkeys(self.materials))}
        for mat in slots:
            data.materials.append(mat)
        layer = data.uv_layers.new()
        for polygon, mat, uv in zip(data.polygons, self.materials, self.uv):
            polygon.material_index = slots[mat]
            for loop, coords in zip(polygon.loop_indices, uv):
                layer.uv[loop].vector = coords
        data.update()
        return link(name, data, kind)


# ---------------------------------------------------------------------------
# Materials — generated textures
# ---------------------------------------------------------------------------

def materials(directory):
    """Generate the track's tileable color maps in sRGB."""
    size = 512
    y, x = np.mgrid[:size, :size]
    u, v = x / size, y / size
    random_pixels = np.random.default_rng(3019)

    def cloud(grid_size, seed):
        grid = np.random.default_rng(seed).normal(0, 1, (grid_size, grid_size))
        xx, yy = x * grid_size / size, y * grid_size / size
        ix, iy = xx.astype(int), yy.astype(int)
        fx, fy = xx - ix, yy - iy
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        ab = blend(grid[iy, ix], grid[iy, (ix + 1) % grid_size], fx)
        cd = blend(grid[(iy + 1) % grid_size, ix], grid[(iy + 1) % grid_size, (ix + 1) % grid_size], fx)
        return blend(ab, cd, fy)

    noise = random_pixels.normal(0, 1.8, x.shape) + cloud(72, 1) * 2.3
    weather = cloud(5, 12) * .52 + cloud(11, 88) * .31 + cloud(23, 7) * .17
    grit = weather * 12 + noise + cloud(42, 28) * 4.5

    def png(path, pixels):
        def chunk(tag, value):
            return struct.pack(">I", len(value)) + tag + value + struct.pack(">I", zlib.crc32(tag + value))
        data = b"".join(b"\0" + r.tobytes() for r in pixels)
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(
            ">IIBBBBB", size, size, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(data)) + chunk(b"IEND", b""))

    def make(name, rgb, pattern="grain", **props):
        shade = grit.copy()
        relief = grit * .19
        tint = np.zeros((size, size, 3))

        if pattern == "basalt":
            # Dark volcanic rock with subtle columnar jointing
            columns = np.abs(np.sin(2 * pi * (u * 6 + .3 * cloud(4, 50))))
            joints = np.exp(-columns * 20) * (weather > 0.1)
            cells = np.sin(np.floor(u * 6) * 7.31 + np.floor(v * 6) * 19.17)
            shade = grit * .8 + cells * 8 - joints * 30
            relief = grit * .3 + joints * 5
            tint += (np.maximum(0, weather - .3) * 1.5)[:, :, None] * np.array([-5, -3, 8])

        if pattern == "carved":
            # Dwarven carved stone — geometric patterns, lighter grey
            course = v * 8 + weather * .05
            px = (u * 4 + .5 * (np.floor(course) % 2)) % 1
            py = course % 1
            distance = np.minimum(np.minimum(px, 1 - px), np.minimum(py, 1 - py))
            bevel = np.clip((distance - .02) / .08, 0, 1)
            mortar = distance < .03
            rune = (np.abs(np.sin(2 * pi * (u * 8 + v * 3))) < .08) & (weather > .4)
            shade = grit * .7 + bevel * 15 - mortar * 40 - rune * 25
            relief = bevel * 12 + grit * .2

        if pattern == "mithril":
            # Silver-blue shimmering metal veins in dark rock
            veins = np.sin(2 * pi * (3 * u + 5 * v + .4 * cloud(6, 33)))
            vein_mask = np.exp(-np.abs(veins) * 15)
            sparkle = np.clip(cloud(128, 77) * 1.2 - .8, 0, 1)
            shade = grit * .5 + vein_mask * 80 + sparkle * 40
            tint += vein_mask[:, :, None] * np.array([30, 45, 70])
            tint += sparkle[:, :, None] * np.array([50, 60, 80])
            relief = grit * .2 + vein_mask * 3

        if pattern == "lava":
            # Molten lava — bright orange-red with darker crust
            flow = np.sin(2 * pi * (2 * v + .2 * np.sin(2 * pi * u) + weather * .1))
            filaments = np.exp(-55 * flow ** 2)
            crust = np.clip(cloud(20, 99) * .8 - .3, 0, 1)
            shade = grit * .3 + 30 * flow + 40 * filaments - crust * 60
            tint += filaments[:, :, None] * np.array([40, 20, 5])
            relief = flow * .5

        if pattern == "fire":
            # Torch flame — bright yellow-orange
            flicker = np.sin(2 * pi * (u * 8 + v * 3 + cloud(8, 44) * .5))
            shade = grit * .4 + flicker * 20 + 30
            tint += np.maximum(0, flicker)[:, :, None] * np.array([30, 15, 0])

        if pattern == "wood":
            # Dark dwarven timber
            grain = np.sin(2 * pi * (u * 20 + .1 * cloud(6, 22)))
            shade = grit * .6 + grain * 5
            relief = grain * .8 + grit * .15

        if pattern == "gold":
            # Dwarven gold trim
            shine = np.sin(2 * pi * (u * 3 + v * 2 + weather * .2))
            shade = grit * .4 + shine * 15 + 20
            tint += np.maximum(0, shine)[:, :, None] * np.array([30, 20, 5])

        if pattern == "crystal":
            # Purple-blue crystal formations
            facets = np.abs(np.sin(2 * pi * (u * 5 + v * 7 + cloud(10, 66) * .3)))
            glow = np.exp(-facets * 8)
            shade = grit * .4 + glow * 50
            tint += glow[:, :, None] * np.array([40, 20, 60])
            relief = facets * 2

        if pattern == "abyss":
            # Bottomless chasm — near black with faint depth
            depth = cloud(8, 111) * .3 + cloud(3, 222) * .5
            shade = grit * .2 - 30 + depth * 10

        pixels = np.clip(np.asarray(rgb)[None, None, :] + shade[:, :, None] + tint, 0, 255).astype(np.uint8)
        path = directory / f"moria_{name}.png"
        png(path, pixels)

        mat = bpy.data.materials.new(PREFIX + name)
        mat.use_nodes = True
        mat.roughness = .85
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        node = mat.node_tree.nodes.new("ShaderNodeTexImage")
        node.image = bpy.data.images.load(str(path))
        node.image.pack()
        mat.node_tree.links.new(node.outputs["Color"], bsdf.inputs["Base Color"])

        # Normal maps for textured surfaces
        if pattern in {"basalt", "carved", "mithril", "wood", "crystal"}:
            slopes = np.stack(((np.roll(relief, 1, 1) - np.roll(relief, -1, 1)) * .12,
                               (np.roll(relief, -1, 0) - np.roll(relief, 1, 0)) * .12,
                               np.ones_like(relief)), axis=2)
            slopes /= np.linalg.norm(slopes, axis=2, keepdims=True)
            normal_name = f"moria_{name}_normal.png"
            png(directory / normal_name, np.clip((slopes * .5 + .5) * 255, 0, 255).astype(np.uint8))
            props["normal_map"] = normal_name
            props.setdefault("shader", "solid")
            detail = mat.node_tree.nodes.new("ShaderNodeTexImage")
            detail.label = "Surface relief"
            detail.image = bpy.data.images.load(str(directory / normal_name))
            detail.image.colorspace_settings.name = "Non-Color"
            detail.image.pack()
            normal = mat.node_tree.nodes.new("ShaderNodeNormalMap")
            normal.inputs["Strength"].default_value = .65
            mat.node_tree.links.new(detail.outputs["Color"], normal.inputs["Color"])
            mat.node_tree.links.new(normal.outputs["Normal"], bsdf.inputs["Normal"])

        mat.diffuse_color = tuple((c / 255) ** 2.2 for c in rgb) + (1,)
        bsdf.inputs["Roughness"].default_value = .84

        # Emissive materials
        if props.get("shader") == "unlit" or name in ("lava", "fire", "mithril", "crystal"):
            mat.node_tree.links.new(node.outputs["Color"], bsdf.inputs["Emission Color"])
            if name in ("lava", "fire"):
                strength = 3.0
            elif name == "mithril":
                strength = 2.0
            elif name == "crystal":
                strength = 2.5
            else:
                strength = 1.5
            bsdf.inputs["Emission Strength"].default_value = strength

        if name in ("gold", "mithril"):
            bsdf.inputs["Roughness"].default_value = .25
            bsdf.inputs["Metallic"].default_value = .6 if name == "gold" else .4

        for key, value in props.items():
            mat[key] = value
        return mat

    return {
        "basalt": make("basalt", (75, 70, 80), "basalt"),
        "basalt_dark": make("basalt_dark", (55, 50, 60), "basalt"),
        "carved": make("carved", (130, 120, 110), "carved"),
        "carved_light": make("carved_light", (160, 148, 135), "carved", high_adhesion="true"),
        "road": make("road", (95, 88, 82), "carved", high_adhesion="true"),
        "mithril": make("mithril", (120, 140, 170), "mithril", shader="solid"),
        "lava": make("lava", (255, 120, 30), "lava", shader="unlit", reset="true",
                     collision_detect="true", collision_reaction="reset"),
        "fire": make("fire", (255, 200, 80), "fire", shader="unlit"),
        "wood": make("wood", (80, 55, 40), "wood"),
        "beam": make("beam", (60, 42, 32), high_adhesion="true"),
        "gold": make("gold", (210, 170, 70), "gold", high_adhesion="true"),
        "crystal": make("crystal", (130, 90, 190), "crystal", shader="unlit"),
        "abyss": make("abyss", (15, 12, 20), "abyss", high_adhesion="true"),
        "torch": make("torch", (255, 220, 120), shader="unlit"),
        "white": make("white", (230, 225, 210), shader="unlit"),
        "booster": make("booster", (100, 130, 160), "carved", zipper="true",
                        zipper_duration=1.7, zipper_max_speed_increase=12.0,
                        zipper_fade_out_time=1.0, zipper_speed_gain=5.0, zipper_min_speed=21.0),
    }


# ---------------------------------------------------------------------------
# Road surface
# ---------------------------------------------------------------------------

def strip(g, a, b, lower, upper, mat, height=0):
    g.face([a.at(lower(a), height), a.at(upper(a), height),
            b.at(upper(b), height), b.at(lower(b), height)][::-1], mat)


def build_road(rows, m):
    """Build the road ribbon under the driveline, including branch roads."""
    road = Geometry()
    for a, b in zip(rows, rows[1:]):
        t = (a.t + b.t) / 2
        # Bridge section: narrow stone
        if 16.5 < t < 19.5:
            mat = m["carved_light"]
        # Hall of Fire: dark basalt with lava glow
        elif 13.0 < t < 16.5:
            mat = m["basalt_dark"]
        # Booster section on Deeping Wall ascent
        elif 30.5 < t < 31.5:
            mat = m["booster"]
        else:
            mat = m["road"]
        strip(road, a, b, lambda r: -r.width, lambda r: r.width, mat)

    road.build("Race surface")

    # Start/finish checker stripe
    marks = Geometry()
    r = row(0)
    for i in range(16):
        for j in range(2):
            d = -r.width + i * (2 * r.width / 16)
            e = d + 2 * r.width / 16
            x = (j - 1) * .57
            marks.face([r.at(d, .024, x), r.at(e, .024, x), r.at(e, .024, x + .57),
                        r.at(d, .024, x + .57)][::-1], m["white"] if (i + j) % 2 else m["beam"])
    marks.build("Start grid", "OBJECT")["interaction"] = "ghost"


def build_branch_tunnels(m):
    """Build fully enclosed tunnel geometry for shortcut branches.

    Each branch gets: road ribbon + side walls + ceiling, forming a closed
    tube that connects to the main road at both endpoints. This prevents
    geometry from floating in empty space (which crashed STK).
    """
    for branch in BRANCHES:
        rows = branch.rows(2.0)
        road = Geometry()
        walls = Geometry()
        ceiling = Geometry()
        n = len(rows)

        # Tunnel dimensions by style
        if branch.style == "mithril":
            wall_mat = m["basalt_dark"]
            ceil_mat = m["basalt_dark"]
            road_mat = m["carved_light"]
            tunnel_h = 5.0
            wall_out = 2.5
        else:
            wall_mat = m["carved"]
            ceil_mat = m["carved"]
            road_mat = m["road"]
            tunnel_h = 4.0
            wall_out = 2.0

        for i, (a, b) in enumerate(zip(rows, rows[1:])):
            strip(road, a, b, lambda r: -r.width, lambda r: r.width, road_mat)

            # Fade tunnel walls near endpoints to blend into main cavern
            edge_fade_a = min(1.0, i / max(1, n * 0.1), (n - 1 - i) / max(1, n * 0.1))
            edge_fade_b = min(1.0, (i + 1) / max(1, n * 0.1), (n - 2 - i) / max(1, n * 0.1))
            h_a = tunnel_h * edge_fade_a
            h_b = tunnel_h * edge_fade_b

            if h_a < 0.5 or h_b < 0.5:
                continue

            for side in (-1, 1):
                w0 = a.at(side * a.width, 0.0)
                w1 = b.at(side * b.width, 0.0)
                w2 = b.at(side * (b.width + wall_out * 0.3), h_b * 0.6)
                w3 = a.at(side * (a.width + wall_out * 0.3), h_a * 0.6)
                w4 = b.at(side * (b.width + wall_out), h_b)
                w5 = a.at(side * (a.width + wall_out), h_a)
                if side == 1:
                    walls.face([w0, w1, w2, w3], wall_mat)
                    walls.face([w3, w2, w4, w5], wall_mat)
                else:
                    walls.face([w3, w2, w1, w0], wall_mat)
                    walls.face([w5, w4, w2, w3], wall_mat)

            # Vaulted ceiling
            cl_a = a.at(-(a.width + wall_out), h_a)
            cr_a = a.at(a.width + wall_out, h_a)
            cl_b = b.at(-(b.width + wall_out), h_b)
            cr_b = b.at(b.width + wall_out, h_b)
            cm_a = a.at(0, h_a + 1.0)
            cm_b = b.at(0, h_b + 1.0)
            ceiling.face([cl_a, cm_a, cm_b, cl_b], ceil_mat)
            ceiling.face([cm_a, cr_a, cr_b, cm_b], ceil_mat)

        road.build(branch.name + " road")
        walls.build(branch.name + " tunnel walls")
        ceiling.build(branch.name + " tunnel ceiling")

        # Style-specific decorations
        deco = Geometry()
        if branch.style == "mithril":
            for i, r in enumerate(rows):
                if i % 3 != 0:
                    continue
                for side in (-1, 1):
                    if RNG.random() < 0.3:
                        continue
                    base = r.at(side * (r.width + 1.5), RNG.uniform(0.5, 2.0))
                    for _ in range(RNG.randint(2, 4)):
                        off = Vector((RNG.uniform(-0.3, 0.3), RNG.uniform(-0.3, 0.3), 0))
                        sb = base + off
                        st = sb + UP * RNG.uniform(0.5, 1.2)
                        st += Vector((RNG.uniform(-0.2, 0.2), RNG.uniform(-0.2, 0.2), 0))
                        deco.beam(sb, st, RNG.uniform(0.1, 0.2), m["crystal"])
                for side in (-1, 1):
                    vb = r.at(side * (r.width + 2.0), RNG.uniform(1.0, 3.0))
                    pts = [vb]
                    for _ in range(3):
                        pts.append(pts[-1] + Vector((
                            RNG.uniform(-0.4, 0.4), RNG.uniform(-0.4, 0.4), RNG.uniform(-0.2, 0.4))))
                    for k in range(len(pts) - 1):
                        deco.beam(pts[k], pts[k + 1], 0.12, m["mithril"])
        else:
            for i, r in enumerate(rows):
                if i % 4 != 0:
                    continue
                for side in (-1, 1):
                    top = r.at(side * r.width * 0.6, -0.2)
                    bottom = top - UP * 8.0
                    deco.beam(top, bottom, 0.8, m["basalt"])
                lt = r.at(r.width * 0.6, -0.2)
                rt = r.at(-r.width * 0.6, -0.2)
                am = r.p - UP * 3.0
                deco.beam(lt, am, 0.6, m["carved"])
                deco.beam(am, rt, 0.6, m["carved"])
            for a, b in zip(rows, rows[1:]):
                ll = a.at(-a.width - 3.0, -6.0)
                lr = a.at(a.width + 3.0, -6.0)
                llb = b.at(-b.width - 3.0, -6.0)
                lrb = b.at(b.width + 3.0, -6.0)
                deco.face([ll, lr, lrb, llb], m["lava"])

        if deco.vertices:
            deco.build(branch.name + " decorations")


# ---------------------------------------------------------------------------
# Underground cavern shell — walls and ceiling
# ---------------------------------------------------------------------------

def cavern_section(r, side, t):
    """Return a profile of points forming the cavern wall/ceiling cross-section.

    side = -1 (left wall) or +1 (right wall).  Returns points from floor
    level up the wall and over the ceiling towards the centerline.
    """
    # How far the cavern extends laterally beyond the road edge
    if 9.0 < t < 13.0:
        # Twenty-first Hall: vast open chamber
        reach = 22.0
        height = 18.0
    elif 13.0 < t < 17.0:
        # Hall of Fire: medium chamber with lava glow
        reach = 10.0
        height = 10.0
    elif 17.0 < t < 20.0:
        # Bridge: open chasm, no walls (handled separately)
        reach = 0.0
        height = 0.0
    elif 4.0 < t < 9.0:
        # Descent and Grand Stair: tunnel — fade in from entrance
        fade_in = min(1.0, (t - 4.0) / 1.5)
        reach = 5.0 * fade_in
        height = 7.0 * fade_in
    elif 20.0 < t < 27.0:
        # Lower Galleries and Lava Falls: winding tunnel
        reach = 6.0
        height = 8.0
    elif 27.0 < t < 30.0:
        # Balin's Tomb: circular chamber
        reach = 12.0
        height = 12.0
    elif 30.0 < t < 33.0:
        # Deeping Wall: tall defensive corridor
        reach = 7.0
        height = 14.0
    elif 33.0 < t < 38.5:
        # East Ascent: tunnel spiraling back to surface, fading out near exit
        fade = min(1.0, (38.5 - t) / 3.0)
        reach = 6.0 * fade
        height = 9.0 * fade
    else:
        # Start straight and return: open-air (surface)
        reach = 0.0
        height = 0.0

    if reach <= 0:
        return []

    w = r.width
    pts = []
    # Wall base (at road edge, slightly below road surface)
    pts.append(r.at(side * (w + 0.3), -0.5))
    # Wall mid (battered inward slightly)
    pts.append(r.at(side * (w + reach * 0.3), height * 0.3))
    # Wall upper
    pts.append(r.at(side * (w + reach * 0.7), height * 0.7))
    # Ceiling spring point
    pts.append(r.at(side * (w + reach), height))
    # Ceiling mid (vaulted)
    pts.append(r.at(side * (w + reach) * 0.5, height + 3.0))
    # Ceiling center (highest point)
    pts.append(r.at(0, height + 4.0))
    return pts


def build_cavern(rows, m):
    """Build the underground cavern walls and ceiling."""
    walls = Geometry()
    ceiling = Geometry()

    for a, b in zip(rows, rows[1:]):
        t = (a.t + b.t) / 2
        # Skip surface sections (start straight, return)
        if t < 3.5 or t > 38.5:
            continue
        # Skip the bridge (open chasm)
        if 16.8 < t < 19.5:
            continue

        for side in (-1, 1):
            pa = cavern_section(a, side, a.t)
            pb = cavern_section(b, side, b.t)
            if not pa or not pb:
                continue
            # Wall panels — emit in both windings for visibility from inside
            for i in range(len(pa) - 1):
                quad = [pa[i], pa[i + 1], pb[i + 1], pb[i]]
                # Choose material based on section
                if 9.0 < t < 13.0:
                    mat = m["carved"] if i % 2 else m["basalt"]
                elif 13.0 < t < 17.0:
                    mat = m["basalt_dark"]
                elif 27.0 < t < 30.0:
                    mat = m["carved_light"]
                else:
                    mat = m["basalt"]
                walls.face(quad, mat)
                walls.face(quad[::-1], mat)

            # Ceiling panels (connect left and right at the top)
            if side == 1 and len(pa) >= 5:
                # Connect the ceiling center points
                pass

    # Build ceiling as a separate pass connecting left and right profiles
    for a, b in zip(rows, rows[1:]):
        t = (a.t + b.t) / 2
        if t < 3.5 or t > 38.5 or 16.8 < t < 19.5:
            continue
        la = cavern_section(a, -1, a.t)
        ra = cavern_section(a, 1, a.t)
        lb = cavern_section(b, -1, b.t)
        rb = cavern_section(b, 1, b.t)
        if not la or not ra or not lb or not rb:
            continue
        # Ceiling spans from left spring point over center to right spring
        # la[-1] is left center, ra[-1] is right center (both at r.at(0, h+4))
        # Connect: left upper -> left center -> right center -> right upper
        for i in range(len(la) - 2, len(la) - 1):
            pass
        # Simple ceiling: quad from left-top to right-top
        if len(la) >= 4 and len(ra) >= 4:
            # Left ceiling spring to center — emit in BOTH windings so the
            # ceiling is visible from below regardless of normal direction
            for quad in (
                [la[3], la[4], lb[4], lb[3]],
                [la[4], la[5], lb[5], lb[4]],
                [ra[5], ra[4], rb[4], rb[5]],
                [ra[4], ra[3], rb[3], rb[4]],
            ):
                ceiling.face(quad, m["basalt_dark"])
                ceiling.face(quad[::-1], m["basalt_dark"])

    walls.build("Cavern walls")
    ceiling.build("Cavern ceiling")

    # Close gaps at section transitions where cavern dimensions change
    # abruptly (e.g., Hall height=18 → Hall of Fire height=10 at t=13)
    transitions = Geometry()
    transition_ts = [4.0, 9.0, 13.0, 17.0, 20.0, 27.0, 30.0, 33.0, 38.5]
    for tt in transition_ts:
        r = row(tt)
        # Get profiles just before and after the transition
        eps = 0.01
        la_before = cavern_section(r, -1, tt - eps)
        ra_before = cavern_section(r, 1, tt - eps)
        la_after = cavern_section(r, -1, tt + eps)
        ra_after = cavern_section(r, 1, tt + eps)

        if not la_before or not la_after:
            continue

        # Connect the before and after profiles with vertical quads
        # Match points by index (both profiles have 6 points)
        for side_profiles in ((la_before, la_after), (ra_before, ra_after)):
            before, after = side_profiles
            if len(before) != len(after):
                continue
            for i in range(len(before)):
                j = (i + 1) % len(before)
                # Skip the floor-level points (they're at road level)
                if i == 0:
                    continue
                quad = [before[i], before[j], after[j], after[i]]
                transitions.face(quad, m["basalt_dark"])
                transitions.face(quad[::-1], m["basalt_dark"])

    transitions.build("Cavern transition walls")


# ---------------------------------------------------------------------------
# Twenty-first Hall — massive dwarven pillars
# ---------------------------------------------------------------------------

def dwarven_pillar(g, base, height, radius, m, yaw=0):
    """A massive square dwarven column with carved base and capital."""
    x = Vector((cos(yaw), sin(yaw), 0))
    y = UP.cross(x)

    # Stepped base
    for i, (size, h) in enumerate(((radius * 2.8, 0.4), (radius * 2.4, 0.4), (radius * 2.1, 0.3))):
        z = base.z + sum(s[1] for s in ((radius * 2.8, 0.4), (radius * 2.4, 0.4), (radius * 2.1, 0.3))[:i])
        g.box((base.x, base.y, z + h / 2), (size, size, h), m["carved_light"], yaw, bevel=0.05)

    base_top = base.z + 1.1
    # Main shaft (octagonal)
    shaft_h = height - 2.2
    segments = 8
    ring_bottom = []
    ring_top = []
    for i in range(segments):
        angle = 2 * pi * i / segments + pi / 8
        px = base.x + cos(angle) * radius
        py = base.y + sin(angle) * radius
        ring_bottom.append(Vector((px, py, base_top)))
        ring_top.append(Vector((px, py, base_top + shaft_h)))
    for i in range(segments):
        j = (i + 1) % segments
        g.face([ring_bottom[i], ring_bottom[j], ring_top[j], ring_top[i]], m["carved"])

    # Carved capital
    cap_z = base_top + shaft_h
    for i, (size, h) in enumerate(((radius * 2.1, 0.3), (radius * 2.5, 0.4), (radius * 2.9, 0.5))):
        z = cap_z + sum(s[1] for s in ((radius * 2.1, 0.3), (radius * 2.5, 0.4), (radius * 2.9, 0.5))[:i])
        g.box((base.x, base.y, z + h / 2), (size, size, h), m["carved_light"], yaw, bevel=0.05)

    # Gold trim rings on the shaft
    for frac in (0.25, 0.5, 0.75):
        z = base_top + shaft_h * frac
        g.cylinder((base.x, base.y, z), radius * 1.05, 0.15, m["gold"], 8)


def build_twenty_first_hall(rows, m):
    """Rows of massive pillars lining the Twenty-first Hall."""
    g = Geometry()
    # Pillars on both sides of the road through the hall (t=9 to t=13)
    for t in (9.3, 9.8, 10.3, 10.8, 11.3, 11.8, 12.3, 12.8):
        r = row(t)
        for side in (-1, 1):
            offset = r.width + 4.0
            base = r.at(side * offset, -0.3)
            dwarven_pillar(g, base, 14.0, 1.2, m, r.yaw)
            # Prominent mithril vein accents on every pillar
            for h_frac in (0.3, 0.5, 0.7):
                vein_base = r.at(side * (offset - 1.3), 14.0 * h_frac)
                g.box((vein_base.x, vein_base.y, vein_base.z),
                      (0.4, 0.4, 2.0), m["mithril"], r.yaw)
            # Glowing crystal cluster at pillar base
            crystal_base = r.at(side * (offset - 2.0), 0.2)
            for _ in range(3):
                offset_v = Vector((RNG.uniform(-0.4, 0.4), RNG.uniform(-0.4, 0.4), 0))
                cb = crystal_base + offset_v
                ct = cb + UP * RNG.uniform(0.8, 1.5)
                g.beam(cb, ct, RNG.uniform(0.15, 0.25), m["crystal"])
    # Extra torches between pillars for more light
    for t in (9.5, 10.0, 10.5, 11.0, 11.5, 12.0, 12.5):
        r = row(t)
        for side in (-1, 1):
            pos = r.at(side * (r.width + 1.5), 4.0)
            g.beam(r.at(side * (r.width + 0.5), 4.0), pos, 0.12, m["beam"])
            g.cylinder(pos, 0.1, 0.5, m["wood"], 6)
            flame_bot = pos + UP * 0.25
            flame_top = pos + UP * 0.9
            fw = r.forward * 0.22
            g.face([flame_bot - fw, flame_bot + fw, flame_top + fw * 0.3, flame_top - fw * 0.3], m["fire"])
    g.build("Twenty-first Hall pillars")


# ---------------------------------------------------------------------------
# Bridge of Khazad-dûm — narrow span over a bottomless chasm
# ---------------------------------------------------------------------------

def build_bridge(rows, m):
    """The Bridge of Khazad-dûm: narrow stone span with arch supports below."""
    bridge = Geometry()
    chasm = Geometry()
    supports = Geometry()

    bridge_rows = [r for r in rows if 16.5 < r.t < 19.8]
    if not bridge_rows:
        return

    for a, b in zip(bridge_rows, bridge_rows[1:]):
        t = (a.t + b.t) / 2
        # Bridge deck (already built by build_road, add side parapets)
        for side in (-1, 1):
            # Low parapet wall
            p0 = a.at(side * (a.width + 0.1), 0.0)
            p1 = b.at(side * (b.width + 0.1), 0.0)
            p2 = b.at(side * (b.width + 0.1), 0.8)
            p3 = a.at(side * (a.width + 0.1), 0.8)
            if side == 1:
                bridge.face([p0, p1, p2, p3], m["carved_light"])
            else:
                bridge.face([p3, p2, p1, p0], m["carved_light"])
            # Parapet cap
            c0 = a.at(side * (a.width + 0.25), 0.8)
            c1 = b.at(side * (b.width + 0.25), 0.8)
            c2 = b.at(side * (b.width - 0.05), 0.8)
            c3 = a.at(side * (a.width - 0.05), 0.8)
            bridge.face([c0, c1, c2, c3], m["carved"])

        # Arch support below (every other segment)
        if int(t * 2) % 2 == 0:
            mid = (a.p + b.p) / 2
            # Arch pier going down into the chasm
            for side in (-1, 1):
                top = mid + a.left * side * a.width * 0.7
                bottom = top - UP * 25.0
                supports.beam(top, bottom, 1.5, m["basalt_dark"])
            # Cross arch
            left_top = mid + a.left * a.width * 0.7
            right_top = mid - a.left * a.width * 0.7
            arch_mid = mid - UP * 8.0
            supports.beam(left_top, arch_mid, 1.0, m["basalt"])
            supports.beam(arch_mid, right_top, 1.0, m["basalt"])

    # Chasm floor (far below, dark abyss)
    for a, b in zip(bridge_rows, bridge_rows[1:]):
        for side in (-1, 1):
            # Chasm walls going down from bridge level
            top_a = a.at(side * (a.width + 8.0), -0.5)
            top_b = b.at(side * (b.width + 8.0), -0.5)
            bot_a = top_a - UP * 40.0
            bot_b = top_b - UP * 40.0
            if side == 1:
                chasm.face([top_a, top_b, bot_b, bot_a], m["abyss"])
                chasm.face([bot_a, bot_b, top_b, top_a], m["abyss"])
            else:
                chasm.face([bot_a, bot_b, top_b, top_a], m["abyss"])
                chasm.face([top_a, top_b, bot_b, bot_a], m["abyss"])

            # Tall canyon walls rising above bridge level to block sky and
            # prevent seeing other track sections floating in the distance
            up_a = top_a + UP * 50.0
            up_b = top_b + UP * 50.0
            # Slight outward angle for a canyon feel
            up_a += a.left * side * 5.0
            up_b += b.left * side * 5.0
            if side == 1:
                chasm.face([top_a, top_b, up_b, up_a], m["basalt_dark"])
                chasm.face([up_a, up_b, top_b, top_a], m["basalt_dark"])
            else:
                chasm.face([up_a, up_b, top_b, top_a], m["basalt_dark"])
                chasm.face([top_a, top_b, up_b, up_a], m["basalt_dark"])

    # Abyss floor
    if bridge_rows:
        r = bridge_rows[len(bridge_rows) // 2]
        floor_z = r.p.z - 40.0
        corners = [
            r.at(-30, 0) - UP * 40.0,
            r.at(30, 0) - UP * 40.0,
            r.at(30, 0, 80) - UP * 40.0,
            r.at(-30, 0, 80) - UP * 40.0,
        ]
        chasm.face(corners, m["abyss"])

    bridge.build("Bridge of Khazad-dûm")
    supports.build("Bridge arch supports")
    chasm.build("The Chasm")


# ---------------------------------------------------------------------------
# Hall of Fire — lava channels and falls
# ---------------------------------------------------------------------------

def build_lava(rows, m):
    """Lava channels alongside the Hall of Fire and lava falls in the galleries."""
    lava = Geometry()
    falls = Geometry()

    # Hall of Fire: lava channels on both sides (t=13 to t=16.5)
    fire_rows = [r for r in rows if 13.0 < r.t < 16.8]
    for a, b in zip(fire_rows, fire_rows[1:]):
        for side in (-1, 1):
            # Lava channel beyond the road edge
            inner_a = a.at(side * (a.width + 0.5), -0.3)
            inner_b = b.at(side * (b.width + 0.5), -0.3)
            outer_a = a.at(side * (a.width + 4.0), -0.5)
            outer_b = b.at(side * (b.width + 4.0), -0.5)
            if side == 1:
                lava.face([inner_a, inner_b, outer_b, outer_a], m["lava"])
            else:
                lava.face([outer_a, outer_b, inner_b, inner_a], m["lava"])
            # Channel retaining wall
            wall_top_a = a.at(side * (a.width + 0.3), 0.3)
            wall_top_b = b.at(side * (b.width + 0.3), 0.3)
            if side == 1:
                lava.face([wall_top_a, wall_top_b, inner_b, inner_a], m["basalt_dark"])
            else:
                lava.face([inner_a, inner_b, wall_top_b, wall_top_a], m["basalt_dark"])

    # Lava Falls section: vertical lava falls (t=24 to t=26.5)
    falls_rows = [r for r in rows if 23.5 < r.t < 27.0]
    for i, r in enumerate(falls_rows):
        if i % 3 != 0:
            continue
        for side in (-1, 1):
            # Vertical lava fall from ceiling to floor
            top = r.at(side * (r.width + 3.0), 8.0)
            bottom = r.at(side * (r.width + 3.0), -0.5)
            width_vec = r.forward * 1.5
            quad = [top - width_vec, top + width_vec, bottom + width_vec, bottom - width_vec]
            if side == 1:
                falls.face(quad, m["lava"])
            else:
                falls.face(quad[::-1], m["lava"])
            # Lava pool at the base
            pool_center = r.at(side * (r.width + 3.0), -0.4)
            falls.cylinder(pool_center, 2.0, 0.2, m["lava"], 8)

    lava.build("Lava channels")
    falls.build("Lava falls")


# ---------------------------------------------------------------------------
# Torch sconces along the walls
# ---------------------------------------------------------------------------

def build_torches(rows, m):
    """Wall-mounted torch sconces with flame planes throughout the underground."""
    g = Geometry()
    # Place torches at regular intervals along UNDERGROUND sections only.
    # Surface sections (t < 4.5 or t > 37.5) have no walls to mount torches on.
    for t in [5.0, 6.0, 7.0, 8.0, 9.5, 10.5, 11.5, 12.5,
              13.5, 14.5, 15.5, 20.5, 21.5, 22.5, 23.5,
              24.5, 25.5, 26.5, 27.5, 28.5, 29.5, 30.5, 31.5, 32.5,
              33.5, 34.5, 35.5, 36.5]:
        r = row(t)
        for side in (-1, 1):
            # Skip bridge (no walls for torches)
            if 16.8 < t < 19.5:
                continue
            pos = r.at(side * (r.width + 0.8), 3.0)
            # Bracket
            g.beam(r.at(side * (r.width + 0.1), 3.0), pos, 0.15, m["beam"])
            # Torch body
            g.cylinder(pos, 0.12, 0.6, m["wood"], 6)
            # Flame (emissive plane, always facing forward)
            flame_bottom = pos + UP * 0.3
            flame_top = pos + UP * 1.0
            fw = r.forward * 0.25
            fl = r.left * 0.15
            g.face([flame_bottom - fw, flame_bottom + fw, flame_top + fw * 0.3, flame_top - fw * 0.3], m["fire"])
            g.face([flame_bottom + fl, flame_bottom - fl, flame_top - fl * 0.3, flame_top + fl * 0.3], m["fire"])
    g.build("Torch sconces")


def build_glow_strips(rows, m):
    """Emissive crystal strips along tunnel walls to provide ambient lighting.

    These thin glowing strips run along the base of the cavern walls in dark
    sections, providing both visual interest and illumination (in STK's
    renderer, emissive materials contribute to scene lighting).
    """
    g = Geometry()
    # Sections that need extra lighting (dark areas without lava)
    dark_sections = [
        (4.5, 9.0),    # Descent and Grand Stair
        (9.0, 13.0),   # Twenty-first Hall (supplement pillars)
        (13.0, 16.5),  # Hall of Fire (supplement lava)
        (19.5, 24.0),  # Lower Galleries
        (24.0, 27.0),  # Lava Falls (supplement lava falls)
        (27.0, 30.0),  # Balin's Tomb
        (30.0, 33.0),  # Deeping Wall
        (33.0, 37.5),  # East Ascent
    ]

    for t_start, t_end in dark_sections:
        t = t_start
        while t < t_end:
            r = row(t)
            for side in (-1, 1):
                if 16.8 < t < 19.5:
                    continue  # skip bridge
                # Glowing strip at wall base
                p0 = r.at(side * (r.width + 0.5), 0.3)
                p1 = r.at(side * (r.width + 0.5), 0.8)
                # Extend along track direction
                r_next = row(t + 0.3)
                p2 = r_next.at(side * (r_next.width + 0.5), 0.8)
                p3 = r_next.at(side * (r_next.width + 0.5), 0.3)
                if side == 1:
                    g.face([p0, p3, p2, p1], m["crystal"])
                else:
                    g.face([p1, p2, p3, p0], m["crystal"])
            t += 0.6

    # Additional glow crystals scattered on walls in the darkest sections
    for t in [5.5, 7.5, 14.0, 15.0, 21.0, 22.0, 23.0, 28.0, 29.0, 34.0, 35.0, 36.0]:
        r = row(t)
        for side in (-1, 1):
            if 16.8 < t < 19.5:
                continue
            base = r.at(side * (r.width + 1.2), RNG.uniform(1.0, 3.0))
            for _ in range(RNG.randint(3, 5)):
                off = Vector((RNG.uniform(-0.4, 0.4), RNG.uniform(-0.4, 0.4), 0))
                sb = base + off
                st = sb + UP * RNG.uniform(0.6, 1.5)
                st += Vector((RNG.uniform(-0.3, 0.3), RNG.uniform(-0.3, 0.3), 0))
                g.beam(sb, st, RNG.uniform(0.15, 0.3), m["crystal"])

    g.build("Glow strips and crystals")


# ---------------------------------------------------------------------------
# Dwarven gates — West-gate and East-gate monuments
# ---------------------------------------------------------------------------

def build_gate(g, r, m, name, monumental=True):
    """A monumental dwarven gate spanning the road."""
    half = r.width + 0.5
    pillar_w = 3.0 if monumental else 1.5
    top = 12.0 if monumental else 6.0

    for side in (-1, 1):
        y = side * (half + pillar_w * 0.55)
        # Main pillar
        g.box(r.at(y, top * 0.5), (4.0 if monumental else 2.5, pillar_w, top), m["carved"], r.yaw, bevel=0.15)
        # Pillar base
        g.box(r.at(y, 0.5), (5.0 if monumental else 3.0, pillar_w + 0.8, 1.0), m["carved_light"], r.yaw, bevel=0.1)
        # Pillar capital
        g.box(r.at(y, top - 0.3), (5.0 if monumental else 3.0, pillar_w + 0.8, 0.6), m["gold"], r.yaw, bevel=0.1)
        # Decorative bands
        for h in (top * 0.25, top * 0.5, top * 0.75):
            g.box(r.at(y, h), (4.3 if monumental else 2.8, pillar_w + 0.3, 0.2), m["gold"], r.yaw)

    # Lintel spanning the road
    g.box(r.at(0, top - 0.5), (3.0 if monumental else 2.0, 2 * half + pillar_w * 0.4, 1.5 if monumental else 0.8),
          m["carved"], r.yaw, bevel=0.1)
    # Gold trim on lintel
    g.box(r.at(0, top + 0.3), (3.2 if monumental else 2.2, 2 * half + pillar_w * 0.4, 0.2), m["gold"], r.yaw)
    # Keystone
    g.box(r.at(0, top - 0.5, 0), (3.5 if monumental else 2.5, 1.0, 1.8 if monumental else 1.0), m["carved_light"], r.yaw, bevel=0.1)

    # Torch brackets on the gate pillars
    for side in (-1, 1):
        y = side * (half + pillar_w * 0.55)
        for h in (top * 0.3, top * 0.7):
            pos = r.at(y, h, 2.0 if monumental else 1.5)
            g.beam(r.at(y, h, 0), pos, 0.12, m["beam"])
            g.cylinder(pos, 0.1, 0.5, m["wood"], 6)
            flame_bot = pos + UP * 0.25
            flame_top = pos + UP * 0.8
            fw = r.forward * 0.2
            g.face([flame_bot - fw, flame_bot + fw, flame_top + fw * 0.3, flame_top - fw * 0.3], m["fire"])


def build_gates(rows, m):
    """West-gate (start) and East-gate (descent) monuments."""
    g = Geometry()
    # West-gate at the start/finish line
    build_gate(g, row(0.3), m, "West-gate", monumental=True)
    # East-gate at the descent entrance
    build_gate(g, row(3.8), m, "East-gate", monumental=True)
    # Deeping Wall gate
    build_gate(g, row(30.2), m, "Deeping Wall", monumental=True)
    g.build("Dwarven gates")


# ---------------------------------------------------------------------------
# Balin's Tomb — circular chamber with central monument
# ---------------------------------------------------------------------------

def build_balins_tomb(rows, m):
    """Circular tomb chamber with a central stone monument."""
    g = Geometry()
    r = row(28.0)
    center = r.p

    # Central tomb monument (stone sarcophagus) — kept clear of driveline
    # Place it OFF the racing line so karts don't collide with it
    offset = r.left * (r.width + 3.0)
    monument_center = center + offset
    g.box((monument_center.x, monument_center.y, center.z + 1.0),
          (3.0, 5.0, 2.0), m["carved_light"], r.yaw, bevel=0.1)
    g.box((monument_center.x, monument_center.y, center.z + 2.2),
          (3.4, 5.4, 0.4), m["carved"], r.yaw, bevel=0.05)
    # Carved pillars flanking the monument
    for dx, dy in ((-2.5, -3.5), (2.5, -3.5), (-2.5, 3.5), (2.5, 3.5)):
        px = monument_center.x + dx * cos(r.yaw) - dy * sin(r.yaw)
        py = monument_center.y + dx * sin(r.yaw) + dy * cos(r.yaw)
        g.cylinder((px, py, center.z + 1.5), 0.3, 3.0, m["carved"], 8)
        g.cylinder((px, py, center.z + 3.2), 0.4, 0.3, m["carved_light"], 8)

    # Blue crystal lights on the opposite side
    offset2 = r.left * (-r.width - 3.0)
    crystal_center = center + offset2
    for i in range(4):
        angle = 2 * pi * i / 4
        px = crystal_center.x + cos(angle) * 3.0
        py = crystal_center.y + sin(angle) * 3.0
        g.cylinder((px, py, center.z + 0.5), 0.3, 1.0, m["crystal"], 6)
        g.cylinder((px, py, center.z + 1.3), 0.2, 0.6, m["crystal"], 6)

    g.build("Balin's Tomb")


# ---------------------------------------------------------------------------
# Mine props — rails, carts, support beams, crystals
# ---------------------------------------------------------------------------

def build_mine_props(rows, m):
    """Mine cart rails, support beams, and crystal formations."""
    g = Geometry()

    # Support beams in the Lower Galleries (t=20 to t=24)
    for t in (20.5, 21.5, 22.5, 23.5):
        r = row(t)
        for side in (-1, 1):
            base = r.at(side * (r.width + 1.0), 0)
            top = r.at(side * (r.width + 1.0), 6.0)
            g.beam(base, top, 0.4, m["wood"])
        # Cross beam
        left_top = r.at(r.width + 1.0, 6.0)
        right_top = r.at(-r.width - 1.0, 6.0)
        g.beam(left_top, right_top, 0.35, m["wood"])

    # Mine cart rails embedded in the road (Lower Galleries)
    for t in (20.0, 21.0, 22.0, 23.0):
        r = row(t)
        for side in (-1, 1):
            rail_offset = side * r.width * 0.4
            p0 = r.at(rail_offset, 0.05, -2.0)
            p1 = r.at(rail_offset, 0.05, 2.0)
            g.beam(p0, p1, 0.12, m["gold"])

    # Crystal formations in the Lower Galleries and near Balin's Tomb
    for t in (20.8, 21.8, 22.8, 23.8, 27.5, 28.5, 29.5):
        r = row(t)
        for side in (-1, 1):
            if RNG.random() < 0.4:
                continue
            base = r.at(side * (r.width + RNG.uniform(1.5, 3.0)), 0)
            h = RNG.uniform(0.8, 2.5)
            # Cluster of crystal spikes
            for _ in range(RNG.randint(2, 4)):
                offset = Vector((RNG.uniform(-0.5, 0.5), RNG.uniform(-0.5, 0.5), 0))
                spike_base = base + offset
                spike_top = spike_base + UP * h * RNG.uniform(0.6, 1.0)
                spike_top += Vector((RNG.uniform(-0.3, 0.3), RNG.uniform(-0.3, 0.3), 0))
                g.beam(spike_base, spike_top, RNG.uniform(0.15, 0.3), m["crystal"])

    # Mithril vein deposits in the Twenty-first Hall walls
    for t in (9.5, 10.5, 11.5, 12.5):
        r = row(t)
        for side in (-1, 1):
            base = r.at(side * (r.width + 2.0), RNG.uniform(1.0, 4.0))
            # Irregular mithril vein
            points = [base]
            for _ in range(4):
                points.append(points[-1] + Vector((
                    RNG.uniform(-0.8, 0.8),
                    RNG.uniform(-0.8, 0.8),
                    RNG.uniform(-0.5, 0.8),
                )))
            for i in range(len(points) - 1):
                g.beam(points[i], points[i + 1], RNG.uniform(0.1, 0.25), m["mithril"])

    g.build("Mine props and crystals")


# ---------------------------------------------------------------------------
# Item boxes and boost pads
# ---------------------------------------------------------------------------

def build_items(rows, m):
    """Place item boxes and nitro pads along the track."""
    # Item box rows
    for t, fractions in (
        (2.0, (-0.5, 0.0, 0.5)),       # Start straight
        (7.0, (-0.6, 0.0, 0.6)),       # Grand Stair
        (10.5, (-0.5, 0.0, 0.5)),      # Twenty-first Hall
        (14.5, (-0.4, 0.4)),           # Hall of Fire
        (21.5, (-0.5, 0.0, 0.5)),      # Lower Galleries
        (25.0, (-0.4, 0.4)),           # Lava Falls
        (28.0, (-0.5, 0.0, 0.5)),      # Balin's Tomb
        (35.0, (-0.5, 0.0, 0.5)),      # East ascent
    ):
        r = row(t)
        for f in fractions:
            obj = link(f"Item {t} {f}", kind="item")
            obj.location = r.at(r.width * f, 0.32)

    # Nitro pads
    for t, f in (
        (8.0, 0.0),        # Grand Stair bottom boost
        (19.5, 0.0),       # After bridge reward
        (31.0, 0.0),       # Deeping Wall ascent
        (36.5, 0.0),       # Final straight boost
    ):
        r = row(t)
        obj = link(f"Nitro {t}", kind="nitro-small")
        obj.location = r.at(r.width * f, 0.42)


# ---------------------------------------------------------------------------
# Surface terrain — the world outside the mines at start/finish
# ---------------------------------------------------------------------------

def build_surface_terrain(rows, m):
    """Build simple surface terrain around the start/finish straight.

    Kept minimal to avoid STK crashes — just a ground plane with some
    scattered rocks and trees near the start area.
    """
    g = Geometry()

    def ground_height(x, y):
        return 40.0 + 2.0 * sin(x * .017 + y * .011) + 1.5 * cos(y * .035)

    # Simple ground plane around the start/finish area
    xs = range(-150, 250, 10)
    ys = range(-60, 60, 10)

    road_rows = [r for r in rows if r.t < 4.0 or r.t > 38.0]
    route_grid = np.array([(r.p.x, r.p.y) for r in road_rows]) if road_rows else np.array([[0, 0]])

    def ground(x, y):
        z = ground_height(x, y)
        if len(route_grid) > 0:
            distances = ((route_grid - (x, y)) ** 2).sum(axis=1)
            i = int(distances.argmin())
            r = road_rows[i]
            d = distances[i] ** .5
            if d < r.width + 15:
                level = r.p.z - 0.5 + max(0, d - r.width) * .08
                z = blend(min(z, level), z, fade(r.width + 3, r.width + 15, d))
        return (x, y, z)

    grid = [[ground(x, y) for x in xs] for y in ys]
    for j in range(len(ys) - 1):
        for i in range(len(xs) - 1):
            corners = [grid[j][i], grid[j][i + 1], grid[j + 1][i + 1], grid[j + 1][i]]
            g.face(corners, m["basalt"])

    # A few rocks and trees near the start
    for _ in range(15):
        x = RNG.uniform(-140, 240)
        y = RNG.uniform(-50, 50)
        if abs(y) < 12:
            continue
        z = ground_height(x, y)
        if RNG.random() < 0.5:
            # Rock
            size = RNG.uniform(1.0, 2.5)
            g.cylinder((x, y, z + size * 0.3), size, size * 0.6, m["basalt"], 6)
        else:
            # Tree
            h = RNG.uniform(3, 6)
            g.cylinder((x, y, z + h * 0.25), 0.15, h * 0.5, m["wood"], 6)
            for frac in (0.4, 0.6, 0.8):
                ring_z = z + h * frac
                radius = h * 0.2
                seg = 6
                ring = [Vector((x + cos(2 * pi * k / seg) * radius,
                                y + sin(2 * pi * k / seg) * radius,
                                ring_z)) for k in range(seg)]
                apex = Vector((x, y, ring_z + h * 0.2))
                for k in range(seg):
                    g.face([ring[k], ring[(k + 1) % seg], apex], m["basalt_dark"])

    g.build("Surface terrain")


# ---------------------------------------------------------------------------
# Scene settings
# ---------------------------------------------------------------------------

def scene_settings():
    scene = bpy.context.scene
    for key, value in {
        "is_stk_track": "true", "name": "Mines of Moria - Khazad-dûm",
        "code": CODE, "track_version": 7, "groups": "addons", "designer": "hna and Mistral Vibe",
        "music": "kart_grand_prix.music", "screenshot": "screenshot.jpg", "sky_type": "box",
        "camera_far": "500", "smooth_normals": "false", "default_num_laps": 3,
        "shadows": "true", "duringday": "day", "reverse": "false", "precalculate_tangents": "true",
        "start_karts_per_row": "3", "start_forwards_distance": "2.15", "start_sidewards_distance": "2.2",
        "start_upwards_distance": "0.2",
    }.items():
        scene[key] = value
    # Skybox — use lightblue (known to work) for now
    for i, side in enumerate(("north", "top", "bottom", "east", "west", "south"), 1):
        scene[f"sky_texture{i}"] = f"generic_lightblue_skybox_{side}.png"

    # Brighter ambient sun for underground visibility
    data = bpy.data.lights.new(PREFIX + "Ambient", "SUN")
    data.energy = 1.5
    data.angle = radians(30)
    data.color = (0.7, 0.65, 0.6)
    sun = link("Ambient", data, "SUN")
    sun.location = (0, 0, 200)
    sun.rotation_euler = (radians(30), 0, 0)
    sun["ambient"] = "90 80 95"
    sun["diffuse"] = "140 125 115"
    sun["specular"] = "100 90 85"

    world = bpy.data.worlds.new(PREFIX + "Underground ambient")
    scene.world = world
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    bg = nodes.get("Background")
    bg.inputs["Color"].default_value = (0.03, 0.04, 0.08, 1)
    bg.inputs["Strength"].default_value = 0.8
    scene.render.fps = 25


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def render_camera(name, position, target, lens=24.0):
    data = bpy.data.cameras.new(PREFIX + name)
    data.lens = lens
    data.clip_end = 2500.0
    cam = link(name, data, "IGNORE")
    cam.location = Vector(position)
    cam.rotation_euler = (Vector(target) - cam.location).to_track_quat("-Z", "Y").to_euler()
    return cam


def render_previews(stage, rows):
    """Render track preview screenshots."""
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 8
    scene.cycles.use_denoising = True
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 10
    scene.render.resolution_x = 960
    scene.render.resolution_y = 540
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "JPEG"
    scene.render.image_settings.quality = 90

    # Main screenshot: view along the start straight towards the West-gate
    r = row(1.0)
    cam = render_camera("TrackPreview",
                        r.at(0, 8.0, -30),
                        row(3.5).at(0, 4.0),
                        lens=28.0)
    scene.camera = cam
    scene.render.filepath = str(stage / "screenshot.jpg")
    bpy.ops.render.render(write_still=True)

    # Twenty-first Hall preview
    hall = row(10.5)
    hall_cam = render_camera("HallPreview",
                             hall.at(-4.0, 5.0, -15),
                             row(12.0).at(2.0, 3.0),
                             lens=24.0)
    scene.camera = hall_cam
    scene.render.filepath = str(ROOT / "preview_hall.jpg")
    bpy.ops.render.render(write_still=True)

    # Bridge preview
    bridge = row(17.5)
    bridge_cam = render_camera("BridgePreview",
                               bridge.at(0, 4.0, -12),
                               row(19.0).at(0, 2.0),
                               lens=22.0)
    scene.camera = bridge_cam
    scene.render.filepath = str(ROOT / "preview_bridge.jpg")
    bpy.ops.render.render(write_still=True)

    # Lava Falls preview
    lava = row(24.5)
    lava_cam = render_camera("LavaPreview",
                             lava.at(-3.0, 4.0, -10),
                             row(26.0).at(2.0, 2.0),
                             lens=24.0)
    scene.camera = lava_cam
    scene.render.filepath = str(ROOT / "preview_lava.jpg")
    bpy.ops.render.render(write_still=True)

    scene.camera = cam


def tools_module(name):
    path = str(TOOLS)
    if path not in sys.path:
        sys.path.insert(0, path)
    return __import__(name)


def export_track(stage):
    addon_utils.enable("io_antarctica_scene", default_set=True)
    addon_utils.enable("io_scene_spm", default_set=True)
    bpy.context.preferences.addons["io_antarctica_scene"].preferences.stk_assets_path = str(ASSETS)
    result = bpy.ops.screen.stk_track_export(filepath=str(stage / CODE))
    assert result == {"FINISHED"}, result
    required = ("track.xml", "scene.xml", "quads.xml", "graph.xml", "materials.xml", f"{CODE}_track.spm")
    for name in required:
        assert (stage / name).stat().st_size > 0, name

    ring = tools_module("stkexport").check_chain(str(stage / "scene.xml"), ahead=CHAIN_AHEAD)
    print(f"[checks] chain thickened: {len(ring)} groups, each gate arms next {CHAIN_AHEAD}")
    checkqa = tools_module("checkqa")
    rc = checkqa.main(
        ["checkqa", str(stage)],
        verge=GATE_VERGE,
        offsets=6.0,
        apex_top=6.0,
        shortcut_offsets=6.0,
        excursions=(8.0, 12.0),
    )
    if rc != 0:
        raise RuntimeError("checkqa failed — refusing to accept export")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    RNG.seed(3019)
    scene = bpy.context.scene
    if scene.world and scene.world.name.startswith(PREFIX):
        scene.world = None
    for obj in list(bpy.data.objects):
        if obj.get("moria_generated") or (obj.name in ("Cube", "Camera", "Light") and bpy.data.filepath == ""):
            bpy.data.objects.remove(obj, do_unlink=True)
    for col in (bpy.data.meshes, bpy.data.curves, bpy.data.lights, bpy.data.cameras,
                bpy.data.materials, bpy.data.worlds, bpy.data.actions):
        for block in list(col):
            if block.name.startswith(PREFIX) and not block.users:
                col.remove(block)
    for img in list(bpy.data.images):
        if img.name.startswith("moria_") and not img.users:
            bpy.data.images.remove(img)

    lines, length = sample(4.0)
    print(f"[track] centerline length: {length:.1f} m ({len(lines) - 1} driveline rows)")
    checks_and_driveline(lines)

    rows, _ = sample(2.0)
    with tempfile.TemporaryDirectory(prefix="moria-build-", dir=ROOT) as temporary:
        stage = Path(temporary)
        m = materials(stage)

        build_road(rows, m)
        build_branch_tunnels(m)
        build_cavern(rows, m)
        build_twenty_first_hall(rows, m)
        build_bridge(rows, m)
        build_lava(rows, m)
        build_torches(rows, m)
        build_glow_strips(rows, m)
        build_gates(rows, m)
        build_balins_tomb(rows, m)
        build_mine_props(rows, m)
        build_surface_terrain(rows, m)
        build_items(rows, m)
        scene_settings()

        bpy.context.view_layer.update()
        faces = sum(len(o.data.polygons) for o in scene.objects if o.type == "MESH")
        print(f"[scene] {len(scene.objects)} objects, {faces:,} faces")

        export_track(stage)
        render_previews(stage, rows)
        # Copy export to persistent directory
        destination = ROOT / "export"
        destination.mkdir(exist_ok=True)
        for file in stage.iterdir():
            if file.is_file():
                shutil.copy2(file, destination / file.name)

        bpy.context.preferences.filepaths.save_version = 0
        bpy.ops.wm.save_as_mainfile(filepath=str(ROOT / f"{CODE}.blend"), compress=True)
        print(f"[done] exported to {destination}")


if __name__ == "__main__":
    main()
