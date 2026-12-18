"""Build and export Rivendell — The Last Homely House in Blender 5.3.

Inspired by J.R.R. Tolkien's watercolor illustration of Rivendell:
- Deep V-shaped Bruinen gorge framed by sheer pale-granite & warm-ochre cliffs
- Jagged snow-capped Misty Mountains towering above the northern valley cleft
- Diverse Elven architecture: The Last Homely House (terracotta roofs & central
  pavilion), terraced cloister villas, slender open-belfry star-spires, airy
  garden rotundas, stone cloister arcades, carved cliffside stairs, and a
  graceful single-arch bridge upstream of the foreground stepped waterfall
- Dynamic 24-segment multi-elevation circuit with curvature banking, Birch
  S-bends, Ochre Cliff switchbacks, Aqueduct dip + boost, High Gorge Skybridge,
  and a signature DRIVE-THROUGH WATERFALL & WET STONE CAVERN GROTTO
- Multi-layered translucent downward-flowing waterfalls with particle mist and
  positional waterfall/river audio
"""
from dataclasses import dataclass
from math import atan2, cos, pi, radians, sin
from pathlib import Path
import random
import struct
import zlib

import addon_utils
import bpy
from mathutils import Vector
import numpy as np


ROOT = Path(__file__).resolve().parent
TOOLS = ROOT.parent.parent / "tools"
CODE = "rivendell"
PREFIX = "Rivendell - "
ASSETS = Path("/usr/share/supertuxkart/data")
RNG = random.Random(1447)
UP = Vector((0, 0, 1))

# Checkline parameters (validated by tools/checkqa.py).
GATE_VERGE = 6.0
CHAIN_AHEAD = 2

# 24-segment closed Catmull-Rom circuit (x, y, z, half_width).
# Valley axis runs South->North along X ~ 0..40; West = pale granite cliffs &
# Homely House; East = golden-ochre cliffs & carved switchbacks.
CONTROLS = (
    # 0..2: Courtyard of the Last Homely House -> Bruinen Single-Arch Bridge
    (-124,   78, 28, 9.0),  # 0: Start/Finish Courtyard (facing East across valley)
    ( -36,   84, 24, 7.6),  # 1: Courtyard Arch -> Bridge approach
    (  54,   90, 20, 6.8),  # 2: Bruinen Single-Arch Bridge (upstream of stepped falls)
    # 3..6: Emerald Meadow & Golden Birch S-Bend (Shortcut 1: Bruinen Ford 3->6)
    ( 142,   62, 15, 7.2),  # 3: East meadow plunge (Birch flats, Shortcut 1 entry)
    ( 248,   94, 17, 7.2),  # 4: Birch S-bend sweeping right
    ( 242,  196, 21, 7.0),  # 5: Birch S-bend sweeping left
    ( 294,  268, 28, 7.0),  # 6: Canyon foothill exit (Shortcut 1 rejoin)
    # 7..12: Ochre Cliff Switchbacks (climb, banked hairpin, aqueduct dip+boost, ridge)
    ( 396,  286, 40, 6.8),  # 7: Ochre cliff climb
    ( 434,  374, 54, 6.8),  # 8: Ochre cliff banked hairpin apex
    ( 352,  436, 65, 6.8),  # 9: Upper ochre terrace (carved cliff stairs beside)
    ( 280,  450, 60, 6.8),  # 10: Aqueduct dip & boost trough
    ( 256,  526, 73, 6.8),  # 11: Forested emerald ridge surge
    ( 186,  578, 84, 7.2),  # 12: High Cloister Overlook (villas & star-spires)
    # 13..15: High Terraces & Gorge Skybridge (Misty Mountains vista ahead!)
    (  84,  588, 92, 7.2),  # 13: North Terrace vista
    ( -20,  540, 94, 6.8),  # 14: High Gorge Skybridge spanning canyon head
    (-134,  556, 86, 7.0),  # 15: West Citadel pale-granite cliffs
    # 16..19: West Cliff Plunge -> GRAND WATERFALL PASS-THROUGH & WET STONE GROTTO
    (-248,  496, 72, 7.0),  # 16: West cliff promenade plunge
    (-316,  394, 57, 7.0),  # 17: Waterfall approach ledge -> Entry Curtain at ~17.56
    (-280,  288, 44, 6.8),  # 18: WATERFALL GROTTO (wet cobbles + boost -> Exit ~18.64)
    (-348,  190, 32, 7.0),  # 19: Post-waterfall sun burst (Shortcut 2 entry)
    # 20..23: Lower Gorge Cascade Sweep -> Foreground Falls Meadow -> Lantern Colonnade
    (-372,   80, 21, 7.2),  # 20: Lower west pale-cliff bend
    (-324,  -22, 15, 7.2),  # 21: Foreground valley meadow (stepped waterfall vista)
    (-228,  -50, 17, 7.5),  # 22: South birch sweeper + boost pad (Shortcut 2 rejoin)
    (-178,   26, 23, 8.2),  # 23: Lantern Colonnade climb into Homely House Courtyard
    (-124,   78, 28, 9.0),  # 24 == 0
)
N_SEG = len(CONTROLS) - 1

# Signature feature intervals along parameter t in [0, N_SEG).
BRIDGE_LOW = (1.58, 2.62)       # Bruinen Single-Arch Bridge
BRIDGE_HIGH = (13.38, 14.92)    # High Gorge Skybridge
GROTTO_RANGE = (17.56, 18.64)   # Drive-through Waterfall Cavern Grotto
WET_ROAD_RANGE = (17.36, 18.92) # Wet splashing cobblestones through falls & grotto
BOOST_SPANS = (
    (10.05, 10.35),  # Aqueduct trough launch up forested ridge
    (18.14, 18.42),  # Inside Waterfall Grotto launching through exit curtain!
    (22.15, 22.45),  # Valley straight launch up Lantern Colonnade
)


def blend(a, b, t):
    return a + (b - a) * t


def fade(a, b, x):
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def in_span(t, span):
    return span[0] <= t <= span[1]


def point(t):
    t %= N_SEG
    i = int(t)
    q = t - i
    a, b, c, d = (Vector(CONTROLS[(i + j) % N_SEG][:3]) for j in (-1, 0, 1, 2))
    return (
        2 * b
        + (-a + c) * q
        + (2 * a - 5 * b + 4 * c - d) * q * q
        + (-a + 3 * b - 3 * c + d) * q * q * q
    ) / 2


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


def _banking_mask(t):
    """Smoothly zero banking on start grid, bridges, grotto, and branch junctions."""
    flat_zones = (
        (0.0, 1.15), (22.85, 24.0),
        (1.50, 2.70), (2.75, 3.30), (5.70, 6.25),
        (13.30, 15.00), (17.45, 18.75),
        (18.75, 19.30), (21.70, 22.25),
    )
    mask = 1.0
    for a, b in flat_zones:
        if a <= t <= b:
            return 0.0
        dist = min(abs(t - a), abs(t - b))
        if dist < 0.35:
            mask = min(mask, fade(0.0, 0.35, dist))
    return mask


def row(t):
    t_mod = t % N_SEG
    p = point(t_mod)
    p_prev = point(t_mod - 0.002)
    p_next = point(t_mod + 0.002)
    direction = p_next - p_prev
    direction.z = 0
    direction.normalize()
    left = UP.cross(direction)

    # Smooth curvature-proportional banking (outer edge lifts on corners).
    f_prev = point(t_mod - 0.02) - point(t_mod - 0.04)
    f_next = point(t_mod + 0.04) - point(t_mod + 0.02)
    f_prev.z = 0
    f_next.z = 0
    f_prev.normalize()
    f_next.normalize()
    ds = (point(t_mod + 0.03) - point(t_mod - 0.03)).xy.length
    curvature = (f_next - f_prev).dot(left) / max(ds, 1e-4)
    bank = max(-0.085, min(0.085, -curvature * 3.1)) * _banking_mask(t_mod)

    i = int(t_mod)
    width = blend(CONTROLS[i][3], CONTROLS[min(i + 1, N_SEG)][3], t_mod - i)
    return Row(t, p, direction, left, width, bank)


def sample(step):
    """Sample by arc length, preserving exact control stations & feature transitions."""
    from bisect import bisect_left

    samples = [0.0]
    length = [0.0]
    previous = point(0)
    steps_fine = N_SEG * 200
    for i in range(1, steps_fine + 1):
        t = i / 200
        p = point(t)
        samples.append(t)
        length.append(length[-1] + (p - previous).length)
        previous = p

    specials = set(float(i) for i in range(N_SEG + 1))
    for span in (BRIDGE_LOW, BRIDGE_HIGH, GROTTO_RANGE, WET_ROAD_RANGE, *BOOST_SPANS):
        specials.update(span)
    result = set(specials)
    total_n = round(length[-1] / step)
    for i in range(1, total_n):
        distance = i * length[-1] / total_n
        k = bisect_left(length, distance)
        t = blend(
            samples[k - 1],
            samples[k],
            (distance - length[k - 1]) / max(length[k] - length[k - 1], 1e-9),
        )
        if all(abs(t - s) > 0.008 for s in specials):
            result.add(t)
    return [row(t) for t in sorted(result)], length[-1]


@dataclass(frozen=True)
class Branch:
    name: str
    start: float
    end: float
    width: float
    hidden: bool
    surface: str
    waypoints: tuple = ()

    def point(self, t):
        knots = [
            (self.start, point(self.start)),
            *[(s, Vector(p)) for s, p in self.waypoints],
            (self.end, point(self.end)),
        ]
        for i, ((a, p), (b, q)) in enumerate(zip(knots, knots[1:])):
            if t <= b or i == len(knots) - 2:
                g = (t - a) / (b - a)

                def tangent(j):
                    if j == 0 or j == len(knots) - 1:
                        st = knots[j][0]
                        return (point(st + 0.001) - point(st - 0.001)) / 0.002
                    left_k, far_k = knots[j - 1], knots[j + 1]
                    return (far_k[1] - left_k[1]) / (far_k[0] - left_k[0])

                d = tangent(i) * (b - a)
                e = tangent(i + 1) * (b - a)
                return (
                    (2 * g**3 - 3 * g * g + 1) * p
                    + (g**3 - 2 * g * g + g) * d
                    + (-2 * g**3 + 3 * g * g) * q
                    + (g**3 - g * g) * e
                )
        raise ValueError(t)

    def row(self, t):
        p = self.point(t)
        direction = self.point(min(self.end, t + 0.001)) - self.point(max(self.start, t - 0.001))
        direction.z = 0
        direction.normalize()
        return Row(t, p, direction, UP.cross(direction), self.width, 0.0)

    def rows(self, spacing):
        from bisect import bisect_left

        ts = [blend(self.start, self.end, i / 300) for i in range(301)]
        pts = [self.point(t) for t in ts]
        distances = [0.0]
        for a, b in zip(pts, pts[1:]):
            distances.append(distances[-1] + (b - a).length)
        count = max(2, round(distances[-1] / spacing))
        out = [self.row(self.start)]
        for i in range(1, count):
            s = i * distances[-1] / count
            j = bisect_left(distances, s)
            f = (s - distances[j - 1]) / max(distances[j] - distances[j - 1], 1e-9)
            out.append(self.row(blend(ts[j - 1], ts[j], f)))
        out.append(self.row(self.end))
        return out


BRANCHES = (
    # Shortcut 1: Splashing stone causeway ford cutting inside the Birch S-bend
    Branch(
        "Bruinen Ford",
        3.0,
        6.0,
        4.8,
        True,
        "ford_stone",
        waypoints=((4.0, (192, 134, 15.5)), (5.0, (216, 212, 21.5))),
    ),
    # Shortcut 2: Mossy cliff-shelf shortcut ducking behind a side waterfall
    Branch(
        "Cascade Ledge",
        19.0,
        22.0,
        4.8,
        True,
        "wood_deck",
        waypoints=((20.0, (-302, 102, 24.8)), (21.0, (-262, 16, 17.0))),
    ),
)


def link(name, data=None, kind="NONE"):
    obj = bpy.data.objects.new(PREFIX + name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj["rivendell_generated"] = True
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
    check_locations = [(f"star{i}", float(i)) for i in range(1, N_SEG)]
    line_rows = rows[:-1]
    drive = make_ladder("Main driveline", line_rows, "MAIN-DRIVELINE")
    drive["activate"] = check_locations[0][0]
    for branch in BRANCHES:
        samples = branch.rows(3.9)
        bdrive = make_ladder(branch.name + " driveline", samples, "DRIVELINE")
        if branch.hidden:
            bdrive["invisible"] = "true"
            bdrive["ai_ignore"] = "true"
        base_length = sum(
            (b.p - a.p).length
            for a, b in zip([row(r.t) for r in samples], [row(r.t) for r in samples[1:]])
        )
        length = sum((b.p - a.p).length for a, b in zip(samples, samples[1:]))
        print(f"[branch] {branch.name}: {length:.1f} m vs {base_length:.1f} m on main (saves {base_length - length:.1f} m)")

    for index, (name, t) in enumerate(check_locations):
        next_group = check_locations[index + 1][0] if index + 1 < len(check_locations) else "lap"
        check_rows = [(name, row(t))]
        for branch in BRANCHES:
            if branch.start < t < branch.end:
                alternate = branch.row(t)
                offset = abs((alternate.p - row(t).p).dot(row(t).left))
                if offset > row(t).width * 0.85:
                    check_rows.append((f"{name} via {branch.name}", alternate))
        for label, r in check_rows:
            check = edge_mesh(
                label,
                [r.at(s * (r.width + GATE_VERGE), 0.06) for s in (1, -1)],
                [(0, 1)],
                "CHECK",
            )
            check["name"], check["activate"] = name, next_group


class Geometry:
    """Collect textured faces for one static section or animated layer."""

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
            uv = [(p[a] / 4, p[b] / 4) for p in pts]
        self.uv.append(uv)

    def prism(self, lower, upper, mat, top=None):
        self.face(list(reversed(lower)), mat)
        self.face(upper, top or mat)
        for i in range(len(lower)):
            j = (i + 1) % len(lower)
            self.face([lower[i], lower[j], upper[j], upper[i]], mat)

    def box(self, center, size, mat, yaw=0.0, top=None, bevel=0.0):
        sx, sy, sz = (s / 2 for s in size)
        origin = Vector(center)
        x = Vector((cos(yaw), sin(yaw), 0))
        y = UP.cross(x)
        bevel = min(bevel, sx * 0.35, sy * 0.35, sz * 0.35)
        if bevel <= 0:
            base = [origin + x * a + y * b for a, b in ((-sx, -sy), (sx, -sy), (sx, sy), (-sx, sy))]
            self.prism([p - UP * sz for p in base], [p + UP * sz for p in base], mat, top)
            return

        def ring(height, inset):
            w, d = sx - inset, sy - inset
            corner = bevel - inset * 0.66
            pts = [
                (-w + corner, -d), (w - corner, -d), (w, -d + corner), (w, d - corner),
                (w - corner, d), (-w + corner, d), (-w, d - corner), (-w, -d + corner),
            ]
            return [origin + x * a + y * b + UP * height for a, b in pts]

        rings = (ring(-sz, bevel), ring(-sz + bevel, 0), ring(sz - bevel, 0), ring(sz, bevel))
        self.face(rings[0][::-1], mat)
        for lower, upper in zip(rings, rings[1:]):
            for i in range(8):
                j = (i + 1) % 8
                self.face([lower[i], lower[j], upper[j], upper[i]], mat)
        self.face(rings[-1], top or mat)

    def cylinder(self, center, radius, depth, material, segments=10, axis=UP, cap=None):
        center = Vector(center)
        segments = segments if segments <= 4 else max(8, segments)
        axis = Vector(axis).normalized()
        x = axis.cross((0, 1, 0)).normalized()
        if x.length < 0.1:
            x = axis.cross((1, 0, 0)).normalized()
        y = axis.cross(x)
        ring = [
            center + radius * (x * cos(2 * pi * i / segments) + y * sin(2 * pi * i / segments))
            for i in range(segments)
        ]
        self.prism([p - axis * depth * 0.5 for p in ring], [p + axis * depth * 0.5 for p in ring], material, cap)

    def beam(self, a, b, width, mat):
        a, b = Vector(a), Vector(b)
        diff = b - a
        if diff.length < 1e-4:
            return
        direction = diff.normalized()
        x = direction.cross(UP).normalized()
        if x.length < 0.1:
            x = Vector((1, 0, 0))
        y = direction.cross(x)
        offsets = [(x * i + y * j) * width / 2 for i, j in [(-1, -1), (1, -1), (1, 1), (-1, 1)]]
        self.prism([a + v for v in offsets], [b + v for v in offsets], mat)

    def build(self, name, kind="NONE"):
        if not self.faces:
            return None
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


def write_png(path, pixels):
    """Write 8-bit RGB (H,W,3) or RGBA (H,W,4) PNG."""
    h, w, ch = pixels.shape
    color_type = 6 if ch == 4 else 2

    def chunk(tag, value):
        return struct.pack(">I", len(value)) + tag + value + struct.pack(">I", zlib.crc32(tag + value))

    raw = b"".join(b"\0" + r.tobytes() for r in pixels)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, color_type, 0, 0, 0)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


