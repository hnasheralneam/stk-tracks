"""Build and export Minas Tirith — The White City in Blender 5.3.

Run headlessly from the repository root:
    blender -b --python-exit-code 1 -P tracks/minas_tirith/build_track.py
"""
from bisect import bisect_left
from dataclasses import dataclass
from math import atan2, cos, pi, radians, sin, sqrt
from pathlib import Path
import random
import shutil
import struct
import sys
import zlib

import addon_utils
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import numpy as np


ROOT = Path(__file__).resolve().parent
TOOLS = ROOT.parent.parent / "tools"
CODE = "minas_tirith"
PREFIX = "Minas Tirith - "
ASSETS = Path("/usr/share/supertuxkart/data")
RNG = random.Random(3019)  # Year of the War of the Ring
UP = Vector((0, 0, 1))

# Checkline verge & chain thickening (passes tools/checkqa.py).
GATE_VERGE = 4.5
CHAIN_AHEAD = 2


def polar(r, deg, z, hw=6.6):
    a = radians(deg)
    return (round(r * cos(a), 2), round(r * sin(a), 2), float(z), float(hw))


# Control points: (x, y, elevation, road half-width).
# City center (White Tower of Ecthelion) is at (0, 0).
# +X = East (Pelennor Fields), -X = West (Mount Mindolluin), +Y = North, -Y = South.
# Radial spacing between concentric circles is 34 m so every 180-deg barbican
# hairpin has a smooth ~17 m turn radius with zero inner-curb folding.
CONTROLS = (
    # Start / Finish straight & Great Gate (heading due West along y=0)
    (335.0,  0.0, 12.0, 8.2),     # 0: Start/finish line (Pelennor Causeway)
    (288.0,  0.0, 12.0, 7.8),     # 1: Great Gate in the Black Wall
    # Circle 1 — Outer Black Wall & Lower Ward (R=260, SE sweep)
    polar(264, -14, 15.0, 7.0),   # 2
    polar(260, -34, 21.0, 6.8),   # 3
    polar(252, -48, 25.0, 6.5),   # 4: 2nd Gate Barbican entry (SE)
    polar(228, -48, 28.5, 6.5),   # 5: 2nd Gate Barbican exit
    # Circle 2 — Merchants' Tier & Great Prow (R=224, SE -> NE)
    polar(224, -24, 33.0, 6.6),   # 6
    polar(224,   0, 38.0, 6.6),   # 7: 2nd-tier Prow Arch
    polar(224, +24, 43.0, 6.6),   # 8
    polar(216, +42, 47.0, 6.5),   # 9: 3rd Gate Barbican entry (NE)
    polar(192, +42, 50.0, 6.5),   # 10: 3rd Gate Barbican exit
    # Circle 3 — Rath Celerdain / Lampwrights' Street (R=188, NE -> SE)
    polar(188, +20, 54.5, 6.6),   # 11
    polar(188,   0, 59.0, 6.6),   # 12: 3rd-tier Prow Arch
    polar(188, -22, 63.5, 6.6),   # 13
    polar(180, -40, 67.5, 6.5),   # 14: 4th Gate Barbican entry (SE)
    polar(156, -40, 70.5, 6.5),   # 15: 4th Gate Barbican exit
    # Circle 4 — Houses of Healing & Gardens (R=152, SE -> NE)
    polar(152, -18, 75.5, 6.6),   # 16
    polar(152,   0, 80.0, 6.6),   # 17: 4th-tier Prow Arch
    polar(152, +20, 84.5, 6.6),   # 18
    polar(144, +40, 88.5, 6.5),   # 19: 5th Gate Barbican entry (NE)
    polar(120, +40, 91.5, 6.5),   # 20: 5th Gate Barbican exit
    # Circle 5 — Nobles' Quarter & Colonnades (R=118, NE -> SE)
    polar(118, +18, 96.5, 6.5),   # 21
    polar(118,   0, 101.0, 6.5),  # 22: 5th-tier Prow Arch
    polar(118, -20, 105.5, 6.5),  # 23
    polar(110, -42, 109.5, 6.5),  # 24: 6th Gate Barbican entry (SE)
    polar(88,  -42, 113.0, 6.5),  # 25: 6th Gate Barbican exit
    # Circle 6 — Stables & Citadel Guard (R=84, SE -> NE)
    polar(84,  -16, 118.0, 6.5),  # 26
    polar(84,   +8, 123.0, 6.5),  # 27: 6th-tier Prow Arch
    polar(80,  +38, 128.0, 6.5),  # 28: Citadel Gatehouse entry (NE)
    polar(58,  +46, 131.5, 6.8),  # 29: Citadel Gatehouse exit
    # Circle 7 — The Citadel (Court of the Fountain, White Tree, Tower of Ecthelion)
    polar(54,   +8, 134.0, 7.2),  # 30: Citadel Prow Overlook
    polar(54,  -42, 134.5, 7.0),  # 31: Court of the Fountain & White Tree
    polar(54, -108, 134.0, 7.0),  # 32: Great Hall of the Kings
    polar(58, +175, 132.5, 7.0),  # 33: West Tower Terrace
    polar(74, +125, 129.0, 7.0),  # 34: Fen Hollen (The Closed Door)
    # Rath Dinen & Mindolluin North Ridge Descent (outside all 7 circles in 2D)
    polar(128, +104, 121.5, 7.2), # 35: Rath Dinen Tombs (Upper)
    polar(198,  +86, 107.0, 7.4), # 36: Rath Dinen Tombs (Lower)
    polar(272,  +68,  88.0, 7.6), # 37: Mindolluin Cliff Overlook
    polar(346,  +48,  68.0, 7.8), # 38: North Cliff Sweeper
    polar(420,  +28,  51.0, 8.0), # 39: Outer Rammas Descent
    (478.0, 82.0, 42.0, 8.0),     # 40: Causeway Sweeping Turn-in (North)
    (502.0, 26.0, 39.5, 8.0),     # 41: Causeway Hairpin Apex (wide 26 m radius!)
    # Straight Cannon Approach, Flight & Landing (aligned due West along y=0)
    (474.0,  0.0, 39.0, 8.0),     # 42: Straight approach
    (442.0,  0.0, 39.0, 8.0),     # 43: CANNON LAUNCH
    (368.0,  0.0, 12.0, 8.4),     # 44: CANNON LANDING
)

N_CTRL = len(CONTROLS)
LAUNCH = 43
LAND = 44


def blend(a, b, t):
    return a + (b - a) * t


def fade(a, b, x):
    if b == a:
        return 1.0 if x >= b else 0.0
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3.0 - 2.0 * t)


def point(t):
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
    # Subtle banking on the fast Mindolluin cliffside descent sweepers
    bank = 0.0
    if 36.5 < t < 41.2:
        bank = 0.048 * sin(pi * (t - 36.5) / 4.7) ** 2
    return Row(t, p, direction, UP.cross(direction), width, bank)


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


@dataclass(frozen=True)
class Branch:
    name: str
    start: float
    end: float
    width: float
    hidden: bool
    style: str  # "tunnel" | "cloister" | "vault" | "catacomb"
    waypoints: tuple = ()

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
                    left_k, right_k = knots[j - 1], knots[j + 1]
                    return (right_k[1] - left_k[1]) / max(1e-6, (right_k[0] - left_k[0]))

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


# Four lore-faithful shortcuts across the 7 circles and Rath Dinen descent.
BRANCHES = (
    # 1. Pierced Prow Tunnel (Circle 2): cuts straight through the Great Prow of Rock
    # Centered at x=209.5 so it clears both Circle 2 (224) and Circle 3 (188) cleanly!
    Branch(
        "Pierced Prow Tunnel", 5.35, 8.65, 4.6, True, "tunnel",
        waypoints=(
            (6.3, (208.5, -76.0, 34.0)),
            (7.0, (209.5,   0.0, 38.0)),
            (7.7, (208.5, +76.0, 42.0)),
        ),
    ),
    # 2. Healing Garden Cloister (Circle 4 -> Circle 5): cuts inside the 5th Gate hairpin
    Branch(
        "Healing Garden Cloister", 17.8, 20.9, 4.6, True, "cloister",
        waypoints=(
            (19.35, (119.5, 64.0, 91.2)),
        ),
    ),
    # 3. Guard's Buttress Vault (Circle 6 -> Circle 7): cuts inside the Citadel Gatehouse hairpin
    Branch(
        "Guards Buttress Vault", 26.8, 30.2, 4.6, True, "vault",
        waypoints=(
            (28.5, (64.5, 29.5, 130.6)),
        ),
    ),
    # 4. Rath Dinen Catacomb Cut (Descent): cuts inside the big Mindolluin cliff sweeper
    Branch(
        "Rath Dinen Catacomb", 36.7, 40.2, 4.9, True, "catacomb",
        waypoints=(
            (37.9, (236.0, 192.0, 77.5)),
            (39.1, (345.0, 132.0, 56.5)),
        ),
    ),
)