def materials(directory):
    """Generate tileable sRGB and RGBA textures + STK/Blender materials."""
    size = 512
    y, x = np.mgrid[:size, :size]
    u, v = x / size, y / size
    random_pixels = np.random.default_rng(725)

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
    weather = cloud(5, 12) * 0.52 + cloud(11, 88) * 0.31 + cloud(23, 7) * 0.17
    grit = weather * 12 + noise + cloud(42, 28) * 4.5
    wave = cloud(4, 33) * 2 + cloud(9, 19) * 3

    def make(name, rgb, pattern="grain", alpha=None, roughness=0.84, metallic=0.0, **props):
        shade = grit.copy()
        relief = grit * 0.19
        tint = np.zeros((size, size, 3))

        if pattern in ("brick", "pave", "wetpave", "ford"):
            columns, rows_c = (4, 8) if pattern == "brick" else (9, 8)
            ry = v * rows_c + weather * 0.065
            column = u * columns + (np.floor(ry) % 2) * 0.5 + weather * 0.045
            px, py = column % 1, ry % 1
            distance = np.minimum(np.minimum(px, 1 - px), np.minimum(py, 1 - py))
            bevel = np.clip((distance - 0.015) / 0.095, 0, 1)
            mortar = distance < (0.034 if pattern == "brick" else 0.048)
            cell = np.sin(np.floor(column) * 7.31 + np.floor(ry) * 19.17)
            fracture = np.abs(np.sin(2 * pi * (11 * u - 17 * v) + cloud(8, 55) * 5)) < 0.048
            shade = grit * 0.88 + cell * 13 + bevel * 12 - mortar * 48 - (fracture & (weather > 0.45)) * 20
            relief = bevel * 16 + grit * 0.26
            if pattern in ("wetpave", "ford"):
                puddle = np.clip(cloud(7, 91) * 0.9 + 0.35, 0, 1)
                ripple = np.sin(2 * pi * (v * 9 + u * 2 + cloud(6, 41) * 0.3))
                shade += puddle * (ripple * 8 - 10)
                tint += puddle[:, :, None] * np.array([-16, 10, 22])
                if pattern == "ford":
                    # Frothy turquoise water streaming between rounded stepping stones
                    stream = mortar | (distance < 0.12)
                    tint += stream[:, :, None] * np.array([-32, 34, 48])
                    shade += stream * (16 + ripple * 12)
            else:
                tint += (np.maximum(0, weather - 0.25) * 1.6)[:, :, None] * np.array([-6, 6, -9])
            if name == "pave":
                dx, dy = u - 0.5, v - 0.5
                radius = np.hypot(dx, dy)
                angle = np.arctan2(dy, dx)
                inlay = (np.abs(radius - 0.185 - 0.115 * np.cos(angle * 8)) < 0.008) | (
                    np.abs(radius - 0.34) < 0.005
                )
                tint += inlay[:, :, None] * np.array([28, 12, -22])
                relief -= inlay * 1.6

        elif pattern in ("roof", "wood"):
            pitch = 10 if pattern == "roof" else 4
            course = v * 11 + wave * 0.015
            px = (u * pitch + 0.5 * (np.floor(course) % 2) + 0.014 * np.sin(v * 2 * pi)) % 1
            stripe = np.sin(2 * pi * (u * pitch * 9 + 0.35 * cloud(6, 24))) + np.sin(
                2 * pi * (u * pitch * 17 + wave * 0.28)
            )
            if pattern == "wood":
                px = (u * pitch + 0.011 * cloud(4, 2)) % 1
            shade = grit * 0.72 + stripe * 3 - (px < 0.045) * 32 + np.sin(2 * pi * px) * 4
            relief = np.clip(px / 0.12, 0, 1) * 7 + grit * 0.16 + stripe * 0.6
            if pattern == "roof":
                shade += (
                    (course % 1 < 0.10) * -32
                    + (course % 1) * 10
                    + np.sin(np.floor(course) * 8.2 + np.floor(u * pitch) * 9.4) * 11
                )
                scallop = np.abs(course % 1 - 0.62 - 0.26 * np.sin(pi * px))
                shade += (scallop < 0.036) * -44 + (np.abs(scallop - 0.052) < 0.017) * 20
                relief += (course % 1) * 10 - (scallop < 0.05) * 4
            else:
                knot = np.hypot((u - 0.375) * 3, v - 0.45)
                grain = np.sin(2 * pi * (u * 96 + wave * 0.38 + knot * 14 * np.exp(-knot * 8)))
                shade += grain * 10 + np.sin(knot * 370) * np.exp(-knot * 14) * 28
                relief += grain * 0.9

        elif pattern == "birch":
            # Pale silver-white bark with dark horizontal lenticel streaks & subtle peeling
            bands = np.sin(2 * pi * (v * 28 + 0.12 * cloud(8, 31)))
            lenticel = (np.abs(bands) > 0.91) & (cloud(18, 77) > -0.15)
            knot_scar = np.exp(-((u - 0.5) ** 2 * 45 + (v - 0.35) ** 2 * 180)) + np.exp(
                -((u - 0.2) ** 2 * 60 + (v - 0.75) ** 2 * 160)
            )
            shade = grit * 0.55 - lenticel * 128 - knot_scar * 110 + cloud(12, 5) * 10
            relief = -6.0 * lenticel - knot_scar * 5.0 + grit * 0.18

        elif pattern == "strata":
            # Dramatic vertical & diagonal cleft fractures like Tolkien's granite/ochre cliffs
            beds = np.sin(2 * pi * (2.5 * v + 0.55 * u + weather * 0.42))
            vertical_cracks = np.abs(np.sin(2 * pi * (6 * u + 0.45 * cloud(7, 29)))) < 0.055
            veins = np.sin(2 * pi * (7 * u + 11 * v + 0.52 * cloud(5, 29)))
            split = np.exp(-np.abs(veins) * 36) * (weather > 0.08)
            pebble = np.clip(cloud(64, 101) * 1.1 + cloud(26, 44) * 0.55 - 0.9, 0, 1)
            crag = np.sin(2 * pi * (5 * u - 3 * v + 0.30 * cloud(6, 17))) * np.exp(-3 * (weather - 0.1) ** 2)
            shade = grit * 1.25 + beds * 11 - split * 28 - vertical_cracks * 34 + pebble * 18 + crag * 12
            relief = grit * 0.42 + beds * 2.8 - split * 3.2 - vertical_cracks * 5.5 + pebble * 6.0
            tint += (np.maximum(0, crag + 0.2))[:, :, None] * np.array([9, 6, 1])

        elif pattern == "soil":
            stones = np.clip(cloud(39, 81) * 0.85 + cloud(16, 12) * 0.26 - 0.84, 0, 1)
            blades = np.abs(np.sin(2 * pi * (u * 210 + 0.22 * cloud(30, 9)))) * np.abs(
                np.sin(2 * pi * (v * 196 + 0.22 * cloud(24, 13)))
            )
            tufts = np.clip(cloud(92, 71) * 0.82 + cloud(44, 33) * 0.42 - 0.62, 0, 1)
            shade = grit * 1.2 + stones * 28 + blades * 10 + tufts * 14
            relief = grit * 0.28 + stones * 6 + blades * 2.2 + tufts * 3.0
            tint += weather[:, :, None] * np.array([-8, 9, 2])
            tint += tufts[:, :, None] * np.array([-10, 16, -6])
            if name == "meadow":
                # Subtle wildflower flecks (white & golden daisies) across emerald meadow
                fl_w = cloud(110, 211) > 1.78
                fl_y = cloud(120, 317) > 1.82
                tint += fl_w[:, :, None] * np.array([125, 118, 108])
                tint += fl_y[:, :, None] * np.array([145, 118, -10])
            if name in ("amber", "ochre", "scarlet", "green", "birch_leaf", "moss"):
                for k in range(3):
                    a = (u * 17 + v * (5 - k * 5) + weather * 0.22 + k * 0.31) % 1 - 0.5
                    b = (v * 10 - u * (3 + k) + weather * 0.19 + k * 0.57) % 1 - 0.5
                    width_l = (0.43 - np.abs(b)) * (0.83 + np.abs(b)) + 0.03 * np.sin(b * 88)
                    blade = np.abs(a) < width_l
                    shade += blade * (17 - 64 * np.abs(a) - 22 * (a < 0) + 14 * (np.abs(a) < 0.024))
                    relief += blade * (1.4 - np.abs(a) * 3)

        elif pattern == "boost":
            # Crisp glowing golden-emerald Elven chevron boost strip pointing along +v
            phase_c = (v * 3.0 - np.abs(u - 0.5) * 3.2) % 1.0
            chev_band = (phase_c > 0.32) & (phase_c < 0.72)
            chev_core = (phase_c > 0.44) & (phase_c < 0.60)
            edge_gold = (u < 0.09) | (u > 0.91)
            shade = grit * 0.35 + chev_band * 48 + chev_core * 42 - (~chev_band) * 28
            tint += chev_band[:, :, None] * np.array([15, 72, 54]) + chev_core[:, :, None] * np.array([70, 68, 25]) + edge_gold[:, :, None] * np.array([105, 72, -32])
            relief = chev_band * 3.5 + chev_core * 2.5

        elif pattern == "rapids":
            # Turquoise-blue rushing Bruinen river with white foam streaks along V (downstream)
            s1 = np.sin(2 * pi * (u * 9 + 0.22 * np.sin(2 * pi * v * 2) + cloud(8, 61) * 0.38))
            s2 = np.sin(2 * pi * (u * 19 + v * 3 + cloud(16, 83) * 0.45))
            foam_streak = np.clip((s1 * 0.55 + s2 * 0.45) - 0.35, 0, 1) ** 1.4
            turbulence = np.clip(cloud(14, 97) * 0.5 + 0.3, 0, 1)
            shade = grit * 0.28 + s1 * 12 + foam_streak * 95
            tint += foam_streak[:, :, None] * np.array([92, 86, 76]) + turbulence[:, :, None] * np.array([-8, 12, 16])
            relief = s1 * 1.4 + foam_streak * 2.2

        elif pattern in ("wfall_core", "wfall_foam", "wfall_mist", "wfall_curtain"):
            # Anisotropic vertically-stretched falling water filaments (high U freq, long V streaks)
            edge_u = np.clip(np.minimum(u, 1.0 - u) / 0.13, 0.0, 1.0)
            edge_u = edge_u * edge_u * (3.0 - 2.0 * edge_u)
            # Anisotropic streak noise: stretched 5x vertically so water clearly pours straight down
            def vstreak(nx, ny, seed):
                grid = np.random.default_rng(seed).normal(0, 1, (ny, nx))
                xx, yy = x * nx / size, y * ny / size
                ix, iy = xx.astype(int), yy.astype(int)
                fx, fy = xx - ix, yy - iy
                fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
                ab = blend(grid[iy, ix], grid[iy, (ix + 1) % nx], fx)
                cd = blend(grid[(iy + 1) % ny, ix], grid[(iy + 1) % ny, (ix + 1) % nx], fx)
                return blend(ab, cd, fy)

            s_broad = np.clip(vstreak(28, 5, 17) * 0.55 + 0.50, 0, 1)
            s_fine = np.clip(vstreak(64, 10, 53) * 0.60 + 0.45, 0, 1)
            s_spark = np.clip(vstreak(96, 18, 89) * 0.70 + 0.32, 0, 1)
            rib = 0.5 + 0.5 * np.sin(2 * pi * (u * 16 + 0.015 * np.sin(2 * pi * v * 2) + s_broad * 0.12))
            bright = np.clip(s_broad * 0.45 + s_fine * 0.40 + rib * 0.28, 0, 1)

            if pattern == "wfall_core":
                shade = bright * 74 + s_spark * 22 + noise * 1.5 - 22
                tint += (bright ** 1.8)[:, :, None] * np.array([82, 68, 52])
                a_ch = np.clip((0.56 + 0.38 * bright) * edge_u, 0.0, 0.94)
            elif pattern == "wfall_foam":
                lace = np.clip((s_fine * 0.58 + s_spark * 0.52) - 0.34, 0, 1) ** 1.2
                shade = lace * 72 + 18 + noise * 1.5
                tint += lace[:, :, None] * np.array([34, 30, 26])
                a_ch = np.clip(lace * 0.92 * edge_u, 0.0, 0.88)
            elif pattern == "wfall_curtain":
                # Drive-through veil: crisp sparkling vertical falling strands, readable center alpha
                veil = np.clip(s_broad * 0.42 + s_fine * 0.42 + s_spark * 0.30, 0, 1)
                shade = veil * 72 + 14 + noise * 1.2
                tint += (veil ** 1.4)[:, :, None] * np.array([68, 60, 52])
                a_ch = np.clip((0.18 + 0.46 * veil) * (0.45 + 0.55 * edge_u), 0.14, 0.62)
            else:  # wfall_mist
                billow = np.clip(vstreak(14, 6, 88) * 0.5 + cloud(10, 23) * 0.35 + 0.42, 0, 1)
                shade = billow * 34 + 14
                a_ch = np.clip(billow * 0.40 * edge_u, 0.0, 0.42)
            alpha = (a_ch * 255).astype(np.uint8)

        elif pattern == "pool_foam":
            dx, dy = u - 0.5, v - 0.5
            r = np.hypot(dx, dy) * 2.0
            ang = np.arctan2(dy, dx)
            ring_w = 0.5 + 0.5 * np.sin(r * 14.0 + cloud(10, 63) * 2.5 + np.sin(ang * 5) * 0.7)
            falloff = np.clip(1.0 - r, 0.0, 1.0) ** 0.75
            foam = np.clip((ring_w * 0.65 + cloud(18, 49) * 0.35 + 0.25) * falloff, 0, 1)
            shade = foam * 48 + 10
            alpha = (np.clip(foam * 0.88, 0, 0.88) * 255).astype(np.uint8)

        rgb_arr = np.clip(np.asarray(rgb)[None, None, :] + shade[:, :, None] + tint, 0, 255).astype(np.uint8)
        if alpha is not None:
            pixels = np.concatenate([rgb_arr, alpha[:, :, None]], axis=2)
        else:
            pixels = rgb_arr

        path = directory / f"rivendell_{name}.png"
        write_png(path, pixels)

        mat = bpy.data.materials.new(PREFIX + name)
        mat.use_nodes = True
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        node = mat.node_tree.nodes.new("ShaderNodeTexImage")
        node.image = bpy.data.images.load(str(path))
        node.image.pack()
        mat.node_tree.links.new(node.outputs["Color"], bsdf.inputs["Base Color"])

        is_alpha = alpha is not None or props.get("shader") in ("alphablend", "additive")
        if is_alpha:
            mat.node_tree.links.new(node.outputs["Alpha"], bsdf.inputs["Alpha"])
            mat.blend_method = "BLEND"

        # Normal maps only for solid PBR materials (never for non-PBR alphablend/unlit)
        if (
            not is_alpha
            and props.get("shader") != "unlit"
            and pattern in {"brick", "pave", "wetpave", "ford", "roof", "wood", "birch", "strata", "soil", "rapids", "boost"}
        ):
            slopes = np.stack(
                (
                    (np.roll(relief, 1, 1) - np.roll(relief, -1, 1)) * 0.12,
                    (np.roll(relief, -1, 0) - np.roll(relief, 1, 0)) * 0.12,
                    np.ones_like(relief),
                ),
                axis=2,
            )
            slopes /= np.linalg.norm(slopes, axis=2, keepdims=True)
            normal_name = f"rivendell_{name}_normal.png"
            write_png(directory / normal_name, np.clip((slopes * 0.5 + 0.5) * 255, 0, 255).astype(np.uint8))
            props["normal_map"] = normal_name
            props.setdefault("shader", "solid")
            detail = mat.node_tree.nodes.new("ShaderNodeTexImage")
            detail.label = "Surface relief"
            detail.image = bpy.data.images.load(str(directory / normal_name))
            detail.image.colorspace_settings.name = "Non-Color"
            detail.image.pack()
            normal = mat.node_tree.nodes.new("ShaderNodeNormalMap")
            normal.inputs["Strength"].default_value = 0.65
            mat.node_tree.links.new(detail.outputs["Color"], normal.inputs["Color"])
            mat.node_tree.links.new(normal.outputs["Normal"], bsdf.inputs["Normal"])

        mat.diffuse_color = tuple((c / 255) ** 2.2 for c in rgb) + (1.0,)
        bsdf.inputs["Roughness"].default_value = roughness
        bsdf.inputs["Metallic"].default_value = metallic
        if props.get("shader") == "unlit" or name in ("window", "crystal", "booster"):
            mat.node_tree.links.new(node.outputs["Color"], bsdf.inputs["Emission Color"])
            bsdf.inputs["Emission Strength"].default_value = 0.85 if name in ("window", "crystal") else 0.45
        if is_alpha and pattern.startswith("wfall"):
            # Subtle sunlit sheen on translucent water curtains in Cycles renders
            mat.node_tree.links.new(node.outputs["Color"], bsdf.inputs["Emission Color"])
            bsdf.inputs["Emission Strength"].default_value = 0.22
        for key, value in props.items():
            mat[key] = value
        return mat

    return {
        # Roads & driveable surfaces
        "pave": make("pave", (188, 174, 148), "pave", high_adhesion="true"),
        "bridge_deck": make("bridge_deck", (202, 194, 176), "brick", high_adhesion="true"),
        "wetpave": make(
            "wetpave", (112, 126, 134), "wetpave", roughness=0.22,
            high_adhesion="true",
            particle="true", particle_base="splash.xml", particle_condition="drive skid",
            use_sfx="true", sfx_filename="splash.ogg", sfx_min_speed=4.0, sfx_max_speed=22.0,
            sfx_min_pitch=0.85, sfx_max_pitch=1.25, sfx_positional="true", sfx_rolloff=0.14,
        ),
        "ford_stone": make(
            "ford_stone", (128, 146, 142), "ford", roughness=0.25,
            high_adhesion="true",
            particle="true", particle_base="splash.xml", particle_condition="drive skid",
            use_sfx="true", sfx_filename="splash.ogg", sfx_min_speed=3.0, sfx_max_speed=20.0,
            sfx_min_pitch=0.85, sfx_max_pitch=1.25, sfx_positional="true", sfx_rolloff=0.14,
        ),
        "wood_deck": make("wood_deck", (124, 92, 66), "wood", high_adhesion="true"),
        "booster": make(
            "booster", (78, 172, 142), "boost", roughness=0.32,
            zipper="true", zipper_duration=1.8, zipper_max_speed_increase=13.5,
            zipper_fade_out_time=1.0, zipper_speed_gain=5.5, zipper_min_speed=22.0,
        ),
        # Multi-layered downward-scrolling translucent waterfalls & river rapids
        "wfall_core": make(
            "wfall_core", (124, 198, 214), "wfall_core", roughness=0.18,
            shader="alphablend", ignore="true",
        ),
        "wfall_foam": make(
            "wfall_foam", (228, 244, 248), "wfall_foam", roughness=0.25,
            shader="alphablend", ignore="true",
        ),
        "wfall_mist": make(
            "wfall_mist", (218, 238, 244), "wfall_mist", roughness=0.50,
            shader="alphablend", ignore="true",
        ),
        "wfall_curtain": make(
            "wfall_curtain", (164, 222, 235), "wfall_curtain", roughness=0.20,
            shader="alphablend", ignore="true",
        ),
        "pool_foam": make(
            "pool_foam", (226, 242, 246), "pool_foam", roughness=0.35,
            shader="alphablend", ignore="true",
        ),
        "rapids": make("rapids", (78, 152, 168), "rapids", roughness=0.20, reset="true"),
        # Tolkien cliff & valley terrain materials
        "cliff_pale": make("cliff_pale", (196, 198, 194), "strata"),     # Sheer pale white-grey granite
        "cliff_mid": make("cliff_mid", (142, 148, 149), "strata"),       # Cool canyon grey stone
        "cliff_ochre": make("cliff_ochre", (196, 148, 86), "strata"),    # Warm golden-ochre cliffs
        "cliff_wet": make("cliff_wet", (74, 86, 84), "strata", roughness=0.35),
        "snow": make("snow", (236, 240, 244), "strata", roughness=0.65),
        "meadow": make("meadow", (98, 142, 68), "soil"),                 # Lush emerald wildflower meadow
        "grass2": make("grass2", (128, 158, 76), "soil"),                # Sunlit upper ridge grass
        "moss": make("moss", (76, 114, 58), "soil"),
        "sandbank": make("sandbank", (212, 174, 102), "soil"),           # Golden-ochre Bruinen sand banks
        # Diversified Rivendell architecture materials
        "limestone": make("limestone", (228, 220, 200), "brick"),        # Cream/ivory carved walls
        "plaster": make("plaster", (236, 224, 194), "grain"),            # Warm stucco upper stories
        "stone": make("stone", (156, 158, 152), "brick"),                # Weathered pale ashlar stone
        "trim": make("trim", (206, 204, 190), "brick"),                  # Bright carved stone trim
        "terracotta": make("terracotta", (174, 72, 52), "roof"),         # Tolkien's red-tiled Homely House!
        "teal": make("teal", (68, 122, 122), "roof"),                    # Patinated verdigris copper
        "copper": make("copper", (98, 146, 126), "roof"),                # Pale sage copper roof
        "slate": make("slate", (82, 96, 112), "roof"),                   # Mountain blue-slate roof
        "wood": make("wood", (104, 74, 52), "wood"),
        "beam": make("beam", (72, 52, 40), "wood"),
        "brass": make("brass", (184, 142, 66), "grain", roughness=0.28, metallic=0.35),
        "jade": make("jade", (58, 116, 94), "brick"),
        "window": make("window", (245, 186, 92), "grain", shader="unlit"),
        "crystal": make("crystal", (132, 224, 242), "strata", shader="unlit"),
        "white": make("white", (238, 236, 218), "grain", shader="unlit"),
        # Flora: silver birches, alpine conifers, golden-autumn maples, wildflowers
        "birch_bark": make("birch_bark", (226, 224, 214), "birch"),
        "birch_leaf": make("birch_leaf", (156, 186, 86), "soil"),
        "green": make("green", (74, 118, 56), "soil"),
        "amber": make("amber", (228, 154, 46), "soil"),
        "ochre": make("ochre", (244, 196, 68), "soil"),
        "scarlet": make("scarlet", (186, 74, 36), "soil"),
        "wildflower": make("wildflower", (246, 226, 108), "grain"),
    }


def strip(g, a, b, lower, upper, mat, height=0.0):
    g.face(
        [a.at(lower(a), height), a.at(upper(a), height), b.at(upper(b), height), b.at(lower(b), height)][::-1],
        mat,
    )


class MainRoadGrade:
    def __init__(self, rows):
        self.rows = rows
        self.starts = np.array([(r.p.x, r.p.y) for r in rows[:-1]])
        ends = np.array([(r.p.x, r.p.y) for r in rows[1:]])
        self.directions = ends - self.starts
        self.length_squared = (self.directions ** 2).sum(axis=1)

    def at(self, p):
        relative = (p.x, p.y) - self.starts
        fractions = np.clip((relative * self.directions).sum(axis=1) / self.length_squared, 0, 1)
        across = relative - self.directions * fractions[:, None]
        distances = (across ** 2).sum(axis=1)
        i = int(distances.argmin())
        a, b = self.rows[i : i + 2]
        fraction = fractions[i]
        lateral = float(across[i, 0] * a.left.x + across[i, 1] * a.left.y)
        width = blend(a.width, b.width, fraction)
        height = blend(a.p.z, b.p.z, fraction) + lateral * blend(a.crossfall, b.crossfall, fraction)
        return distances[i] ** 0.5 - width, height


def branch_surfaces(m, main_rows):
    grade = MainRoadGrade(main_rows)
    for branch in BRANCHES:
        rows = branch.rows(1.35)
        deck, base = Geometry(), Geometry()

        def vertex(r, fraction):
            p = r.at(fraction * (r.width + 1.8))
            distance, height = grade.at(p)
            p.z = blend(height - 0.10, p.z, fade(2.0, 20.0, distance))
            return p

        for a, b in zip(rows, rows[1:]):
            mid = (a.t + b.t) / 2
            sep = grade.at((a.p + b.p) * 0.5)[0]
            # Place a short boost pad on the Bruinen Ford stepping-stone middle
            if branch.name == "Bruinen Ford" and 4.35 <= mid <= 4.72:
                tile = m["booster"]
            elif sep < 7.0:
                tile = m["pave"]
            else:
                tile = m[branch.surface]
            for i in range(8):
                near, far = i / 4 - 1, (i + 1) / 4 - 1
                pts = [vertex(a, near), vertex(b, near), vertex(b, far), vertex(a, far)]
                if tile == m["booster"]:
                    uv = [(i / 8, 0.0), (i / 8, 1.0), ((i + 1) / 8, 1.0), ((i + 1) / 8, 0.0)]
                    deck.face(pts, tile, uv)
                else:
                    deck.face(pts, tile)
            for side in (-1, 1):
                p, q = vertex(a, side), vertex(b, side)
                if grade.at((p + q) * 0.5)[0] < 0.28:
                    continue
                skirt = [p, q, q - UP * 4.2, p - UP * 4.2]
                base.face(skirt if side == 1 else skirt[::-1], m["stone"])
        deck.build(branch.name + " road")
        base.build(branch.name + " retaining stone")


# ==============================================================================
# Geometry & Flora Helpers
# ==============================================================================

def radial(p, angle, d, z):
    return Vector(p) + Vector((d * cos(angle), d * sin(angle), z))


def bell(g, p, r, h, mats, n=10, profile=((1, 0), (0.6, 0.2), (0.27, 0.54), (0.02, 1)), flute=0.0):
    rings = [
        [radial(p, i * 2 * pi / n, r * x, h * y + (i % 2) * flute * x) for i in range(n)]
        for x, y in profile
    ]
    g.face(rings[0][::-1], mats[0])
    for j, (a, b) in enumerate(zip(rings, rings[1:])):
        for i in range(n):
            g.face([a[i - 1], a[i], b[i], b[i - 1]], mats[j % len(mats)])
    g.face(rings[-1], mats[-1])


def elven_lantern_head(g, center, m, scale=1.0, glowing_mat=None):
    """Detailed hexagonal/octagonal Elven lantern with filigree cage, scalloped hood & finials."""
    c = Vector(center)
    s = scale
    gold, teal = m["brass"], m["teal"]
    glass = glowing_mat or m["window"]

    # Lower turned teardrop pendant finial
    bell(
        g, c + UP * (-0.78 * s), 0.14 * s, 0.44 * s, [gold], 8,
        ((0.04, 0.0), (0.45, 0.22), (0.85, 0.48), (0.42, 0.78), (0.65, 1.0)),
    )
    # Lower brass catch-cup & gallery base
    bell(
        g, c + UP * (-0.34 * s), 0.34 * s, 0.14 * s, [gold, teal], 8,
        ((0.28, 0.0), (0.72, 0.45), (1.0, 1.0)),
    )
    # Recessed glowing glass chamber
    bell(
        g, c + UP * (-0.22 * s), 0.28 * s, 0.54 * s, [glass], 8,
        ((0.72, 0.0), (0.94, 0.45), (1.0, 0.78), (0.82, 1.0)),
    )
    # 6-ribbed Elven brass filigree cage framing the glass
    r_bot, r_mid, r_top = 0.25 * s, 0.33 * s, 0.29 * s
    z_bot, z_mid, z_top = -0.21 * s, 0.12 * s, 0.30 * s
    rib_w = 0.036 * s
    ring_w = 0.032 * s
    bot_pts = [radial(c, i * 2 * pi / 6, r_bot, z_bot) for i in range(6)]
    mid_pts = [radial(c, i * 2 * pi / 6, r_mid, z_mid) for i in range(6)]
    top_pts = [radial(c, i * 2 * pi / 6, r_top, z_top) for i in range(6)]
    for i in range(6):
        j = (i + 1) % 6
        # Tapered vertical corner mullions
        g.beam(bot_pts[i], mid_pts[i], rib_w, gold)
        g.beam(mid_pts[i], top_pts[i], rib_w, gold)
        # Upper & lower horizontal brass gallery rings
        g.beam(bot_pts[i], bot_pts[j], ring_w, gold)
        g.beam(top_pts[i], top_pts[j], ring_w, gold)
        # Pointed Elven arch filigree between mullions
        arch_apex = (top_pts[i] + top_pts[j]) * 0.5 + UP * (0.01 * s)
        g.beam(mid_pts[i], arch_apex, ring_w * 0.85, gold)
        g.beam(mid_pts[j], arch_apex, ring_w * 0.85, gold)

    # Scalloped flared teal-copper & brass pagoda hood
    bell(
        g, c + UP * (0.28 * s), 0.50 * s, 0.44 * s, [gold, teal, teal, gold], 12,
        ((0.62, 0.0), (1.04, 0.10), (0.82, 0.34), (0.44, 0.68), (0.14, 1.0)),
        flute=0.035 * s,
    )
    # Turned brass crown finial & suspension eyelet
    bell(
        g, c + UP * (0.70 * s), 0.13 * s, 0.32 * s, [gold], 8,
        ((0.62, 0.0), (0.95, 0.28), (0.42, 0.62), (0.68, 0.82), (0.08, 1.0)),
    )


def elven_road_lamp(g, p, inward, m, tall=True):
    """Ornate Rivendell roadside lamp post with stone plinth, fluted shaft, swan-neck & lantern."""
    p = Vector(p)
    inw = Vector((inward.x, inward.y, 0.0))
    inw = inw.normalized() if inw.length > 1e-4 else Vector((1.0, 0.0, 0.0))
    gold, stone, trim, wood = m["brass"], m["stone"], m["trim"], m["wood"]

    if not tall:
        # Shorter ornate stone-and-timber bollard lamp for hidden paths & shortcuts
        bell(
            g, p, 0.32, 0.65, [stone, trim, gold], 8,
            ((1.0, 0.0), (0.95, 0.25), (0.68, 0.65), (0.50, 0.90), (0.58, 1.0)),
        )
        bell(g, p + UP * 0.62, 0.13, 1.48, [wood], 8, ((1.0, 0.0), (0.86, 0.5), (0.76, 1.0)))
        bell(g, p + UP * 1.32, 0.14, 0.12, [gold], 8, ((0.85, 0.0), (1.12, 0.5), (0.85, 1.0)))
        bell(g, p + UP * 2.02, 0.24, 0.22, [gold, trim], 8, ((0.45, 0.0), (0.88, 0.55), (1.0, 1.0)))
        for k in range(4):
            ang = k * pi * 0.5 + pi * 0.25
            b0 = radial(p, ang, 0.11, 1.80)
            b1 = radial(p, ang, 0.22, 2.04)
            b2 = radial(p, ang, 0.26, 2.26)
            g.beam(b0, b1, 0.035, gold)
            g.beam(b1, b2, 0.035, gold)
        elven_lantern_head(g, p + UP * 2.66, m, scale=0.76)
        return

    # Stepped carved pale-stone plinth & octagonal pedestal base
    bell(
        g, p, 0.38, 0.92, [stone, trim, trim, gold], 8,
        ((1.0, 0.0), (0.96, 0.22), (0.78, 0.32), (0.66, 0.72), (0.48, 0.90), (0.56, 1.0)),
    )
    # 4 curved brass scroll buttresses hugging the lower shaft
    for k in range(4):
        ang = k * pi * 0.5 + pi * 0.25
        s0 = radial(p, ang, 0.28, 0.52)
        s1 = radial(p, ang, 0.23, 0.92)
        s2 = radial(p, ang, 0.13, 1.34)
        g.beam(s0, s1, 0.042, gold)
        g.beam(s1, s2, 0.038, gold)

    # Tapered timber column shaft with three turned brass collar bands
    bell(g, p + UP * 0.90, 0.145, 2.58, [wood], 10, ((1.0, 0.0), (0.84, 0.50), (0.66, 1.0)))
    for z_ring, r_ring in ((1.52, 0.155), (2.42, 0.135), (3.32, 0.125)):
        bell(g, p + UP * z_ring, r_ring, 0.13, [gold], 10, ((0.82, 0.0), (1.15, 0.5), (0.82, 1.0)))

    # Carved brass capital & vertical post finial
    bell(
        g, p + UP * 3.42, 0.20, 0.48, [gold, trim, gold], 8,
        ((0.55, 0.0), (1.0, 0.28), (0.62, 0.55), (0.82, 0.78), (0.10, 1.0)),
    )

    # Graceful Elven swan-neck bracket arm curving inward over the verge
    arm_pts = [
        p + UP * 3.46,
        p + inw * 0.14 + UP * 3.92,
        p + inw * 0.36 + UP * 4.24,
        p + inw * 0.58 + UP * 4.28,
        p + inw * 0.70 + UP * 4.10,
    ]
    for a0, a1 in zip(arm_pts, arm_pts[1:]):
        g.beam(a0, a1, 0.062, gold)

    # Curved filigree scroll brace in the spandrel under the swan-neck
    brace_pts = [
        p + inw * 0.10 + UP * 2.86,
        p + inw * 0.24 + UP * 3.38,
        p + inw * 0.42 + UP * 3.82,
        p + inw * 0.56 + UP * 4.16,
    ]
    for b0, b1 in zip(brace_pts, brace_pts[1:]):
        g.beam(b0, b1, 0.042, gold)
    # Inner filigree leaf-scroll strut
    g.beam(p + inw * 0.12 + UP * 3.30, p + inw * 0.34 + UP * 3.68, 0.032, gold)
    g.beam(p + inw * 0.34 + UP * 3.68, p + inw * 0.36 + UP * 4.16, 0.032, gold)

    # Short brass suspension rod & hanging Elven lantern head
    hang = p + inw * 0.70 + UP * 4.10
    lantern_center = p + inw * 0.70 + UP * 3.16
    g.beam(hang, lantern_center + UP * (0.88 * 0.96), 0.032, gold)
    elven_lantern_head(g, lantern_center, m, scale=0.88)