def link(name, data=None, kind="NONE"):
    obj = bpy.data.objects.new(PREFIX + name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj["mt_generated"] = True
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


def checks_and_driveline(rows):
    # Place checklines cleanly along every circle, barbican, Citadel, and descent.
    # Avoid placing a gate directly inside the cannon flight (43..44).
    check_stations = [
        ("gate1_in", 1.5),
        ("c1_south", 3.2),
        ("gate2_barb", 5.0),
        ("c2_prow", 7.0),
        ("gate3_barb", 9.6),
        ("c3_lamp", 12.0),
        ("gate4_barb", 14.5),
        ("c4_heal", 17.0),
        ("gate5_barb", 19.3),
        ("c5_noble", 22.0),
        ("gate6_barb", 24.5),
        ("c6_guard", 26.8),
        ("gate7_cit", 28.8),
        ("c7_fountain", 31.2),
        ("c7_tower", 33.4),
        ("rd_upper", 35.6),
        ("rd_mid", 37.8),
        ("rd_lower", 39.4),
        ("causeway_in", 41.6),
        ("land_pad", 44.35),
    ]
    line_rows = rows[:-1]
    drive = make_ladder("Main driveline", line_rows, "MAIN-DRIVELINE")
    drive["activate"] = check_stations[0][0]

    grade = MainRoadGrade(rows)
    for branch in BRANCHES:
        samples = smooth_branch_rows(branch, 3.9, grade)
        bdrive = make_ladder(branch.name + " driveline", samples, "DRIVELINE")
        if branch.hidden:
            bdrive["invisible"] = "true"
            bdrive["ai_ignore"] = "true"
        base_len = sum((b.p - a.p).length for a, b in zip(
            [row(r.t) for r in samples], [row(r.t) for r in samples[1:]]))
        b_len = sum((b.p - a.p).length for a, b in zip(samples, samples[1:]))
        print(f"[branch] {branch.name}: {b_len:.1f} m vs {base_len:.1f} m on main "
              f"(saves {base_len - b_len:.1f} m)")

    for index, (name, t) in enumerate(check_stations):
        next_group = check_stations[index + 1][0] if index + 1 < len(check_stations) else "lap"
        check_rows = [(name, row(t))]
        for branch in BRANCHES:
            if branch.start < t < branch.end:
                alt = branch.row(t)
                if (alt.p - row(t).p).length > row(t).width * 0.85:
                    check_rows.append((f"{name} via {branch.name}", alt))
        for label, r in check_rows:
            check = edge_mesh(
                label,
                [r.at(s * (r.width + GATE_VERGE + 1.0), 0.06) for s in (1, -1)],
                [(0, 1)],
                "CHECK",
            )
            check["name"] = name
            check["activate"] = next_group

    # Pelennor Causeway Cannon Flight (LAUNCH=43 -> LAND=44)
    start_r = row(LAUNCH)
    end_r = row(LAND)
    trigger = edge_mesh(
        "Pelennor Cannon Launch",
        [start_r.at(s * (start_r.width + 0.5), 0.05) for s in (1, -1)],
        [(0, 1)],
        "cannonstart",
    )
    landing = edge_mesh(
        "Pelennor Cannon Landing",
        [end_r.at(s * (end_r.width + 0.5), 0.12) for s in (1, -1)],
        [(0, 1)],
        "cannonend",
    )
    curve = bpy.data.curves.new(PREFIX + "Pelennor Cannon Flight", "CURVE")
    curve.dimensions = "3D"
    spline = curve.splines.new("BEZIER")
    spline.bezier_points.add(1)
    p0 = point(LAUNCH) + UP * 0.25
    p1 = point(LAND) + UP * 0.25
    dx = p1.x - p0.x  # ~ -74 m due West
    dz = p1.z - p0.z  # ~ -27 m drop
    bp0, bp1 = spline.bezier_points[0], spline.bezier_points[1]
    bp0.co = p0
    bp0.handle_left = p0 - Vector((dx / 3.0, 0.0, 16.0))
    bp0.handle_right = p0 + Vector((dx / 3.0, 0.0, 16.0))
    bp1.co = p1
    bp1.handle_left = p1 - Vector((dx / 3.0, 0.0, dz / 3.0 - 14.0))
    bp1.handle_right = p1 + Vector((dx / 3.0, 0.0, dz / 3.0 - 14.0))
    flight = link("Pelennor Cannon Flight", curve, "IGNORE")
    trigger["cannonend"] = landing.name
    trigger["cannonpath"] = flight.name
    trigger["cannonspeed"] = 44.0


class Geometry:
    """Collect textured faces for one static mesh."""
    def __init__(self):
        self.vertices = []
        self.faces = []
        self.materials = []
        self.uv = []

    def face(self, points, material, uv=None):
        pts = [Vector(p) for p in points]
        start = len(self.vertices)
        self.vertices.extend(pts)
        self.faces.append(tuple(range(start, start + len(pts))))
        self.materials.append(material)
        if uv is None:
            normal = (pts[1] - pts[0]).cross(pts[2] - pts[0])
            axis = max(range(3), key=lambda i: abs(normal[i]))
            a, b = ((1, 2), (0, 2), (0, 1))[axis]
            uv = [(p[a] / 4.0, p[b] / 4.0) for p in pts]
        self.uv.append(uv)

    def prism(self, lower, upper, mat, top=None):
        self.face(list(reversed(lower)), mat)
        self.face(upper, top or mat)
        n = len(lower)
        for i in range(n):
            j = (i + 1) % n
            self.face([lower[i], lower[j], upper[j], upper[i]], mat)

    def box(self, center, size, mat, yaw=0.0, top=None):
        sx, sy, sz = (s * 0.5 for s in size)
        origin = Vector(center)
        x = Vector((cos(yaw), sin(yaw), 0.0))
        y = UP.cross(x)
        base = [origin + x * a + y * b for a, b in ((-sx, -sy), (sx, -sy), (sx, sy), (-sx, sy))]
        self.prism([p - UP * sz for p in base], [p + UP * sz for p in base], mat, top)

    def cylinder(self, center, radius, depth, material, segments=12, axis=UP, cap=None):
        center = Vector(center)
        axis = Vector(axis).normalized()
        x = axis.cross((0, 1, 0))
        if x.length < 0.1:
            x = axis.cross((1, 0, 0))
        x.normalize()
        y = axis.cross(x)
        ring = [center + radius * (x * cos(2 * pi * i / segments) + y * sin(2 * pi * i / segments))
                for i in range(segments)]
        self.prism([p - axis * depth * 0.5 for p in ring],
                   [p + axis * depth * 0.5 for p in ring], material, cap)

    def beam(self, a, b, width, mat):
        a, b = Vector(a), Vector(b)
        diff = b - a
        if diff.length < 1e-4:
            return
        direction = diff.normalized()
        x = direction.cross(UP)
        if x.length < 0.1:
            x = Vector((1, 0, 0))
        else:
            x.normalize()
        y = direction.cross(x)
        hw = width * 0.5
        offsets = [(x * i + y * j) * hw for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        self.prism([a + v for v in offsets], [b + v for v in offsets], mat)

    def banner(self, center, width, height, mat, yaw=0.0):
        """Double-sided Gondor banner with exact 0..1 UV mapping so the White Tree & 7 Stars render crisply."""
        origin = Vector(center)
        x = Vector((cos(yaw), sin(yaw), 0.0))
        hw, hh = width * 0.5, height * 0.5
        p0 = origin - x * hw - UP * hh
        p1 = origin + x * hw - UP * hh
        p2 = origin + x * hw + UP * hh
        p3 = origin - x * hw + UP * hh
        uv_f = [(0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (0.0, 0.0)]
        self.face([p0, p1, p2, p3], mat, uv_f)
        self.face([p1, p0, p3, p2], mat, uv_f)

    def build(self, name, kind="NONE"):
        if not self.faces:
            return None
        data = bpy.data.meshes.new(PREFIX + name)
        data.from_pydata(self.vertices, [], self.faces)
        slots = {mat: idx for idx, mat in enumerate(dict.fromkeys(self.materials))}
        for mat in slots:
            data.materials.append(mat)
        layer = data.uv_layers.new()
        for poly, mat, uv in zip(data.polygons, self.materials, self.uv):
            poly.material_index = slots[mat]
            for loop, coords in zip(poly.loop_indices, uv):
                layer.uv[loop].vector = coords
        data.update()
        return link(name, data, kind)


def radial(p, angle, d, z=0.0):
    return Vector(p) + Vector((d * cos(angle), d * sin(angle), z))


def bell(g, p, r, h, mats, n=12, profile=((1, 0), (0.65, 0.25), (0.28, 0.6), (0.02, 1)), flute=0.0):
    rings = [[radial(p, i * 2 * pi / n, r * x, h * y + (i % 2) * flute * x) for i in range(n)]
             for x, y in profile]
    g.face(rings[0][::-1], mats[0])
    for j, (a, b) in enumerate(zip(rings, rings[1:])):
        for i in range(n):
            g.face([a[i - 1], a[i], b[i], b[i - 1]], mats[j % len(mats)])
    g.face(rings[-1], mats[-1])


# ----------------------------------------------------------------- Materials
def materials(directory):
    """Generate tileable 512 px sRGB color + tangent-space normal maps."""
    size = 512
    y, x = np.mgrid[:size, :size]
    u, v = x / size, y / size
    rng = np.random.default_rng(3019)

    def cloud(grid_size, seed):
        grid = np.random.default_rng(seed).normal(0, 1, (grid_size, grid_size))
        xx, yy = x * grid_size / size, y * grid_size / size
        ix, iy = xx.astype(int), yy.astype(int)
        fx, fy = xx - ix, yy - iy
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        ab = blend(grid[iy, ix], grid[iy, (ix + 1) % grid_size], fx)
        cd = blend(grid[(iy + 1) % grid_size, ix], grid[(iy + 1) % grid_size, (ix + 1) % grid_size], fx)
        return blend(ab, cd, fy)

    noise = rng.normal(0, 1.6, x.shape) + cloud(72, 1) * 2.1
    weather = cloud(5, 12) * 0.52 + cloud(11, 88) * 0.31 + cloud(23, 7) * 0.17
    grit = weather * 11.0 + noise + cloud(42, 28) * 4.0
    wave = cloud(4, 33) * 2.0 + cloud(9, 19) * 3.0

    def png(path, pixels):
        def chunk(tag, value):
            return struct.pack(">I", len(value)) + tag + value + struct.pack(">I", zlib.crc32(tag + value))
        data = b"".join(b"\0" + r.tobytes() for r in pixels)
        path.write_bytes(
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(data))
            + chunk(b"IEND", b"")
        )

    def make(name, rgb, pattern="grain", **props):
        shade = grit.copy()
        relief = grit * 0.18
        tint = np.zeros((size, size, 3))

        if pattern in ("ashlar", "pave", "blackstone"):
            cols, rows_n = (4, 8) if pattern == "ashlar" else (10, 10) if pattern == "pave" else (3, 6)
            ry = v * rows_n + weather * 0.04
            col = u * cols + (np.floor(ry) % 2) * 0.5 + weather * 0.03
            px, py = col % 1.0, ry % 1.0
            dist = np.minimum(np.minimum(px, 1.0 - px), np.minimum(py, 1.0 - py))
            bevel = np.clip((dist - 0.012) / 0.085, 0.0, 1.0)
            mortar = dist < (0.028 if pattern == "ashlar" else 0.045 if pattern == "pave" else 0.014)
            cell = np.sin(np.floor(col) * 7.31 + np.floor(ry) * 19.17)
            if pattern == "blackstone":
                # Smooth dark Numenorean masonry with subtle sheen
                shade = grit * 0.45 + cell * 5.0 + bevel * 7.0 - mortar * 18.0
                relief = bevel * 9.0 + grit * 0.12
            else:
                shade = grit * 0.78 + cell * 11.0 + bevel * 13.0 - mortar * (44.0 if pattern == "pave" else 34.0)
                relief = bevel * 16.0 + grit * 0.24
                if pattern == "ashlar":
                    tint += (np.maximum(0.0, weather - 0.3) * 1.4)[:, :, None] * np.array([5, 3, -4])
        elif pattern == "marble":
            vein = np.sin(2 * pi * (2 * u + 3 * v + 0.45 * cloud(6, 41)))
            vein2 = np.exp(-32 * vein ** 2)
            grid_m = (np.minimum(u * 4 % 1, 1 - u * 4 % 1) < 0.02) | (np.minimum(v * 4 % 1, 1 - v * 4 % 1) < 0.02)
            shade = grit * 0.35 - vein2 * 18.0 - grid_m * 22.0
            relief = grit * 0.08 - grid_m * 6.0
            tint += vein2[:, :, None] * np.array([-8, -5, 4])
        elif pattern == "roof":
            pitch = 10
            course = v * 12 + wave * 0.012
            px = (u * pitch + 0.5 * (np.floor(course) % 2)) % 1.0
            shade = grit * 0.72 - (px < 0.05) * 28.0 - (course % 1 < 0.09) * 30.0 + (course % 1) * 10.0
            shade += np.sin(np.floor(course) * 8.2 + np.floor(u * pitch) * 9.4) * 10.0
            relief = np.clip(px / 0.12, 0, 1) * 7.0 + (course % 1) * 11.0 + grit * 0.15
        elif pattern == "strata":
            beds = np.sin(2 * pi * (3 * v + 0.7 * u + weather * 0.48))
            fissure = np.abs(np.sin(2 * pi * (11 * u + 5 * v) + cloud(8, 73) * 4.0)) < 0.035
            crag = np.sin(2 * pi * (5 * u - 3 * v + 0.32 * cloud(6, 17)))
            shade = grit * 1.25 + beds * 12.0 + crag * 10.0 - fissure * 34.0
            relief = grit * 0.4 + beds * 3.0 + crag * 3.0 - fissure * 5.0
        elif pattern == "soil":
            blades = (np.abs(np.sin(2 * pi * (u * 190 + 0.2 * cloud(28, 9))))
                      * np.abs(np.sin(2 * pi * (v * 180 + 0.2 * cloud(24, 13)))))
            tufts = np.clip(cloud(84, 71) * 0.8 + cloud(40, 33) * 0.4 - 0.6, 0, 1)
            shade = grit * 1.1 + blades * 10.0 + tufts * 14.0
            relief = grit * 0.25 + blades * 2.0 + tufts * 3.0
            tint += weather[:, :, None] * np.array([10, 6, -8])
        elif pattern == "banner":
            # Black Gondorian banner with silver border & stylized white tree + 7 stars
            weave = np.sin(2 * pi * u * 110) * np.sin(2 * pi * v * 110)
            border = (u < 0.08) | (u > 0.92) | (v < 0.05) | (v > 0.95)
            trunk = (np.abs(u - 0.5) < 0.025) & (v > 0.22) & (v < 0.58)
            crown = ((u - 0.5) ** 2 + (v - 0.60) ** 2 < 0.045) & (v > 0.46)
            stars = np.zeros_like(u, dtype=bool)
            for k in range(7):
                ang = pi * (0.15 + 0.70 * k / 6.0)
                sx, sy = 0.5 + 0.28 * cos(ang), 0.62 + 0.22 * sin(ang)
                stars |= ((u - sx) ** 2 + (v - sy) ** 2) < 0.0007
            emblem = border | trunk | crown | stars
            shade = grit * 0.4 + weave * 4.0
            tint += emblem[:, :, None] * np.array([190, 196, 208])
            relief = weave * 1.5 + emblem * 2.5
        elif pattern == "booster":
            chevron = ((v * 4.0 + np.abs(u - 0.5) * 2.4) % 1.0) < 0.34
            border = (u < 0.07) | (u > 0.93)
            shade = grit * 0.4 + chevron * 65.0 + border * 45.0
            tint += chevron[:, :, None] * np.array([65, 110, 130])
            relief = chevron * 4.0
        elif pattern == "flow":
            flow = np.sin(2 * pi * (2 * v + 0.2 * np.sin(2 * pi * (2 * u - v)) + weather * 0.1))
            shade = grit * 0.5 + 28.0 * flow
        elif pattern == "wood":
            planks = (u * 5.0 + 0.01 * cloud(4, 2)) % 1.0
            grain = np.sin(2 * pi * (u * 40 + 0.4 * cloud(6, 24)))
            shade = grit * 0.65 + grain * 4.0 - (planks < 0.04) * 32.0
            relief = np.clip(planks / 0.1, 0, 1) * 6.0 + grain * 0.8

        pixels = np.clip(np.asarray(rgb)[None, None, :] + shade[:, :, None] + tint, 0, 255).astype(np.uint8)
        path = directory / f"mt_{name}.png"
        png(path, pixels)

        mat = bpy.data.materials.new(PREFIX + name)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        node = mat.node_tree.nodes.new("ShaderNodeTexImage")
        node.image = bpy.data.images.load(str(path))
        node.image.pack()
        mat.node_tree.links.new(node.outputs["Color"], bsdf.inputs["Base Color"])

        if pattern in {"ashlar", "pave", "blackstone", "marble", "roof", "strata", "soil", "banner", "wood"}:
            slopes = np.stack((
                (np.roll(relief, 1, 1) - np.roll(relief, -1, 1)) * 0.12,
                (np.roll(relief, -1, 0) - np.roll(relief, 1, 0)) * 0.12,
                np.ones_like(relief),
            ), axis=2)
            slopes /= np.linalg.norm(slopes, axis=2, keepdims=True)
            normal_name = f"mt_{name}_normal.png"
            png(directory / normal_name, np.clip((slopes * 0.5 + 0.5) * 255, 0, 255).astype(np.uint8))
            props["normal_map"] = normal_name
            props.setdefault("shader", "solid")
            detail = mat.node_tree.nodes.new("ShaderNodeTexImage")
            detail.image = bpy.data.images.load(str(directory / normal_name))
            detail.image.colorspace_settings.name = "Non-Color"
            detail.image.pack()
            nmap = mat.node_tree.nodes.new("ShaderNodeNormalMap")
            nmap.inputs["Strength"].default_value = 0.6
            mat.node_tree.links.new(detail.outputs["Color"], nmap.inputs["Color"])
            mat.node_tree.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])

        mat.diffuse_color = tuple((c / 255.0) ** 2.2 for c in rgb) + (1.0,)
        bsdf.inputs["Roughness"].default_value = 0.82
        if props.get("shader") == "unlit":
            mat.node_tree.links.new(node.outputs["Color"], bsdf.inputs["Emission Color"])
            bsdf.inputs["Emission Strength"].default_value = 2.6 if name in ("fire", "lantern") else 0.75
        if name in ("marble", "silver", "gold", "water", "black_wall"):
            bsdf.inputs["Roughness"].default_value = 0.28
            bsdf.inputs["Metallic"].default_value = 0.35 if name in ("silver", "gold") else 0.08
        for key, value in props.items():
            mat[key] = value
        return mat

    return {
        "pave": make("pave", (196, 190, 178), "pave", high_adhesion="true"),
        "pave_alt": make("pave_alt", (174, 166, 152), "pave", high_adhesion="true"),
        "marble": make("marble", (232, 232, 228), "marble", high_adhesion="true"),
        "white_stone": make("white_stone", (224, 222, 214), "ashlar"),
        "warm_stone": make("warm_stone", (204, 196, 180), "ashlar"),
        "trim_stone": make("trim_stone", (238, 236, 230), "ashlar"),
        "black_wall": make("black_wall", (36, 40, 46), "blackstone"),
        "dark_stone": make("dark_stone", (84, 88, 94), "ashlar"),
        "roof_slate": make("roof_slate", (64, 78, 96), "roof"),
        "roof_blue": make("roof_blue", (54, 84, 118), "roof"),
        "roof_terra": make("roof_terra", (156, 86, 58), "roof"),
        "wood": make("wood", (96, 68, 46), "wood"),
        "banner": make("banner", (26, 30, 38), "banner"),
        "gold": make("gold", (212, 174, 74)),
        "silver": make("silver", (206, 214, 224)),
        "rock": make("rock", (112, 118, 126), "strata"),
        "rock_dark": make("rock_dark", (76, 82, 90), "strata"),
        "snow": make("snow", (236, 240, 246), "strata"),
        "grass": make("grass", (112, 134, 72), "soil"),
        "pelennor": make("pelennor", (142, 146, 82), "soil"),
        "cypress": make("cypress", (48, 78, 46), "soil"),
        "leaf": make("leaf", (74, 114, 56), "soil"),
        "blossom": make("blossom", (242, 246, 250), "soil"),
        "water": make("water", (54, 118, 148), "flow", reset="true"),
        "fountain_water": make("fountain_water", (110, 188, 216), "flow", shader="unlit"),
        "window": make("window", (232, 186, 98), shader="unlit"),
        "lantern": make("lantern", (255, 206, 110), shader="unlit"),
        "fire": make("fire", (255, 132, 34), "flow", shader="unlit"),
        "smoke": make("smoke", (196, 198, 204), "flow"),
        "awning_red": make("awning_red", (156, 38, 36), "roof"),
        "awning_blue": make("awning_blue", (34, 68, 128), "roof"),
        "carpet_royal": make("carpet_royal", (34, 58, 118), "marble", high_adhesion="true"),
        "flower_garden": make("flower_garden", (194, 102, 136), "soil"),
        "siege_char": make("siege_char", (44, 40, 38), "strata"),
        "tent_mordor": make("tent_mordor", (54, 46, 48), "wood"),
        "mordor_banner": make("mordor_banner", (132, 26, 22), "banner"),
        "booster": make(
            "booster", (64, 148, 186), "booster",
            zipper="true", zipper_duration=1.6, zipper_max_speed_increase=12.0,
            zipper_fade_out_time=1.0, zipper_speed_gain=5.0, zipper_min_speed=22.0,
        ),
    }