def elven_hanging_lantern(g, anchor, drop, m, scale=1.0):
    """Overhead hanging Elven lantern with ceiling rose, brass rod & filigree lantern head."""
    anchor = Vector(anchor)
    bell(g, anchor - UP * (0.14 * scale), 0.22 * scale, 0.16 * scale, [m["brass"]], 8, ((0.35, 0.0), (1.0, 0.7), (0.85, 1.0)))
    center = anchor - UP * (drop + 0.85 * scale)
    g.beam(anchor - UP * (0.10 * scale), center + UP * (0.95 * scale), 0.04 * scale, m["brass"])
    elven_lantern_head(g, center, m, scale=scale)


def elven_wall_sconce(g, p, inward, m):
    """Carved stone & brass wall sconce holding a glowing aqua Elven crystal lantern."""
    p = Vector(p)
    inw = Vector((inward.x, inward.y, 0.0))
    inw = inw.normalized() if inw.length > 1e-4 else Vector((1.0, 0.0, 0.0))
    gold = m["brass"]
    bell(g, p - UP * 0.38, 0.24, 0.76, [m["trim"], gold], 8, ((0.45, 0.0), (1.0, 0.5), (0.45, 1.0)))
    arm = [p - UP * 0.18, p + inw * 0.32 - UP * 0.04, p + inw * 0.56 + UP * 0.12]
    for a0, a1 in zip(arm, arm[1:]):
        g.beam(a0, a1, 0.055, gold)
    g.beam(p + UP * 0.28, p + inw * 0.42 + UP * 0.08, 0.038, gold)
    elven_lantern_head(g, p + inw * 0.56 + UP * 0.62, m, scale=0.72, glowing_mat=m["crystal"])


def birch(g, p, h, m):
    """Slender silver-barked birch tree inspired by Tolkien's foreground tree."""
    lean_a = RNG.uniform(0, 2 * pi)
    lean = Vector((cos(lean_a), sin(lean_a), 0)) * (h * 0.05)
    mid = p + UP * (h * 0.45) + lean * 0.45
    top = p + UP * (h * 0.88) + lean
    g.beam(p - UP * 3.8, mid, h * 0.036, m["birch_bark"])
    g.beam(mid, top, h * 0.024, m["birch_bark"])
    # Airy drooping birch foliage clusters (8-sided smooth organic sprays)
    for i in range(5):
        a = i * 1.35 + RNG.uniform(-0.3, 0.3)
        z_f = 0.42 + i * 0.11
        base_b = p + UP * (h * z_f) + lean * z_f
        tip = radial(base_b, a, h * RNG.uniform(0.14, 0.24), h * RNG.uniform(0.06, 0.16))
        g.beam(base_b, tip, h * 0.015, m["birch_bark"])
        tone = m[RNG.choice(["birch_leaf", "birch_leaf", "grass2", "ochre"])]
        bell(
            g,
            tip - UP * (h * 0.04),
            h * RNG.uniform(0.12, 0.19),
            h * RNG.uniform(0.18, 0.26),
            [m["birch_leaf"], tone, tone],
            8,
            ((0.35, -0.55), (0.95, -0.1), (0.78, 0.42), (0.18, 0.85)),
            h * 0.024,
        )


def grove(g, p, h, m, autumn_bias=0.6):
    """Sculpted broadleaf tree (smooth 8-sided multi-lobed canopy, deep grounded trunk)."""
    bark = RNG.choice([m["wood"], m["beam"]])
    if RNG.random() < autumn_bias:
        colors = RNG.choice(["amber", "ochre", "scarlet", "birch_leaf"])
    else:
        colors = RNG.choice(["green", "birch_leaf", "grass2", "ochre"])
    g.beam(p - UP * 4.2, p + UP * h * 0.68, h * 0.062, bark)
    for i in range(5):
        a = i * 2.4 + RNG.random() * 0.6
        q = radial(p, a, h * 0.17, h * (0.52 + i * 0.08))
        g.beam(p + UP * h * (0.26 + i * 0.06), q, h * 0.030, bark)
        tone2 = m["ochre"] if colors == "amber" else m["grass2"] if colors == "green" else m[colors]
        bell(
            g,
            q,
            h * RNG.uniform(0.16, 0.25),
            h * 0.25,
            [m[colors], m[colors], tone2],
            8,
            ((0.38, -0.58), (1.0, -0.15), (0.82, 0.38), (0.22, 0.78)),
            h * 0.032,
        )


def cedar(g, p, h, m):
    """Deep-green alpine valley conifer / cypress with deeply grounded trunk."""
    g.beam(p - UP * 4.2, p + UP * h * 0.82, h * 0.038, m["wood"])
    tone = RNG.choice(["green", "green", "moss", "grass2"])
    for i in range(4):
        bell(
            g,
            p + UP * h * (0.16 + i * 0.175),
            h * (0.22 - i * 0.034),
            h * 0.38,
            [m["moss"], m[tone], m[tone]],
            7,
            ((0.30, 0), (1.0, 0.14), (0.48, 0.58), (0.04, 1.0)),
            h * 0.038,
        )


def wildflower_tuft(g, p, m):
    """Low-poly meadow wildflower & grass cluster."""
    bell(g, p, RNG.uniform(0.35, 0.75), RNG.uniform(0.30, 0.65), [m["meadow"], m["grass2"]], 5, ((1, 0), (0.2, 1)), 0.15)
    for k in range(3):
        a = k * 2.1 + RNG.random()
        q = radial(p, a, RNG.uniform(0.18, 0.55), RNG.uniform(0.32, 0.58))
        g.box(q, (0.24, 0.24, 0.14), m["wildflower" if k % 2 == 0 else "white"], a)


# ==============================================================================
# Diversified Rivendell Architecture Kit (6 Distinct Archetypes)
# ==============================================================================

def _pitched_roof(g, origin, x, y, w, d, z_base, ridge_h, mat_roof, mat_trim, mat_gable, hip=False):
    """Build a crisp gabled or hipped Elven roof with overhanging eaves & ridge finial."""
    ew, ed = w * 0.5 + 1.35, d * 0.5 + 1.35
    c0 = origin - x * ew - y * ed + UP * z_base
    c1 = origin + x * ew - y * ed + UP * z_base
    c2 = origin + x * ew + y * ed + UP * z_base
    c3 = origin - x * ew + y * ed + UP * z_base
    ridge_inset = (ew * 0.42) if hip else 0.0
    r0 = origin - x * (ew - ridge_inset) + UP * (z_base + ridge_h)
    r1 = origin + x * (ew - ridge_inset) + UP * (z_base + ridge_h)

    # Sloped main roof planes + soffit undersides
    for quad in ([c0, c1, r1, r0], [c2, c3, r0, r1]):
        g.face(quad, mat_roof)
        g.face(quad[::-1], mat_trim)
    if hip:
        for tri in ([c1, c2, r1], [c3, c0, r0]):
            g.face(tri, mat_roof)
            g.face(tri[::-1], mat_trim)
    else:
        # Recessed pale stone/plaster gable ends + bargeboard trim beams
        g0 = origin - x * (w * 0.5) - y * (d * 0.5) + UP * z_base
        g1 = origin - x * (w * 0.5) + y * (d * 0.5) + UP * z_base
        g2 = origin + x * (w * 0.5) - y * (d * 0.5) + UP * z_base
        g3 = origin + x * (w * 0.5) + y * (d * 0.5) + UP * z_base
        gr0 = origin - x * (w * 0.5) + UP * (z_base + ridge_h)
        gr1 = origin + x * (w * 0.5) + UP * (z_base + ridge_h)
        g.face([g1, g0, gr0], mat_gable)
        g.face([g2, g3, gr1], mat_gable)
        for a, b in ((c0, r0), (c3, r0), (c1, r1), (c2, r1)):
            g.beam(a, b, 0.34, mat_trim)
    # Decorative ridge beam & brass finials
    g.beam(r0, r1, 0.42, mat_trim)
    for tip in (r0, r1):
        g.beam(tip, tip + UP * 1.6, 0.24, mat_trim)


def _arched_windows(g, wall_center, along, out, span, z_mid, count, win_w, win_h, m):
    """Add recessed warm-lit mullioned arched windows along a building facade."""
    if count <= 0:
        return
    for i in range(count):
        f = (i + 0.5) / count - 0.5
        c = wall_center + along * (f * span) + out * 0.08 + UP * z_mid
        # Dark stone recessed frame + warm amber glass pane + slender center mullion
        yaw = atan2(along.y, along.x)
        g.box(c, (win_w + 0.42, 0.26, win_h + 0.42), m["stone"], yaw)
        g.box(c + out * 0.08, (win_w, 0.16, win_h), m["window"], yaw)
        g.beam(c + out * 0.18 - UP * (win_h * 0.5), c + out * 0.18 + UP * (win_h * 0.5), 0.12, m["trim"])
        g.beam(c + out * 0.18 - along * (win_w * 0.5), c + out * 0.18 + along * (win_w * 0.5), 0.12, m["trim"])


def homely_house(g, p, yaw, m):
    """Archetype 1: The Last Homely House (Hero Landmark from Tolkien's painting).

    Multi-wing ivory-limestone Elven manor with terracotta red-tiled hipped &
    gabled roofs, an arched ground-floor stone colonnade, a raised central
    pyramidal red-roofed pavilion dome, flanking wings, and terraced gardens.
    """
    p = Vector(p)
    x = Vector((cos(yaw), sin(yaw), 0))
    y = UP.cross(x)

    # Tiered pale-stone retaining plinth + emerald garden apron
    g.box(p - UP * 18, (64, 34, 36), m["stone"], yaw, top=m["meadow"])
    g.box(p + UP * 1.4, (54, 24, 2.8), m["trim"], yaw, top=m["pave"])

    # Main central hall (limestone walls, terracotta hipped roof)
    hall_w, hall_d, hall_h = 34.0, 14.5, 11.5
    g.box(p + UP * (2.8 + hall_h * 0.5), (hall_w, hall_d, hall_h), m["limestone"], yaw)
    _pitched_roof(g, p, x, y, hall_w, hall_d, 2.8 + hall_h, 6.2, m["terracotta"], m["brass"], m["plaster"], hip=True)

    # Signature Tolkien arched ground-floor stone loggia / colonnade along front face (-y)
    col_n = 7
    for i in range(col_n + 1):
        u_pos = (i / col_n - 0.5) * (hall_w - 2.0)
        col_base = p + x * u_pos - y * (hall_d * 0.5 + 2.6) + UP * 2.8
        g.cylinder(col_base + UP * 2.8, 0.42, 5.6, m["trim"], 8)
        g.beam(col_base + UP * 5.6, col_base + y * 2.6 + UP * 5.6, 0.45, m["trim"])
        if i < col_n:
            u_next = ((i + 1) / col_n - 0.5) * (hall_w - 2.0)
            c_mid = p + x * ((u_pos + u_next) * 0.5) - y * (hall_d * 0.5 + 2.6) + UP * 5.9
            g.beam(col_base + UP * 4.8, c_mid, 0.38, m["trim"])
            g.beam(c_mid, p + x * u_next - y * (hall_d * 0.5 + 2.6) + UP * (2.8 + 4.8), 0.38, m["trim"])
    # Loggia balcony roof deck & balustrade
    g.box(p - y * (hall_d * 0.5 + 1.3) + UP * 8.9, (hall_w + 0.8, 3.4, 0.65), m["terracotta"], yaw)

    # Warm recessed arched windows across both main facades
    _arched_windows(g, p - y * (hall_d * 0.5), x, -y, hall_w - 4.0, 11.4, 6, 1.8, 2.9, m)
    _arched_windows(g, p + y * (hall_d * 0.5), -x, y, hall_w - 4.0, 10.6, 6, 1.8, 2.9, m)

    # Iconic raised central pyramidal/domed red-roofed pavilion lantern (from Tolkien's illustration!)
    lan_z = 2.8 + hall_h + 4.8
    g.box(p + UP * (lan_z + 2.6), (9.5, 9.5, 5.2), m["plaster"], yaw)
    for s_ang in range(4):
        ax = Vector((cos(yaw + s_ang * pi / 2), sin(yaw + s_ang * pi / 2), 0))
        ay = UP.cross(ax)
        _arched_windows(g, p + ax * 4.75, ay, ax, 6.2, lan_z + 2.6, 2, 1.4, 2.3, m)
    bell(
        g, p + UP * (lan_z + 5.2), 7.6, 7.2,
        [m["wood"], m["brass"], m["terracotta"], m["terracotta"], m["brass"]],
        8, ((1.15, -0.05), (1.18, 0.04), (0.82, 0.25), (0.38, 0.62), (0.04, 1.0)), 0.35,
    )

    # Two asymmetrical flanking wings (East gabled wing + West slate-roofed library wing)
    for side, wx, wy, wh, rmat, is_hip in (
        (-1, 14.0, 18.0, 13.5, m["terracotta"], False),
        (1, 15.0, 16.5, 10.2, m["slate"], True),
    ):
        wp = p + x * (side * (hall_w * 0.5 + wx * 0.38)) - y * (side * 2.2)
        g.box(wp + UP * (2.8 + wh * 0.5), (wx, wy, wh), m["plaster" if side < 0 else "limestone"], yaw)
        _pitched_roof(g, wp, y, -x, wy, wx, 2.8 + wh, 5.4, rmat, m["brass"], m["limestone"], hip=is_hip)
        _arched_windows(g, wp - y * (wy * 0.5), x, -y, wx - 3.0, 2.8 + wh * 0.55, 3, 1.6, 2.7, m)
        # Tall slender chimney stack on library wing
        if side > 0:
            g.box(wp + x * 4.0 + y * 4.0 + UP * (2.8 + wh + 3.8), (1.8, 1.8, 7.6), m["stone"], yaw, top=m["trim"])

    # Courtyard garden cypresses & silver birches framing the manor
    for dx in (-26, -18, 18, 26):
        cedar(g, p + x * dx - y * 13.5 + UP * 0.2, RNG.uniform(11, 16), m)
    birch(g, p + x * 28 - y * 9.0 + UP * 0.2, 15.0, m)