def strip(g, a, b, lower, upper, mat, height=0.0):
    g.face([a.at(lower(a), height), a.at(upper(a), height),
            b.at(upper(b), height), b.at(lower(b), height)][::-1], mat)


class MainRoadGrade:
    def __init__(self, rows):
        self.rows = rows
        self.starts = np.array([(r.p.x, r.p.y) for r in rows[:-1]])
        ends = np.array([(r.p.x, r.p.y) for r in rows[1:]])
        self.directions = ends - self.starts
        self.length_sq = np.maximum(1e-8, (self.directions ** 2).sum(axis=1))

    def at(self, p):
        rel = (p.x, p.y) - self.starts
        frac = np.clip((rel * self.directions).sum(axis=1) / self.length_sq, 0.0, 1.0)
        across = rel - self.directions * frac[:, None]
        dists = (across ** 2).sum(axis=1)
        i = int(dists.argmin())
        a, b = self.rows[i], self.rows[i + 1]
        f = float(frac[i])
        lat = float(across[i, 0] * a.left.x + across[i, 1] * a.left.y)
        w = blend(a.width, b.width, f)
        h = blend(a.p.z, b.p.z, f) + lat * blend(a.crossfall, b.crossfall, f)
        return float(dists[i] ** 0.5) - w, h


def smooth_branch_rows(branch, spacing, grade):
    """Return branch rows with C1-smooth elevation flush at both main-road junctions."""
    brows = branch.rows(spacing)
    d_list = [grade.at(r.p)[0] for r in brows]
    h_list = [grade.at(r.p)[1] for r in brows]
    clear_idx = [i for i, d in enumerate(d_list) if d > 0.5]
    if clear_idx:
        i0, i1 = clear_idx[0], clear_idx[-1]
        z0, z1 = h_list[i0], h_list[i1]
        for i, r in enumerate(brows):
            if i <= i0 or i >= i1:
                r.p.z = h_list[i]
            else:
                u = (i - i0) / max(1, i1 - i0)
                su = u * u * (3.0 - 2.0 * u)
                r.p.z = blend(z0, z1, su)
    return brows


# --------------------------------------------------------------- Road & Shortcuts
def build_road_and_branches(rows, m):
    g = Geometry()
    for a, b in zip(rows, rows[1:]):
        t = 0.5 * (a.t + b.t)
        # No solid deck across the mid-air cannon chasm (43.12..43.88)
        if 43.12 < t < 43.88:
            continue
        is_citadel = 29.3 < t < 34.2
        is_boost = (
            (1.15 < t < 1.38)
            or (5.92 < t < 6.12)
            or (11.6 < t < 11.82)
            or (21.6 < t < 21.82)
            or (22.78 < t < 22.98)
            or (38.4 < t < 38.68)
            or (42.55 < t < 42.92)
        )
        road_mat = m["booster"] if is_boost else m["marble"] if is_citadel else m["pave"]
        strip(g, a, b, lambda r: -r.width, lambda r: r.width, road_mat)
        # Dressed stone curbs & raised retaining apron on both edges
        for s in (-1, 1):
            def edge(r, d, z):
                return r.at(s * (r.width + d), z)

            def panel(d, z, e, h, mat):
                vs = [edge(a, d, z), edge(b, d, z), edge(b, e, h), edge(a, e, h)]
                g.face(vs if s > 0 else vs[::-1], mat)

            panel(0.0, 0.0, 1.3, 0.06, m["trim_stone"] if is_citadel else m["white_stone"])
            panel(1.3, 0.06, 1.8, -36.0, m["black_wall"] if t < 4.6 else m["white_stone"])
    # Solid 1.4 m thick stone abutment end-walls closing the Cannon launch & landing ramps cleanly!
    for t_cap, drop in ((43.12, 42.0), (43.88, 16.0)):
        rc = row(t_cap)
        g.box(rc.at(0.0, -drop * 0.5), (1.4, 2.0 * (rc.width + 1.8), drop), m["white_stone"], rc.yaw)

    # Start/finish marble checker strip at t = 0
    r0 = row(0.0)
    for i in range(20):
        lat = -r0.width + (i + 0.5) * (2.0 * r0.width / 20.0)
        g.box(r0.at(lat, 0.025), (1.3, 2.0 * r0.width / 20.0, 0.03),
              m["marble"] if i % 2 == 0 else m["black_wall"], r0.yaw)
    g.build("Main Roadway")

    # Shortcut decks, retaining walls, and themed roofs/arches
    # Cleanly cut incoming shortcut decks wherever they overlap the main paved road
    # so nothing ever peeks through or z-fights!
    grade = MainRoadGrade(rows)
    for branch in BRANCHES:
        brows = smooth_branch_rows(branch, 1.6, grade)
        deck, walls = Geometry(), Geometry()

        def vtx(r, frac):
            p = r.at(frac * (r.width + 1.4))
            dist, h = grade.at(p)
            if dist < -0.3 and abs(h - p.z) < 2.5:
                p.z = h - 0.12
            return p

        for idx, (a, b) in enumerate(zip(brows, brows[1:])):
            mid = 0.5 * (a.t + b.t)
            sep_mid, h_mid = grade.at((a.p + b.p) * 0.5)
            frac_b = (mid - branch.start) / (branch.end - branch.start)
            is_boost = 0.42 < frac_b < 0.56
            tile = m["booster"] if is_boost else (
                m["marble"] if branch.style == "vault" else m["pave_alt"]
            )
            for i in range(6):
                f0, f1 = i / 3.0 - 1.0, (i + 1) / 3.0 - 1.0
                q0, q1, q2, q3 = vtx(a, f0), vtx(b, f0), vtx(b, f1), vtx(a, f1)
                qc = (q0 + q1 + q2 + q3) * 0.25
                d_c, h_c = grade.at(qc)
                # Cut incoming road quad cleanly if it sits inside the main road surface
                if d_c < -0.25 and abs(h_c - qc.z) < 3.5:
                    continue
                deck.face([q0, q1, q2, q3], tile)
            for side in (-1, 1):
                p, q = vtx(a, side), vtx(b, side)
                d_s, h_s = grade.at((p + q) * 0.5)
                if d_s < 1.2 and abs(h_s - 0.5 * (p.z + q.z)) < 4.5:
                    continue
                skirt = [p, q, q - UP * 34.0, p - UP * 34.0]
                walls.face(skirt if side == 1 else skirt[::-1], m["white_stone"])

                # Solid 1.55 m parapet barrier on shortcuts once safely clear of main road edge
                if d_s > 6.5 or abs(h_s - 0.5 * (p.z + q.z)) >= 5.5:
                    if not (branch.style in ("tunnel", "catacomb") and sep_mid > 9.0):
                        bp_w = a.at(side * (a.width + 1.0), 0.0)
                        bq_w = b.at(side * (b.width + 1.0), 0.0)
                        bface = [bp_w - UP * 0.2, bq_w - UP * 0.2, bq_w + UP * 1.55, bp_w + UP * 1.55]
                        walls.face(bface if side == 1 else bface[::-1], m["white_stone"])
                        walls.face(bface[::-1] if side == 1 else bface, m["white_stone"])
                        walls.beam(bp_w + UP * 1.55, bq_w + UP * 1.55, 0.55, m["trim_stone"])
                if sep_mid > 7.5:
                    if branch.style in ("tunnel", "vault", "catacomb") and idx % 4 == 0:
                        h_top = 8.4 if branch.style == "tunnel" else 7.4
                        pts_arch = [
                            a.at(side * (a.width + 0.9), 0.0),
                            a.at(side * (a.width + 0.9), h_top * 0.62),
                            a.at(side * (a.width * 0.55), h_top * 0.92),
                            a.at(0.0, h_top),
                        ]
                        for u0, u1 in zip(pts_arch, pts_arch[1:]):
                            walls.beam(u0, u1, 0.75,
                                       m["rock_dark"] if branch.style == "tunnel" else m["white_stone"])
                        if side == 1:
                            walls.box(a.at(a.width + 0.35, 3.2), (0.65, 0.65, 0.95), m["lantern"], a.yaw)
                            walls.box(a.at(-(a.width + 0.35), 3.2), (0.65, 0.65, 0.95), m["lantern"], a.yaw)
                    elif branch.style == "cloister" and idx % 4 == 0:
                        walls.cylinder(a.at(side * (a.width + 0.95), 3.0), 0.38, 6.0, m["trim_stone"], 8)
                        if side == 1:
                            walls.beam(a.at(a.width + 0.95, 6.0), a.at(-(a.width + 0.95), 6.0), 0.5, m["trim_stone"])
                            cypress_tree(walls, a.at(a.width + 3.8, -0.2), 11.0, m)

            # Closed double-sided tunnel ceiling for Pierced Prow Tunnel & Catacomb
            if branch.style in ("tunnel", "catacomb") and sep_mid > 9.0:
                h_ceil = 8.6 if branch.style == "tunnel" else 7.9
                cmat = m["rock_dark"] if branch.style == "tunnel" else m["dark_stone"]
                c_pts = [
                    a.at(-(a.width + 1.2), h_ceil),
                    a.at(+(a.width + 1.2), h_ceil),
                    b.at(+(b.width + 1.2), h_ceil),
                    b.at(-(b.width + 1.2), h_ceil),
                ]
                walls.face(c_pts, cmat)
                walls.face(c_pts[::-1], cmat)
                for side in (-1, 1):
                    w_pts = [
                        a.at(side * (a.width + 1.2), 0.0),
                        b.at(side * (b.width + 1.2), 0.0),
                        b.at(side * (b.width + 1.2), h_ceil),
                        a.at(side * (a.width + 1.2), h_ceil),
                    ]
                    walls.face(w_pts, cmat)
                    walls.face(w_pts[::-1], cmat)

        deck.build(branch.name + " road")
        walls.build(branch.name + " structure")


# ----------------------------------------------------------- Architectural Helpers
def cypress_tree(g, base, h, m, planter=False):
    if planter:
        # Grounded stone garden terrace plinth so no cypress ever floats on a wall!
        g.box(base - UP * 8.0, (3.2, 3.2, 16.4), m["warm_stone"], 0.0, top=m["grass"])
    g.beam(base - UP * 1.5, base + UP * h * 0.45, h * 0.07, m["wood"])
    bell(g, base + UP * h * 0.16, h * 0.17, h * 0.86, [m["cypress"], m["leaf"]], 7,
         ((0.25, 0.0), (1.0, 0.25), (0.82, 0.62), (0.35, 0.88), (0.04, 1.0)), h * 0.03)


def brazier(g, base, m, scale=1.0, smoking=False):
    """Iron-and-stone fire brazier cauldron with crisp glowing flame."""
    g.cylinder(base + UP * (0.9 * scale), 0.75 * scale, 1.8 * scale, m["dark_stone"], 8)
    g.cylinder(base + UP * (1.95 * scale), 1.05 * scale, 0.55 * scale, m["black_wall"], 8)
    bell(g, base + UP * (2.15 * scale), 0.78 * scale, 1.55 * scale, [m["fire"], m["lantern"]], 7,
         ((0.85, 0.0), (1.0, 0.35), (0.45, 0.75), (0.05, 1.0)))


def trebuchet(g, base, yaw, m):
    """Gondorian counterweight trebuchet mounted on a grounded stone bastion tower."""
    ca, sa = cos(yaw), sin(yaw)
    fwd = Vector((ca, sa, 0.0))
    lft = Vector((-sa, ca, 0.0))
    # Solid grounded stone bastion plinth extending down into the lower tier (never floats!)
    g.box(base - UP * 14.0, (9.6, 6.4, 28.0), m["white_stone"], yaw, top=m["trim_stone"])
    g.box(base + UP * 0.4, (7.5, 4.4, 0.8), m["wood"], yaw)
    for s in (-1.6, 1.6):
        g.beam(base + lft * s - fwd * 2.8 + UP * 0.5, base + lft * s + UP * 6.8, 0.55, m["wood"])
        g.beam(base + lft * s + fwd * 2.8 + UP * 0.5, base + lft * s + UP * 6.8, 0.55, m["wood"])
    g.beam(base - lft * 1.9 + UP * 6.6, base + lft * 1.9 + UP * 6.6, 0.5, m["dark_stone"])
    g.beam(base - fwd * 3.2 + UP * 4.4, base + fwd * 7.2 + UP * 10.6, 0.48, m["wood"])
    g.box(base - fwd * 3.1 + UP * 3.0, (2.2, 2.2, 2.4), m["dark_stone"], yaw)


def siege_tower(g, base, yaw, m):
    """Looming dark-timber Mordor siege belfry advancing across Pelennor Fields."""
    ca, sa = cos(yaw), sin(yaw)
    fwd = Vector((ca, sa, 0.0))
    g.box(base + UP * 11.5, (11.0, 10.0, 23.0), m["tent_mordor"], yaw, top=m["black_wall"])
    for hz in (4.5, 11.0, 17.5, 22.8):
        g.box(base + UP * hz, (11.6, 10.6, 0.9), m["black_wall"], yaw)
    g.box(base + fwd * 5.8 + UP * 18.0, (1.2, 7.2, 7.5), m["wood"], yaw)
    brazier(g, base + UP * 23.0, m, scale=1.35, smoking=True)
    g.banner(base + fwd * 5.9 + UP * 10.5, 3.4, 7.2, m["mordor_banner"], yaw)


def siege_hazard(g, r, lat, m):
    """Scorched siege boulder impact zone tucked off-center on the road (leaves wide clear lane)."""
    c = r.at(lat, 0.0)
    g.cylinder(c + UP * 0.04, 2.2, 0.08, m["siege_char"], 10)
    bell(g, c + UP * 0.05, 1.15, 1.5, [m["rock_dark"], m["black_wall"]], 7,
         ((1.0, 0.0), (0.92, 0.45), (0.55, 0.85), (0.15, 1.0)), 0.16)
    bell(g, r.at(lat + (0.9 if lat > 0 else -0.9), 0.05, -0.85), 0.62, 0.78, [m["rock"]], 6,
         ((1.0, 0.0), (0.7, 0.6), (0.2, 1.0)))
    bell(g, c + UP * 1.35, 0.55, 1.0, [m["fire"], m["lantern"]], 6,
         ((0.8, 0.0), (1.0, 0.35), (0.15, 1.0)))


def booster_ramp(g, r, lat, m):
    """Optional off-center timber-and-stone booster jump ramp (10.5 m long, 0.95 m high)."""
    hw = 1.75
    p1 = r.at(lat, 0.95, +5.2)
    l0, r0 = r.at(lat - hw, 0.02, -5.2), r.at(lat + hw, 0.02, -5.2)
    l1, r1 = r.at(lat - hw, 0.95, +5.2), r.at(lat + hw, 0.95, +5.2)
    l1b, r1b = r.at(lat - hw, 0.0, +5.2), r.at(lat + hw, 0.0, +5.2)
    g.face([l0, r0, r1, l1], m["booster"])
    g.face([l0, l1, l1b], m["wood"])
    g.face([r0, r1b, r1], m["wood"])
    g.face([l1b, r1b, r1, l1], m["dark_stone"])
    for s in (-1, 1):
        g.box(r.at(lat + s * (hw + 0.18), 1.35, +4.9), (0.35, 0.35, 0.65), m["lantern"], r.yaw)
    return p1 + UP * 1.15