def cloister_villa(g, p, w, d, h, yaw, m, variant=0):
    """Archetype 2: Terraced Elven Longhouse / Cloister Villa (rectangular or L-wing)."""
    p = Vector(p)
    x = Vector((cos(yaw), sin(yaw), 0))
    y = UP.cross(x)
    roof_mat = m[("terracotta", "teal", "slate", "copper", "terracotta")[variant % 5]]
    wall_mat = m[("limestone", "plaster", "limestone", "plaster")[variant % 4]]
    hip = (variant % 2 == 0)

    # Deep pale-stone retaining terrace foundation with stepped Elven buttress piers
    g.box(p - UP * 38.0, (w + 4.8, d + 4.8, 76.0), m["stone"], yaw, top=m["trim"])
    g.box(p - UP * 0.6, (w + 6.0, d + 6.0, 1.2), m["trim"], yaw)
    for bx in (-w * 0.42, 0.0, w * 0.42):
        g.box(p + x * bx - y * (d * 0.5 + 2.4) - UP * 16.0, (1.8, 1.4, 32.0), m["trim"], yaw)
    # Main story + upper timber-framed cornice
    g.box(p + UP * (h * 0.5), (w, d, h), wall_mat, yaw)
    g.box(p + UP * (h - 0.3), (w + 0.8, d + 0.8, 0.7), m["trim"], yaw)
    _pitched_roof(g, p, x, y, w, d, h, min(7.5, d * 0.42), roof_mat, m["wood"], wall_mat, hip=hip)

    # Recessed arched windows on front and back walls (crisp, never glowing solid walls)
    n_win = max(2, int(w // 5.2))
    _arched_windows(g, p - y * (d * 0.5), x, -y, w - 2.6, h * 0.58, n_win, 1.35, min(2.8, h * 0.36), m)
    _arched_windows(g, p + y * (d * 0.5), -x, y, w - 2.6, h * 0.58, n_win, 1.35, min(2.8, h * 0.36), m)

    # Optional L-wing annex or projecting stone balcony for silhouette diversity
    if variant % 3 == 0:
        aw, ad, ah = w * 0.46, d * 0.65, h * 0.78
        ap = p + x * (w * 0.32) - y * (d * 0.48)
        g.box(ap + UP * (ah * 0.5), (aw, ad, ah), m["plaster"], yaw)
        _pitched_roof(g, ap, y, -x, ad, aw, ah, min(5.5, aw * 0.45), roof_mat, m["brass"], m["plaster"], hip=False)
        _arched_windows(g, ap - y * (ad * 0.5), x, -y, aw - 1.8, ah * 0.55, 2, 1.1, 2.0, m)
    elif variant % 3 == 1:
        # Projecting carved stone balcony overlooking the valley
        bp = p - y * (d * 0.5 + 1.3) + UP * (h * 0.34)
        g.box(bp, (w * 0.62, 2.6, 0.55), m["trim"], yaw)
        for s in (-1, 1):
            g.beam(bp + x * (s * w * 0.3) - y * 1.15, bp + x * (s * w * 0.3) - y * 1.15 + UP * 1.2, 0.22, m["trim"])
        g.beam(bp - x * (w * 0.3) - y * 1.15 + UP * 1.1, bp + x * (w * 0.3) - y * 1.15 + UP * 1.1, 0.2, m["brass"])


def star_spire(g, p, r, h, yaw, m, variant=0):
    """Archetype 3: Slender Open-Belfry Elven Star-Spire / Observatory Tower."""
    p = Vector(p)
    n = 8 if variant % 2 == 0 else 4
    roof_mat = m[("copper", "slate", "terracotta", "teal")[variant % 4]]
    shaft_h = h * 0.72
    belfry_h = h * 0.28

    # Grounded pale-stone plinth + tapered pale-limestone tower shaft
    bell(
        g, p, r, shaft_h, [m["stone"], m["limestone"], m["limestone"], m["trim"]], n,
        ((1.22, -45.0 / max(shaft_h, 1.0)), (1.18, 0.04), (1.0, 0.14), (0.86, 0.94), (1.06, 1.0)),
    )
    # Vertical stone corner pilasters + subtle tall lancet windows
    for i in range(n):
        ang = yaw + i * 2 * pi / n
        g.beam(radial(p, ang, r * 1.02, 0.0), radial(p, ang, r * 0.88, shaft_h), 0.45, m["trim"])
        if i % 2 == 0:
            wpos = radial(p, ang + pi / n, r * 0.89, shaft_h * 0.56)
            g.box(wpos, (0.55, 0.85, shaft_h * 0.24), m["window"], ang + pi / n)

    # Open-air pillared upper observatory / belfry (airy, NOT a glowing tube!)
    bbase = p + UP * shaft_h
    for i in range(n):
        ang = yaw + i * 2 * pi / n
        g.beam(radial(bbase, ang, r * 0.92, 0.0), radial(bbase, ang, r * 0.88, belfry_h), 0.38, m["trim"])
        g.beam(radial(bbase, ang, r * 0.92, belfry_h * 0.72), radial(bbase, ang + pi / n, r * 0.9, belfry_h * 0.95), 0.24, m["brass"])
        g.beam(radial(bbase, ang + 2 * pi / n, r * 0.92, belfry_h * 0.72), radial(bbase, ang + pi / n, r * 0.9, belfry_h * 0.95), 0.24, m["brass"])
    # Hanging crystal/warm beacon lantern inside the open belfry
    bell(g, bbase + UP * (belfry_h * 0.35), r * 0.28, belfry_h * 0.42, [m["window"], m["brass"]], 6, ((0.1, 0), (1, 0.5), (0.1, 1)))

    # Slender ribbed spire roof
    bell(
        g, bbase + UP * belfry_h, r * 1.18, r * 2.5,
        [m["wood"], m["brass"], roof_mat, roof_mat, m["brass"]], n,
        ((1.08, -0.04), (1.12, 0.04), (0.68, 0.24), (0.28, 0.62), (0.02, 1.05)), r * 0.10,
    )


def garden_rotunda(g, p, r, h, m, variant=0):
    """Archetype 4: Airy Open-Columned Garden Rotunda / Riverside Gazebo."""
    p = Vector(p)
    n = 8
    roof_mat = m[("copper", "terracotta", "teal", "slate")[variant % 4]]
    # Low stone floor plinth & deep grounded foundation into steep cliffs
    bell(g, p, r, 1.4, [m["stone"], m["trim"]], n, ((1.14, -68.0), (1.12, 0.0), (1.16, 0.85), (1.05, 1.0)))
    # Open slender stone columns + low balustrade + curved wood/brass filigree arches
    for i in range(n):
        ang = i * 2 * pi / n
        nxt = (i + 1) * 2 * pi / n
        g.cylinder(radial(p, ang, r * 0.94, 1.4 + h * 0.5), 0.28, h, m["trim"], 8)
        g.beam(radial(p, ang, r * 0.94, 2.3), radial(p, nxt, r * 0.94, 2.3), 0.20, m["trim"])
        g.beam(radial(p, ang, r * 0.94, 1.4 + h * 0.68), radial(p, (ang + nxt) * 0.5, r * 0.94, 1.4 + h * 0.96), 0.22, m["brass"])
        g.beam(radial(p, nxt, r * 0.94, 1.4 + h * 0.68), radial(p, (ang + nxt) * 0.5, r * 0.94, 1.4 + h * 0.96), 0.22, m["brass"])
    # Hanging lantern in center
    elven_hanging_lantern(g, p + UP * (1.4 + h), h * 0.24, m, scale=0.95)
    # Flared scalloped roof
    bell(
        g, p + UP * (1.4 + h), r * 1.24, r * 1.15,
        [m["wood"], m["brass"], roof_mat, roof_mat, m["brass"]], n,
        ((1.12, -0.05), (1.15, 0.04), (0.72, 0.26), (0.32, 0.64), (0.03, 1.05)), r * 0.08,
    )


def build_cloister_arcade(g, t_start, t_end, step_t, m, roofed=True):
    """Archetype 5: Arched pale-stone & timber cloister gallery framing the track."""
    n = max(2, round((t_end - t_start) / step_t))
    ts = [blend(t_start, t_end, i / n) for i in range(n + 1)]
    for idx, t in enumerate(ts):
        r = row(t)
        for s in (-1, 1):
            def pt(x_off, z_off):
                return r.at(s * x_off, z_off)

            g.cylinder(pt(r.width + 1.1, 5.2), 0.48, 10.4, m["trim"], 8)
            g.cylinder(pt(r.width + 1.1, 0.55), 0.72, 0.55, m["stone"], 8)
            g.cylinder(pt(r.width + 1.1, 9.8), 0.72, 0.45, m["brass"], 8)
            # Pointed Elven arch vaulting cleanly overhead (>= 10.5 m clear)
            pts = [
                pt(r.width + 1.1, 5.5),
                pt(r.width * 0.62, 8.8),
                pt(r.width * 0.26, 10.6),
                pt(0.0, 11.8),
            ]
            for a, b in zip(pts, pts[1:]):
                g.beam(a, b, 0.42, m["trim"])
                g.beam(a + UP * 1.3, b + UP * 1.3, 0.34, m["wood"])
            if s == 1:
                elven_hanging_lantern(g, pt(0.0, 11.7), 0.65, m, scale=1.05)
        if roofed and idx < n:
            r2 = row(ts[idx + 1])
            for s in (-1, 1):
                for x0, x1, z0, z1 in ((0.0, r.width * 0.55, 13.4, 11.7), (r.width * 0.55, r.width + 1.6, 11.7, 10.1)):
                    vs = [r.at(s * x0, z0), r.at(s * x1, z1), r2.at(s * x1, z1), r2.at(s * x0, z0)]
                    g.face(vs if s < 0 else vs[::-1], m["terracotta"])
                    g.face(vs[::-1] if s < 0 else vs, m["wood"])


def build_cliff_stairs(g, p_start, p_end, width, m):
    """Archetype 6: Grounded carved pale-stone cliffside stairways hugging the cliff."""
    p0, p1 = Vector(p_start), Vector(p_end)
    diff = p1 - p0
    horiz = Vector((diff.x, diff.y, 0))
    dist = horiz.length
    if dist < 2.0:
        return
    fwd = horiz.normalized()
    side = UP.cross(fwd)
    yaw = atan2(fwd.y, fwd.x)
    steps = max(10, int(dist / 2.2))
    step_l = dist / steps + 0.35
    for i in range(steps):
        f = (i + 0.5) / steps
        c = p0.lerp(p1, f)
        # Deep grounded retaining wall extending down into the cliff (never floating!)
        drop = max(24.0, c.z + 4.0)
        g.box(c - UP * (drop * 0.5), (step_l, width, drop), m["stone"], yaw, top=m["limestone"])
        # Low carved stone cheek walls along both edges of staircase
        for s in (-1, 1):
            g.box(c + side * (s * (width * 0.5 + 0.25)) + UP * 0.65, (step_l, 0.5, 1.3), m["trim"], yaw)


# ==============================================================================
# Multi-Layered Downward Waterfalls & Drive-Through Cavern Grotto
# ==============================================================================

def _add_particle_emitter(name, pos, kind, clip_dist=280):
    em = link(name, None, "PARTICLE_EMITTER")
    em.location = Vector(pos)
    em["kind"] = kind
    em["clip_distance"] = int(clip_dist)
    return em


def _add_sfx_emitter(name, pos, filename, volume=0.9, rolloff=0.035, max_dist=190.0):
    em = link(name, None, "SFX_EMITTER")
    em.location = Vector(pos)
    em["sfx_filename"] = filename
    em["sfx_volume"] = float(volume)
    em["sfx_rolloff"] = float(rolloff)
    em["sfx_max_dist"] = float(max_dist)
    return em


def add_waterfall(
    layers,
    g_rock,
    origin,
    across,
    outward,
    width,
    top_z,
    bot_z,
    bow,
    m,
    *,
    ledges=1,
    is_curtain=False,
    add_alcove=True,
    sfx=True,
    label="Falls",
):
    """Build a detailed, multi-layered downward-flowing waterfall.

    UV convention (verified against stock STK waterfalls):
      - Blender V increases upward with height (top_z = high V, bot_z = low V).
      - SPM export writes v_spm = 1 - v_blend (top = low v_spm, bottom = high v_spm).
      - Combined with NEGATIVE anim_dy (-0.70 to -1.65), STK scrolls water strictly DOWNWARD.
    """
    origin = Vector((origin[0], origin[1], 0.0))
    across = Vector((across[0], across[1], 0.0)).normalized()
    outward = Vector((outward[0], outward[1], 0.0)).normalized()
    height = max(3.0, top_z - bot_z)
    cols = max(14, int(width / 2.2))
    rows_v = max(8, int(height / 4.5))

    # 1. Dark wet rock cliff alcove, curved upper weir lip & jutting breaking boulders
    if add_alcove:
        back_steps = max(6, int(width / 7.0))
        for j in range(back_steps + 1):
            u_f = j / back_steps - 0.5
            # Natural tapered rock cheeks framing the cascade (never flat-topped silos)
            edge_push = (abs(u_f) * 2.0) ** 2.0
            p_rock = origin + across * (u_f * width * 1.15) + outward * (-5.5 + edge_push * (bow + 4.5))
            r_top = top_z + 0.6 + edge_push * (4.5 + RNG.uniform(0, 5.0))
            bell(
                g_rock,
                Vector((p_rock.x, p_rock.y, bot_z - 4.0)),
                10.5 + edge_push * 7.5,
                r_top - (bot_z - 4.0),
                [m["cliff_wet"], m["cliff_wet"], m["cliff_mid"], m["moss"]],
                7,
                ((1.35, 0.0), (1.02, 0.45), (0.64, 0.85), (0.28, 1.0)),
                1.6,
            )
        # Mossy wet weir lip rock shelf right at crest
        for j in range(max(4, int(width / 6.0))):
            u_f = (j + 0.5) / max(4, int(width / 6.0)) - 0.5
            lp = origin + across * (u_f * width * 0.96) + outward * (bow * 0.16) + UP * (top_z - 0.6)
            bell(g_rock, lp, 3.8, 2.2, [m["cliff_wet"], m["moss"]], 6, ((1, -0.5), (0.9, 0.2), (0.3, 1.0)), 0.4)

    # Optional stepped ledges / protruding boulders splitting the cascade into braided plumes
    for l_idx in range(ledges):
        frac = (l_idx + 1) / (ledges + 1)
        lz = blend(top_z, bot_z, frac)
        n_boulders = max(2, int(width / 12.0))
        for k in range(n_boulders):
            u_f = (k + 0.5) / n_boulders - 0.5 + RNG.uniform(-0.08, 0.08)
            parab = (1.0 - (1.0 - frac) ** 1.6) * bow
            bp = origin + across * (u_f * width * 0.82) + outward * (parab - 0.8) + UP * (lz - 1.5)
            bell(g_rock, bp, RNG.uniform(2.6, 4.4), RNG.uniform(3.0, 4.8), [m["cliff_wet"], m["moss"]], 6, ((1, -0.4), (0.85, 0.4), (0.25, 1.0)), 0.5)

    # 2. Three offset curved translucent falling curtains (core/curtain, foam veil, outer mist)
    if is_curtain:
        sheet_specs = (
            ("curtain", m["wfall_curtain"], 0.0, 1.00, 0.075),
            ("foam", m["wfall_foam"], 0.42, 0.96, 0.085),
            ("mist", m["wfall_mist"], 0.95, 1.08, 0.055),
        )
    else:
        sheet_specs = (
            ("core", m["wfall_core"], 0.0, 1.00, 0.068),
            ("foam", m["wfall_foam"], 0.58, 0.98, 0.078),
            ("mist", m["wfall_mist"], 1.30, 1.12, 0.050),
        )

    for key, mat, out_off, w_scale, v_scale in sheet_specs:
        g_layer = layers[key]
        cur_w = width * w_scale

        def grid_pt(ci, ri):
            u_f = ci / cols
            v_f = ri / rows_v  # 0 at top lip -> 1 at plunge pool
            # Smooth gravity parabola bowing outward from crest to base
            curve_out = bow * (v_f ** 0.62) + out_off
            # Organic braided wave undulation across width & height
            ripple = 0.42 * sin(u_f * pi * 5.0 + out_off * 2.0) * sin(v_f * pi)
            z = blend(top_z, bot_z, v_f)
            # Slight lip crest arch at the very top
            if v_f < 0.12:
                z += 0.65 * sin(v_f / 0.12 * pi)
            pos = origin + across * ((u_f - 0.5) * cur_w) + outward * (curve_out + ripple) + UP * z
            # V increases upward with height (top = high v_blend, bottom = low v_blend)
            v_uv = (z - bot_z) * v_scale
            return pos, (u_f, v_uv)

        grid = [[grid_pt(ci, ri) for ri in range(rows_v + 1)] for ci in range(cols + 1)]
        for ci in range(cols):
            for ri in range(rows_v):
                p00, uv00 = grid[ci][ri]
                p10, uv10 = grid[ci + 1][ri]
                p11, uv11 = grid[ci + 1][ri + 1]
                p01, uv01 = grid[ci][ri + 1]
                g_layer.face([p00, p10, p11, p01], mat, [uv00, uv10, uv11, uv01])
                g_layer.face([p00, p01, p11, p10], mat, [uv00, uv01, uv11, uv10])

    # 3. Churning splash plunge pool foam discs + glossy wet base boulders
    g_pool = layers["pool"]
    n_pools = max(3, int(width / 10.0))
    for k in range(n_pools):
        u_f = (k + 0.5) / n_pools - 0.5
        base_c = origin + across * (u_f * width * 0.88) + outward * (bow + 1.8) + UP * (bot_z + 0.35)
        rad = width / n_pools * 0.85 + 3.2
        q0 = base_c - across * rad - outward * rad
        q1 = base_c + across * rad - outward * rad
        q2 = base_c + across * rad + outward * rad
        q3 = base_c - across * rad + outward * rad
        g_pool.face([q0, q1, q2, q3], m["pool_foam"], [(0, 0), (1, 0), (1, 1), (0, 1)])
        if not is_curtain:
            bp = base_c + outward * RNG.uniform(1.5, 4.5) - UP * 1.2
            bell(g_rock, bp, RNG.uniform(2.2, 4.2), RNG.uniform(2.4, 4.0), [m["cliff_wet"], m["cliff_mid"]], 6, ((1, -0.4), (0.82, 0.5), (0.2, 1.0)), 0.4)

    # 4. STK mist/spray particle emitters & waterfall audio
    n_em = max(1, min(3, int(width / 18.0)))
    for k in range(n_em):
        u_f = (k + 0.5) / n_em - 0.5
        em_base = origin + across * (u_f * width * 0.72) + outward * (bow + 2.2) + UP * (bot_z + 2.5)
        _add_particle_emitter(f"{label} mist {k}", em_base, "waterfall.xml", 300)
        if is_curtain:
            em_lip = origin + across * (u_f * width * 0.65) + outward * 1.2 + UP * (top_z - 1.5)
            _add_particle_emitter(f"{label} spray {k}", em_lip, "gfx_smallWaterFlow.xml", 180)
    if sfx:
        mid_sfx = origin + outward * (bow * 0.5) + UP * blend(bot_z, top_z, 0.35)
        _add_sfx_emitter(f"{label} roar", mid_sfx, "waterfall_loop_2.ogg", 0.95, 0.032, 220.0)


def build_waterfalls_and_grotto(rows, m):
    """Build the signature Drive-Through Waterfall Grotto, Tolkien's Stepped
    Foreground Cascade, and 3 Scenic Gorge Cliff Waterfalls."""
    layers = {
        "core": Geometry(),
        "foam": Geometry(),
        "mist": Geometry(),
        "curtain": Geometry(),
        "pool": Geometry(),
    }
    g_rock = Geometry()
    g_grotto = Geometry()

    # ------------------------------------------------------------------
    # 1. THE GRAND DRIVE-THROUGH WATERFALL & WET STONE GROTTO (t=17.56..18.64)
    # ------------------------------------------------------------------
    g_rows = [r for r in rows if GROTTO_RANGE[0] - 0.03 <= r.t <= GROTTO_RANGE[1] + 0.03]
    arch_h = 11.8  # Generous overhead clearance (>= 10 m) for karts & chase camera
    for idx, (a, b) in enumerate(zip(g_rows, g_rows[1:])):
        # Sculpt natural wet-stone vaulted cavern shell over the road.
        # Outer cliff side (right, s=-1) is solid wet rock; valley side (left, s=+1)
        # has dramatic open rock-arch windows looking straight out through the falling water!
        n_arc = 10
        for k in range(n_arc):
            ang0 = pi * k / n_arc
            ang1 = pi * (k + 1) / n_arc
            # Valley side openings on lower-left arc (k=0,1,2) in middle bays
            is_valley_window = (k in (0, 1, 2)) and (idx % 6 not in (0, 1)) and (2 <= idx <= len(g_rows) - 4)
            if is_valley_window:
                continue

            def vault_pt(r, ang, thick=0.0):
                lat = (r.width + 2.4 + thick) * cos(ang)
                z = (arch_h + thick) * sin(ang)
                # Slight organic cave ceiling cragginess
                z += 0.45 * sin(r.t * 19.0 + ang * 3.0) * sin(ang)
                return r.at(lat, max(-0.5, z))

            p00, p10 = vault_pt(a, ang0), vault_pt(b, ang0)
            p11, p01 = vault_pt(b, ang1), vault_pt(a, ang1)
            # Inner cave ceiling & walls
            g_grotto.face([p00, p01, p11, p10], m["cliff_wet"])
            # Thick outer cliff carapace capping the grotto roof
            q00, q10 = vault_pt(a, ang0, 5.5), vault_pt(b, ang0, 5.5)
            q11, q01 = vault_pt(b, ang1, 5.5), vault_pt(a, ang1, 5.5)
            outer_mat = m["moss"] if 0.25 * pi < ang0 < 0.75 * pi else m["cliff_pale"]
            g_grotto.face([q00, q10, q11, q01], outer_mat)

        # Carved Elven pale-stone reinforcing ribs & glowing aqua crystal sconces every 6 rows
        if idx % 6 == 0:
            for k in range(8):
                ang0 = pi * k / 8
                ang1 = pi * (k + 1) / 8
                r0 = a.at((a.width + 2.1) * cos(ang0), (arch_h - 0.4) * sin(ang0))
                r1 = a.at((a.width + 2.1) * cos(ang1), (arch_h - 0.4) * sin(ang1))
                g_grotto.beam(r0, r1, 0.52, m["trim"])
            # Glowing Elven crystal sconces illuminating the damp cavern walls
            for s in (-1, 1):
                sc = a.at(s * (a.width + 1.65), 3.6)
                elven_wall_sconce(g_grotto, sc, a.at(0.0, 3.6) - sc, m)
            # Hanging warm golden ceiling lantern at apex
            elven_hanging_lantern(g_grotto, a.at(0.0, arch_h - 0.5), 0.85, m, scale=1.10)

    # Valley-side continuous cascade plunging past the open cavern arch windows!
    r_mid = row((GROTTO_RANGE[0] + GROTTO_RANGE[1]) * 0.5)
    add_waterfall(
        layers, g_rock,
        origin=r_mid.at(r_mid.width + 4.8, 0.0),
        across=r_mid.forward,
        outward=r_mid.left,
        width=92.0,
        top_z=r_mid.p.z + 18.0,
        bot_z=10.5,
        bow=9.5,
        m=m,
        ledges=1,
        is_curtain=False,
        add_alcove=False,
        sfx=True,
        label="Grotto Side Torrent",
    )

    # High highland feeder cascade pouring down the sheer West Cliff onto the grotto roof!
    add_waterfall(
        layers, g_rock,
        origin=r_mid.at(-(r_mid.width + 16.0), 0.0),
        across=r_mid.forward,
        outward=r_mid.left,
        width=54.0,
        top_z=r_mid.p.z + 66.0,
        bot_z=r_mid.p.z + 15.0,
        bow=14.0,
        m=m,
        ledges=1,
        is_curtain=False,
        add_alcove=True,
        sfx=False,
        label="High Grotto Feeder",
    )

    # ENTRY DRIVE-THROUGH WATERFALL CURTAIN (t = 17.56): hangs directly across the roadway!
    r_in = row(GROTTO_RANGE[0])
    # Organic asymmetric craggy cliff brow framing the tunnel mouth (varied boulders, no gumdrop row!)
    for ang_d, rad_b, h_b, z_off, mat_b in (
        (-74, 5.2, 7.0, -2.5, "cliff_pale"),
        (-48, 4.4, 5.2, -1.6, "cliff_wet"),
        (-18, 5.6, 4.8, -1.2, "cliff_wet"),
        ( 16, 4.8, 5.6, -1.4, "cliff_wet"),
        ( 46, 5.2, 4.4, -1.6, "cliff_mid"),
        ( 74, 5.4, 7.2, -2.6, "cliff_pale"),
    ):
        ang = radians(ang_d)
        lp = r_in.at(sin(ang) * (r_in.width + 3.4), cos(ang) * (arch_h + 1.8) + z_off, -0.7)
        bell(g_grotto, lp, rad_b, h_b, [m[mat_b], m["cliff_wet"], m["moss"]], 7, ((1.15, 0), (0.9, 0.5), (0.35, 1)), 0.7)
    add_waterfall(
        layers, g_rock,
        origin=r_in.at(0.0, 0.0, -0.6),
        across=r_in.left,
        outward=-r_in.forward,
        width=(r_in.width + 3.2) * 2.0,
        top_z=r_in.p.z + arch_h + 0.8,
        bot_z=r_in.p.z - 0.6,
        bow=2.6,
        m=m,
        ledges=0,
        is_curtain=True,
        add_alcove=False,
        sfx=True,
        label="Grotto Entry Curtain",
    )

    # EXIT DRIVE-THROUGH WATERFALL CURTAIN (t = 18.64): sunlit veil you blast out through!
    r_out = row(GROTTO_RANGE[1])
    for ang_d, rad_b, h_b, z_off, mat_b in (
        (-72, 5.0, 6.8, -2.4, "cliff_pale"),
        (-36, 4.8, 5.0, -1.4, "cliff_wet"),
        (  4, 5.4, 4.6, -1.2, "cliff_wet"),
        ( 40, 4.6, 5.2, -1.5, "cliff_mid"),
        ( 72, 5.2, 6.8, -2.5, "cliff_pale"),
    ):
        ang = radians(ang_d)
        lp = r_out.at(sin(ang) * (r_out.width + 3.4), cos(ang) * (arch_h + 1.8) + z_off, 0.7)
        bell(g_grotto, lp, rad_b, h_b, [m[mat_b], m["cliff_wet"], m["moss"]], 7, ((1.15, 0), (0.9, 0.5), (0.35, 1)), 0.7)
    add_waterfall(
        layers, g_rock,
        origin=r_out.at(0.0, 0.0, 0.6),
        across=r_out.left,
        outward=r_out.forward,
        width=(r_out.width + 3.2) * 2.0,
        top_z=r_out.p.z + arch_h + 0.8,
        bot_z=r_out.p.z - 0.6,
        bow=2.6,
        m=m,
        ledges=0,
        is_curtain=True,
        add_alcove=False,
        sfx=False,
        label="Grotto Exit Curtain",
    )

    # ------------------------------------------------------------------
    # 2. TOLKIEN'S FOREGROUND STEPPED BRUINEN WATERFALL (below Single-Arch Bridge)
    # ------------------------------------------------------------------
    # Broad stepped river cascade right at Y ~ 28, directly downstream of the stone arch bridge!
    add_waterfall(
        layers, g_rock,
        origin=(38.0, 28.0, 0.0),
        across=(1.0, 0.08, 0.0),
        outward=(0.08, -1.0, 0.0),
        width=62.0,
        top_z=11.4,
        bot_z=2.0,
        bow=5.8,
        m=m,
        ledges=1,
        is_curtain=False,
        add_alcove=True,
        sfx=True,
        label="Bruinen Foreground Falls",
    )

    # ------------------------------------------------------------------
    # 3. THREE SCENIC CLIFFSIDE GORGE WATERFALLS + SHORTCUT VEIL
    # ------------------------------------------------------------------
    # East Ochre Cliff Cascade recessed cleanly into the golden-ochre cliff wall
    r_east = row(7.2)
    add_waterfall(
        layers, g_rock,
        origin=r_east.at(-58.0, 0.0),
        across=r_east.forward,
        outward=r_east.left,
        width=26.0,
        top_z=102.0,
        bot_z=11.0,
        bow=10.5,
        m=m,
        ledges=2,
        is_curtain=False,
        add_alcove=False,
        sfx=True,
        label="Ochre Cliff Falls",
    )

    # North Gorge Head Twin Falls plunging down the north canyon wall (45+ m clear of road!)
    for sx in (-68.0, 56.0):
        add_waterfall(
            layers, g_rock,
            origin=(sx, 656.0, 0.0),
            across=(1.0, 0.0, 0.0),
            outward=(0.0, -1.0, 0.0),
            width=32.0,
            top_z=136.0,
            bot_z=11.0,
            bow=12.0,
            m=m,
            ledges=2,
            is_curtain=False,
            add_alcove=True,
            sfx=(sx < 0),
            label=f"Gorge Head Falls {'W' if sx < 0 else 'E'}",
        )

    # Shortcut #2 ("Cascade Ledge") mini drive-through side waterfall veil framed by a grounded stone arch!
    r_sc = BRANCHES[1].row(20.35)
    # Grounded mossy natural rock arch piers + curved rock bridge spanning overhead
    for s in (-1, 1):
        pier_p = r_sc.at(s * (r_sc.width + 3.4), -12.0)
        bell(g_rock, pier_p, 4.4, 23.0, [m["cliff_wet"], m["cliff_pale"], m["moss"]], 7, ((1.1, 0), (0.95, 0.6), (0.72, 1.0)), 0.7)
    for k in range(7):
        ang = pi * k / 6.0
        a0 = r_sc.at((r_sc.width + 2.8) * cos(ang), 4.0 + 6.4 * sin(ang))
        bell(g_rock, a0 - UP * 0.6, 2.3, 2.5, [m["cliff_wet"], m["moss"]], 6, ((1, 0), (0.8, 0.6), (0.3, 1)), 0.35)
    add_waterfall(
        layers, g_rock,
        origin=r_sc.at(0.0, 0.0),
        across=r_sc.left,
        outward=r_sc.forward,
        width=(r_sc.width + 2.2) * 2.0,
        top_z=r_sc.p.z + 9.4,
        bot_z=r_sc.p.z - 0.5,
        bow=2.1,
        m=m,
        ledges=0,
        is_curtain=True,
        add_alcove=False,
        sfx=False,
        label="Shortcut Veil",
    )

    # Export each animated waterfall layer as its own track mesh with NATIVE STK anim_dy < 0!
    anim_specs = (
        ("core", "Waterfall core", "rivendell_wfall_core.png", -1.10),
        ("foam", "Waterfall foam", "rivendell_wfall_foam.png", -1.65),
        ("mist", "Waterfall mist", "rivendell_wfall_mist.png", -0.70),
        ("curtain", "Waterfall curtain", "rivendell_wfall_curtain.png", -1.35),
        ("pool", "Waterfall pools", None, 0.0),
    )
    for key, obj_name, tex_name, dy in anim_specs:
        obj = layers[key].build(obj_name, "NONE")
        if obj is not None and tex_name:
            obj["enable_anim_texture"] = "true"
            obj["anim_texture"] = tex_name
            obj["anim_dy"] = float(dy)

    g_rock.build("Waterfall rock alcoves", "NONE")
    g_grotto.build("Waterfall grotto cavern", "NONE")


# ==============================================================================
# Tolkien Valley Terrain, River Bruinen, Cliffs, Mountains & Skylines
# ==============================================================================

def build_river_and_valley_floor(m):
    """Build the stepped Bruinen river (animated downstream!), golden sandbanks,
    emerald meadows, and lower gorge basin inspired by Tolkien's illustration."""
    g_river = Geometry()
    g_banks = Geometry()

    # Upper Bruinen River (from Gorge Head Y=590 down to Foreground Stepped Falls Y=28, z=11.0m)
    # Meanders gently through the deep valley cleft.
    upper_pts = [
        (0.0, 595.0, 44.0),
        (8.0, 490.0, 46.0),
        (22.0, 380.0, 42.0),
        (16.0, 270.0, 38.0),
        (36.0, 175.0, 36.0),
        (46.0, 92.0, 32.0),   # Right beneath Bruinen Single-Arch Bridge!
        (38.0, 28.0, 31.0),   # Crest of Tolkien Foreground Stepped Waterfall!
    ]
    # Lower Bruinen River (from base of Foreground Falls Y=22 south to Y=-290, z=2.0m)
    lower_pts = [
        (38.0, 22.0, 34.0),
        (18.0, -45.0, 42.0),
        (-28.0, -135.0, 52.0),
        (-68.0, -260.0, 65.0),
    ]

    def build_channel(pts, z_water, bank_z_off):
        acc_len = 0.0
        for (x0, y0, w0), (x1, y1, w1) in zip(pts, pts[1:]):
            seg_len = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
            # River water strip: V increases upstream (high y -> high v_blend -> low v_spm)
            # With negative anim_dy (-0.55), rapids flow DOWNSTREAM (-Y)!
            v0 = -acc_len * 0.04
            v1 = -(acc_len + seg_len) * 0.04
            p00 = Vector((x0 - w0, y0, z_water))
            p10 = Vector((x0 + w0, y0, z_water))
            p11 = Vector((x1 + w1, y1, z_water))
            p01 = Vector((x1 - w1, y1, z_water))
            g_river.face([p00, p01, p11, p10], m["rapids"], [(0, v0), (0, v1), (3, v1), (3, v0)])

            # Golden-ochre sand/gravel banks + emerald meadow flats flanking the river!
            for s in (-1, 1):
                b0 = Vector((x0 + s * w0, y0, z_water - 0.2))
                b1 = Vector((x1 + s * w1, y1, z_water - 0.2))
                s0 = Vector((x0 + s * (w0 + 18.0), y0, z_water + bank_z_off))
                s1 = Vector((x1 + s * (w1 + 18.0), y1, z_water + bank_z_off))
                m0 = Vector((x0 + s * (w0 + 82.0), y0, z_water + bank_z_off + 1.3))
                m1 = Vector((x1 + s * (w1 + 82.0), y1, z_water + bank_z_off + 1.3))
                q_sand = [b0, b1, s1, s0]
                q_mead = [s0, s1, m1, m0]
                g_banks.face(q_sand if s > 0 else q_sand[::-1], m["sandbank"])
                g_banks.face(q_mead if s > 0 else q_mead[::-1], m["meadow"])
            acc_len += seg_len

    build_channel(upper_pts, 11.0, 0.65)
    build_channel(lower_pts, 2.0, 1.4)

    # Broad fallback water basin far below everything (z=-6) so no sky void ever peeks beneath cliffs
    g_river.box((20, 220, -8), (1500, 1450, 4), m["rapids"])

    # River ambient audio emitters along the Bruinen valley
    for rx, ry, rz in ((44, 88, 14), (24, 240, 14), (10, -45, 6)):
        _add_sfx_emitter(f"Bruinen River {ry}", (rx, ry, rz), "river_loop.ogg", 0.75, 0.04, 150.0)

    obj_riv = g_river.build("Bruinen River", "NONE")
    if obj_riv is not None:
        obj_riv["enable_anim_texture"] = "true"
        obj_riv["anim_texture"] = "rivendell_rapids.png"
        obj_riv["anim_dy"] = -0.55
    g_banks.build("Bruinen golden banks", "NONE")


def build_tolkien_cliffs_and_mountains(m):
    """Build continuous sculpted pale-granite & warm-ochre canyon cliff walls
    crowned with green forested ridges, and jagged snow-capped alpine Misty Mountains."""
    g_cliffs = Geometry()
    g_mtn = Geometry()

    def cliff_ribbon(spine_pts, out_sign, cliff_mats, top_mat, forest_bias=0.3):
        """Build a continuous sculpted faceted cliff wall with stepped ledges & green forested ridge."""
        # Resample spine smoothly into ~28 columns
        n_col = 28
        cols = []
        for i in range(n_col + 1):
            u = i / n_col * (len(spine_pts) - 1)
            k = min(int(u), len(spine_pts) - 2)
            f = u - k
            x0, y0, h0 = spine_pts[k]
            x1, y1, h1 = spine_pts[k + 1]
            cx = blend(x0, x1, f)
            cy = blend(y0, y1, f)
            ch = blend(h0, h1, f) + 12.0 * sin(i * 1.15) + 7.0 * cos(i * 2.3)
            cols.append((cx, cy, ch))

        # Compute outward normals & 6 elevation profile tiers:
        # 0: base talus -> 1: lower cliff -> 2: mid sheer face -> 3: upper cliff crest ->
        # 4: lush green forested terrace slope -> 5: high forested mountain back-ridge!
        tiers = [
            (-16.0,  -8.0, 0.0),   # base buried deep below valley
            (  0.0,  14.0, 0.28),  # lower stratified cliff
            ( 14.0,  26.0, 0.68),  # towering sheer cliff face
            ( 32.0,  34.0, 1.00),  # sharp cliff rim!
            ( 74.0,  46.0, 1.24),  # lush emerald forested upper slope (just like Tolkien's art!)
            (155.0,  58.0, 1.52),  # high ridge blending toward mountains
        ]
        grid = []
        for i, (cx, cy, ch) in enumerate(cols):
            p_prev = cols[max(0, i - 1)]
            p_next = cols[min(n_col, i + 1)]
            tang = Vector((p_next[0] - p_prev[0], p_next[1] - p_prev[1], 0)).normalized()
            out_v = Vector((tang.y * out_sign, -tang.x * out_sign, 0))
            col_pts = []
            for ti, (push, jitter_amp, hf) in enumerate(tiers):
                # Craggy rock rib relief (stronger on sheer rock tiers)
                crag = sin(i * 1.9 + ti * 1.3) * (jitter_amp * 0.42) + cos(i * 3.7 - ti * 0.9) * (jitter_amp * 0.24)
                z = -18.0 if ti == 0 else ch * hf + sin(i * 2.1 + ti) * 4.5
                pos = Vector((cx, cy, z)) + out_v * (push + crag)
                col_pts.append(pos)
            grid.append(col_pts)

        for i in range(n_col):
            for ti in range(len(tiers) - 1):
                p00, p10 = grid[i][ti], grid[i + 1][ti]
                p11, p01 = grid[i + 1][ti + 1], grid[i][ti + 1]
                if ti < 3:
                    mat = cliff_mats[min(ti, len(cliff_mats) - 1)]
                else:
                    mat = top_mat
                quad = [p00, p10, p11, p01] if out_sign > 0 else [p00, p01, p11, p10]
                g_cliffs.face(quad, mat)
            # Crown the forested upper ledge (tier 3..4) with grounded trees sitting strictly ON the slope!
            if i % 2 == 0:
                for k in range(2):
                    u_slope = 0.35 + k * 0.38
                    v_along = 0.25 + (k % 2) * 0.50
                    p_a = grid[i][3].lerp(grid[i][4], u_slope)
                    p_b = grid[i + 1][3].lerp(grid[i + 1][4], u_slope)
                    tp = p_a.lerp(p_b, v_along) - UP * 2.2
                    if (i + k) % 2 == 0:
                        grove(g_cliffs, tp, RNG.uniform(15, 23), m, autumn_bias=forest_bias)
                    else:
                        cedar(g_cliffs, tp, RNG.uniform(16, 25), m)

    # West Pale-Granite Sheer Canyon Wall (signature massive pale white-grey cliff on left of Tolkien's art!)
    west_spine = [
        (-440, -200, 125), (-475, -55, 138), (-485, 95, 150),
        (-472, 245, 162), (-442, 415, 174), (-355, 585, 184), (-145, 678, 182),
    ]
    cliff_ribbon(west_spine, -1.0, [m["cliff_mid"], m["cliff_pale"], m["cliff_pale"]], m["grass2"], forest_bias=0.28)

    # East Warm-Ochre-to-Pale Sheer Canyon Wall (signature golden-ochre cliffs on right of Tolkien's art!)
    east_spine = [
        (330, -170, 118), (415, -15, 132), (485, 145, 148),
        (542, 325, 166), (485, 495, 178), (355, 635, 182), (145, 682, 180),
    ]
    cliff_ribbon(east_spine, 1.0, [m["cliff_ochre"], m["cliff_ochre"], m["cliff_pale"]], m["meadow"], forest_bias=0.32)

    # Jagged Multi-Ridged Snow-Capped Alpine Misty Mountains (NO uniform cones!)
    def alpine_massif(cx, cy, rx, ry, h, yaw_d, snow_frac=0.58):
        """Asymmetric sharp-crested alpine peak with faceted snow ridges & rock shoulders."""
        yaw = radians(yaw_d)
        x_ax = Vector((cos(yaw), sin(yaw), 0))
        y_ax = UP.cross(x_ax)
        origin = Vector((cx, cy, -24.0))
        # 5-point irregular star-ridge base tapering to a sharp offset alpine crest!
        n_sp = 10
        crest = origin + x_ax * (rx * 0.08) + UP * h
        rings = []
        for frac, rad_s, z_s in ((0.0, 1.0, 0.0), (0.38, 0.68, 0.36), (0.70, 0.36, 0.68), (0.92, 0.12, 0.90)):
            ring = []
            for j in range(n_sp):
                ang = j * 2 * pi / n_sp
                # Alternating sharp ridge spurs & deep couloir gullies
                spur = 1.28 if j % 2 == 0 else 0.72
                wobble = 1.0 + 0.16 * sin(j * 2.7 + cx * 0.01)
                r_x = rx * rad_s * spur * wobble
                r_y = ry * rad_s * spur * wobble
                z = h * z_s + (14.0 * (1.0 - frac) if j % 2 == 0 else -12.0 * (1.0 - frac))
                ring.append(origin + x_ax * (cos(ang) * r_x) + y_ax * (sin(ang) * r_y) + UP * max(0.0, z))
            rings.append(ring)
        for ti, (a, b) in enumerate(zip(rings, rings[1:])):
            mat = m["cliff_mid"] if ti == 0 else (m["cliff_pale"] if ti == 1 and snow_frac < 0.7 else m["snow"])
            for j in range(n_sp):
                g_mtn.face([a[j - 1], a[j], b[j], b[j - 1]], mat)
        top_r = rings[-1]
        for j in range(n_sp):
            g_mtn.face([top_r[j - 1], top_r[j], crest], m["snow"])

    # North Hero Massif: dramatic central snowy spire framed straight down Tolkien's cleft!
    alpine_massif(  12, 1020, 290, 210, 495,   8, 0.72)  # Central iconic snowy peak!
    alpine_massif(-220,  965, 250, 190, 415, -18, 0.68)  # West snowy alpine shoulder
    alpine_massif( 245,  955, 260, 195, 428,  22, 0.68)  # East snowy alpine shoulder
    alpine_massif(-465,  865, 240, 185, 365, -35, 0.62)
    alpine_massif( 490,  860, 245, 190, 378,  32, 0.62)

    # Enclosing distant alpine mountain range around the other 3 sides of the horizon
    for i in range(18):
        ang = -0.35 + i * (2 * pi - 1.35) / 17.0
        if 0.85 < (ang % (2 * pi)) < 2.30:
            continue
        dx = RNG.uniform(860, 1020)
        dy = RNG.uniform(760, 920)
        alpine_massif(
            20 + cos(ang) * dx, 240 + sin(ang) * dy,
            RNG.uniform(220, 310), RNG.uniform(160, 230),
            RNG.uniform(255, 410), RNG.uniform(-45, 45),
            0.65 if i % 2 == 0 else 0.50,
        )

    g_cliffs.build("Tolkien Gorge Cliffs", "NONE")
    g_mtn.build("Misty Mountains", "NONE")


def build_skyline_and_landmarks(m):
    """Place the Last Homely House, prominent roadside Elvish districts, High
    Cloister skyline, grounded cliff stairs, and return building sightline zones."""
    g = Geometry()
    clear_zones = []  # (x, y, radius) where roadside trees are suppressed for clear views!

    # 1. HERO LANDMARK: The Last Homely House right beside the Start/Finish Courtyard!
    # Unobstructed view immediately from the start grid AND from the Bruinen Arch Bridge!
    hh_pos = (-92, 122, 28.5)
    homely_house(g, hh_pos, radians(-8), m)
    clear_zones.append((hh_pos[0], hh_pos[1], 56.0))

    # 2. Prominent Roadside Elven Buildings along EVERY major sector (facing the track!)
    # Placed at exact road-relative offsets (side=+1 left, -1 right; dist=16..22m from road edge)
    # so they are richly visible as you race without ever touching the roadway.
    roadside_buildings = [
        # (t, side, edge_dist, kind, scale, variant)
        (0.55, -1, 18.0, "rotunda", 0.95, 0),  # Start courtyard overlook gazebo (right)
        (1.05,  1, 20.0, "spire",   0.85, 0),  # Courtyard sentinel star-spire (left)
        (3.45, -1, 19.0, "villa",   1.00, 0),  # East meadow terracotta villa (right)
        (4.35, -1, 18.5, "rotunda", 0.95, 1),  # Birch S-bend garden gazebo (right)
        (5.45, -1, 19.5, "villa",   1.05, 1),  # River bend teal-roofed cloister villa
        (6.45,  1, 19.5, "villa",   1.05, 2),  # Foothill slate villa facing approach
        (7.40,  1, 18.0, "rotunda", 0.95, 2),  # Ochre cliff overlook rotunda (valley side)
        (8.15, -1, 20.0, "villa",   1.10, 0),  # Banked hairpin cliffside villa (terracotta)
        (8.75,  1, 19.0, "spire",   0.92, 1),  # Upper ochre switchback star-spire!
        (9.35, -1, 19.5, "villa",   1.05, 3),  # Upper ochre copper-roofed hall
        (10.55, 1, 19.5, "villa",   1.05, 4),  # Aqueduct surge overlook villa (terracotta)
        (11.35,-1, 19.5, "villa",   1.15, 1),  # High city entry cloister hall
        (11.75, 1, 18.5, "spire",   0.95, 2),  # High Cloister Gateway star-spire!
        (13.05,-1, 19.5, "villa",   1.15, 0),  # North Terrace grand villa beside Skybridge
        (15.25,-1, 20.0, "villa",   1.15, 2),  # West Citadel arrival hall
        (15.85, 1, 18.5, "rotunda", 0.95, 3),  # West cliff canyon-edge gazebo (valley side)
        (16.45,-1, 19.5, "villa",   1.10, 3),  # Pre-waterfall Elven watch-villa
        (16.95, 1, 18.5, "spire",   0.90, 3),  # Waterfall Sentinel Star-Spire!
        (19.25,-1, 19.5, "villa",   1.05, 0),  # Post-grotto sanctuary villa (terracotta)
        (20.45,-1, 19.5, "villa",   1.05, 1),  # Lower pale-cliff villa
        (21.45,-1, 19.0, "rotunda", 0.95, 0),  # Foreground falls viewing gazebo
        (22.55, 1, 18.5, "villa",   1.00, 4),  # South meadow riverside villa
    ]
    for bt, bside, bdist, bkind, bsc, bvar in roadside_buildings:
        r = row(bt)
        bp = r.at(bside * (r.width + bdist), -1.0)
        # Orient front facade (+y/-y) directly toward the roadway!
        byaw = r.yaw + (0.0 if bside > 0 else pi)
        if bkind == "villa":
            cloister_villa(g, bp, 19 * bsc, 11 * bsc, 11 * bsc, byaw, m, bvar)
        elif bkind == "spire":
            star_spire(g, bp, 4.8 * bsc, 32 * bsc, byaw, m, bvar)
        else:
            garden_rotunda(g, bp, 6.6 * bsc, 8.2 * bsc, m, bvar)
        clear_zones.append((bp.x, bp.y, 34.0))

    # 3. Distant High Cloister District & Valley Landmarks (NO off-plinth floating trees!)
    north_placements = [
        (-215, 628, 92, "villa",  -16, 1.15, 0),
        (-155, 636, 98, "spire",  -10, 1.05, 0),
        ( -92, 628, 95, "villa",   -6, 1.25, 1),
        (  55, 648, 98, "villa",    8, 1.20, 2),
        ( 125, 650, 102, "spire",  12, 1.15, 1),
        ( 192, 638, 94, "villa",   22, 1.15, 3),
        ( 256, 602, 86, "rotunda", 18, 1.00, 0),
        ( 148, 522, 74, "villa",   15, 0.95, 4),
        (  52, 514, 72, "rotunda",  0, 0.95, 1),
        (-268, 568, 82, "spire",  -32, 1.05, 2),
        # Mid-valley terraced villas & riverside rotundas clearly visible across the gorge
        (-176, 248, 36, "villa",  -78, 1.05, 0),
        (-168, 318, 44, "rotunda",  0, 0.95, 2),
        (-152, 382, 50, "spire",  -65, 0.95, 3),
        ( 155, 305, 34, "villa",  105, 1.00, 1),
        ( 148, 378, 42, "rotunda",  0, 0.95, 3),
        (  96,  14, 15, "rotunda",  0, 0.85, 0),  # Riverside gazebo near foreground falls!
    ]
    for x, y, z, kind, yaw_d, sc, var in north_placements:
        yaw = radians(yaw_d)
        if kind == "villa":
            cloister_villa(g, (x, y, z), 20 * sc, 11.5 * sc, 11.5 * sc, yaw, m, var)
        elif kind == "spire":
            star_spire(g, (x, y, z), 5.2 * sc, 34 * sc, yaw, m, var)
        else:
            garden_rotunda(g, (x, y, z), 6.8 * sc, 8.2 * sc, m, var)

    # 4. Grounded Carved Cliffside Stone Stairways (hugging the ochre cliff & Homely House terrace)
    build_cliff_stairs(g, (315, 186, 22), (376, 224, 38), 4.6, m)
    build_cliff_stairs(g, (-72, 118, 14), (-92, 122, 28), 4.2, m)

    # 5. Cloister Arcades & Architectural Threshold Arches framing key transitions
    build_cloister_arcade(g, 23.10, 23.82, 0.18, m, roofed=False)   # Final Lantern Colonnade
    build_cloister_arcade(g, 12.10, 12.82, 0.18, m, roofed=True)    # High Cloister Overlook Gallery
    build_cloister_arcade(g, 18.88, 18.88, 1.0, m, roofed=False)    # Grotto Exit Sanctuary Arch (wet->dry threshold!)
    build_cloister_arcade(g, 0.0, 0.0, 1.0, m, roofed=False)        # Grand Start/Finish Arch!

    r0 = row(0.0)
    for i in range(24):
        g.box(r0.at(i * 0.75 - 8.625, 0.022), (0.85, 0.75, 0.024), m["white" if i % 2 else "jade"], r0.yaw)

    g.build("Rivendell Landmarks", "NONE")
    return clear_zones


def hidden_paths(rows, m):
    """Dress the two shortcut corridors (Bruinen Ford & Cascade Ledge)."""
    main = MainRoadGrade(rows)
    for branch in BRANCHES:
        g = Geometry()
        path = branch.rows(2.2)
        is_ford = branch.name == "Bruinen Ford"
        for i, (a, b) in enumerate(zip(path, path[1:])):
            gap = main.at(a.p)[0]
            if gap < 9.5:
                continue
            for side in (-1, 1):
                def verge(r, d, z):
                    return r.at(side * (r.width + 1.8 + d), z)

                if gap > 20.0:
                    verge_mat = "sandbank" if is_ford else "moss"
                    drop_mat = "cliff_ochre" if is_ford else "cliff_pale"
                    for d, z, e, h, mat in [(0, -0.10, 6.5, -0.45, verge_mat), (6.5, -0.45, 7.5, -55.0, drop_mat)]:
                        vs = [verge(a, d, z), verge(b, d, z), verge(b, e, h), verge(a, e, h)]
                        g.face(vs if side == 1 else vs[::-1], m[mat])
                    if i % 4 == 0:
                        if is_ford:
                            birch(g, verge(a, 4.5, -0.35), RNG.uniform(10, 16), m)
                        else:
                            cedar(g, verge(a, 4.2, -0.30), RNG.uniform(10, 16), m)
                if gap > 18.0:
                    rail_mat = m["stone"] if is_ford else m["wood"]
                    g.beam(verge(a, 0.2, 0.32), verge(b, 0.2, 0.32), 0.42, rail_mat)
                    if i % 10 == 0:
                        lp = verge(a, 0.2, 0.0)
                        elven_road_lamp(g, lp, a.at(0.0, 0.0) - lp, m, tall=False)
            if gap > 26.0 and i % 18 == 0:
                link("Hidden spring", None, "nitro-small").location = a.at(0, 0.58)
        g.build(branch.name + " scenery")


def valley_corridor(rows, m):
    """Build road edges, bridges, cliff skirts, silver birches, wildflowers, and items."""
    hidden_paths(rows, m)
    build_river_and_valley_floor(m)
    build_tolkien_cliffs_and_mountains(m)
    build_waterfalls_and_grotto(rows, m)
    clear_zones = build_skyline_and_landmarks(m)

    def near_building(pt):
        for bx, by, br in clear_zones:
            if (pt.x - bx) ** 2 + (pt.y - by) ** 2 < br * br:
                return True
        return False

    paths = [MainRoadGrade(branch.rows(2.2)) for branch in BRANCHES]
    gold, stone, wood = m["brass"], m["trim"], m["wood"]

    g = Geometry()
    for index, (a, b) in enumerate(zip(rows, rows[1:])):
        if index % 44 == 0:
            g = Geometry()
        t = (a.t + b.t) * 0.5
        low_bridge = in_span(t, BRIDGE_LOW)
        high_bridge = in_span(t, BRIDGE_HIGH)
        span = low_bridge or high_bridge
        in_grotto = in_span(t, GROTTO_RANGE)

        for s in (-1, 1):
            # Inside fork openings for the two shortcuts
            fork = (s == 1 and 3.0 < t < 6.0) or (s == 1 and 19.0 < t < 22.0)

            def edge(r, d=0.0, z=0.0):
                return r.at(s * (r.width + d), z)

            def panel(d, z, e, h, mat):
                vs = [edge(a, d, z), edge(b, d, z), edge(b, e, h), edge(a, e, h)]
                g.face(vs if s > 0 else vs[::-1], mat)

            # Inlaid Elven golden-jade edge trim & deep grounded stone curb retaining wall
            panel(-0.62, 0.014, -0.45, 0.014, gold)
            panel(-0.42, 0.014, -0.15, 0.014, m["jade"])
            panel(0.0, 0.0, 2.0, 0.0, stone)
            panel(2.0, 0.0, 2.0, -18.0 if not span else -3.2, m["stone"])

            if not span:
                # Smoothly blended verge drop at shortcut junctions (eliminates vertical slit gaps!)
                fork_w = 0.0
                if s == 1:
                    if 2.6 < t < 6.4:
                        fork_w = fade(2.6, 3.1, t) * (1.0 - fade(5.9, 6.4, t))
                    elif 18.6 < t < 22.4:
                        fork_w = fade(18.6, 19.1, t) * (1.0 - fade(21.9, 22.4, t))
                v_drop = blend(-1.4, -2.8, fork_w)
                is_east_ochre = 3.2 < t < 11.2
                verge_mat = m["meadow"] if (t < 6.5 or t > 19.5) else m["grass2"] if is_east_ochre else m["moss"]
                cliff_mat = m["cliff_ochre"] if is_east_ochre else m["cliff_pale"]
                panel(2.0, -0.02, 12.5, v_drop, verge_mat)
                panel(12.5, v_drop, 22.0, -9.5, m["meadow"] if t < 6.5 else m["green"])
                panel(22.0, -9.5, 24.5, -108.0, cliff_mat)

            if fork:
                path = paths[0 if t < 10.0 else 1]
                if index % 3 == 0:
                    for d in (4.5, 11.5):
                        p = edge(a, d + RNG.uniform(-1, 1), -0.22 * (d - 2))
                        if path.at(p)[0] > 6.5:
                            if t < 10.0:
                                birch(g, p, RNG.uniform(10, 16), m)
                            else:
                                cedar(g, p, RNG.uniform(10, 17), m)
                continue

            # Carved pale-stone balustrade + brass rail along road edges
            g.beam(edge(a, 1.65, 0.92), edge(b, 1.65, 0.92), 0.22, gold)
            g.beam(edge(a, 1.65, 0.30), edge(b, 1.65, 0.30), 0.46, stone)
            if index % 2 == 0:
                g.beam(edge(a, 1.65, 0.0), edge(a, 1.65, 1.04), 0.22, stone)

            if not in_grotto and index % 8 == 0:
                p = edge(a, 1.65)
                elven_road_lamp(g, p, a.at(0.0, 0.0) - p, m, tall=True)

            if low_bridge:
                # TOLKIEN'S ICONIC SINGLE-ARCH BRUINEN STONE BRIDGE (t=1.58..2.62)!
                # Parabolic stone arch rising gracefully over the Bruinen rapids!
                u0 = (a.t - BRIDGE_LOW[0]) / (BRIDGE_LOW[1] - BRIDGE_LOW[0])
                u1 = (b.t - BRIDGE_LOW[0]) / (BRIDGE_LOW[1] - BRIDGE_LOW[0])
                drop0 = -2.2 - 11.5 * (2.0 * u0 - 1.0) ** 2
                drop1 = -2.2 - 11.5 * (2.0 * u1 - 1.0) ** 2
                g.beam(edge(a, 1.0, drop0), edge(b, 1.0, drop1), 2.1, m["trim"])
                g.beam(edge(a, 1.0, -1.8), edge(b, 1.0, -1.8), 1.6, m["stone"])
                # Spandrel masonry filling between bridge deck and parabolic stone arch
                vs_sp = [edge(a, 1.2, -1.2), edge(b, 1.2, -1.2), edge(b, 1.2, drop1), edge(a, 1.2, drop0)]
                g.face(vs_sp if s > 0 else vs_sp[::-1], m["limestone"])
                g.face(vs_sp[::-1] if s > 0 else vs_sp, m["limestone"])
            elif high_bridge:
                # HIGH GORGE SKYBRIDGE with tall soaring pale-stone piers & pointed arches
                p = edge(a, 1.0, -2.0)
                if index % 12 == 0:
                    g.cylinder(p - UP * 52, 1.9, 104, stone, 8)
                g.beam(p, edge(b, 1.0, -2.0), 2.1, m["stone"])
                g.beam(p, edge(b, 1.0, -2.0), 0.32, gold)
                phase = index % 12
                g.beam(
                    edge(a, 1.0, -3.0 - 15.0 * ((phase - 6) / 6) ** 2),
                    edge(b, 1.0, -3.0 - 15.0 * ((phase - 5) / 6) ** 2),
                    1.35,
                    stone,
                )
            elif not in_grotto:
                # Curated sightlines: keep valley overlooks & building fronts OPEN so Elvish
                # architecture shines clearly instead of hiding behind walls of trees!
                in_valley = (2.6 < t < 7.0) or (19.0 < t < 23.2)
                open_vista = (
                    (t < 1.6)
                    or (11.6 < t < 16.2)
                    or (s == 1 and 18.6 < t < 20.8)
                )
                tp_near = edge(a, 9.5, -0.8)
                if not open_vista and not near_building(tp_near):
                    if index % 7 == 0:
                        if in_valley and (index + s) % 2 == 0:
                            birch(g, edge(a, RNG.uniform(7.0, 12.0), -0.6), RNG.uniform(11, 17), m)
                        else:
                            grove(g, edge(a, RNG.uniform(8.0, 13.0), -0.8), RNG.uniform(9, 16), m, autumn_bias=0.55)
                    if index % 9 == 0:
                        cedar(g, edge(a, RNG.uniform(11.5, 16.0), -1.4), RNG.uniform(12, 20), m)
                if index % 2 == 0 and (in_valley or t < 1.5):
                    wildflower_tuft(g, edge(a, RNG.uniform(3.0, 7.0), -0.35), m)

        if index % 44 == 43 or b == rows[-1]:
            g.build(f"Terrace {index}")

    # Item boxes & nitro canisters distributed cleanly around all 24 segments
    for i in range(1, N_SEG * 2):
        t_item = i * 0.5
        r = row(t_item)
        if i % 4 == 0:
            for x_off in (-4.2, 0.0, 4.2):
                link("Star item", None, "item").location = r.at(x_off, 0.58)
        elif i % 2 == 0:
            x_off = 3.0 * ((-1) ** (i // 2))
            kind = "nitro-big" if i in (10, 22, 36) else "nitro-small"
            link("Star nitro", None, kind).location = r.at(x_off, 0.58)


def build_road(rows, m):
    """Build the main racing surface continuously with wet splashing cobbles & boost pads."""
    g = Geometry()
    for a, b in zip(rows, rows[1:]):
        t = (a.t + b.t) * 0.5
        if in_span(t, WET_ROAD_RANGE):
            base_mat = m["wetpave"]
        elif in_span(t, BRIDGE_LOW) or in_span(t, BRIDGE_HIGH):
            base_mat = m["bridge_deck"]
        else:
            base_mat = m["pave"]
        # Continuous full-width deck guarantees zero seam cracks at boost transitions
        strip(g, a, b, lambda r: -r.width, lambda r: r.width, base_mat)
        if any(in_span(t, sp) for sp in BOOST_SPANS):
            pts = [a.at(-3.4, 0.024), a.at(3.4, 0.024), b.at(3.4, 0.024), b.at(-3.4, 0.024)][::-1]
            g.face(pts, m["booster"], [(0, 0), (0, 1), (1, 1), (1, 0)])
    g.build("Causeway", "NONE")


def scene_settings():
    scene = bpy.context.scene
    for key, value in {
        "is_stk_track": "true",
        "name": "Rivendell - The Last Homely House",
        "code": CODE,
        "track_version": 7,
        "groups": "addons",
        "designer": "hna and Antigravity",
        "music": "garden.music",
        "screenshot": "screenshot.jpg",
        "sky_type": "box",
        "camera_far": "1100",
        "smooth_normals": "false",
        "default_num_laps": 3,
        "shadows": "true",
        "duringday": "day",
        "reverse": "false",
        "precalculate_tangents": "true",
        "start_karts_per_row": "3",
        "start_forwards_distance": "2.15",
        "start_sidewards_distance": "2.2",
        "start_upwards_distance": "0.2",
    }.items():
        scene[key] = value
    for i, side in enumerate(("north", "top", "bottom", "east", "west", "south"), 1):
        scene[f"sky_texture{i}"] = f"generic_lightblue_skybox_{side}.png"

    # Bright crisp alpine valley sunlight inspired by Tolkien's luminous watercolor palette
    data = bpy.data.lights.new(PREFIX + "Valley Sun", "SUN")
    data.energy = 4.6
    data.angle = radians(6)
    data.color = (1.0, 0.91, 0.78)
    sun = link("Valley Sun", data, "SUN")
    sun.location = (-260, -340, 440)
    sun.rotation_euler = (-sun.location).to_track_quat("-Z", "Y").to_euler()
    sun["ambient"] = "116 126 140"
    sun["diffuse"] = "246 230 202"
    sun["specular"] = "242 228 198"

    world = bpy.data.worlds.new(PREFIX + "Alpine Valley Sky")
    scene.world = world
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    gradient = nodes.new("ShaderNodeValToRGB")
    gradient.color_ramp.elements[0].position = 0.0
    gradient.color_ramp.elements[0].color = (0.46, 0.68, 0.84, 1.0)
    gradient.color_ramp.elements[1].position = 0.55
    gradient.color_ramp.elements[1].color = (0.14, 0.34, 0.58, 1.0)
    coordinates = nodes.new("ShaderNodeTexCoord")
    separate = nodes.new("ShaderNodeSeparateXYZ")
    links.new(coordinates.outputs["Normal"], separate.inputs[0])
    links.new(separate.outputs["Z"], gradient.inputs[0])
    links.new(gradient.outputs[0], nodes.get("Background").inputs["Color"])
    nodes.get("Background").inputs["Strength"].default_value = 0.78
    scene.render.fps = 25


def render_camera(name, position, target, lens):
    data = bpy.data.cameras.new(PREFIX + name)
    data.lens = lens
    data.clip_end = 1500
    camera = link(name, data, "IGNORE")
    camera.location = position
    camera.rotation_euler = (Vector(target) - camera.location).to_track_quat("-Z", "Y").to_euler()
    return camera


def tools_module(name):
    import sys

    path = str(TOOLS)
    if path not in sys.path:
        sys.path.insert(0, path)
    return __import__(name)


def verify_waterfalls(stage):
    """Programmatically verify downward waterfall flow, alpha & pass-through flags."""
    import xml.etree.ElementTree as ET

    sc = ET.parse(stage / "scene.xml").getroot()
    mats = ET.parse(stage / "materials.xml").getroot()
    anim_dy = {a.get("name"): float(a.get("dy", "0")) for a in sc.findall(".//animated-texture")}
    mat_map = {el.get("name"): el.attrib for el in mats.findall("material")}

    for tex in ("rivendell_wfall_core.png", "rivendell_wfall_foam.png", "rivendell_wfall_mist.png", "rivendell_wfall_curtain.png"):
        assert tex in anim_dy and anim_dy[tex] < 0, f"{tex} must have negative dy for downward flow, got {anim_dy.get(tex)}"
        assert mat_map[tex].get("shader") == "alphablend", f"{tex} missing alphablend"
        assert mat_map[tex].get("ignore") == "Y", f"{tex} missing ignore='Y' pass-through"
    assert anim_dy.get("rivendell_rapids.png", 0) < 0, "Bruinen rapids must scroll downstream (dy < 0)"

    # Verify SPM UV-to-height polarity on exported rivendell_track.spm (top = low v_spm)
    spm_path = stage / f"{CODE}_track.spm"
    with open(spm_path, "rb") as f:
        assert f.read(2) == b"SP"
        f.read(1)
        flags = f.read(1)[0]
        read_normal, read_vcolor, read_tangent = bool(flags & 1), bool(flags & 2), bool(flags & 4)
        f.read(24)
        mat_count = struct.unpack("<H", f.read(2))[0]
        spm_mats = []
        for _ in range(mat_count):
            t1 = f.read(f.read(1)[0]).decode()
            t2 = f.read(f.read(1)[0]).decode()
            spm_mats.append((t1, t2))
        sec_count = struct.unpack("<H", f.read(2))[0]
        checked = {}
        for _ in range(sec_count):
            mc = struct.unpack("<H", f.read(2))[0]
            for _ in range(mc):
                vc = struct.unpack("<I", f.read(4))[0]
                ic = struct.unpack("<I", f.read(4))[0]
                mid = struct.unpack("<H", f.read(2))[0]
                t1, t2 = spm_mats[mid]
                uv1, uv2 = bool(t1), bool(t2)
                ys, vs = [], []
                for _ in range(vc):
                    x, y_up, z = struct.unpack("<fff", f.read(12))
                    if read_normal:
                        f.read(4)
                    if read_vcolor:
                        if f.read(1)[0] != 128:
                            f.read(3)
                    if uv1:
                        _, vv = struct.unpack("<ee", f.read(4))
                        if "wfall_" in t1:
                            ys.append(y_up)
                            vs.append(vv)
                        if uv2:
                            f.read(4)
                        if read_tangent:
                            f.read(4)
                idx_sz = 4 if vc > 65535 else 2 if vc > 255 else 1
                f.read(ic * idx_sz)
                if ys:
                    checked.setdefault(t1, ([], []))
                    checked[t1][0].extend(ys)
                    checked[t1][1].extend(vs)
    for tex, (ys, vs) in checked.items():
        ym = sum(ys) / len(ys)
        vm = sum(vs) / len(vs)
        cov = sum((y - ym) * (v - vm) for y, v in zip(ys, vs))
        assert cov < 0, f"{tex} SPM UV polarity inverted (cov={cov:.2f}); must be < 0 for negative dy!"
        print(f"[waterfall-qa] {tex}: {len(ys)} verts, cov(y_up,v_spm)={cov:.1f} < 0, dy={anim_dy[tex]:.2f} -> DOWNWARD OK")


def export_track(stage):
    addon_utils.enable("io_antarctica_scene", default_set=True)
    addon_utils.enable("io_scene_spm", default_set=True)
    bpy.context.preferences.addons["io_antarctica_scene"].preferences.stk_assets_path = str(ASSETS)
    result = bpy.ops.screen.stk_track_export(filepath=str(stage / CODE))
    assert result == {"FINISHED"}, result
    required = ("track.xml", "scene.xml", "quads.xml", "graph.xml", "materials.xml", f"{CODE}_track.spm")
    for name in required:
        assert (stage / name).stat().st_size > 0, name

    # Sanitize stray '/>>' emitted by io_antarctica_scene on material <sfx .../> tags
    mat_xml = stage / "materials.xml"
    mat_xml.write_text(mat_xml.read_text().replace("/>>", "/>"))

    ring = tools_module("stkexport").check_chain(str(stage / "scene.xml"), ahead=CHAIN_AHEAD)
    print(f"[checks] chain thickened: {len(ring)} groups, each gate arms the next {CHAIN_AHEAD}")
    checkqa = tools_module("checkqa")
    if (
        checkqa.main(
            ["checkqa", str(stage)],
            verge=GATE_VERGE,
            offsets=8.0,
            apex_top=8.0,
            shortcut_offsets=8.0,
            excursions=(10.0, 16.0),
        )
        != 0
    ):
        raise RuntimeError("checkqa: a sloppy line loses a lap - not exporting")
    verify_waterfalls(stage)


def main():
    RNG.seed(1447)
    scene = bpy.context.scene
    if scene.world and scene.world.name.startswith(PREFIX):
        scene.world = None
    for obj in list(bpy.data.objects):
        if obj.get("rivendell_generated") or (obj.name in ("Cube", "Camera", "Light") and bpy.data.filepath == ""):
            bpy.data.objects.remove(obj, do_unlink=True)
    for collection in (
        bpy.data.meshes, bpy.data.curves, bpy.data.lights, bpy.data.cameras,
        bpy.data.materials, bpy.data.worlds, bpy.data.actions,
    ):
        for block in list(collection):
            if block.name.startswith(PREFIX) and not block.users:
                collection.remove(block)
    for image in list(bpy.data.images):
        if image.name.startswith("rivendell_") and not image.users:
            bpy.data.images.remove(image)

    lines, length = sample(4)
    print(f"[layout] Main centerline length: {length:.1f} m ({N_SEG} segments)")
    checks_and_driveline(lines)
    rows, _ = sample(2)
    stage = ROOT / "export"
    if stage.exists():
        for old in stage.iterdir():
            if old.is_file():
                old.unlink()
    stage.mkdir(exist_ok=True)
    m = materials(stage)
    branch_surfaces(m, rows)
    build_road(rows, m)
    valley_corridor(rows, m)
    scene_settings()
    bpy.context.view_layer.update()
    export_track(stage)

    faces = sum(len(o.data.polygons) for o in scene.objects if o.type == "MESH")
    print(f"[mesh] Total Blender faces: {faces:,}")

    # Track selection screenshot: iconic Tolkien cleft vista looking down the Bruinen
    # over the stepped foreground waterfall, single-arch bridge, Last Homely House & Misty Mountains!
    scene.camera = render_camera("Tolkien Vista", (58, -125, 48), (-18, 220, 42), 26)
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 6
    scene.cycles.use_denoising = True
    scene.render.resolution_x = 960
    scene.render.resolution_y = 540
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "JPEG"
    scene.render.filepath = str(stage / "screenshot.jpg")
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(ROOT / "rivendell.blend"), compress=True)
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