def gondor_house(g, base, w, d, h, yaw, m, roof_mat, plinth=26.0, style=0):
    """6 detailed Gondorian architectural archetypes with real 3D relief:
    0 = Stepped Townhouse (arcade, pilasters, dormers, chimney)
    1 = Octagonal Belfry / Watch-Spire (buttresses, open bell gallery, finial)
    2 = Domed Rotunda / Hall of Lore (colonnaded drum, ribbed dome, cupola)
    3 = Grand Stepped Noble Hall (colonnaded portico, clerestory, wing roofs)
    4 = Cloistered Healing Courtyard (U-shaped arches, garden cypress)
    5 = Fortified Ward Bastion (corner turrets, crenelations, Gondor banner)
    """
    x = Vector((cos(yaw), sin(yaw), 0.0))
    y = UP.cross(x)

    if style == 1:
        # Octagonal Belfry / Watch-Spire with buttresses & open bell gallery
        rad = max(3.6, min(w, d) * 0.42)
        th = h * 1.55
        g.cylinder(base - UP * (plinth * 0.5), rad + 0.6, plinth, m["warm_stone"], 8)
        g.cylinder(base + UP * (th * 0.45), rad, th * 0.9, m["white_stone"], 8, cap=m["trim_stone"])
        # Corner pilasters + open belfry columns at top
        for k in range(4):
            ang = yaw + k * pi * 0.5
            p_b = radial(base, ang, rad + 0.35, 0.0)
            g.beam(p_b, p_b + UP * (th * 0.92), 0.85, m["trim_stone"])
            g.cylinder(radial(base, ang + pi * 0.25, rad * 0.82, th * 0.96), 0.35, th * 0.2, m["marble"], 6)
            g.box(radial(base, ang, rad + 0.06, th * 0.58), (0.3, 1.0, 3.6), m["window"], ang)
        g.cylinder(base + UP * (th * 1.05), rad + 0.65, 1.0, m["trim_stone"], 8)
        bell(g, base + UP * (th * 1.08), rad + 0.3, rad * 2.5, [roof_mat, m["silver"]], 8,
             ((1.0, 0.0), (0.65, 0.45), (0.25, 0.82), (0.02, 1.0)))
        return

    if style == 2:
        # Domed Rotunda / Hall of Lore with pillared ambulatory & cupola
        rad = max(5.0, min(w, d) * 0.52)
        g.cylinder(base - UP * (plinth * 0.5), rad + 1.0, plinth, m["warm_stone"], 12)
        g.cylinder(base + UP * (h * 0.45), rad * 0.82, h * 0.9, m["white_stone"], 12, cap=m["trim_stone"])
        for k in range(8):
            ang = yaw + k * (2 * pi / 8.0)
            g.cylinder(radial(base, ang, rad * 0.95, h * 0.45), 0.42, h * 0.88, m["marble"], 6)
            if k % 2 == 0:
                g.box(radial(base, ang, rad * 0.84, h * 0.52), (0.3, 1.3, 2.8), m["window"], ang)
        g.cylinder(base + UP * (h * 0.92), rad + 0.5, 1.1, m["trim_stone"], 12)
        bell(g, base + UP * (h * 0.96), rad * 0.88, rad * 0.85, [roof_mat, m["silver"]], 12,
             ((1.0, 0.0), (0.92, 0.38), (0.62, 0.76), (0.14, 1.0)))
        bell(g, base + UP * (h * 0.96 + rad * 0.82), rad * 0.22, rad * 0.45, [m["trim_stone"], m["gold"]], 8)
        return

    if style == 3:
        # Grand Stepped Noble Hall with colonnaded portico & raised clerestory
        g.box(base - UP * (plinth * 0.5), (w + 1.0, d + 1.0, plinth), m["warm_stone"], yaw)
        g.box(base + UP * (h * 0.42), (w, d, h * 0.84), m["white_stone"], yaw, top=m["trim_stone"])
        # Raised central clerestory hall
        g.box(base + UP * (h * 0.92), (w * 0.64, d * 0.64, h * 0.44), m["trim_stone"], yaw)
        rh = max(2.6, min(w, d) * 0.36)
        eave = [base + UP * (h * 1.14) + x * (sx * (w * 0.36)) + y * (sy * (d * 0.36))
                for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        ridge = [base + UP * (h * 1.14 + rh) + x * (sx * (w * 0.16)) + y * (sy * (d * 0.05))
                 for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        g.prism(eave, ridge, roof_mat, roof_mat)
        # Front colonnade pillars & glowing tall windows
        for k in range(4):
            off = blend(-w * 0.36, w * 0.36, k / 3.0)
            g.cylinder(base + x * off + y * (d * 0.54) + UP * (h * 0.4), 0.38, h * 0.8, m["marble"], 6)
        for side in (-1, 1):
            g.box(base + y * (side * (d * 0.5 + 0.08)) + UP * (h * 0.48), (w * 0.66, 0.24, 2.4), m["window"], yaw)
            g.box(base + y * (side * (d * 0.32 + 0.08)) + UP * (h * 0.96), (w * 0.46, 0.24, 1.5), m["window"], yaw)
        return

    if style == 4:
        # Cloistered Healing Courtyard with U-wings & garden cypress
        g.box(base - UP * (plinth * 0.5), (w + 1.0, d + 1.0, plinth), m["warm_stone"], yaw, top=m["grass"])
        # Main rear wing + two side cloister wings
        g.box(base - y * (d * 0.28) + UP * (h * 0.45), (w, d * 0.42, h * 0.9), m["white_stone"], yaw, top=roof_mat)
        for sx in (-1, 1):
            g.box(base + x * (sx * w * 0.36) + y * (d * 0.12) + UP * (h * 0.32),
                  (w * 0.26, d * 0.64, h * 0.64), m["trim_stone"], yaw, top=roof_mat)
        cypress_tree(g, base + y * (d * 0.16), min(13.0, h * 0.95), m)
        return

    if style == 5:
        # Fortified Ward Bastion with corner turrets, crenelations & Gondor banner
        g.box(base - UP * (plinth * 0.5), (w + 0.8, d + 0.8, plinth), m["warm_stone"], yaw)
        g.box(base + UP * (h * 0.52), (w, d, h * 1.04), m["white_stone"], yaw, top=m["trim_stone"])
        for sx in (-1, 1):
            for sy in (-1, 1):
                tc = base + x * (sx * w * 0.48) + y * (sy * d * 0.48)
                g.cylinder(tc + UP * (h * 0.58), 1.65, h * 1.16, m["trim_stone"], 8)
                bell(g, tc + UP * (h * 1.16), 1.8, 3.8, [m["roof_blue"], m["silver"]], 8)
        g.box(base + y * (d * 0.54) + UP * (h * 0.62), (0.25, 2.2, 5.2), m["banner"], yaw + pi * 0.5)
        g.box(base + y * (d * 0.5 + 0.08) + UP * (h * 0.35), (w * 0.42, 0.24, 1.8), m["window"], yaw)
        return

    # Style 0: Detailed Stepped Gondorian Townhouse (pilasters, stringcourses, dormer, chimney)
    g.box(base - UP * (plinth * 0.5), (w + 0.7, d + 0.7, plinth), m["warm_stone"], yaw)
    g.box(base + UP * (h * 0.5), (w, d, h), m["white_stone"], yaw, top=m["trim_stone"])
    # Mid-height stone stringcourse & top cornice
    g.box(base + UP * (h * 0.5), (w + 0.45, d + 0.45, 0.45), m["trim_stone"], yaw)
    g.box(base + UP * (h - 0.35), (w + 0.7, d + 0.7, 0.75), m["trim_stone"], yaw)
    # Corner stone pilasters
    for sx in (-1, 1):
        for sy in (-1, 1):
            g.box(base + x * (sx * w * 0.48) + y * (sy * d * 0.48) + UP * (h * 0.5),
                  (0.85, 0.85, h), m["trim_stone"], yaw)
    # Closed pitched roof + stone chimney + roof dormer
    rh = max(2.5, min(w, d) * 0.46)
    eave = [base + UP * h + x * (sx * (w * 0.55)) + y * (sy * (d * 0.55))
            for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    ridge = [base + UP * (h + rh) + x * (sx * (w * 0.28)) + y * (sy * (d * 0.06))
             for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    g.prism(eave, ridge, roof_mat, roof_mat)
    g.box(base + x * (w * 0.26) + y * (d * 0.14) + UP * (h + rh * 0.65),
          (1.2, 1.2, rh * 0.95), m["warm_stone"], yaw, top=m["dark_stone"])
    stories = max(1, int(h // 3.9))
    for st in range(stories):
        wz = 2.2 + st * 3.8
        if wz > h - 1.4:
            break
        for side in (-1, 1):
            g.box(base + y * (side * (d * 0.5 + 0.08)) + UP * wz,
                  (w * 0.62, 0.22, 1.55), m["window"], yaw)


def gatehouse(g, r, m, tier_idx, is_great_gate=False):
    """Monumental arched stone Gatehouse with twin flanking towers & Gondor banners."""
    w = r.width + (3.2 if is_great_gate else 2.2)
    h_arch = 14.5 if is_great_gate else 11.2
    h_tower = 34.0 if is_great_gate else 24.0
    wall_mat = m["black_wall"] if is_great_gate else m["white_stone"]
    trim_mat = m["dark_stone"] if is_great_gate else m["trim_stone"]

    # Flanking cylindrical towers with crenelated crowns & spire caps
    for side in (-1, 1):
        tc = r.at(side * (w + 3.2), 0.0)
        g.cylinder(tc + UP * (h_tower * 0.5 - 12.0), 4.6 if is_great_gate else 3.6,
                   h_tower + 24.0, wall_mat, 12)
        g.cylinder(tc + UP * (h_tower + 0.8), 5.2 if is_great_gate else 4.1, 1.8, trim_mat, 12)
        bell(g, tc + UP * (h_tower + 1.6), 4.8 if is_great_gate else 3.8,
             11.0 if is_great_gate else 8.0, [m["roof_blue"], m["silver"]], 10)
        # Tall Gondor banner hanging on the tower face (exact 0..1 UVs)
        banner_p = r.at(side * (w + 1.0), h_arch * 0.72, -3.5)
        g.banner(banner_p, 2.4, 7.5, m["banner"], r.yaw + pi * 0.5)
        # Warm gatehouse brazier
        g.box(r.at(side * (w - 0.6), 3.6, -2.2), (1.1, 1.1, 1.5), m["lantern"], r.yaw)
        g.box(r.at(side * (w - 0.6), 4.6, -2.2), (0.85, 0.85, 1.2), m["fire"], r.yaw)

    # Overhead arched gatehouse bridge & crenelations
    g.box(r.at(0.0, h_arch + 3.2), (7.5 if is_great_gate else 5.8, 2.0 * (w + 3.0), 6.4),
          wall_mat, r.yaw, top=trim_mat)
    # Crenelation merlons along gatehouse roof
    n_merlons = 7
    for k in range(n_merlons):
        lat = blend(-w - 1.5, w + 1.5, k / (n_merlons - 1))
        g.box(r.at(lat, h_arch + 7.2, -2.5), (1.2, 1.8, 1.9), trim_mat, r.yaw)
        g.box(r.at(lat, h_arch + 7.2, +2.5), (1.2, 1.8, 1.9), trim_mat, r.yaw)
    # Portcullis iron-gold crest
    g.box(r.at(0.0, h_arch + 0.6, -3.2 if is_great_gate else -2.6), (0.5, 4.2, 1.8), m["gold"], r.yaw)


# ----------------------------------------------------------- Seven Concentric Circles
def build_seven_circles_walls(rows, m):
    """Build the full +/-85 deg monumental concentric walls, buttresses & outer bastions."""
    grade = MainRoadGrade(rows)
    branch_grades = [MainRoadGrade(b.rows(2.0)) for b in BRANCHES]

    def wall_clear(p, z_top):
        d, h = grade.at(p)
        if d < 3.6 and z_top > h - 1.5:
            return False
        for bg in branch_grades:
            bd, bh = bg.at(p)
            if bd < 8.5 and z_top > bh - 2.0:
                return False
        return True

    tiers = [
        # (radius, base_z, wall_top_z, mat, is_black)
        (276.0,  -8.0,  22.5, m["black_wall"], True),   # 1st Circle Outer Black Wall
        (242.0,  10.0,  42.0, m["white_stone"], False),  # 2nd Circle Wall
        (206.0,  26.0,  62.0, m["white_stone"], False),  # 3rd Circle Wall
        (170.0,  46.0,  83.0, m["white_stone"], False),  # 4th Circle Wall
        (135.0,  68.0, 105.0, m["white_stone"], False),  # 5th Circle Wall
        (101.0,  90.0, 128.0, m["white_stone"], False),  # 6th Circle Wall
        ( 69.0, 110.0, 141.0, m["trim_stone"],  False),  # 7th Circle Citadel Wall
    ]
    g = Geometry()
    for t_idx, (rad, z0, ztop, wmat, is_black) in enumerate(tiers):
        n_segs = 64
        for i in range(n_segs):
            a0 = radians(blend(-84.0, 84.0, i / n_segs))
            a1 = radians(blend(-84.0, 84.0, (i + 1) / n_segs))
            am = 0.5 * (a0 + a1)
            # Leave opening for Great Gate on Circle 1
            if t_idx == 0 and abs(am) < radians(4.5):
                continue
            r_out = rad + (4.5 if is_black else 3.2)
            r_in = rad - 2.0
            # Check endpoints & midpoint against all roads and shortcuts
            if not all(wall_clear(Vector((rr * cos(aa), rr * sin(aa), ztop)), ztop)
                       for rr in (r_in, rad, r_out) for aa in (a0, am, a1)):
                continue
            p00 = Vector((r_out * cos(a0), r_out * sin(a0), z0))
            p10 = Vector((r_out * cos(a1), r_out * sin(a1), z0))
            p01 = Vector((r_out * cos(a0), r_out * sin(a0), ztop))
            p11 = Vector((r_out * cos(a1), r_out * sin(a1), ztop))
            q01 = Vector((r_in * cos(a0), r_in * sin(a0), ztop))
            q11 = Vector((r_in * cos(a1), r_in * sin(a1), ztop))
            q00 = Vector((r_in * cos(a0), r_in * sin(a0), z0))
            q10 = Vector((r_in * cos(a1), r_in * sin(a1), z0))

            # Outer face, inner face, and top parapet walk (all closed!)
            g.face([p00, p10, p11, p01], wmat)
            g.face([q10, q00, q01, q11], wmat)
            g.face([p01, p11, q11, q01], m["trim_stone"] if not is_black else m["dark_stone"])

            # Crenelated merlons, vertical buttress piers & periodic watch-towers along outer wall
            if i % 2 == 0:
                mc = Vector(((r_out - 0.8) * cos(am), (r_out - 0.8) * sin(am), ztop + 1.1))
                g.box(mc, (1.8, 3.2, 2.2), m["trim_stone"] if not is_black else m["black_wall"], am)
                # Vertical architectural buttress rib breaking up flat wall spans
                bp_xy = Vector(((r_out + 0.9) * cos(am), (r_out + 0.9) * sin(am), ztop))
                if wall_clear(bp_xy, ztop):
                    g.box(Vector((bp_xy.x, bp_xy.y, 0.5 * (z0 + ztop))),
                          (2.4, 2.2, ztop - z0), m["trim_stone"] if not is_black else m["dark_stone"], am)
            if i % 6 == 0 and abs(am) > radians(8.0):
                bc_xy = Vector(((r_out + 1.5) * cos(am), (r_out + 1.5) * sin(am), ztop))
                if wall_clear(bc_xy, ztop + 10.0):
                    bc = Vector((bc_xy.x, bc_xy.y, 0.5 * (z0 + ztop)))
                    g.cylinder(bc, 3.8 if is_black else 3.0, ztop - z0 + 7.5, wmat, 10)
                    bell(g, Vector((bc_xy.x, bc_xy.y, ztop + 3.8)),
                         3.6 if is_black else 2.8, 7.5, [m["roof_blue"], m["silver"]], 8)
    g.build("Seven Concentric Walls")


# ------------------------------------------------------------ Great Prow of Rock
def build_great_prow(m):
    """Tolkien's colossal keel of Mount Mindolluin piercing east through all 7 tiers."""
    g = Geometry()
    # The Prow juts along +X (y=0) from the Citadel (x=68, z=140) out to x=228,
    # rising sheer above the lower circles. We carve generous arched road portals
    # on each circle by placing twin flanking cliff buttresses on either side of y=0
    # and a dramatic soaring stone keel overhead!
    # Main upper keel spine (from x=62 to x=196, rising to z=140 at Citadel and tapering)
    # Wait: circles 2..6 cross y=0 at x=212 (z=38), x=180 (z=59), x=148 (z=80),
    # x=116 (z=101), x=84 (z=123). Let's build soaring rock buttresses *between*
    # the road crossings (at x=196, 164, 132, 100) and grand rock-cut Prow Arches
    # *over* each road crossing so racers literally drive THROUGH the Great Prow!
    prow_crossings = [
        (7.0,  22.0),  # Circle 2 Prow Arch
        (12.0, 24.0),  # Circle 3 Prow Arch
        (17.0, 26.0),  # Circle 4 Prow Arch
        (22.0, 28.0),  # Circle 5 Prow Arch
        (27.0, 20.0),  # Circle 6 Prow Arch
    ]
    for tp, arch_top_extra in prow_crossings:
        rp = row(tp)
        # Twin sheer rock crags flanking the road (perpendicular, clear of road & Pierced Prow Tunnel!)
        for side in (-1, 1):
            if (tp == 7.0 and side == 1) or (tp == 12.0 and side == 1):
                # Start above Pierced Prow Tunnel's ceiling (z = 48.5 m)!
                z_base = max(48.5, rp.p.z - 10.0)
                p_crag = Vector((rp.at(side * (rp.width + 12.2)).x, rp.at(side * (rp.width + 12.2)).y, z_base))
                bell(g, p_crag, 5.2, rp.p.z + arch_top_extra + 8.0 - z_base,
                     [m["rock_dark"], m["rock"], m["white_stone"]], 8,
                     ((1.0, 0.0), (0.85, 0.5), (0.42, 1.0)), 1.0)
                continue
            p_crag = rp.at(side * (rp.width + 12.2), -28.0)
            bell(g, p_crag, 5.2, arch_top_extra + 36.0,
                 [m["rock_dark"], m["rock"], m["white_stone"]], 8,
                 ((1.1, 0.0), (0.95, 0.45), (0.72, 0.85), (0.38, 1.0)), 1.0)
        # Soaring vaulted Prow Rock Bridge high overhead (clearance = 12.0 m!)
        g.box(rp.at(0.0, 14.8), (12.5, 2.0 * (rp.width + 11.0), 5.5),
              m["rock"], rp.yaw, top=m["white_stone"])
        # Warm torches illuminating the Prow Archway
        for side in (-1, 1):
            g.box(rp.at(side * (rp.width + 1.8), 3.6, -5.2), (1.0, 1.0, 1.5), m["lantern"], rp.yaw)
            g.box(rp.at(side * (rp.width + 1.8), 3.6, +5.2), (1.0, 1.0, 1.5), m["lantern"], rp.yaw)

    # Sheer cliff keel pillars placed DEAD-CENTER between the new concentric circles
    # (radii 260, 224, 188, 152, 118, 84 -> midpoints 242, 206, 170, 135, 101) with zero road clipping!
    keel_nodes = [
        (242.0, 14.0, 56.0, 7.2),
        (206.0, 30.0, 78.0, 7.0),
        (170.0, 50.0, 100.0, 7.2),
        (135.0, 72.0, 122.0, 7.2),
        (101.0, 94.0, 140.0, 7.0),
    ]
    for kx, z0, ztop, r_k in keel_nodes:
        # Keep Pierced Prow Tunnel (x=207, z=38) completely clear by starting x=206 keel at z=50!
        z_start = 50.0 if abs(kx - 206.0) < 5.0 else z0 - 20.0
        bell(g, Vector((kx, 0.0, z_start)), r_k, ztop - z_start,
             [m["rock_dark"], m["rock"], m["rock"], m["white_stone"]], 7,
             ((1.12, 0.0), (0.90, 0.5), (0.68, 0.88), (0.42, 1.0)), 1.6)

    # Iconic Citadel Prow Bastion Balcony jutting east at z=140 m (x=64..92)
    g.box((76.0, 0.0, 136.5), (26.0, 16.0, 5.0), m["trim_stone"], 0.0, top=m["marble"])
    # Parapet railing along the Prow tip
    for lat in (-7.2, 7.2):
        g.beam((64.0, lat, 139.8), (88.5, lat, 139.8), 0.75, m["trim_stone"])
    g.beam((88.5, -7.2, 139.8), (88.5, 7.2, 139.8), 0.75, m["trim_stone"])
    # Flagpole with Gondor banner at the very prow tip
    g.cylinder((88.0, 0.0, 146.5), 0.25, 15.0, m["silver"], 8)
    g.box((88.0, 2.2, 150.5), (0.25, 4.2, 6.2), m["banner"])

    g.build("Great Prow of Rock")


# ------------------------------------------------------------ Citadel Landmarks
def build_citadel(m):
    """7th Circle: White Tower of Ecthelion, Court of the Fountain, White Tree, Great Hall."""
    g = Geometry()
    z_cit = 134.2

    # Broad paved Citadel plateau disc safely below the Citadel road (inner plaza rises to z_cit)
    g.cylinder((0.0, 0.0, z_cit - 19.5), 62.0, 32.0, m["trim_stone"], 28, cap=m["marble"])
    g.cylinder((0.0, 0.0, z_cit - 1.5), 42.0, 3.0, m["trim_stone"], 24, cap=m["marble"])

    # ---- WHITE TOWER OF ECTHELION (monumental 124 m Gothic-Numenorean alabaster spire to z=258 m!)
    tx, ty = -8.0, -4.0
    # Stepped star-bastion plinth
    bell(g, (tx, ty, z_cit), 18.0, 22.0, [m["trim_stone"], m["white_stone"]], 8,
         ((1.15, 0.0), (1.0, 0.42), (0.86, 1.0)))
    # Lower fluted alabaster shaft with flying buttresses
    bell(g, (tx, ty, z_cit + 22.0), 12.6, 48.0, [m["trim_stone"], m["marble"]], 12,
         ((1.0, 0.0), (0.92, 0.5), (0.82, 1.0)), 0.5)
    # Mid observation crown, gilded filigree bands, and tall lancet windows
    g.cylinder((tx, ty, z_cit + 70.5), 12.2, 2.0, m["gold"], 12)
    g.cylinder((tx, ty, z_cit + 72.8), 11.6, 2.0, m["silver"], 12)
    for k in range(12):
        ang = 2 * pi * k / 12.0
        g.box(radial((tx, ty, z_cit + 48.0), ang, 11.1, 0.0), (0.6, 1.35, 14.5), m["window"], ang)
        g.beam(radial((tx, ty, z_cit + 14.0), ang, 14.2, 0.0),
               radial((tx, ty, z_cit + 70.0), ang, 11.2, 0.0), 1.05, m["trim_stone"])
        # Open crown-gallery arches at z_cit + 74..82
        if k % 2 == 0:
            g.cylinder(radial((tx, ty, z_cit + 78.5), ang, 9.6, 0.0), 0.55, 10.0, m["marble"], 6)
            g.box(radial((tx, ty, z_cit + 78.0), ang, 8.2, 0.0), (0.7, 1.2, 5.5), m["lantern"], ang)
    g.cylinder((tx, ty, z_cit + 84.0), 10.2, 1.8, m["gold"], 12)
    # Soaring upper spire & silver-blue pinnacle (to z = 258 m!)
    bell(g, (tx, ty, z_cit + 85.0), 8.2, 42.0,
         [m["marble"], m["trim_stone"], m["roof_blue"], m["silver"]], 12,
         ((1.0, 0.0), (0.72, 0.40), (0.34, 0.74), (0.02, 1.0)), 0.35)
    # Four tall flying-buttressed companion spires around the White Tower
    for k in range(4):
        ang = k * pi * 0.5 + pi * 0.25
        mp = radial((tx, ty, z_cit), ang, 16.5, 0.0)
        g.cylinder(mp + UP * 26.0, 2.9, 52.0, m["white_stone"], 10)
        g.cylinder(mp + UP * 52.5, 3.4, 1.4, m["gold"], 10)
        bell(g, mp + UP * 53.2, 3.2, 16.0, [m["roof_blue"], m["silver"]], 8)
        # Flying buttress arch connecting companion spire to the main tower
        g.beam(mp + UP * 36.0, radial((tx, ty, z_cit + 48.0), ang, 11.5, 0.0), 1.4, m["trim_stone"])
        g.box(radial((tx, ty, z_cit + 36.0), ang, 13.0, 0.0), (0.3, 3.2, 14.0), m["banner"], ang + pi * 0.5)

    # Crown of 8 slender alabaster Citadel rim pinnacles & banners framing the summit skyline
    for k in range(8):
        ang = radians(-70.0 + k * 20.0)
        if abs(ang) < radians(12.0):
            continue
        pp = Vector((41.0 * cos(ang), 41.0 * sin(ang), z_cit))
        g.cylinder(pp + UP * 13.0, 2.2, 26.0, m["trim_stone"], 8)
        bell(g, pp + UP * 26.0, 2.4, 9.5, [m["roof_blue"], m["silver"]], 8)
        g.box(pp + UP * 18.0 + Vector((2.3 * cos(ang), 2.3 * sin(ang), 0.0)),
              (0.25, 1.8, 6.5), m["banner"], ang + pi * 0.5)

    # ---- COURT OF THE FOUNTAIN & THE WHITE TREE OF GONDOR (at (+24, -8), right beside the racing line!)
    fx, fy = 24.0, -8.0
    # Tiered octagonal marble fountain basin + sparkling water jet
    g.cylinder((fx, fy, z_cit + 0.6), 11.8, 1.2, m["trim_stone"], 12)
    g.cylinder((fx, fy, z_cit + 1.0), 10.5, 0.7, m["fountain_water"], 12)
    g.cylinder((fx, fy, z_cit + 1.5), 5.2, 1.4, m["marble"], 12)
    g.cylinder((fx, fy, z_cit + 1.9), 4.4, 0.6, m["fountain_water"], 12)
    # 6 marble columns, golden lanterns, smoking braziers & sparkling water-jet arcs!
    for k in range(6):
        ang = k * (2 * pi / 6.0)
        cp = radial((fx, fy, z_cit), ang, 13.5, 0.0)
        g.cylinder(cp + UP * 4.5, 0.48, 9.0, m["marble"], 8)
        g.box(cp + UP * 9.5, (0.7, 0.7, 1.1), m["lantern"])
        if k % 2 == 0:
            brazier(g, radial((fx, fy, z_cit), ang + pi / 6.0, 14.2, 0.0), m, scale=0.85, smoking=True)
        # Sparkling fountain water-jet arc from outer basin rim into inner pool
        j0 = radial((fx, fy, z_cit + 1.3), ang, 9.8, 0.0)
        j1 = radial((fx, fy, z_cit + 4.4), ang, 7.2, 0.0)
        j2 = radial((fx, fy, z_cit + 2.2), ang, 4.2, 0.0)
        g.beam(j0, j1, 0.32, m["fountain_water"])
        g.beam(j1, j2, 0.28, m["fountain_water"])
    # The White Tree of Gondor rising from the fountain island
    tbase = Vector((fx, fy, z_cit + 2.0))
    g.beam(tbase, tbase + UP * 9.2, 1.4, m["marble"])
    for k in range(7):
        ang = k * (2 * pi / 7.0) + 0.2
        b_mid = radial(tbase, ang, 3.4, 8.0 + (k % 2) * 1.5)
        b_tip = radial(tbase, ang + 0.22, 6.6, 12.2 + (k % 3) * 1.2)
        g.beam(tbase + UP * 5.6, b_mid, 0.68, m["marble"])
        g.beam(b_mid, b_tip, 0.38, m["silver"])
        bell(g, b_tip, 2.6, 2.4, [m["blossom"], m["silver"]], 7,
             ((0.4, -0.4), (1.0, 0.1), (0.75, 0.7), (0.2, 1.0)))
    bell(g, tbase + UP * 14.2, 3.8, 3.4, [m["blossom"]], 8,
         ((0.4, -0.3), (1.0, 0.15), (0.65, 0.8), (0.15, 1.0)))

    # ---- GREAT HALL OF THE KINGS (Merethrond: grand vaulted basilica with clerestory & colonnade)
    gondor_house(g, Vector((-2.0, -25.0, z_cit)), 22.0, 12.0, 19.5, radians(-18), m, m["roof_blue"],
                 plinth=10.0, style=3)
    # North Citadel Royal Archives / Hall of the Stewards balancing the summit skyline
    gondor_house(g, Vector((10.0, +24.0, z_cit)), 19.0, 11.0, 16.5, radians(22), m, m["roof_slate"],
                 plinth=10.0, style=2)

    g.build("Citadel Landmarks")


# ------------------------------------------------ City Districts, Street Dressing & Landscape
def build_city_and_landscape(rows, m):
    grade = MainRoadGrade(rows)
    branch_grades = [MainRoadGrade(b.rows(2.0)) for b in BRANCHES]

    def clear_of_roads(p, margin=10.5):
        if grade.at(p)[0] < margin:
            return False
        for bg in branch_grades:
            if bg.at(p)[0] < margin - 1.5:
                return False
        return True

    # ---- 7 Staggered Gatehouses (placed on straighter tier entrances after each barbican!)
    g_gates = Geometry()
    gate_ts = [
        (1.0, True),   # 1st Gate: THE GREAT GATE (Black Wall)
        (5.05, False), # 2nd Gate (SE, clear of Pierced Prow Tunnel entry)
        (10.4, False), # 3rd Gate (NE)
        (15.4, False), # 4th Gate (SE)
        (21.25, False),# 5th Gate (NE, clear of Healing Garden Cloister exit)
        (25.4, False), # 6th Gate (SE)
        (30.65, False),# 7th Gate: CITADEL GATE (NE, clear of Guard's Buttress Vault exit)
        (34.2, False), # Fen Hollen (Closed Door to Rath Dinen)
    ]
    for gt, is_great in gate_ts:
        rg = row(gt)
        gatehouse(g_gates, rg, m, int(gt), is_great_gate=is_great)
        # Flaming smoking braziers flanking every gatehouse approach!
        for side in (-1, 1):
            brazier(g_gates, rg.at(side * (rg.width + 2.4), 0.0, -5.5), m,
                    scale=1.15 if is_great else 0.85, smoking=True)
    g_gates.build("Seven Gatehouses")

    # ---- Dense Double-Row Gondorian Districts across all 6 residential circles (no empty gaps!)
    g_town = Geometry()
    roof_palette = [m["roof_slate"], m["roof_blue"], m["roof_terra"]]
    # Two staggered radial bands per circle so buildings pack every tier tightly
    terrace_bands = [
        # (radius, base_z, count, scale)
        (271.0,  13.0, 34, 1.12),
        (253.0,  19.0, 34, 1.08),
        (237.0,  29.0, 32, 1.10),
        (215.0,  37.0, 30, 1.05),
        (201.0,  49.0, 30, 1.08),
        (179.0,  58.0, 28, 1.04),
        (165.0,  70.0, 26, 1.06),
        (143.0,  79.0, 24, 1.02),
        (130.0,  92.0, 24, 1.08),
        (108.0, 102.0, 20, 1.05),
        ( 96.0, 115.0, 18, 1.05),
        ( 74.0, 128.0, 16, 1.00),
    ]
    for b_idx, (rad, bz, count, sc) in enumerate(terrace_bands):
        for k in range(count):
            deg = blend(-82.0, 82.0, (k + 0.5) / count) + RNG.uniform(-1.2, 1.2)
            # Keep only the immediate Prow keel clear
            if abs(deg) < 4.5:
                continue
            ang = radians(deg)
            p = Vector((rad * cos(ang), rad * sin(ang), bz))
            if not clear_of_roads(p, margin=8.2):
                continue
            w = RNG.uniform(9.5, 15.5) * sc
            d = RNG.uniform(7.5, 11.5) * sc
            h = RNG.uniform(11.5, 22.0) * sc
            roof_m = roof_palette[(b_idx * 2 + k) % len(roof_palette)]
            # Rich variety across all 6 Gondorian archetypes (with Healing Cloisters on Circle 4!)
            if b_idx in (6, 7) and k % 3 == 0:
                b_style = 4  # Houses of Healing cloister courtyard
            else:
                b_style = (b_idx * 3 + k) % 6
            gondor_house(g_town, p, w, d, h, ang + pi * 0.5, m, roof_m, plinth=30.0, style=b_style)
            # Cypress & healing garden trees tucked between buildings (with grounded stone planter plinths!)
            if k % 2 == 0:
                tp = Vector(((rad + 5.5) * cos(ang + 0.025), (rad + 5.5) * sin(ang + 0.025), bz))
                if clear_of_roads(tp, margin=5.8):
                    cypress_tree(g_town, tp, RNG.uniform(9.0, 15.5), m, planter=True)
    g_town.build("Gondor Districts")

    # ---- Roadside Parapets, Lampwrights' Lanterns, Banners & Rath Dinen Domed Tombs
    g_dress = Geometry()
    for idx, (a, b) in enumerate(zip(rows, rows[1:])):
        t = 0.5 * (a.t + b.t)
        if 43.05 < t < 43.95:
            continue
        # Solid 1.65 m crenelated stone parapet barrier along both sides (prevents vaulting!)
        for side in (-1, 1):
            pa = a.at(side * (a.width + 0.95), 0.0)
            pb = b.at(side * (b.width + 0.95), 0.0)
            pm = (pa + pb) * 0.5
            # Leave wide, clean openings where branches split/merge (check a, mid, b + Z!)
            if any(
                bg.at(pt)[0] < 7.5 and abs(bg.at(pt)[1] - pt.z) < 5.0
                for bg in branch_grades
                for pt in (pa, pm, pb)
            ):
                continue
            wmat = m["black_wall"] if t < 4.5 else m["white_stone"]
            cmat = m["dark_stone"] if t < 4.5 else m["trim_stone"]
            # Double-sided vertical barrier wall from -0.25 to +1.65 m
            wface = [pa - UP * 0.25, pb - UP * 0.25, pb + UP * 1.65, pa + UP * 1.65]
            g_dress.face(wface if side == 1 else wface[::-1], wmat)
            g_dress.face(wface[::-1] if side == 1 else wface, wmat)
            g_dress.beam(pa + UP * 1.65, pb + UP * 1.65, 0.55, cmat)
            # Periodic crenelation merlons on the outer parapet
            if idx % 3 == 0:
                g_dress.box(pa + UP * 2.05, (0.95, 0.6, 0.65), cmat, a.yaw)
            # Periodic lamp posts (dense on Circle 3 Lampwrights' Street!)
            lamp_step = 4 if (10.5 < t < 14.0) else 9
            if idx % lamp_step == 0 and side == 1:
                lp = a.at(a.width + 1.0, 0.0)
                g_dress.cylinder(lp + UP * 2.9, 0.14, 5.8, m["dark_stone"], 6)
                g_dress.box(lp + UP * 5.9, (0.55, 0.55, 0.85), m["lantern"], a.yaw)
            # Gondor banners lining the Start Straight & Nobles' Quarter (Circle 5)
            if idx % 7 == 0 and (t < 1.2 or 20.5 < t < 24.0 or 29.5 < t < 33.0):
                bp = a.at(side * (a.width + 1.6), 0.0)
                g_dress.cylinder(bp + UP * 5.0, 0.14, 10.0, m["silver"], 6)
                g_dress.banner(bp + UP * 7.3, 1.6, 3.8, m["banner"], a.yaw + pi * 0.5)

        # ---- Per-Circle Visual Signature & Atmospheric Storytelling ----
        # Skip any roadside/overhead structure near a shortcut mouth so nothing blocks entries/exits!
        in_shortcut_zone = any(
            bg.at(a.p)[0] < 9.5 and abs(bg.at(a.p)[1] - a.p.z) < 6.0
            for bg in branch_grades
        )

        # Circle 1 (Lower Ward): Colorful crimson & sapphire market stall awnings along inner terrace
        if 1.5 < t < 4.5 and idx % 10 == 0 and not in_shortcut_zone:
            mp = a.at(-(a.width + 3.6), 0.0)
            if clear_of_roads(mp, margin=2.2):
                amat = m["awning_red"] if (idx // 10) % 2 == 0 else m["awning_blue"]
                g_dress.box(mp + UP * 3.1, (5.2, 3.0, 0.25), amat, a.yaw)
                for ox in (-2.2, 2.2):
                    g_dress.cylinder(a.at(-(a.width + 2.4), 1.55, ox), 0.12, 3.1, m["wood"], 6)

        # Circle 2 (Craftsmen's Ward): Gondorian trebuchets on grounded outer bastions overlooking Pelennor
        if 5.8 < t < 9.5 and idx % 22 == 0 and not in_shortcut_zone:
            tp_tr = a.at(a.width + 8.5, 0.2)
            if clear_of_roads(tp_tr, margin=6.5):
                trebuchet(g_dress, tp_tr, atan2(tp_tr.y, tp_tr.x), m)

        # Circle 3 (Lampwrights' Street): Grounded iron-post lantern garlands arching overhead!
        if 10.7 < t < 14.4 and idx % 10 == 0 and not in_shortcut_zone:
            for s_l in (-1, 1):
                g_dress.cylinder(a.at(s_l * (a.width + 1.05), 3.6), 0.16, 7.2, m["dark_stone"], 6)
            g_dress.beam(a.at(-(a.width + 1.05), 7.2), a.at(+(a.width + 1.05), 7.2), 0.18, m["dark_stone"])
            for lat_l in (-3.6, 0.0, 3.6):
                g_dress.box(a.at(lat_l, 6.65), (0.65, 0.65, 0.95), m["lantern"], a.yaw)

        # Circle 4 (Houses of Healing): Dignified marble-and-timber garden pergolas overhead!
        if 15.7 < t < 19.6 and idx % 12 == 0 and not in_shortcut_zone:
            for s_p in (-1, 1):
                g_dress.cylinder(a.at(s_p * (a.width + 1.15), 4.0), 0.34, 8.0, m["marble"], 8)
            g_dress.beam(a.at(-(a.width + 1.15), 8.0), a.at(+(a.width + 1.15), 8.0), 0.42, m["marble"])
            g_dress.beam(a.at(-(a.width + 1.15), 8.45), a.at(+(a.width + 1.15), 8.45), 0.24, m["cypress"])
            for lat_f in (-3.4, 3.4):
                g_dress.box(a.at(lat_f, 7.45), (0.55, 0.55, 0.8), m["lantern"], a.yaw)

        # Circle 5 (Nobles' Quarter): Royal blue-and-gold ceremonial carpet runner down the road center!
        if 20.8 < t < 24.8:
            strip(g_dress, a, b, lambda r: -2.0, lambda r: 2.0, m["carpet_royal"], height=0.03)
            strip(g_dress, a, b, lambda r: -2.35, lambda r: -2.0, m["gold"], height=0.035)
            strip(g_dress, a, b, lambda r: 2.0, lambda r: 2.35, m["gold"], height=0.035)

        # Circle 6 (Citadel Guard): Flaming guard braziers flanking the steep ascent (clear of shortcuts!)
        if 25.8 < t < 28.8 and idx % 11 == 0 and not in_shortcut_zone:
            for s_g in (-1, 1):
                brazier(g_dress, a.at(s_g * (a.width + 1.8), 0.0), m, scale=0.78)

        # Rath Dinen (t = 34.5..39.2): Varied Domed Tombs of the Kings & Cypress Alleys
        if 34.6 < t < 39.2 and idx % 14 == 0:
            for side in (-1, 1):
                tp = a.at(side * (a.width + 14.5), -1.0)
                if clear_of_roads(tp, margin=9.0):
                    sc_t = RNG.uniform(0.85, 1.35)
                    g_dress.box(tp - UP * 14.0, (11.0 * sc_t, 11.0 * sc_t, 28.0), m["warm_stone"], a.yaw)
                    g_dress.cylinder(tp + UP * (4.0 * sc_t), 4.8 * sc_t, 8.0 * sc_t, m["white_stone"], 10)
                    bell(g_dress, tp + UP * (8.0 * sc_t), 5.0 * sc_t, 5.2 * sc_t,
                         [m["roof_slate"] if (idx // 14) % 2 else m["trim_stone"], m["silver"]], 10,
                         ((1.0, 0.0), (0.85, 0.45), (0.45, 0.82), (0.04, 1.0)))
                    cypress_tree(g_dress, a.at(side * (a.width + 6.5), -0.5), RNG.uniform(11.0, 16.0), m)

    # ---- Dynamic Siege Hazards (off-center flaming rubble, wide clear main line) ----
    for t_haz, lat_haz in ((6.6, +4.9), (9.0, -4.9), (36.2, +4.9)):
        siege_hazard(g_dress, row(t_haz), lat_haz, m)

    # Pelennor Cannon Launch Portal (t = 43) & Landing Arch (t = 44)
    r_launch = row(LAUNCH)
    for side in (-1, 1):
        g_dress.cylinder(r_launch.at(side * 9.2, 5.0), 1.4, 12.0, m["white_stone"], 10)
        g_dress.box(r_launch.at(side * 9.2, 11.6), (1.8, 1.8, 2.2), m["fire"], r_launch.yaw)
    g_dress.beam(r_launch.at(-9.2, 10.2), r_launch.at(9.2, 10.2), 1.1, m["gold"])
    # High stone viaduct piers supporting the Pelennor Causeway launch ramp
    for t_pier in (40.8, 41.6, 42.3, 42.9):
        rp = row(t_pier)
        for side in (-1, 1):
            g_dress.cylinder(rp.at(side * 6.5, -24.0), 2.4, 48.0, m["white_stone"], 10)
    g_dress.build("Street Dressing and Rath Dinen")

    # ---- Mount Mindolluin, Lit Warning Beacon & Pelennor Fields + River Anduin + Tall Grass
    g_land = Geometry()
    # Pelennor Fields rolling green-gold townlands (z = 4 m)
    g_land.box((520.0, 0.0, 2.0), (1600.0, 1800.0, 4.0), m["pelennor"])

    # Winding Great River Anduin clearly visible across the Pelennor Fields (x ~ 580..760 m)!
    n_riv = 28
    for i in range(n_riv):
        y0 = blend(-850.0, 850.0, i / n_riv)
        y1 = blend(-850.0, 850.0, (i + 1) / n_riv)
        cx0 = 640.0 + 75.0 * sin(y0 * 0.0055)
        cx1 = 640.0 + 75.0 * sin(y1 * 0.0055)
        rw = 82.0
        # Sparkling water ribbon + sandy/green riverbanks
        g_land.face([
            Vector((cx0 - rw, y0, 4.45)),
            Vector((cx0 + rw, y0, 4.45)),
            Vector((cx1 + rw, y1, 4.45)),
            Vector((cx1 - rw, y1, 4.45)),
        ], m["fountain_water"])
        g_land.face([
            Vector((cx0 - rw - 16.0, y0, 4.25)),
            Vector((cx0 - rw, y0, 4.45)),
            Vector((cx1 - rw, y1, 4.45)),
            Vector((cx1 - rw - 16.0, y1, 4.25)),
        ], m["grass"])

    # Distant Osgiliath broken stone bridge arches, domed ruins & watchtowers across the Anduin
    for oy in (-200.0, -105.0, 0.0, 105.0, 200.0):
        ox = 640.0 + 75.0 * sin(oy * 0.0055)
        gondor_house(g_land, Vector((ox + 95.0, oy, 4.0)), 18.0, 14.0,
                     RNG.uniform(16.0, 28.0), radians(90), m, m["warm_stone"],
                     plinth=4.0, style=2 if oy == 0.0 else 1)
        if oy == 0.0:
            # Grand Osgiliath stone bridge piers & arches spanning the Anduin
            for px in (-52.0, -18.0, 18.0, 52.0):
                g_land.box((ox + px, 0.0, 11.0), (9.0, 13.0, 15.0), m["warm_stone"])
            g_land.beam((ox - 58.0, 0.0, 18.8), (ox + 58.0, 0.0, 18.8), 4.5, m["trim_stone"])

    # Distant Ephel Duath (Mountains of Shadow) ridged silhouette on the far eastern horizon
    for k in range(16):
        ey = blend(-860.0, 860.0, k / 15.0)
        bell(g_land, (1240.0 + RNG.uniform(-55.0, 55.0), ey, -20.0),
             195.0, RNG.uniform(170.0, 290.0), [m["rock_dark"], m["rock"]], 11,
             ((1.0, 0.0), (0.76, 0.42), (0.42, 0.78), (0.04, 1.0)), 18.0)

    # Lush tall grass meadow patches across the Pelennor Fields (1,400 waving grass fans!)
    meadow_centers = [
        (330, -55), (355, 55), (390, -85), (415, 75), (455, -50), (485, 45),
        (320, -145), (410, -175), (495, -135), (350, 165), (465, 160), (535, 0),
        (530, -90), (540, 100), (375, -25), (395, 25),
    ]
    for mx, my in meadow_centers:
        for k in range(88):
            gx = mx + RNG.gauss(0.0, 28.0)
            gy = my + RNG.gauss(0.0, 28.0)
            gp = Vector((gx, gy, 4.0))
            if gx < 282.0 or gx > 565.0 or not clear_of_roads(gp, margin=11.0):
                continue
            gh = RNG.uniform(1.8, 3.8)
            gw = RNG.uniform(2.8, 5.2)
            yaw_g = RNG.uniform(0.0, pi)
            for a_off in (0.0, pi * 0.5):
                ang_g = yaw_g + a_off
                dx_g, dy_g = cos(ang_g) * gw * 0.5, sin(ang_g) * gw * 0.5
                pts_g = [
                    Vector((gx - dx_g, gy - dy_g, 3.9)),
                    Vector((gx + dx_g, gy + dy_g, 3.9)),
                    Vector((gx + dx_g * 0.45, gy + dy_g * 0.45, 3.9 + gh)),
                    Vector((gx - dx_g * 0.45, gy - dy_g * 0.45, 3.9 + gh)),
                ]
                gmat = m["grass"] if (k % 3) else m["pelennor"]
                g_land.face(pts_g, gmat)
                g_land.face(pts_g[::-1], gmat)
    # Stone field hedgerows & Pelennor farmstead cottages dotting the plains
    for fx, fy in [(340, -140), (420, -210), (470, -110), (360, 190), (490, 175), (510, -45)]:
        gondor_house(g_land, Vector((float(fx), float(fy), 4.0)), 11.0, 8.0, 6.5,
                     RNG.uniform(0, pi), m, m["roof_terra"], plinth=4.0, style=0)
        cypress_tree(g_land, Vector((float(fx) + 8.5, float(fy) + 4.0, 4.0)), 11.0, m)

    # Outer Rammas Echor fortified causeway towers flanking the cannon jump
    for sy in (-32.0, 32.0):
        g_land.cylinder((405.0, sy, 14.0), 5.5, 28.0, m["dark_stone"], 10)
        g_land.box((405.0, sy, 29.0), (4.0, 4.0, 2.5), m["fire"])

    # ---- Siege of Gondor: Mordor Siege Towers & Encampment across the Pelennor Fields! ----
    for st_x, st_y in ((430.0, -135.0), (465.0, 145.0), (505.0, -65.0)):
        siege_tower(g_land, Vector((st_x, st_y, 4.0)), radians(180.0), m)
    for k in range(24):
        tx_m = 455.0 + (k % 4) * 28.0 + RNG.uniform(-8.0, 8.0)
        ty_m = blend(-260.0, 260.0, k / 23.0) + RNG.uniform(-10.0, 10.0)
        if abs(ty_m) < 42.0:
            continue
        # Dark pitched Mordor siege tent + crimson pennant
        g_land.box((tx_m, ty_m, 6.2), (8.5, 6.5, 4.4), m["tent_mordor"], RNG.uniform(0, pi))
        bell(g_land, (tx_m, ty_m, 8.2), 5.2, 3.8, [m["black_wall"]], 4, ((1.0, 0.0), (0.05, 1.0)))
        if k % 3 == 0:
            brazier(g_land, Vector((tx_m - 6.5, ty_m, 4.0)), m, scale=1.25, smoking=True)
            g_land.banner((tx_m, ty_m, 14.5), 1.6, 3.6, m["mordor_banner"], radians(180.0))

    # Sculpted craggy alpine Mount Mindolluin & White Mountains heightfield behind the city (-X)
    # High-resolution 84x108 grid for sharp granite ridges and crisp snowlines!
    nx, ny = 84, 108
    xs = np.linspace(-620.0, 40.0, nx)
    ys = np.linspace(-580.0, 580.0, ny)

    def mindolluin_z(px, py):
        # Distance from main summit ridge centers
        summits = [
            (-305.0,    0.0, 495.0, 235.0),  # Mindolluin Main Peak
            (-390.0, -175.0, 520.0, 250.0),  # South-West White Mountain Peak
            (-380.0, +195.0, 505.0, 245.0),  # North-West White Mountain Peak
            (-260.0, -340.0, 360.0, 210.0),  # South Spur
            (-240.0, +380.0, 340.0, 200.0),  # North Spur behind Rath Dinen
        ]
        h = -15.0
        for sx, sy, sh, sr in summits:
            d = sqrt((px - sx) ** 2 + (py - sy) ** 2) / sr
            if d < 1.35:
                # Sharp alpine ridge profile + multi-octave crag ridges
                base_h = sh * max(0.0, 1.0 - d * 0.78) ** 1.35
                ridge1 = 1.0 - abs(sin(px * 0.017 + py * 0.013))
                ridge2 = 1.0 - abs(sin(px * 0.037 - py * 0.029 + 1.4))
                crag = (ridge1 * 0.65 + ridge2 * 0.35) * 68.0 * max(0.0, 1.0 - d * 0.7)
                h = max(h, base_h + crag)
        # Smoothly suppress mountain height anywhere near the 7-circle city or Rath Dinen
        p_vec = Vector((px, py, 0.0))
        d_road, h_road = grade.at(p_vec)
        if d_road < 42.0:
            cap = h_road - 6.0
            h = min(h, blend(cap, h, fade(14.0, 42.0, d_road)))
        if px > -65.0 and abs(py) < 280.0:
            # Keep east of the Citadel clear for the 7 concentric tiers
            h = min(h, blend(h, -10.0, fade(-85.0, 15.0, px)))
        return h

    grid_pts = [[Vector((float(px), float(py), mindolluin_z(float(px), float(py))))
                 for px in xs] for py in ys]
    for j in range(ny - 1):
        for i in range(nx - 1):
            p00, p10 = grid_pts[j][i], grid_pts[j][i + 1]
            p11, p01 = grid_pts[j + 1][i + 1], grid_pts[j + 1][i]
            avg_z = 0.25 * (p00.z + p10.z + p11.z + p01.z)
            if avg_z < -12.0:
                continue
            # Realistic alpine snowline on high ridges, dark granite on steep faces, grass on low foothills
            nrm = (p10 - p00).cross(p01 - p00)
            slope_z = nrm.normalized().z if nrm.length > 1e-4 else 1.0
            if avg_z > 325.0 and slope_z > 0.42:
                mat_m = m["snow"]
            elif avg_z > 240.0 and slope_z > 0.62:
                mat_m = m["snow"]
            elif slope_z < 0.55 or avg_z > 130.0:
                mat_m = m["rock_dark"] if slope_z < 0.48 else m["rock"]
            else:
                mat_m = m["grass"] if avg_z < 65.0 else m["rock"]
            g_land.face([p00, p10, p11, p01], mat_m)

    # Solid mountain rock core beneath the 7 concentric circles (stays below every circle's road)
    bell(g_land, (-45.0, 0.0, -40.0), 240.0, 162.0,
         [m["rock_dark"], m["rock"], m["grass"]], 16,
         ((1.0, 0.0), (0.85, 0.30), (0.52, 0.72), (0.20, 1.0)), 3.0)

    # THE LIT WARNING BEACON OF MINDOLLUIN on the main summit shoulder (-295, 0, 515)!
    bx, by = -295.0, 0.0
    bz = mindolluin_z(bx, by)
    g_land.box((bx, by, bz + 2.0), (20.0, 20.0, 12.0), m["dark_stone"])
    bell(g_land, (bx, by, bz + 7.0), 15.0, 42.0, [m["fire"], m["lantern"]], 8,
         ((0.8, 0.0), (1.0, 0.25), (0.55, 0.7), (0.05, 1.0)), 3.0)
    bell(g_land, (bx - 10.0, by, bz + 44.0), 20.0, 58.0, [m["smoke"]], 7,
         ((0.4, 0.0), (1.0, 0.4), (0.8, 0.85), (0.2, 1.0)))

    g_land.build("Mindolluin and Pelennor")

    # ---- Items (Bonus Boxes) & Nitro Canisters along Main Route and Shortcuts
    # Sample by uniform arc length (~160 m spacing, starting at 180 m past Great Gate)
    # so the first stretch isn't overcrowded and pickups are balanced across all 7 circles.
    s_acc = 0.0
    next_pickup_s = 180.0
    pickup_idx = 0
    for a, b in zip(rows, rows[1:]):
        s_acc += (b.p - a.p).length
        if s_acc < next_pickup_s:
            continue
        t = 0.5 * (a.t + b.t)
        if 42.5 < t < 44.3:
            next_pickup_s = s_acc + 160.0
            continue
        r = row(t)
        if pickup_idx % 2 == 0:
            for lat in (-3.2, 0.0, 3.2):
                link("Item", None, "item").location = r.at(lat, 0.55)
        else:
            kind = "nitro-big" if pickup_idx % 4 == 1 else "nitro-small"
            link("Nitro", None, kind).location = r.at(2.8 * (1 if pickup_idx % 2 else -1), 0.55)
        pickup_idx += 1
        next_pickup_s += 160.0

    for branch in BRANCHES:
        brows = smooth_branch_rows(branch, 38.0, grade)
        for j, r in enumerate(brows[1:-1]):
            kind = "nitro-big" if j % 2 == 0 else "item"
            link(f"{branch.name} pickup", None, kind).location = r.at(0.0, 0.55)


# ---------------------------------------------------------------- Scene & Export
def scene_settings():
    scene = bpy.context.scene
    for key, value in {
        "is_stk_track": "true",
        "name": "Minas Tirith - The White City",
        "code": CODE,
        "track_version": 7,
        "groups": "addons",
        "designer": "hna and Antigravity",
        "music": "minas_tirith.music",
        "screenshot": "screenshot.jpg",
        "sky_type": "box",
        "camera_far": "1600",
        "smooth_normals": "false",
        "default_num_laps": 3,
        "shadows": "true",
        "duringday": "day",
        "sunlensflare": "true",
        "fog": "true",
        "fog_color": "226 202 170",
        "fog_start": "260.0",
        "fog_end": "1450.0",
        "fog_max": "0.35",
        "reverse": "false",
        "precalculate_tangents": "true",
        "start_karts_per_row": "3",
        "start_forwards_distance": "2.2",
        "start_sidewards_distance": "2.2",
        "start_upwards_distance": "0.2",
    }.items():
        scene[key] = value
    for i, side in enumerate(("n", "t", "b", "e", "w", "s"), 1):
        scene[f"sky_texture{i}"] = f"summersky_{side}.jpg"

    # Crisp golden morning sunlight from the East-South-East illuminating all 7 white tiers!
    sun_data = bpy.data.lights.new(PREFIX + "Morning Sun", "SUN")
    sun_data.energy = 4.9
    sun_data.angle = radians(5.5)
    sun_data.color = (1.0, 0.87, 0.68)
    sun = link("Morning Sun", sun_data, "SUN")
    sun.location = (420.0, -240.0, 320.0)
    sun.rotation_euler = (-sun.location).to_track_quat("-Z", "Y").to_euler()
    sun["ambient"] = "112 118 136"
    sun["diffuse"] = "255 232 192"
    sun["specular"] = "255 236 204"

    world = bpy.data.worlds.new(PREFIX + "Gondor Sky")
    scene.world = world
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    grad = nodes.new("ShaderNodeValToRGB")
    grad.color_ramp.elements[0].position = 0.0
    grad.color_ramp.elements[0].color = (0.42, 0.64, 0.86, 1.0)
    grad.color_ramp.elements[1].position = 0.55
    grad.color_ramp.elements[1].color = (0.12, 0.30, 0.56, 1.0)
    texcoord = nodes.new("ShaderNodeTexCoord")
    sep = nodes.new("ShaderNodeSeparateXYZ")
    links.new(texcoord.outputs["Normal"], sep.inputs[0])
    links.new(sep.outputs["Z"], grad.inputs[0])
    links.new(grad.outputs[0], nodes.get("Background").inputs["Color"])
    nodes.get("Background").inputs["Strength"].default_value = 0.72
    scene.render.fps = 25


def render_camera(name, position, target, lens=24.0):
    data = bpy.data.cameras.new(PREFIX + name)
    data.lens = lens
    data.clip_end = 2500.0
    cam = link(name, data, "IGNORE")
    cam.location = Vector(position)
    cam.rotation_euler = (Vector(target) - cam.location).to_track_quat("-Z", "Y").to_euler()
    return cam


def tools_module(name):
    path = str(TOOLS)
    if path not in sys.path:
        sys.path.insert(0, path)
    return __import__(name)


def probe_surfaces(rows):
    """Verify continuous drivable geometry with no holes or height steps."""
    deps = bpy.context.evaluated_depsgraph_get()
    miss_main = []
    for r in rows[:-1]:
        if 43.10 < r.t < 43.90:
            continue
        for lat in (0.0, -3.5, 3.5):
            origin = r.at(lat, 2.5)
            hit, loc, _, _, obj, _ = bpy.context.scene.ray_cast(deps, origin, Vector((0, 0, -1)), distance=6.0)
            if not hit or abs(loc.z - r.at(lat, 0.0).z) > 1.2:
                miss_main.append((round(r.t, 2), lat, obj.name if hit else "NONE",
                                  round(loc.z, 2) if hit else None, round(r.at(lat, 0.0).z, 2)))
    miss_branch = []
    max_step = 0.0
    grade = MainRoadGrade(rows)
    for branch in BRANCHES:
        brows = smooth_branch_rows(branch, 3.0, grade)
        for lat in (0.0, -2.5, 2.5):
            prev_z = None
            for r in brows:
                origin = r.at(lat, 2.5)
                hit, loc, _, _, obj, _ = bpy.context.scene.ray_cast(deps, origin, Vector((0, 0, -1)), distance=6.5)
                if not hit or loc.z > r.at(lat, 0.0).z + 1.5 or loc.z < r.at(lat, 0.0).z - 3.6:
                    miss_branch.append((branch.name, round(r.t, 2), lat, obj.name if hit else "NONE",
                                        round(loc.z, 2) if hit else None, round(r.at(lat, 0.0).z, 2)))
                elif prev_z is not None:
                    step = abs(loc.z - prev_z)
                    if step > max_step:
                        max_step = step
                prev_z = loc.z if hit else None
    print(f"[probe] surface misses: main={len(miss_main)}, branches={len(miss_branch)}, max_branch_step={max_step:.2f} m")
    for item in miss_main[:8]:
        print("  main miss:", item)
    for item in miss_branch[:8]:
        print("  branch miss:", item)
    assert not miss_main and not miss_branch, f"Surface probe failed: main={len(miss_main)}, branches={len(miss_branch)}"


def export_track(stage):
    addon_utils.enable("io_antarctica_scene", default_set=True)
    addon_utils.enable("io_scene_spm", default_set=True)
    bpy.context.preferences.addons["io_antarctica_scene"].preferences.stk_assets_path = str(ASSETS)
    result = bpy.ops.screen.stk_track_export(filepath=str(stage / CODE))
    assert result == {"FINISHED"}, result
    required = ("track.xml", "scene.xml", "quads.xml", "graph.xml", "materials.xml", f"{CODE}_track.spm")
    for name in required:
        assert (stage / name).stat().st_size > 0, name

    music_dir = ROOT / "music"
    if music_dir.is_dir():
        for mf in music_dir.iterdir():
            if mf.suffix in (".music", ".ogg"):
                shutil.copy2(mf, stage / mf.name)

    ring = tools_module("stkexport").check_chain(str(stage / "scene.xml"), ahead=CHAIN_AHEAD)
    print(f"[checks] chain thickened: {len(ring)} groups, each gate arms next {CHAIN_AHEAD}")
    checkqa = tools_module("checkqa")
    rc = checkqa.main(
        ["checkqa", str(stage)],
        verge=GATE_VERGE,
        offsets=6.0,
        apex_top=6.0,
        shortcut_offsets=6.0,
        excursions=(10.0, 14.0),
    )
    if rc != 0:
        raise RuntimeError("checkqa failed — refusing to accept export")


def main():
    RNG.seed(3019)
    scene = bpy.context.scene
    if scene.world and scene.world.name.startswith(PREFIX):
        scene.world = None
    for obj in list(bpy.data.objects):
        if obj.get("mt_generated") or (obj.name in ("Cube", "Camera", "Light") and bpy.data.filepath == ""):
            bpy.data.objects.remove(obj, do_unlink=True)
    for col in (bpy.data.meshes, bpy.data.curves, bpy.data.lights, bpy.data.cameras,
                bpy.data.materials, bpy.data.worlds, bpy.data.actions):
        for block in list(col):
            if block.name.startswith(PREFIX) and not block.users:
                col.remove(block)
    for img in list(bpy.data.images):
        if img.name.startswith("mt_") and not img.users:
            bpy.data.images.remove(img)

    lines, length = sample(4.0)
    print(f"[track] centerline length: {length:.1f} m ({len(lines) - 1} driveline rows)")
    checks_and_driveline(lines)

    rows, _ = sample(2.0)
    stage = ROOT / "export"
    stage.mkdir(parents=True, exist_ok=True)
    m = materials(stage)

    build_road_and_branches(rows, m)
    build_seven_circles_walls(rows, m)
    build_great_prow(m)
    build_citadel(m)
    build_city_and_landscape(rows, m)
    scene_settings()

    bpy.context.view_layer.update()
    probe_surfaces(rows)
    export_track(stage)

    faces = sum(len(o.data.polygons) for o in scene.objects if o.type == "MESH")
    print(f"[mesh] total faces: {faces:,}")

    # Dramatic track-selection screenshot looking up at all 7 tiers + Great Prow + Tower of Ecthelion
    scene.camera = render_camera("TrackPreview", (445.0, -155.0, 148.0), (45.0, 0.0, 108.0), lens=26.0)
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 4
    scene.cycles.use_denoising = True
    scene.render.resolution_x = 960
    scene.render.resolution_y = 540
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "JPEG"
    scene.render.filepath = str(stage / "screenshot.jpg")

    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(ROOT / f"{CODE}.blend"), compress=True)
    bpy.ops.render.render(write_still=True)
    print(f"[done] exported to {stage}")


if __name__ == "__main__":
    main()
