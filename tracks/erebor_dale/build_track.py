"""Build and export The Front Gate Run in Blender 5.3."""
from dataclasses import dataclass
from math import atan2, cos, pi, radians, sin
from pathlib import Path
import random
import shutil
import tempfile

import addon_utils
import bpy
from mathutils import Vector
import numpy as np


ROOT = Path(__file__).resolve().parent
TOOLS = ROOT.parent.parent / "tools"
CODE = "erebor_dale"
PREFIX = "Erebor - "
ASSETS = Path("/usr/share/supertuxkart/data")
RNG = random.Random(1447)
UP = Vector((0, 0, 1))

# How far a gate reaches past the road edge.  The road is bounded by rock or by
# building fronts, but the Dale squares, the quay and the side streets are open,
# so a gate that stops at the asphalt turns "went a little wide" into a lost lap.
GATE_VERGE = 6.0
# The checkline chain arms the next two groups, so one missed plane is survived
# (two in a row still stop the lap, so cutting a section is still caught).
CHAIN_AHEAD = 2

# (x, y, elevation, road half-width). The four straight jump controls preserve
# both the travel direction and the horizontal alignment of the STK cannon.
CONTROLS = (
    (0, 0, 2, 8.5), (110, -3, 2, 8.5), (224, 21, 4, 8.2),
    (315, 81, 11, 5.6), (384, 174, 23, 5.5), (366, 280, 36, 5.8),
    (252, 340, 44, 7.0), (164, 391, 38, 7.1), (66, 410, 24, 8.0),
    (-32, 413, 13, 8.5), (-131, 394, 7, 9.5), (-210, 335, 5, 10.5),
    (-271, 262, 6, 9.5), (-307, 174, 10, 7.6), (-288, 99, 14, 7.4),
    (-217, 22, 16, 8), (-145, 0, 17, 8), (-125, 0, 19, 8),
    (-49, 0, 3, 10.5), (-29, 0, 2, 9), (0, 0, 2, 8.5),
)
DOOR, GATE, LAUNCH, LAND = 6.0, 16.0, 17.0, 18.0


def blend(a, b, t):
    return a + (b - a) * t


def fade(a, b, x):
    t = min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)


def _base_point(t):
    t %= len(CONTROLS) - 1
    i = int(t)
    q = t - i
    n = len(CONTROLS) - 1
    a, b, c, d = (Vector(CONTROLS[(i + j) % n][:3]) for j in (-1, 0, 1, 2))
    if LAUNCH <= t < LAND:
        return Vector((blend(-125, -49, q), 0, blend(19, 3, q) + 43 * q * (1 - q)))
    if i == 16:
        return Vector((blend(-145, -125, q), 0, blend(17, 19, q)))
    if i == 18:
        return Vector((blend(-49, -29, q), 0, 2 + (1 - q) ** 2))
    return (2*b + (-a+c)*q + (2*a-5*b+4*c-d)*q*q + (-a+3*b-3*c+d)*q*q*q) / 2


def bend(t):
    """Alternating S-curves through the mine, faded out at both portals.

    One low-frequency component with a 1.45 control-unit period keeps the
    tightest radius above ~70 m, so the wide halls and the mountain cover do
    not fold. The route under Erebor gains a dozen direction changes instead
    of the single long sweep it had before.
    """
    if not 6.04 < t < 15.92:
        return 0.0
    envelope = fade(6.06, 6.78, t) * (1 - fade(15.12, 15.88, t))
    return envelope * 6.0 * sin(2 * pi * (t - 6.04) / 1.45)


def point(t):
    p = _base_point(t)
    offset = bend(t)
    if offset:
        ahead, behind = _base_point(t + .004), _base_point(t - .004)
        direction = Vector((ahead.x - behind.x, ahead.y - behind.y, 0))
        if direction.length > 1e-9:
            p += UP.cross(direction.normalized()) * offset
    return p


@dataclass
class Row:
    t: float
    p: Vector
    forward: Vector
    left: Vector
    width: float
    crossfall: float

    def at(self, lateral=0, height=0, along=0):
        return self.p + self.left * lateral + self.forward * along + UP * (
            height + lateral * self.crossfall
        )

    @property
    def yaw(self):
        return atan2(self.forward.y, self.forward.x)


def row(t):
    p = point(t)
    direction = point(t + .001) - point(t - .001)
    direction.z = 0
    direction.normalize()
    i = int(t)
    width = blend(CONTROLS[i][3], CONTROLS[min(i + 1, 20)][3], t - i)
    bank = .53 * fade(10.15, 10.9, t) * (1 - fade(11.45, 12.25, t))
    return Row(t, p, direction, UP.cross(direction), width, bank)


def sample(step):
    """Sample by arc length and preserve exact sector and jump boundaries."""
    from bisect import bisect_left
    samples = [0.0]
    length = [0.0]
    previous = point(0)
    for i in range(1, 4001):
        t = i / 200
        p = point(t)
        samples.append(t)
        length.append(length[-1] + (p - previous).length)
        previous = p
    result = set(float(i) for i in range(21))
    for i in range(1, round(length[-1] / step)):
        distance = i * length[-1] / round(length[-1] / step)
        k = bisect_left(length, distance)
        t = blend(samples[k - 1], samples[k], (distance - length[k - 1]) / (length[k] - length[k - 1]))
        if all(abs(t - special) > .008 for special in range(21)):
            result.add(t)
    return [row(t) for t in sorted(result)], length[-1]


@dataclass(frozen=True)
class Branch:
    name: str
    start: float
    end: float
    offset: float
    width: float
    hidden: bool
    tunnel_at: float | None = None
    waypoints: tuple = ()

    def lateral(self, t):
        phase = (t - self.start) / (self.end - self.start)
        return self.offset * sin(pi * phase) ** 2

    def point(self, t):
        if self.waypoints:
            return self.interpolate_passage(t)
        base = row(t)
        # The bank belongs to the main race surface. Branches diverge on
        # level approaches and climb with the longitudinal grade.
        return base.p + self.lateral(t) * base.left + UP * .035

    def interpolate_passage(self, t):
        knots = [(self.start, point(self.start)), *[(s,Vector(p)) for s,p in self.waypoints],
                 (self.end,point(self.end))]
        for i, ((a,p),(b,q)) in enumerate(zip(knots,knots[1:])):
            if t <= b or i == len(knots)-2:
                g = (t-a)/(b-a)
                def tangent(j):
                    if j == 0 or j == len(knots)-1:
                        station = knots[j][0]
                        return (point(station+.001)-point(station-.001))/.002
                    left,far = knots[j-1],knots[j+1]
                    return (far[1]-left[1])/(far[0]-left[0])
                d,e = tangent(i)*(b-a),tangent(i+1)*(b-a)
                return (2*g**3-3*g*g+1)*p+(g**3-2*g*g+g)*d+(-2*g**3+3*g*g)*q+(g**3-g*g)*e
        raise ValueError(t)

    def row(self, t):
        p = self.point(t)
        direction = self.point(min(self.end, t + .001)) - self.point(max(self.start, t - .001))
        direction.z = 0
        direction.normalize()
        return Row(t, p, direction, UP.cross(direction), self.width, 0)

    def rows(self, spacing):
        from bisect import bisect_left

        ts = [blend(self.start,self.end,i/300) for i in range(301)]
        points = [self.point(t) for t in ts]
        distances = [0.0]
        for a,b in zip(points,points[1:]):
            distances.append(distances[-1]+(b-a).length)
        count = max(2,round(distances[-1]/spacing))
        rows = [self.row(self.start)]
        for i in range(1,count):
            s = i*distances[-1]/count
            j = bisect_left(distances,s)
            f = (s-distances[j-1])/(distances[j]-distances[j-1])
            rows.append(self.row(blend(ts[j-1],ts[j],f)))
        rows.append(self.row(self.end))
        return rows


BRANCHES = (
    Branch("Market Lane", .32, 1.99, -26.5, 5.65, False),
    Branch("Scree Passage",4.12,7.42,0,4.3,True,4.99,(
        (4.40,(375,212,26)), (4.73,(352,230,28.5)), (4.99,(325,247,31)),
        (5.45,(286,269,33.8)), (5.88,(249,295,36.5)), (6.30,(217,327,39)),
        (6.67,(185,359,39.4)), (7.04,(156,387,36)),
    )),
    Branch("Miners Passage", 11.97, 15.10, 22.0, 4.35, True),
)
HIDDEN_ENTRANCE = BRANCHES[1]


class RouteClearance:
    def __init__(self, branches):
        rows = [r for branch in branches for r in branch.rows(1.6)]
        self.xy = np.array([(r.p.x, r.p.y) for r in rows])
        self.widths = np.array([r.width for r in rows])

    def distance(self, p):
        d = np.linalg.norm(self.xy - (p[0], p[1]), axis=1)
        return float((d - self.widths).min())



def link(name, data=None, kind="NONE"):
    obj = bpy.data.objects.new(PREFIX + name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj["erebor_generated"] = True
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
    vertices = [r.at(side * (r.width - .18), .10) for r in line_rows for side in (1, -1)]
    vertices[0] -= rows[0].forward * 1.5
    vertices[1] -= rows[0].forward * 1.5
    edges = [(2*i+s, 2*(i+1)+s) for i in range(len(line_rows)-1) for s in range(2)]
    edges.extend((2*i,2*i+1) for i in range(1,len(line_rows)))
    degree = [0] * len(vertices)
    for a,b in edges:
        degree[a] += 1
        degree[b] += 1
    assert [i for i,count in enumerate(degree) if count == 1] == [0,1]
    return edge_mesh(name, vertices, edges, kind)



def checks_and_driveline(rows):
    check_locations = (
        ("market",1.35), ("weavers",2.15), ("old_ward",3.0), ("ruins",3.86),
        ("mountain_road",4.60), ("terraces",5.42), ("secret_door",6.30), ("upper_incline",7.10),
        ("forge",8.10), ("hoists",8.95), ("rails",9.65), ("treasury",10.64), ("gold_hall",11.55),
        ("lower_works",12.73), ("gallery",13.60), ("guardroom",14.41), ("front_gate",16.36),
        ("quay",18.45),
    )
    line_rows = rows[:-1]
    drive = make_ladder("Main driveline", line_rows, "MAIN-DRIVELINE")
    drive["activate"] = check_locations[0][0]
    for branch in BRANCHES:
        samples = branch.rows(3.9)
        drive = make_ladder(branch.name + " driveline", samples, "DRIVELINE")
        if branch.hidden:
            drive["invisible"] = "true"
            drive["ai_ignore"] = "true"
        base_length = sum((b.p-a.p).length for a,b in zip(
            [row(r.t) for r in samples], [row(r.t) for r in samples[1:]]))
        length = sum((b.p-a.p).length for a,b in zip(samples,samples[1:]))
        print(f"[branch] {branch.name}: {length:.1f} m vs {base_length:.1f} m on main")
    for index, (name, t) in enumerate(check_locations):
        next_group = check_locations[index + 1][0] if index + 1 < len(check_locations) else "lap"
        check_rows = [(name, row(t))]
        for branch in BRANCHES:
            if branch.start < t < branch.end:
                alternate = branch.row(t)
                offset = abs((alternate.p-row(t).p).dot(row(t).left))
                if offset > row(t).width*.85:
                    check_rows.append((f"{name} via {branch.name}",alternate))
        for label, r in check_rows:
            check = edge_mesh(label, [r.at(s * (r.width + GATE_VERGE), .06)
                                      for s in (1, -1)], [(0, 1)], "CHECK")
            check["name"], check["activate"] = name, next_group
    start = row(LAUNCH)
    finish = row(LAND)
    trigger = edge_mesh("Valley launch", [start.at(s * 8.25, .04) for s in (1, -1)],
                        [(0, 1)], "cannonstart")
    landing = edge_mesh("Quay landing", [finish.at(s * 7.9, .10) for s in (1, -1)],
                        [(0, 1)], "cannonend")
    path = bpy.data.curves.new(PREFIX + "Valley flight", "CURVE")
    path.dimensions = "3D"
    spline = path.splines.new("BEZIER")
    spline.bezier_points.add(1)
    for bp, u in zip(spline.bezier_points, (0, 1)):
        bp.co = point(LAUNCH + (1 - 1e-7) * u) + UP * .15
        tangent = Vector((76, 0, -16 + 43 * (1 - 2 * u))) / 3
        bp.handle_left = bp.co - tangent
        bp.handle_right = bp.co + tangent
    flight = link("Valley flight", path, "IGNORE")
    trigger["cannonend"], trigger["cannonpath"], trigger["cannonspeed"] = landing.name, flight.name, 40.0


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
        sx,sy,sz = (s/2 for s in size)
        origin = Vector(center)
        x = Vector((cos(yaw),sin(yaw),0))
        y = UP.cross(x)
        bevel = min(bevel,sx*.35,sy*.35,sz*.35)
        if bevel <= 0:
            base = [origin+x*a+y*b for a,b in ((-sx,-sy),(sx,-sy),(sx,sy),(-sx,sy))]
            self.prism([p-UP*sz for p in base],[p+UP*sz for p in base],mat,top)
            return

        def ring(height, inset):
            w,d = sx-inset,sy-inset
            corner = bevel-inset*.66
            points = [(-w+corner,-d),(w-corner,-d),(w,-d+corner),(w,d-corner),
                      (w-corner,d),(-w+corner,d),(-w,d-corner),(-w,-d+corner)]
            return [origin+x*a+y*b+UP*height for a,b in points]

        rings = (ring(-sz,bevel),ring(-sz+bevel,0),ring(sz-bevel,0),ring(sz,bevel))
        self.face(rings[0][::-1],mat)
        for lower,upper in zip(rings,rings[1:]):
            for i in range(8):
                j=(i+1)%8
                self.face([lower[i],lower[j],upper[j],upper[i]],mat)
        self.face(rings[-1],top or mat)

    def cylinder(self, center, radius, depth, material, segments=10, axis=UP, cap=None):
        center = Vector(center)
        segments = segments if segments<=4 else max(12,round(segments*1.6))
        axis = Vector(axis).normalized()
        x = axis.cross((0, 1, 0)).normalized()
        if x.length < .1:
            x = axis.cross((1, 0, 0)).normalized()
        y = axis.cross(x)
        ring = [center + radius * (x * cos(2*pi*i/segments) + y * sin(2*pi*i/segments))
                for i in range(segments)]
        self.prism([p-axis*depth*.5 for p in ring], [p+axis*depth*.5 for p in ring], material, cap)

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


def materials(directory):
    """Generate the track's tileable color maps in sRGB."""
    import struct
    import zlib

    size = 512
    y, x = np.mgrid[:size, :size]
    u, v = x / size, y / size
    random_pixels = np.random.default_rng(725)

    def cloud(grid_size, seed):
        grid = np.random.default_rng(seed).normal(0,1,(grid_size,grid_size))
        xx, yy = x*grid_size/size, y*grid_size/size
        ix, iy = xx.astype(int), yy.astype(int)
        fx, fy = xx-ix, yy-iy
        fx, fy = fx*fx*(3-2*fx), fy*fy*(3-2*fy)
        ab = blend(grid[iy,ix],grid[iy,(ix+1)%grid_size],fx)
        cd = blend(grid[(iy+1)%grid_size,ix],grid[(iy+1)%grid_size,(ix+1)%grid_size],fx)
        return blend(ab,cd,fy)

    noise = random_pixels.normal(0,1.8,x.shape) + cloud(72,1)*2.3
    weather = cloud(5,12)*.52 + cloud(11,88)*.31 + cloud(23,7)*.17
    grit = weather*12 + noise + cloud(42,28)*4.5
    wave = cloud(4,33)*2 + cloud(9,19)*3
    def png(path, pixels):
        def chunk(tag, value):
            return struct.pack(">I", len(value)) + tag + value + struct.pack(">I", zlib.crc32(tag + value))
        data = b"".join(b"\0" + r.tobytes() for r in pixels)
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(
            ">IIBBBBB", size, size, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(data)) + chunk(b"IEND", b""))

    def make(name, rgb, pattern="grain", **props):
        shade = grit.copy()
        relief = grit*.19
        tint = np.zeros((size,size,3))
        if pattern in ("brick", "pave"):
            columns, rows = (4,8) if pattern == "brick" else (10,9)
            ry = v*rows + weather*.075
            column = u*columns + (np.floor(ry) % 2)*.5 + weather*.051
            px, py = column%1, ry%1
            distance = np.minimum(np.minimum(px,1-px),np.minimum(py,1-py))
            bevel = np.clip((distance-.015)/.095,0,1)
            mortar = distance < (.034 if pattern == "brick" else .047)
            cell = np.sin(np.floor(column)*7.31+np.floor(ry)*19.17)
            fracture = np.abs(np.sin(2*pi*(11*u-17*v)+cloud(8,55)*5)) < .053
            shade = grit*.91 + cell*14 + bevel*12 - mortar*53 - (fracture & (weather > .49))*22
            relief = bevel*17 + grit*.27
            tint += (np.maximum(0,weather-.25)*1.8)[:,:,None] * np.array([-8,6,-11])
        if pattern in ("roof", "wood"):
            pitch = 9 if pattern == "roof" else 4
            course = v*10 + wave*.015
            px = (u*pitch + .5*(np.floor(course)%2) + .016*np.sin(v*2*pi))%1
            stripe = np.sin(2*pi*(u*pitch*9 + .38*cloud(6,24))) + np.sin(2*pi*(u*pitch*17+wave*.30))
            if pattern == "wood":
                px = (u*pitch+.011*cloud(4,2))%1
            shade = grit*.75 + stripe*3 - (px < .045)*34 + np.sin(2*pi*px)*4
            relief = np.clip(px/.12,0,1)*7 + grit*.16 + stripe*.65
            if pattern == "roof":
                shade += (course%1 < .10)*-31 + (course%1)*9 + np.sin(np.floor(course)*8.2+np.floor(u*pitch)*9.4)*11
                relief += (course%1)*11
        if pattern == "strata":
            beds = np.sin(2*pi*(3*v + .85*u + weather*.46))
            veins = np.sin(2*pi*(7*u+11*v + .52*cloud(5,29)))
            split = np.exp(-np.abs(veins)*39)*(weather > .11)
            pebble = np.clip(cloud(64,101)*1.15 + cloud(26,44)*.55 - .95, 0, 1)
            fissure = np.abs(np.sin(2*pi*(13*u+5*v)+cloud(9,73)*4)) < .033
            crag = np.sin(2*pi*(5*u-3*v+.30*cloud(6,17)))*np.exp(-3*(weather-.1)**2)
            flake = np.clip(cloud(128,57)*.9 + cloud(48,83)*.35 - .7, 0, 1)
            shade = grit*1.37 + beds*10 - split*26 + pebble*19 + crag*9 - fissure*31 + flake*10
            relief = grit*.43 + beds*2.6 - split*3 + pebble*6.5 + crag*3 - fissure*4.5 + flake*2
            tint += (np.maximum(0, crag+.2))[:,:,None]*np.array([7,5,1])
        if pattern == "soil":
            stones = np.clip(cloud(39,81)*.85 + cloud(16,12)*.26-.84,0,1)
            blades = (np.abs(np.sin(2*pi*(u*210 + .22*cloud(30,9))))
                      * np.abs(np.sin(2*pi*(v*196 + .22*cloud(24,13)))))
            tufts = np.clip(cloud(92,71)*.82 + cloud(44,33)*.42 - .62, 0, 1)
            clover = np.clip(cloud(150,19)*.7 + cloud(62,47)*.4 - .78, 0, 1)
            shade = grit*1.33 + stones*34 + blades*9 + tufts*13 + clover*7
            relief = grit*.29 + stones*7 + blades*2.2 + tufts*3.2
            tint += weather[:,:,None]*np.array([-8,8,2])
            tint += tufts[:,:,None]*np.array([-12,15,-5])
            tint += clover[:,:,None]*np.array([-9,12,-8])
        if pattern == "cloth":
            weave = np.sin(2*pi*u*120) * np.sin(2*pi*v*116)
            border = (u > .035) & (u < .086) | (u > .914) & (u < .965)
            stamp = np.maximum(np.abs(u-.5),np.abs(v-.51)) + np.minimum(np.abs(u-.5),np.abs(v-.51))*.8
            stitch = border | ((stamp > .185) & (stamp < .218))
            shade = grit*.72 + weave*6 + np.cos(2*pi*u*4)*9
            tint += stitch[:,:,None]*np.array([72,43,4])
            relief = weave*1.9 + border*2
        if pattern == "flow":
            flow = np.sin(2*pi*(2*v + .17*np.sin(2*pi*(2*u-v)) + weather*.09)) + .35*np.sin(2*pi*(5*u+3*v))
            filaments = np.exp(-55*flow**2)
            shade = grit*.67 + 25*flow + 28*filaments
            tint += filaments[:,:,None]*np.array([19,11,8])
            relief = flow*.85
        if pattern == "river":
            ripple = np.sin(2*pi*(v*8+.20*np.sin(u*2*pi)+cloud(5,66)*.27))
            shade = grit*.32 + ripple*10 + np.exp(-50*(ripple-.88)**2)*5
            relief = ripple*.9
        pixels = np.clip(np.asarray(rgb)[None,None,:]+shade[:,:,None]+tint,0,255).astype(np.uint8)
        if name == "gold_data":
            pixels[:,:,0] = np.clip(50 + 20*weather + 8*noise,26,88)
            pixels[:,:,1] = np.clip(185 + 25*weather,140,216)
            pixels[:,:,2] = np.clip(19 + 14*weather,5,41)
        path = directory / f"erebor_{name}.png"
        png(path, pixels)
        mat = bpy.data.materials.new(PREFIX + name)
        mat.use_nodes = True
        mat.roughness = .85
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        node = mat.node_tree.nodes.new("ShaderNodeTexImage")
        node.image = bpy.data.images.load(str(path))
        node.image.pack()
        mat.node_tree.links.new(node.outputs["Color"], bsdf.inputs["Base Color"])
        if pattern in {"brick","pave","roof","wood","strata","soil","river","flow","cloth"} and name not in {"lava","fire"}:
            slopes = np.stack(((np.roll(relief,1,1)-np.roll(relief,-1,1))*.12,
                               (np.roll(relief,-1,0)-np.roll(relief,1,0))*.12,
                               np.ones_like(relief)),axis=2)
            slopes /= np.linalg.norm(slopes,axis=2,keepdims=True)
            normal_name = f"erebor_{name}_normal.png"
            png(directory/normal_name,np.clip((slopes*.5+.5)*255,0,255).astype(np.uint8))
            props["normal_map"] = normal_name
            props.setdefault("shader","solid")
            detail = mat.node_tree.nodes.new("ShaderNodeTexImage")
            detail.label = "Surface relief"
            detail.image = bpy.data.images.load(str(directory/normal_name))
            detail.image.colorspace_settings.name = "Non-Color"
            detail.image.pack()
            normal = mat.node_tree.nodes.new("ShaderNodeNormalMap")
            normal.inputs["Strength"].default_value = .65
            mat.node_tree.links.new(detail.outputs["Color"],normal.inputs["Color"])
            mat.node_tree.links.new(normal.outputs["Normal"],bsdf.inputs["Normal"])
        mat.diffuse_color = tuple((c/255)**2.2 for c in rgb) + (1,)
        bsdf.inputs["Roughness"].default_value = .84
        if props.get("shader") == "unlit" or name in ("gold", "bullion"):
            mat.node_tree.links.new(node.outputs["Color"], bsdf.inputs["Emission Color"])
            bsdf.inputs["Emission Strength"].default_value = .7 if props.get("shader") == "unlit" else .22
        if name in ("gold", "bullion", "brass", "water"):
            bsdf.inputs["Roughness"].default_value = .24
            bsdf.inputs["Metallic"].default_value = .25 if name != "water" else .05
        for key, value in props.items():
            mat[key] = value
        return mat

    return {
        "pave": make("pave", (131, 132, 124), "pave", high_adhesion="true"),
        "stone": make("stone", (119, 133, 132), "brick"),
        "trim": make("trim", (168, 179, 153), "brick"),
        "plaster": make("plaster", (214, 181, 128)),
        "teal": make("teal", (66, 110, 113), "roof"),
        "rust": make("rust", (143, 74, 51), "roof"),
        "slate": make("slate", (72, 83, 94), "roof"),
        "moss": make("moss",(78,102,58),"soil"),
        "copper": make("copper",(103,136,116),"strata"),
        "mortar": make("mortar",(171,148,108),"brick"),
        "redcloth": make("redcloth",(137,61,44),"cloth"),
        "bluecloth": make("bluecloth",(49,98,117),"cloth"),
        "goldcloth": make("goldcloth",(178,115,40),"cloth"),
        "skin": make("skin",(204,149,104)),
        "beard": make("beard",(147,97,65),"wood"),
        "crystal": make("crystal",(63,153,168),"strata",shader="unlit"),
        "wood": make("wood", (96, 67, 49), "wood"),
        "beam": make("beam", (65, 49, 42)),
        "window": make("window", (220, 152, 64), shader="unlit"),
        "white": make("white", (226, 224, 185), shader="unlit"),
        "green": make("green", (103, 124, 63), "soil"),
        "grass2": make("grass2", (123, 140, 77), "soil"),
        "shore": make("shore", (127, 111, 82), "soil"),
        "water": make("water", (52, 114, 123), "river", reset="true"),
        "foam": make("foam", (144, 187, 179), "river"),
        "rock": make("rock", (107, 118, 125), "strata"),
        "rockdark": make("rockdark", (94, 106, 113), "strata"),
        "rocklight": make("rocklight", (124, 135, 136), "strata"),
        "snow": make("snow", (216, 224, 215), "strata"),
        "basalt": make("basalt", (65, 68, 70), "brick"),
        "dressed": make("dressed", (104, 99, 86), "brick", high_adhesion="true"),
        "jade": make("jade", (48, 99, 82), "brick"),
        "brass": make("brass", (164, 126, 57)),
        "bullion": make("bullion", (236, 170, 48), "flow"),
        "gold": make("gold", (234, 162, 36), "flow", shader="solid", gloss_map="erebor_gold_data.png"),
        "gold_data": make("gold_data", (56, 175, 24)),
        "lava": make("lava", (240, 84, 13), "flow", shader="unlit", reset="true",
                     collision_detect="true", collision_reaction="reset"),
        "fire": make("fire", (255, 184, 45), "flow", shader="unlit"),
        "booster": make("booster", (104, 149, 130), "pave", zipper="true",
                        zipper_duration=1.7, zipper_max_speed_increase=12.0,
                        zipper_fade_out_time=1.0, zipper_speed_gain=5.0, zipper_min_speed=21.0),
    }


def strip(g, a, b, lower, upper, mat, height=0):
    g.face([a.at(lower(a), height), a.at(upper(a), height),
            b.at(upper(b), height), b.at(lower(b), height)][::-1], mat)


class MainRoadGrade:
    def __init__(self, rows):
        self.rows = rows
        self.starts = np.array([(r.p.x,r.p.y) for r in rows[:-1]])
        ends = np.array([(r.p.x,r.p.y) for r in rows[1:]])
        self.directions = ends-self.starts
        self.length_squared = (self.directions**2).sum(axis=1)

    def at(self, p):
        relative = (p.x,p.y)-self.starts
        fractions = np.clip((relative*self.directions).sum(axis=1)/self.length_squared,0,1)
        across = relative-self.directions*fractions[:,None]
        distances = (across**2).sum(axis=1)
        i = int(distances.argmin())
        a,b = self.rows[i:i+2]
        fraction = fractions[i]
        lateral = float(across[i,0]*a.left.x+across[i,1]*a.left.y)
        width = blend(a.width,b.width,fraction)
        height = blend(a.p.z,b.p.z,fraction) + lateral*blend(a.crossfall,b.crossfall,fraction)
        return distances[i]**.5-width,height


def branch_surfaces(m, main_rows):
    grade = MainRoadGrade(main_rows)
    for branch in BRANCHES:
        rows = branch.rows(1.28)
        deck, base = Geometry(), Geometry()

        def skirt_drop(t):
            if branch.name != "Miners Passage":
                return 3.1
            return blend(3.1, 12.2,
                         fade(11.98, 12.72, t) * (1 - fade(14.78, 15.12, t)))

        def vertex(r, fraction):
            p = r.at(fraction*r.width)
            distance,height = grade.at(p)
            p.z = blend(height+.014,p.z,fade(.15,4.8,distance))
            return p

        for a,b in zip(rows, rows[1:]):
            midpoint = (a.t+b.t)/2
            if branch.tunnel_at is not None:
                separated = grade.at((a.p+b.p)*.5)[0]>5
                tile = m["dressed"] if midpoint>=branch.tunnel_at else m["shore"] if separated else m["pave"]
            else:
                tile = m["dressed"] if branch.start>DOOR else m["pave"]
            for i in range(8):
                near,far = i/4-1,(i+1)/4-1
                deck.face([vertex(a,near),vertex(b,near),vertex(b,far),vertex(a,far)],tile)
            for side in (-1,1):
                p,q = vertex(a,side),vertex(b,side)
                if grade.at((p+q)*.5)[0] < .26:
                    continue
                skirt = [p,q,q-UP*skirt_drop(b.t),p-UP*skirt_drop(a.t)]
                base.face(skirt if side == 1 else skirt[::-1],m["stone"] if branch.start < DOOR else m["basalt"])
        deck.build(branch.name + " road")
        base.build(branch.name + " retaining stone")


def cavern_extent(t, side):
    if side < 0:
        return 34 * fade(7.30,7.95,t) * (1-fade(9.06,9.61,t))
    overlook = 23 * fade(9.22,9.92,t) * (1-fade(11.04,11.88,t))
    service = 24 * fade(11.65,12.52,t) * (1-fade(14.67,15.47,t))
    return max(overlook,service)


def vault(r):
    open_hall = fade(7.0,7.7,r.t) * (1-fade(12.3,13.15,r.t))
    height = 6.2 + open_hall*15 + 6*fade(15.1,16.0,r.t)
    sections = {}
    for side in (-1,1):
        reach = cavern_extent(r.t,side)
        spread = r.width+4.25+open_hall*9.4+reach
        depth = -2.3-reach*.27
        crown = height+reach*.42
        def at(fraction, z):
            distance = spread*fraction
            return r.p + r.left*side*distance + UP*(z + side*min(distance,r.width)*r.crossfall)
        sections[side] = [
            at(1.00, depth), at(1.04,crown*.35), at(.92,crown*.74),
            at(.74,crown*.96), at(.49,crown*.93), at(.27,height*.93),
        ]
    return sections[-1]+[r.at(0,height+1.25)]+sections[1][::-1]



def road_and_chambers(rows, m, clearance, entrance):
    road, walls, cavern, trenches = (Geometry() for _ in range(4))
    for a, b in zip(rows, rows[1:]):
        t = (a.t + b.t) / 2
        if LAUNCH < t < LAND:
            continue
        inside = DOOR < t < GATE
        molten = 10.05 < t < 12.12
        booster = 16.35 < t < 16.85
        mat = m["gold"] if molten else m["booster"] if booster else m["dressed"] if inside else m["pave"]
        strip(road, a, b, lambda r: -r.width, lambda r: r.width, mat)
        if inside or (GATE <= t < LAUNCH) or (LAND < t < 18.65):
            for side in (-1, 1):
                rim = ([a.at(side * a.width), b.at(side * b.width),
                        b.at(side * (b.width + .35), .24), a.at(side * (a.width + .35), .24)])
                if clearance.distance((rim[0]+rim[1])*.5) < .8:
                    continue
                walls.face(rim if side == 1 else rim[::-1], m["brass"] if molten or booster else m["trim"])
                overlook = side < 0 and 7.7 < t < 9.0
                service_bend = side > 0 and 12.35 < t < 15.10
                if overlook or service_bend:
                    p,q = a.at(side*(a.width+.44)),b.at(side*(b.width+.44))
                    block = [p,q,q+UP*.78,p+UP*.78]
                    walls.face(block[::-1] if side == 1 else block,m["basalt"])
                    cap = [p+UP*.78,q+UP*.78,q+b.left*side*.36+UP*.78,p+a.left*side*.36+UP*.78]
                    walls.face(cap if side == 1 else cap[::-1],m["brass"])
        if not inside:
            for side in (-1, 1):
                paved = t < 4.7 or LAND < t < 20
                ext = 3.7 if paved else 2.0
                ground = m["stone"] if paved else m["shore"]
                bevel = [a.at(side * a.width, -.045), b.at(side * b.width, -.045),
                         b.at(side * (b.width + ext), -.24), a.at(side * (a.width + ext), -.24)]
                merge = clearance.distance((bevel[0]+bevel[1])*.5) < .85
                if not merge:
                    walls.face(bevel if side == 1 else bevel[::-1], ground)
                # Deep retaining walls carry the road above the river banks.
                drop = [bevel[2], bevel[3], bevel[3] - UP*22, bevel[2] - UP*22]
                if clearance.distance((drop[0]+drop[1])*.5) > 1.0:
                    walls.face(drop if side == 1 else drop[::-1], m["stone"] if paved else m["rock"])
            continue

        end_a,end_b = vault(a),vault(b)
        for i in range(len(end_a)-1):
            carved = cavern_extent(t,-1 if i<6 else 1)>5
            tile = m["rockdark"] if carved and i%3 else m["rock"] if carved else m["basalt"]
            panel=[end_a[i],end_a[i+1],end_b[i+1],end_b[i]]
            if not entrance.crosses(panel):
                cavern.face(panel,tile)
        # Road-edge ledges and continuous hazard floor in either forge trench.
        for side in (-1, 1):
            p, q = a.at(side * a.width, -.04), b.at(side * b.width, -.04)
            outside_a, outside_b = end_a[0 if side < 0 else -1], end_b[0 if side < 0 else -1]
            depth_a = 2.3 + cavern_extent(a.t,side)*.27
            depth_b = 2.3 + cavern_extent(b.t,side)*.27
            edge_a, edge_b = p - UP*depth_a, q - UP*depth_b
            tile = m["lava"] if 7.05 < t < 12.4 else m["basalt"]
            side_face = [p, q, edge_b, edge_a]
            floor_face = [edge_a, edge_b, outside_b, outside_a]
            if clearance.distance((p+q)*.5) > .8:
                trenches.face(side_face if side == 1 else side_face[::-1], m["basalt"])
            if not entrance.crosses(floor_face):
                trenches.face(floor_face if side == 1 else floor_face[::-1], tile)

    # Checker stripe and gold chevrons are separate, thin overlays using
    # ignored Blender geometry only when rendering cameras. In the game they
    # are ghost objects so the tires stay on the continuous road ribbon.
    marks = Geometry()
    r = row(0)
    for i in range(16):
        for j in range(2):
            d = -r.width + i * (2*r.width/16)
            e = d + 2*r.width/16
            x = (j - 1) * .57
            marks.face([r.at(d, .024, x), r.at(e, .024, x), r.at(e, .024, x+.57),
                        r.at(d, .024, x+.57)][::-1], m["white"] if (i+j) % 2 else m["beam"])
    for t in (16.32, 16.48, 16.64, 16.80, 16.96, 18.08, 18.19):
        r = row(t)
        for side in (-1, 1):
            face = [r.at(0, .035, .85), r.at(side*6.8, .035, -.70),
                    r.at(side*6.8, .035, -1.16), r.at(0, .035, .39)]
            marks.face(face if side == 1 else face[::-1], m["white"])
    road.build("Race surface")
    walls.build("Road shoulders and quay walls")
    cavern.build("Continuous vaulted mountain shell")
    trenches.build("Lava trenches and lower galleries")
    marks.build("Start grid and launch arrows", "OBJECT")["interaction"] = "ghost"


def ground_height(x, y):
    basin = -1.4 + 1.8*sin(x*.017 + y*.011) + 1.2*cos(y*.035)
    east = (6 + .105 * max(y-36, 0)) * fade(35, 302, x) * fade(-10, 292, y)
    river = 12 * (1 - fade(24, 45, abs(x + 87 + 7*sin(y*.024))))
    return basin + east - river


def terrain_surface(x, y, rows):
    """Approximate the terrain mesh height near the racing line.

    Mirrors the road-flattening blend used when the terrain grid is built so
    props that sit beside the road (trees, boulders) are rooted in the visible
    ground instead of floating above or sinking below it.
    """
    z = ground_height(x, y)
    for r in rows:
        d = ((x-r.p.x)**2 + (y-r.p.y)**2) ** .5
        if d < r.width + 24:
            level = r.p.z - 1.0 + max(0, d - r.width) * .10
            z = blend(min(z, level), z, fade(r.width + 5, r.width + 24, d))
    return z


def terrain(rows, m):
    g, water = Geometry(), Geometry()
    outside = [r for r in rows if r.t < LAUNCH or r.t > LAND]
    inside = [r for r in outside if DOOR < r.t < GATE]
    outside = [r for r in outside if r not in inside]
    for branch in BRANCHES:
        for r in branch.rows(3.0):
            underground = r.t > DOOR or branch.tunnel_at is not None and r.t >= branch.tunnel_at
            (inside if underground else outside).append(r)
    route_grid = np.array([(r.p.x, r.p.y) for r in outside])
    tunnel_grid = np.array([(r.p.x, r.p.y) for r in inside])
    base_rows = [r for r in inside if abs(r.t-8.5)<1.25]
    xs = range(-530, 568, 7)
    ys = range(-273, 726, 7)

    def ground(x, y):
        z = ground_height(x, y)
        distances = ((route_grid - (x, y)) ** 2).sum(axis=1)
        i = int(distances.argmin())
        r, d = outside[i], distances[i] ** .5
        if d < r.width + 24:
            level = r.p.z - 1.0 + max(0, d - r.width) * .10
            z = blend(min(z, level), z, fade(r.width + 5, r.width + 24, d))
        distances = ((tunnel_grid - (x, y)) ** 2).sum(axis=1)
        i = int(distances.argmin())
        r, d = inside[i], distances[i] ** .5
        if d < r.width + 33:
            level = r.p.z - 10 + max(0, d - r.width) * .11
            z = blend(min(z, level), z, fade(r.width + 14, r.width + 33, d))
        if any((r.p.x-x)**2+(r.p.y-y)**2 < (r.width+48)**2 and (y-r.p.y)>3
               for r in base_rows):
            z = min(z, -11)
        return (x, y, z)

    grid = [[ground(x, y) for x in xs] for y in ys]
    for j in range(len(ys) - 1):
        for i in range(len(xs) - 1):
            corners = [grid[j][i], grid[j][i+1], grid[j+1][i+1], grid[j+1][i]]
            x, y, _ = corners[0]
            channel = abs(x + 87 + 7*sin(y*.024))
            mat = m["shore"] if channel < 48 else m["green"] if sin(x*.05 + y*.08) > .3 else m["grass2"]
            g.face(corners, mat)
    for y in range(-269, 381, 7):
        a = -87 - 7*sin(y*.024)
        b = -87 - 7*sin((y+7)*.024)
        water.face([(a-36, y, -.65), (a+36, y, -.65), (b+36, y+7, -.65), (b-36, y+7, -.65)],
                   m["water"], [(0, y/12), (5, y/12), (5, (y+7)/12), (0, (y+7)/12)])
        if y % 4 != 1:
            edge = 32 if y % 2 else -32
            water.face([(a+edge-.35,y,-.62),(a+edge+.35,y,-.62),
                        (b+edge+.35,y+7,-.62),(b+edge-.35,y+7,-.62)], m["foam"])
    g.build("Long Lake valley and Dale terraces")
    water.build("River Running")


def mountain(m, entrance):
    g = Geometry()
    # Build a continuous rock cover over the corridor, with distinct shoulders
    # and a ridge line. End caps leave the two decorated portals open.
    stations, _ = sample(4.4)
    spine = [r for r in stations if DOOR <= r.t <= GATE]

    def section(r):
        end = fade(6, 7.55, r.t) * (1 - fade(14.75, 16, r.t))
        relief = (27*sin((r.t-6)*pi/10)**2 + 14*sin(r.t*2.3)**2
                  + 9*sin(r.t*5.7+1.3)**2)
        ridge = 31 + end * (77 + relief)
        spread = 10 + end*18
        profile = []
        for side, height in (
            (-1.48, -10), (-1.22, 8), (-1.0, ridge*.52),
            (-.63, ridge*.82), (-.26, ridge*.93), (.12, ridge+7*end),
            (.47, ridge*.89), (.80, ridge*.69), (1.04, ridge*.45),
            (1.23, 11), (1.49, -10),
        ):
            extra = cavern_extent(r.t,-1 if side<0 else 1)
            wobble = 2.4*sin(r.t*7.3+side*2.1) + 1.3*sin(r.t*12.7+side*5.4)
            p = r.p + r.left*side*(r.width+spread+extra*.82+wobble) + UP*(height+extra*.19*(height>11))
            if height < 0:
                p.z = min(p.z,ground_height(p.x,p.y)-13)
            if height > 11:
                p += (r.forward * (sin(r.t*4.5+side*8)*4.0 + sin(r.t*11.3+side*4.2)*1.7) +
                      r.left * (sin(r.t*3.1+side*12)*3.0 + sin(r.t*8.7+side*6.5)*1.5) +
                      UP * (sin(r.t*6+side*9)*2.0 + sin(r.t*13.1+side*2.3)*1.1)) * end
            elif height > 0:
                p += (r.forward * sin(r.t*10.1+side*3.7)*1.1 +
                      r.left * sin(r.t*7.7+side*5.1)*.9 +
                      UP * sin(r.t*9.3+side*8.2)*.8) * end
            profile.append(p)
        return profile

    for a, b in zip(spine, spine[1:]):
        lower, upper = section(a), section(b)
        for j in range(len(lower)-1):
            p, q, r, u = lower[j], lower[j+1], upper[j+1], upper[j]
            high = min(v.z for v in (p,q,r,u))
            mat = m["snow"] if high > 111 + 5*sin(a.t*3+j) else m[
                ("rock", "rock", "rocklight", "rockdark")[(int(a.t*3+j*.45)+j*2)%4]]
            for panel in ([p,r,q],[p,u,r]):
                if not entrance.crosses(panel):
                    g.face(panel,mat)
    for end, opening in ((spine[0], 6.05), (spine[-1], 15.9)):
        profile = section(end)
        z = end.p.z + opening
        right = end.p - end.left * (end.width+.45)
        left = end.p + end.left * (end.width+.45)
        a = Vector((right.x,right.y,z))
        b = Vector((left.x,left.y,z))
        facing = end.forward * (-1 if end.t == DOOR else 1)

        def cap_face(points):
            normal = (points[1]-points[0]).cross(points[2]-points[0])
            if not entrance.crosses(points):
                g.face(points if normal.dot(facing) > 0 else points[::-1], m["rockdark"])

        for j in range(10):
            p, q = profile[j:j+2]
            feet = [Vector((v.x,v.y,z)) for v in (p,q)]
            if min(p.z,q.z) >= z:
                cap = [feet[0],feet[1],q,p]
                cap_face(cap)
        for outside, inside in ((profile[:3],a), (profile[8:][::-1],b)):
            wing = [outside[0],outside[1],outside[2],inside,inside-UP*23]
            cap_face(wing)

    peaks = [
        (-157,425,261,131,112,100,22), (-308,349,213,126,125,93,19),
        (30,469,235,114,114,95,20), (-431,540,204,126,142,99,19),
        (163,557,218,107,133,106,20), (380,460,170,114,110,83,18),
        (-318,596,240,114,92,82,19),
    ]
    for index, (cx, cy, height, rx, ry, base, segments) in enumerate(peaks):
        rings = [(1.14,-18),(.98,base*.51),(.79,base*.91),(.71,base+20),
                 (.50,base+(height-base)*.58),(.33,height-31),(.17,height-13),(.025,height)]
        angles = [2*pi*i/segments+RNG.uniform(-.075,.075) for i in range(segments)]
        ridges = [RNG.uniform(.80,1.21) for _ in angles]
        levels = []
        for level,(scale,z) in enumerate(rings):
            ring=[]
            for i,(angle,ridge) in enumerate(zip(angles,ridges)):
                width = scale*ridge*(1+.10*sin(angle*3+level*.64))
                offset_x = (-25+14*sin(index*4.7))*(1-scale)
                offset_y = (18+13*cos(index*3.1))*(1-scale)
                vertical = scale*(9*sin(angle*3.8+.82*level)+6*cos(angle*6.1-level))
                ring.append(Vector((
                    cx+cos(angle)*rx*width+offset_x,
                    cy+sin(angle)*ry*width+offset_y,
                    z+vertical,
                )))
            levels.append(ring)
        # The close summits rise from the continuous corridor cover. Their
        # lower ribs would otherwise cross the hollow racing caverns.
        first_level = 3 if index < 3 else 0
        for level,(lower,upper) in enumerate(zip(levels,levels[1:])):
            if level < first_level:
                continue
            for i in range(segments):
                j=(i+1)%segments
                edge_height = min(lower[i].z,lower[j].z)
                snowline = height-43+16*sin(i*.82+index)
                mat = m["snow"] if edge_height>snowline else m[
                    ("rock","rocklight","rockdark","rock")[(i//3+level//2+index)%4]]
                g.face([lower[i],lower[j],upper[i]],mat)
                g.face([lower[j],upper[j],upper[i]],mat)
        g.face(levels[-1],m["snow"])
    g.build("Erebor massif and distant snowy peaks")


def local_box(g,r,x,y,z,size,material,yaw=0,top=None,bevel=0):
    return g.box(r.at(y,z,x),size,material,r.yaw+yaw,top,bevel)


def sign(text, r, height, size, m, lateral=0, along=0, outward=False):
    origin = r.at(lateral, height, along)
    facing = r.forward * (1 if outward else -1)
    local_x = UP.cross(facing)
    label = bpy.data.curves.new(PREFIX + text, "FONT")
    label.body = text
    label.align_x = "CENTER"
    label.align_y = "CENTER"
    label.size = size
    label.space_character = 1.13
    for path in ("/usr/share/fonts/dejavu-serif-fonts/DejaVuSerif-Bold.ttf",
                 "/usr/share/fonts/dejavu/DejaVuSerif-Bold.ttf"):
        if Path(path).exists():
            label.font = bpy.data.fonts.load(path, check_existing=True)
            break
    temp = link(text, label, "IGNORE")
    bpy.context.view_layer.update()
    evaluated = temp.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    geo = Geometry()
    for p in mesh.polygons:
        geo.face([origin + local_x*mesh.vertices[i].co.x + UP*mesh.vertices[i].co.y for i in p.vertices],
                 m["white"], [(.5, .5)] * len(p.vertices))
    evaluated.to_mesh_clear()
    bpy.data.objects.remove(temp, do_unlink=True)
    bpy.data.curves.remove(label)
    geo.build(text + " lettering", "OBJECT")["interaction"] = "ghost"


def portal(g, m, t, name, subtitle, monumental=False):
    r = row(t)
    half = r.width + .45
    pillar = 5.0 if monumental else 2.0
    top = 20 if monumental else 7.0
    for side in (-1, 1):
        y = side * (half + pillar*.53)
        local_box(g,r,0,y,top*.49,(8 if monumental else 4.2,pillar,top+2),m["jade"],bevel=.24)
        for h, scale in ((.5, 1.23), (2, 1.12), (top*.64, 1.1), (top-.4, 1.22), (top+2, 1.36)):
            local_box(g, r, 0, y, h, (8.7 if monumental else 4.5, pillar*scale, .52), m["trim"])
        for x, surface in ((-4.14, -1), (4.14, 1)) if monumental else ((-2.16, -1),):
            loc = r.at(y, top*.55, x)
            g.cylinder(loc, .61 if monumental else .37, .16, m["brass"], 4, surface*r.forward, m["fire"])
            g.beam(r.at(y, 3.8, x), r.at(y, top*.55-1, x), .23, m["brass"])
        if monumental:
            for step in range(3):
                local_box(g, r, -.3, y + side*.25*step, top+2.4+step*1.5,
                          (7.6-step, pillar+1.1-step*.55, 1.5), m["jade"])
            local_box(g, r, 0, side*(half+pillar*1.75), 8, (9, 5, 17), m["basalt"])
    depth = 8.2 if monumental else 4.35
    local_box(g, r, 0, 0, top-.35, (depth, 2*half+pillar*.4, 2.9 if monumental else 1.6), m["jade"])
    for h in (top-1.75, top+1.1) if monumental else (top-.95, top+.47):
        local_box(g, r, 0, 0, h, (depth+.35, 2*half+pillar*.4, .25), m["brass"])
    sign(name, r, top-.25, 2.18 if monumental else 1.37, m, along=-(depth/2+.21))
    if monumental:
        sign(name, r, top-.25, 2.18, m, along=depth/2+.21, outward=True)
    if subtitle:
        sign(subtitle, r, top+.02 if monumental else top-1.72, .63, m, along=-(depth/2+.43))


def home(g, m, r, side, offset, width, depth, height, roof, style):
    yaw = r.yaw + RNG.uniform(-.12, .12)
    center = r.at(side * (r.width + offset), -.2)
    x = Vector((cos(yaw), sin(yaw), 0))
    y = UP.cross(x)

    def at(a, b, c):
        return center + a*x + b*y + c*UP

    g.box(at(0, 0, -1.8), (width+.4, depth+.4, 3.9), m["stone"], yaw)
    g.box(at(0,0,height/2),(width,depth,height),m["plaster"],yaw,bevel=.11)
    g.box(at(0,0,.85),(width+.21,depth+.21,1.7),m["stone"],yaw,bevel=.07)
    wx, dy = width/2, depth/2
    ridge = depth*.52
    ov, thick = .55, .28
    eave_top = height - .10
    ridge_top = height + ridge
    for s in (-1, 1):
        # Roof is a closed slab: tiled top, boarded soffit, eave fascia and
        # capped ends. No single-sided surface remains, so the game's backface
        # culling can no longer open the gables or the overhangs.
        top = [at(-wx-ov, s*(dy+ov), eave_top), at(wx+ov, s*(dy+ov), eave_top),
               at(wx+ov, 0, ridge_top), at(-wx-ov, 0, ridge_top)]
        low = [p - UP*thick for p in top]
        g.face(top if s < 0 else top[::-1], m[roof],
               [(0,0),(width/4,0),(width/4,depth/5),(0,depth/5)])
        g.face(low if s > 0 else low[::-1], m["wood"])
        g.face([top[0], top[1], low[1], low[0]] if s > 0 else
               [low[0], low[1], top[1], top[0]], m["beam"])
        for xside in (-1, 1):
            e = at(xside*(wx+ov), s*(dy+ov), eave_top)
            r = at(xside*(wx+ov), 0, ridge_top)
            el, rl = e - UP*thick, r - UP*thick
            g.face([e, r, rl, el] if s*xside > 0 else [el, rl, r, e],
                   m[roof] if xside*s < 0 else m["beam"])
        g.beam(top[0], top[1], .17, m["beam"])
        # Lapped slate courses and eave boards stay on the new roof plane.
        for j in range(9):
            a,b = blend(-wx,wx,j/9),blend(-wx,wx,(j+1)/9)
            for fraction in (.20,.54,.85):
                yy = s*(dy+ov)*(1-fraction)
                z = eave_top + (ridge_top-eave_top)*fraction
                g.beam(at(a,yy,z),at(b-.08,yy,z),.075,m[roof])
            g.beam(at(a,s*dy,height-.10),at(a,s*(dy+.40),height-.12),.105,m["wood"])
        gable = [at(s*wx,-dy,height), at(s*wx,dy,height), at(s*wx,0,ridge_top)]
        g.face(gable if s > 0 else gable[::-1], m["plaster"])
        for xside in (-1, 1):
            g.beam(at(s*wx, xside*dy, height), at(s*wx, 0, height+ridge), .25, m["beam"])
            g.box(at(s*wx, xside*dy, height*.51), (.18,.18,height), m["beam"], yaw)
        g.box(at(0, s*dy, height-.18), (width+.16, .26, .26), m["beam"], yaw)
    street = -side
    for a in (-wx+.35,0,wx-.35):
        g.beam(at(a,street*(dy+.075),1.55),at(a,street*(dy+.075),height),.21,m["beam"])
    for h in (1.72,height*.57,height-.08):
        g.beam(at(-wx,street*(dy+.075),h),at(wx,street*(dy+.075),h),.23,m["beam"])
    for sx in (-1,1):
        g.beam(at(sx*wx*.10,street*(dy+.07),height*.57),at(sx*wx*.89,street*(dy+.07),height-.1),.15,m["wood"])
    for h in (2.8, height-1.4):
        for a in (-wx*.65, wx*.65):
            g.box(at(a, street*(dy+.06), h), (1.38,.20,1.65), m["beam"], yaw)
            g.box(at(a, street*(dy+.18), h+.03), (1.03,.07,1.24), m["window"], yaw)
            for d in (-.85,.85):
                g.box(at(a+d,street*(dy+.18),h),(.30,.13,1.31),m[roof],yaw)
            g.box(at(a, street*(dy+.24), h), (.1,.08,1.30), m["beam"], yaw)
            g.box(at(a, street*(dy+.26), h), (1.11,.08,.11), m["beam"], yaw)
            g.box(at(a,street*(dy+.31),h-.78),(1.54,.50,.16),m["trim"],yaw)
    g.box(at(0,street*(dy+.08),1.42), (1.35,.25,2.84), m["wood"], yaw)
    g.box(at(.38,street*(dy+.27),1.15),(.19,.20,.19),m["brass"],yaw)
    g.box(at(0,street*(dy+.38),.08),(1.75,.88,.2),m["trim"],yaw)
    g.box(at(wx*.65,dy*.4,height+ridge*.65),(.87,.94,2.65),m["stone"],yaw,bevel=.08)
    g.box(at(wx*.65, dy*.4, height+ridge*.65+1.3), (1.07,1.15,.23), m["trim"], yaw)
    g.beam(at(-wx-.5,0,height+ridge+.03),at(wx+.5,0,height+ridge+.03),.22,m["beam"])
    for s in (-1,1):
        g.beam(at(s*(wx+.44),0,height+ridge),at(s*(wx+.44),dy+.42,height-.11),.21,m["wood"])
        g.beam(at(s*(wx+.44),0,height+ridge),at(s*(wx+.44),-dy-.42,height-.11),.21,m["wood"])
    if style:
        canopy = "bluecloth" if roof == "rust" else "redcloth"
        for i in range(8):
            a,b = -2+i*.5,-1.5+i*.5
            g.face([at(a,street*(dy+.02),3.2),at(b,street*(dy+.02),3.2),
                    at(b,street*(dy+1.89),2.63),at(a,street*(dy+1.89),2.63)],m[canopy if i%3 else "goldcloth"],
                   [(0,0),(1,0),(1,1),(0,1)])
            under = [at(a,street*(dy+.02),3.12),at(b,street*(dy+.02),3.12),
                     at(b,street*(dy+1.89),2.55),at(a,street*(dy+1.89),2.55)]
            g.face(under[::-1], m[canopy if i%3 else "goldcloth"])
            valance = [at(a,street*(dy+1.89),2.63),at(b,street*(dy+1.89),2.63),
                       at(b,street*(dy+1.89),2.42),at(a,street*(dy+1.89),2.32)]
            g.face(valance, m[canopy if i%3 else "goldcloth"])
            g.face(valance[::-1], m[canopy if i%3 else "goldcloth"])
        for a in (-1.9,1.9):
            g.beam(at(a,street*(dy+1.8),0),at(a,street*(dy+1.8),2.7),.13,m["wood"])


def lantern(g, p, m, height=3.7):
    p = Vector(p)
    g.cylinder(p + UP * (height/2), .13, height, m["beam"], 6)
    g.box(p + UP * height, (.61,.61,.85), m["window"], pi/4)
    g.cylinder(p + UP * (height+.48), .51, .21, m["beam"], 4)
    g.cylinder(p + UP * .35, .34, .7, m["trim"], 6)


def conifer(g, p, size, m):
    p = Vector(p)
    g.cylinder(p + UP * size*.25, size*.06, size*.5, m["wood"], 6)
    for i, fraction in enumerate((.25, .43, .61)):
        z = p + UP * size * fraction
        n = 12
        radius = size*(.31 - i*.06)
        rot = RNG.uniform(0, pi)
        ring = [z + Vector((radius*cos(rot+j*2*pi/n), radius*sin(rot+j*2*pi/n), 0)) for j in range(n)]
        for j in range(n):
            g.face([ring[j], ring[(j+1)%n], z + UP*size*.43], m["green"] if j%3 else m["grass2"])


def dale(rows, m, clearance):
    g = Geometry()
    roofs = ("teal","slate","rust")
    houses = 0
    for i in range(22):
        t = .23+i*.137
        for side in (-1,1):
            r = row(t+(0 if side==1 else .055))
            if (i+2*side)%9 == 4:
                continue
            center = r.at(side*(r.width+8.5))
            if clearance.distance(center) < 6.8:
                continue
            home(g,m,r,side,8.5,RNG.uniform(9.6,13.4),RNG.uniform(8,11.6),
                 RNG.uniform(6.1,10.1),roofs[(i+side)%3],i%4!=3 and i<13)
            houses += 1
            if i%2 == 1:
                lantern(g,r.at(side*(r.width+1.75),-.13),m)
    # Two rows behind the market, set around back lanes rather than the
    # racing line. Plot sizes vary by district.
    for i in range(19):
        t=.21+i*.151
        for side,offset in ((1,24),(1,41),(-1,22),(-1,42)):
            r=row(t+(.054 if side<0 else 0))
            center=r.at(side*(r.width+offset))
            if clearance.distance(center)<7.5 or (i+round(offset)+side)%5==0:
                continue
            if side==1 and offset==24 and .75<t<1.07:
                continue  # civic square and fountain
            foundation = min(center.z-.65,ground_height(center.x,center.y)-.8)
            g.box((center.x,center.y,(foundation+center.z)/2-1.8),
                  (13.4,10.75,max(1,center.z-foundation)),m["stone"],r.yaw,bevel=.08)
            home(g,m,r,side,offset,RNG.uniform(9.4,13.4),RNG.uniform(7.8,10.5),
                 RNG.uniform(5.8,10.8),roofs[(i+side+round(offset))%3],False)
            houses += 1
    # A third tier of streets on the open terraces above the old town. The
    # lanes are staggered against the inner blocks so gaps stay as yards and
    # passages instead of long uninterrupted walls.
    for i in range(24):
        t = .20 + i*.152
        for side, offset in ((1,58),(1,75),(-1,58),(-1,74)):
            r = row(t + (.05 if side < 0 else 0))
            center = r.at(side*(r.width+offset))
            if abs(center.x + 87 + 7*sin(center.y*.024)) < 56:
                continue  # keep the river channel clear
            if clearance.distance(center) < 8.2:
                continue
            if (i*3 + round(offset) + side) % 7 < 2:
                continue  # leave lanes, yards and drying greens
            # These plots sit on the open terraces, so the plinth has to follow
            # the slope: take the lowest corner of the footprint and carry the
            # stonework well below it.
            corners = [center + r.left*dx + r.forward*dy
                       for dx in (-6.2, 6.2) for dy in (-5.05, 5.05)]
            foundation = min([center.z-.7] + [ground_height(c.x, c.y)-.35
                                              for c in corners])
            top = center.z - 1.8
            g.box((center.x, center.y, (foundation-6.0+top)/2),
                  (12.4,10.1,top-(foundation-6.0)),m["stone"],r.yaw,bevel=.08)
            home(g,m,r,side,offset,RNG.uniform(9.0,12.8),RNG.uniform(7.6,10.2),
                 RNG.uniform(5.6,10.2),roofs[(i+side+round(offset))%3],False)
            houses += 1
    print(f"[town] {houses} houses in the market, wharf and upper ward blocks")
    # An open gatehouse crowns the grid and frames the rebuilt market street.
    r = row(.08)
    for side in (-1, 1):
        local_box(g, r, 0, side*10.75, 4.8, (5.6,4.4,10), m["stone"])
        local_box(g, r, 0, side*10.75, 9.7, (6.2,5,1.1), m["trim"])
        for s in (-1,1):
            for x in (-2.4, 0, 2.4):
                local_box(g, r, x, side*10.75+s*1.9, 10.65, (.83,1,1.4), m["stone"])
        local_box(g, r, -2.85, side*10.75, 7.7, (.2,1.3,1.9), m["window"])
    local_box(g, r, 0, 0, 7.4, (2.6,18.2,1.72), m["stone"])
    local_box(g, r, 0, 0, 8.35, (2.9,18.2,.26), m["trim"])
    sign("D A L E", r, 7.45, 1.36, m, along=-1.39)
    sign("D A L E", r, 7.45, 1.36, m, along=1.39, outward=True)

    # Fragmented walls of the old town open onto the upper road.
    for t in (3.20, 3.36, 3.52, 3.68, 3.86, 4.03, 4.18, 4.34, 4.51, 4.68):
        r = row(t)
        for side in (-1,1):
            for i in range(3):
                h = RNG.uniform(1.1, 6.1)
                if clearance.distance(r.at(side*(r.width+4.1),along=i*2.6)) < 1.7:
                    continue
                local_box(g, r, i*2.6, side*(r.width+4.1), h/2-1,
                          (2.64,2.1,h+2), m["stone"])
                if i == 0:
                    local_box(g, r, 0, side*(r.width+4.1), h+.08,
                              (2.9,2.35,.33), m["trim"])
            for _ in range(5):
                x,y = RNG.uniform(-3,9),side*RNG.uniform(10.3,16)
                if clearance.distance(r.at(y,along=x))>1.75:
                    local_box(g,r,x,y,.12,(RNG.uniform(.6,2),.8,RNG.uniform(.4,1.5)),m["rock"],RNG.random())

    for t in (3.85, 4.10, 4.55, 4.92, 5.27, 5.58, 5.81, 18.54, 18.76, 19.0):
        r = row(t)
        for side in (-1,1):
            for _ in range(3):
                p = r.at(side * RNG.uniform(r.width+4.8, r.width+15), 0, RNG.uniform(-7, 7))
                p.z = terrain_surface(p.x, p.y, rows) - .15
                if clearance.distance(p)>3.3:
                    conifer(g,p,RNG.uniform(3,8),m)
    for i in range(30):
        x, y = RNG.uniform(-1, 185), RNG.uniform(-103, -31)
        if x < 21 or y < -45 or x > 163:
            conifer(g, (x,y,terrain_surface(x,y,rows)), RNG.uniform(4.3, 10.5), m)

    for i, y in enumerate((-22,-35,-48,-61,-74,-87,-100,-113,-126)):
        x = -52 + 4*sin(-y*.035)
        dock = row(18.2)
        dock.p = Vector((x+9, y, .85))
        home(g, m, dock, 1 if i%2 else -1, 0, 8, 6, 4.6, ("teal","slate","rust")[i%3], False)
        g.box((x - 2.7, y, .30), (11, 3, .46), m["wood"])
        for a in (-7, -3, 1, 5):
            for b in (-1.2, 1.2):
                g.cylinder((x+a-2,y+b,-1.2), .2, 3.5, m["wood"], 7)
    for x, y, yaw in [(-77,-32,.32), (-66,-53,.11), (-97,-78,-.49), (-65,-100,.23)]:
        axis = Vector((cos(yaw), sin(yaw), 0))
        perp = UP.cross(axis)
        center = Vector((x,y,-.28))
        ring = [center + a*axis + b*perp for a,b in [(-3.65,0),(-1.7,-1.05),(1.7,-1.05),(3.65,0),(1.7,1.05),(-1.7,1.05)]]
        g.prism([center + (p-center)*.78-UP*.55 for p in ring], ring, m["wood"])
        g.beam(center, center+UP*4.4, .16, m["beam"])
        g.face([center+UP*.9-axis*2.2, center+UP*.9+axis*1.6, center+UP*4.1], m["plaster"])
        g.face([center+UP*4.1, center+UP*.9+axis*1.6, center+UP*.9-axis*2.2], m["plaster"])

    # Stone landing shelf and launch foundation are visible from the river.
    for t, depth, rise in ((16.92, 2.8, 17.5), (18.02, 2.0, 5.0)):
        r = row(t)
        local_box(g, r, 0, 0, -rise/2-.12, (depth, 2*r.width+.7, rise), m["stone"])
        for side in (-1, 1):
            local_box(g, r, 0, side*(r.width+1.7), -.55, (depth+1.0, 2.4, 1.15), m["trim"])
            lantern(g, r.at(side*(r.width+1.8), .01), m, 2.7)

    # Groves on the Dale side of the river help distinguish the open terraces
    # from the bare slopes around the mountain cleft.
    for cx, cy in ((-32, 19), (-17, 35), (10,42), (45,36), (73,48),
                   (98,65), (112,88), (150,107), (189,77), (100,-40)):
        for _ in range(8):
            x, y = cx + RNG.uniform(-9,9), cy + RNG.uniform(-7,7)
            if clearance.distance((x,y)) > 4.5 and all((r.p.x-x)**2 + (r.p.y-y)**2 > (r.width+9)**2
                   for r in rows if r.t < DOOR or r.t > LAND):
                conifer(g, (x,y,terrain_surface(x,y,rows)-.4), RNG.uniform(3.8, 8.2), m)

    portal(g, m, DOOR, "SECRET DOOR", "")
    portal(g, m, GATE, "FRONT GATE", "", monumental=True)
    g.build("Dale, the old ward, docks and gate masonry")



def boulder(g, p, size, m, yaw=0):
    center = Vector(p)
    width,depth,height = size
    sides = 11
    angles = [yaw+2*pi*i/sides+.09*sin(i*7+yaw) for i in range(sides)]
    rings = []
    for level,(radius,z) in enumerate(((.84,-.23),(1.0,.13),(.86,.53),(.56,.84),(.24,1.0))):
        ring = []
        for i,angle in enumerate(angles):
            rough = 1+.16*cos(i*3.7+level*1.1+yaw)
            ring.append(center+Vector((cos(angle)*width*radius*rough+.14*width*z,
                                       sin(angle)*depth*radius*rough-.11*depth*z,
                                       height*(z+.065*sin(i*2.6+level)))))
        rings.append(ring)
    for level,(lower,upper) in enumerate(zip(rings,rings[1:])):
        for i in range(sides):
            j=(i+1)%sides
            tile=m[("rock","rockdark","rocklight")[(i//3+round(yaw)+level//2)%3]]
            g.face([lower[i],lower[j],upper[i]],tile)
            g.face([lower[j],upper[j],upper[i]],tile)
    g.face(rings[-1],m["rock"])


def hanging_banner(g, start, across, height, m, color):
    start,across = Vector(start),Vector(across)
    sag = .14
    end = start+across
    g.beam(start-across*.06,end+across*.06,.095,m["brass"])
    tile = m[color]
    n = 7
    for i in range(n):
        a,b=i/n,(i+1)/n
        alpha=start+across*a+UP*(-sag*sin(a*pi))
        beta=start+across*b+UP*(-sag*sin(b*pi))
        d = lambda t: height*(.72+.28*sin(t*pi))
        g.face([alpha,beta,beta-UP*d(b),alpha-UP*d(a)],tile,[(a,1),(b,1),(b,0),(a,0)])
        g.face([beta,alpha,alpha-UP*d(a),beta-UP*d(b)],tile,[(b,1),(a,1),(a,0),(b,0)])


def stand(g, r, y, m, color):
    local_box(g,r,0,y,1.0,(2.9,1.18,.16),m["wood"])
    for x in (-1.22,1.22):
        for z in (-.45,.45):
            local_box(g,r,x,y+z,1.32,(.15,.15,2.7),m["beam"])
    for i in range(6):
        x=-1.52+i*.5
        g.face([r.at(y-.85,2.42,x),r.at(y-.85,2.42,x+.5),r.at(y+.75,2.86,x+.5),
                r.at(y+.75,2.86,x)],m[color if i%2 else "goldcloth"],[(0,0),(1,0),(1,1),(0,1)])
    for a in (-.95,0,.95):
        local_box(g,r,a,y,1.17,(.72,.61,.23),m["wood"])
        for i in range(5):
            g.cylinder(r.at(y+.25*sin(i*2),1.34,a+.26*cos(i*2)),.11,.12,
                       m[("rust","grass2","bullion")[i%3]],7)


def town_detail(m, clearance, rows):
    g = Geometry()
    public = BRANCHES[0]
    # Continuous pavement extends to the market stalls and courtyard thresholds.
    for a,b in zip(rows,rows[1:]):
        if not .16 < a.t < 2.83:
            continue
        for side in (-1,1):
            if clearance.distance(a.at(side*(a.width+2))) < .9:
                continue
            width = 3.95 if side==1 else 2.4
            strip(g,a,b,lambda r,s=side: min(s*(r.width+.1),s*(r.width+width)),
                  lambda r,s=side:max(s*(r.width+.1),s*(r.width+width)),m["mortar"],-.012)
    for t,side in ((.27,1),(.61,1),(.94,1),(1.19,1),(1.56,1),(1.86,1),(2.42,-1)):
        r=row(t)
        y=side*(r.width+2.55)
        if clearance.distance(r.at(y))>1.4:
            stand(g,r,y,m,"redcloth" if t<1.5 else "bluecloth")
    for t in (.67,1.01,1.31,1.59,1.8):
        r=public.row(t)
        for side in (-1,1):
            y=side*(r.width+5.5)
            nearest=min(rows,key=lambda a:(a.p-r.at(y)).length_squared)
            if (nearest.p-r.at(y)).length > nearest.width+6.7 and clearance.distance(r.at(y))>3.2:
                home(g,m,r,side,5.8,8.7,6.0,5.8,"teal" if int(t*20)%2 else "slate",False)
    for t in (.69,1.05,1.39,1.62):
        r=public.row(t)
        for side in (-1,1):
            lantern(g,r.at(side*(r.width+.85),-.04),m,2.9)
        hanging_banner(g,r.at(-r.width-.85,5.9),r.left*(2*r.width+1.7),1.35,m,"bluecloth")
        for side in (-1,1):
            local_box(g,r,0,side*(r.width+.85),2.9,(.25,.25,5.9),m["beam"])
    r=public.row(.79)
    sign("MARKET LANE",r,5.08,.75,m,along=-.16)
    for t in (.38, .87, 1.24, 1.74, 2.28):
        r=row(t)
        pole_side=1 if t<2 else -1
        y=pole_side*(r.width+1.75)
        if clearance.distance(r.at(y))<1.4:
            continue
        local_box(g,r,0,y,3.3,(.22,.22,6.6),m["beam"])
        hanging_banner(g,r.at(y,6.5),r.forward*1.34,2.22,m,"bluecloth" if t>1.1 else "redcloth")
        for delta in (-.83,.8):
            g.cylinder(r.at(y+delta,.43,2.0),.44,.94,m["wood"],12)
            for z in (.19,.70):
                g.cylinder(r.at(y+delta,z,2.0),.451,.105,m["brass"],12)
    # Raised civic square behind the north market frontage.
    plaza = row(.90)
    center = plaza.at(plaza.width+22.2,-.12)
    g.box(center-UP*.33,(16,12,.6),m["pave"],plaza.yaw)
    for radius, z, tile in ((3.25,.13,"trim"),(2.95,.43,"stone"),(2.68,.72,"trim"),(2.45,.78,"water")):
        g.cylinder(center+UP*z,radius,.25,m[tile],16)
    g.cylinder(center+UP*1.39,.7,1.8,m["jade"],8)
    g.cylinder(center+UP*2.28,1.17,.20,m["brass"],12)
    g.cylinder(center+UP*3.04,.44,1.4,m["trim"],8)
    for x in (-5.8,5.8):
        for y in (-4.55,4.55):
            p=center+plaza.forward*x+plaza.left*y
            lantern(g,p,m,3.3)
            g.box(p+plaza.left*.62-UP*.08,(1.28,1.13,.35),m["mortar"],plaza.yaw)
    # River speed marks break up the long channel and tiny boats have cargo.
    for x,y in ((-65,-31),(-77,-38),(-66,-53),(-97,-78),(-66,-100)):
        for i in range(3):
            length=(4-i)*1.85
            g.face([(x-length*.5,y+i*.65,-.60),(x+length*.5,y-.12+i*.65,-.60),
                    (x+length*.5,y+.10+i*.65,-.60),(x-length*.5,y+.21+i*.65,-.60)],m["foam"])
    g.build("Dale market stalls and guild banners")



class EntranceCut:
    """Intersection queries against the driveable volume of the concealed tunnel."""
    def __init__(self):
        rows = [r for r in HIDDEN_ENTRANCE.rows(1.45) if r.t>HIDDEN_ENTRANCE.tunnel_at-.05]
        self.centers = np.array([tuple(r.p) for r in rows])
        self.radius = HIDDEN_ENTRANCE.width + 1.45

    def crosses(self, face):
        points = np.asarray([tuple(v) for v in face])
        limits = self.centers[
            ((self.centers[:,:2]>=points[:,:2].min(axis=0)-self.radius)&
             (self.centers[:,:2]<=points[:,:2].max(axis=0)+self.radius)).all(axis=1)
        ]
        if not len(limits):
            return False
        edges = [a.lerp(b,f) for a,b in zip(face,face[1:]+face[:1]) for f in (0,.2,.4,.6,.8)]
        probes = np.asarray([tuple(v) for v in edges])
        mid = probes.mean(axis=0)
        probes = np.concatenate((probes,(probes+mid)/2,mid[None,:]))
        delta = probes[:,None,:]-limits[None,:,:]
        return bool((((delta[:,:,:2]**2).sum(axis=2)<self.radius**2)&
                     (delta[:,:,2]>-.92)&(delta[:,:,2]<6.3)).any())


def scree_tunnel(m, grade):
    branch = HIDDEN_ENTRANCE
    g, shell = Geometry(),Geometry()
    first = branch.row(branch.tunnel_at)
    stations = [first]+[r for r in branch.rows(2.35) if first.t+.004 < r.t < 7.44]

    def lining(r):
        return [r.at(x,z) for x,z in (
            (-6.0,-1.3),(-6.05,2.6),(-5.1,4.7),(-3.5,6.45),(-1.7,7.08),
            (0,7.55),(1.7,7.14),(3.5,6.5),(5.1,4.8),(6.05,2.65),(6.0,-1.3),
        )]

    def outer(r):
        scale=fade(first.t,first.t+.47,r.t)
        return [r.at(x*(1+scale*.52),z+scale*h) for x,z,h in (
            (-11,-5,0),(-10,3,0),(-8.6,8,4),(-6.3,11,13),(-2.4,14,19),
            (1.75,14.8,21),(6.6,11,14),(9.3,7.5,5),(11.2,3.5,0),(12,-5,0),
        )]

    for a,b in zip(stations,stations[1:]):
        for inner,geometry in ((True,g),(False,shell)):
            x,y = (lining(a),lining(b)) if inner else (outer(a),outer(b))
            for i in range(len(x)-1):
                points=[x[i],x[i+1],y[i+1],y[i]]
                if not inner and any(grade.at(p)[0] < 1.2 and p.z<grade.at(p)[1]+8.0 for p in points):
                    continue
                if inner and ((a.t+b.t)/2>6.78) and (
                    all(grade.at(p)[0]<2.2 for p in points) or
                    any(grade.at(p)[0]<.8 and p.z<grade.at(p)[1]+3.2 for p in points)):
                    continue
                material=m["rockdark" if (i+int(a.t*7))%4==0 else "rock"]
                # Build both windings. The tunnel shell and lining are seen from
                # the inside where the passage opens into the main cavern, and
                # STK culls backfaces, so a single-sided panel can open the sky.
                side_a, side_b = (points, points[::-1]) if inner else (points[::-1], points)
                geometry.face(side_a, material)
                geometry.face(side_b, material)

    # The outer cap surrounds the mouth while the jagged lining and a dogleg
    # screen the pale lamps and the road from the normal Dale route.
    inner = lining(first)
    rim = [first.p+(p-first.p)*1.41-UP*.3 for p in inner]
    for i in range(len(inner)-1):
        j=i+1
        rim_face = [inner[i],inner[j],rim[j],rim[i]][::-1]
        g.face(rim_face,m["rockdark" if i%3 else "rock"])
        g.face(rim_face[::-1],m["rockdark" if i%3 else "rock"])
    for side in (-1,1):
        for i in range(3):
            at=first.at(side*(7.1+i*2.0),-.9,-.9+i*.6)
            boulder(shell,at,(2.5+i*.72,2.6+i*.71,6.8-i*.84),m,first.yaw+side*i)
    for t in (4.57,4.67,4.76,4.88):
        r = branch.row(t)
        for side in (-1,1):
            p = r.at(side*(r.width+4.8),-1.15)
            if grade.at(p)[0]>3.6:
                boulder(shell,p,(3.4,3.4,4.6 if side<0 else 5.1),m,t+side)
                conifer(shell,p+r.left*side*1.5,6.2,m)
    for t in (5.18,5.46,5.76,6.06,6.34,6.60,6.83):
        r = branch.row(t)
        for side in (-1,1):
            local_box(g,r,0,side*5.30,2.12,(.51,.51,4.35),m["wood"],bevel=.055)
        local_box(g,r,0,0,5.08,(.62,11.2,.62),m["wood"],bevel=.065)
        point_light(f"Scree lantern {t:.2f}",r.at(-4.8,3.3),(1,.66,.29),940,14)
        local_box(g,r,0,-5.0,3.32,(.39,.33,.46),m["window"],bevel=.05)
    g.build("Concealed upper mountain entrance and vaulted passage")
    shell.build("Scree overburden and entrance screen")

def landscape_detail(m, rows, clearance):
    g = Geometry()
    rng=random.Random(2516)
    route=np.array([(r.p.x,r.p.y) for r in rows if r.t < DOOR or r.t > LAND])
    for _ in range(650):
        x,y=rng.uniform(-440,477),rng.uniform(-215,372)
        if abs(x+87+7*sin(y*.024)) < 37:
            continue
        d=float(np.linalg.norm(route-(x,y),axis=1).min())
        if d<16 or clearance.distance((x,y))<6.0 or (-330<x<290 and y>190):
            continue
        if -61<x<345 and -53<y<66:
            continue
        z=ground_height(x,y)
        size=rng.uniform(.28,2.8)
        if y>36 or rng.random()<.54:
            boulder(g,(x,y,z-.15),(size,size*rng.uniform(.44,.85),size*rng.uniform(.35,1.1)),m,rng.uniform(0,2*pi))
        else:
            n=rng.randrange(3,8)
            for j in range(n):
                angle=j*2*pi/n
                a=Vector((x,y,z-.2))+Vector((cos(angle),sin(angle),0))*size*.22
                tip=a+Vector((cos(angle)*size*.34,sin(angle)*size*.34,size*.8))
                g.face([a,a+Vector((-sin(angle),cos(angle),0))*size*.36,tip],
                       m["moss"] if j%2 else m["grass2"])
    for x,y in ((-49,-97),(-46,-61),(-46,19),(-53,34),(-124,-35),(-119,-76),(-116,-112)):
        for _ in range(7):
            a,b=x+rng.uniform(-4,4),y+rng.uniform(-6,6)
            z=ground_height(a,b)
            if z>-.9 and float(np.linalg.norm(route-(a,b),axis=1).min())>17:
                boulder(g,(a,b,z),(.95,.70,.42),m,rng.uniform(0,pi))
    plots = ((4,93,25,13),(30,136,34,14),(75,99,30,14),(122,151,42,15),(160,113,27,13))
    for x,y,w,d in plots:
        for i in range(7):
            yy=y-d/2+i*d/7
            corners=[Vector((a,b,ground_height(a,b)+.055)) for a,b in
                     ((x-w/2,yy),(x+w/2,yy),(x+w/2,yy+d/10),(x-w/2,yy+d/10))]
            g.face(corners,m["moss"] if i%3 else m["shore"])
        for dx in (-.56,.56):
            p=Vector((x+w*dx,y,ground_height(x+w*dx,y)-.25))
            for j in range(3):
                g.box(p+Vector((0,(j-1)*5,0)),(1.05,4.85,.83),m["stone"],.02*j,bevel=.08)
    for i,(x,y) in enumerate(((-7,72),(31,87),(58,114),(107,96),(149,136),(171,116),(192,153))):
        height=ground_height(x,y)
        r=row(.12)
        r.p=Vector((x,y,height+.32))
        home(g,m,r,1,0,9.9+i%3,7.8,5.5+i%4*.65,("rust","slate","teal")[i%3],False)
        for j in range(2):
            p=Vector((x+9+j*3,y+1.9*j,0))
            p.z = terrain_surface(p.x,p.y,rows)
            conifer(g,p,4.9+j+(.3*i),m)
    g.build("River gravel, hillside scree and grasses")


def stone_arch(g, r, clear_width, spring, rise, depth, m):
    outer = .68
    for side in (-1,1):
        y=side*(clear_width+.45)
        local_box(g,r,0,y,spring/2,(depth,1.02,spring),m["stone"],bevel=.11)
        for z in (.55,spring-.2):
            local_box(g,r,0,y,z,(depth+.2,1.22,.28),m["trim"],bevel=.085)
    for i in range(19):
        a,b = pi*(i+.06)/19,pi*(i+.94)/19
        profile = [(cos(a)*clear_width,spring+sin(a)*rise),
                   (cos(a)*(clear_width+outer),spring+sin(a)*(rise+outer)),
                   (cos(b)*(clear_width+outer),spring+sin(b)*(rise+outer)),
                   (cos(b)*clear_width,spring+sin(b)*rise)]
        for sign in (-1,1):
            points = [r.at(y,z,sign*depth/2) for y,z in profile]
            g.face(points if sign>0 else points[::-1],m["trim"] if i%3 else m["stone"])
        for s in range(4):
            y,z = profile[s]
            w,h = profile[(s+1)%4]
            g.face([r.at(y,z,-depth/2),r.at(w,h,-depth/2),
                    r.at(w,h,depth/2),r.at(y,z,depth/2)],m["stone"])


def dale_landmarks(m, grade):
    g=Geometry()
    # Upper Ward gates look across a block of slate-roofed trading houses.
    r=row(2.76)
    stone_arch(g,r,r.width+.88,5.25,3.7,2.38,m)
    for side in (-1,1):
        y=side*(r.width+3.15)
        local_box(g,r,0,y,5.1,(6.4,4.45,10.2),m["mortar"],bevel=.30)
        local_box(g,r,0,y,10.05,(7.05,5.1,.72),m["trim"],bevel=.16)
        local_box(g,r,0,y,10.65,(6.32,4.58,.75),m["stone"],bevel=.09)
        for x in (-2.55,-1.25,0,1.25,2.55):
            for s in (-1,1):
                local_box(g,r,x,y+s*2.16,11.45,(.87,.98,1.12),m["stone"],bevel=.08)
        local_box(g,r,-3.3,y,7.49,(.2,.95,1.8),m["window"],bevel=.03)
        hanging_banner(g,r.at(y-.88,8.9,-3.45),r.left*1.77,2.89,m,"bluecloth")
    local_box(g,r,0,0,10.36,(2.68,2*r.width+4.4,.73),m["stone"],bevel=.11)
    sign("UPPER WARD",r,9.83,1.0,m,along=-1.41)
    # A roofed guildhall and a separate bell tower ground the larger market.
    for t,side,offset in ((.94,1,47),(1.68,-1,57),(2.60,1,56)):
        r=row(t)
        y=side*(r.width+offset)
        home(g,m,r,side,offset,18.4,16.4,12.8,"teal",False)
        local_box(g,r,10.18,y,7.6,(5.9,6.1,15.2),m["stone"],bevel=.38)
        for h in (5.3,10.25,14.7):
            local_box(g,r,10.18,y,h,(6.21,6.44,.47),m["trim"],bevel=.12)
        for x in (-2.1,0,2.1):
            local_box(g,r,10.18+x,y-3.125,11.9,(.70,.19,1.33),m["window"],bevel=.032)
        cap=r.at(y,16.53,10.18)
        g.cylinder(cap,3.78,.31,m["copper"],12)
        ring=[cap+r.forward*cos(i*2*pi/16)*3.69+r.left*sin(i*2*pi/16)*3.69 for i in range(16)]
        for i in range(16):
            g.face([ring[i],ring[(i+1)%16],cap+UP*4.2],m["teal"])
        g.cylinder(cap+UP*4.5,.22,.82,m["brass"],10)
    # Terraced old stone houses trace the road into the upper quarry.
    for t in (3.15,3.32,3.51,3.69,3.91,4.10):
        r=row(t)
        for side in (-1,1):
            offset=18.8+3*(t%1)
            center=r.at(side*(r.width+offset))
            if grade.at(center)[0]<18:
                continue
            home(g,m,r,side,offset,11.1,10.2,7.5,"slate" if side<0 else "rust",False)
            local_box(g,r,2.8,side*(r.width+12.8),.16,(8.1,1.4,.61),m["stone"],bevel=.12)
    # Sawn log stacks, iron fittings, and spare wheel assemblies give the
    # wharf real silhouettes on the run back to the starting line.
    for x,y in ((-37,-19),(-27,-27),(-39,-48),(-35,-82),(-39,-118)):
        for level in range(3):
            for j in range(3-level):
                g.cylinder((x,y+(j-1)*.68+level*.33,.30+level*.55),.324,4.9,
                           m["wood"],12,axis=(1,0,0),cap=m["trim"])
        for j in range(3):
            g.box((x+3.66,y+(j-1)*.74,.72),(.85,.78,1.35),m["wood"],.1*j,bevel=.06)
    g.build("Guildhalls, belfries, masonry arches, and wharf workshops")


def forged_detail(m, clearance):
    g=Geometry()
    for t in (6.44,6.78,7.51,8.34,8.72,9.14,9.74,10.12,10.58,11.40,12.48,13.00,14.94,15.45):
        r=row(t)
        for side in (-1,1):
            y=side*(r.width+3.1)
            if clearance.distance(r.at(y))<3.4:
                continue
            local_box(g,r,0,y,1.98,(1.95,1.42,5.1),m["jade"],bevel=.18)
            for z in (.26,1.35,3.37):
                local_box(g,r,0,y,z,(2.25,1.64,.33),m["brass"],bevel=.078)
            g.cylinder(r.at(y-side*.84,2.95),.59,.16,m["brass"],16,r.left,m["fire"])
            lantern(g,r.at(y+side*1.42),m,3.12)
            point_light(f"Copper lantern {t:.2f} {side}",r.at(y-side*.83,3.3),(1,.63,.29),1130,14)
    for t in (7.92,8.49,8.84,9.31):
        r=row(t)
        y=-(r.width+18)
        p=r.at(y,5.5)
        g.cylinder(p,2.47,.51,m["wood"],26,r.forward)
        g.cylinder(p,2.58,.15,m["brass"],30,r.forward)
        g.cylinder(p+r.forward*.38,.49,.74,m["brass"],16,r.forward)
        for i in range(14):
            angle=i*2*pi/14
            edge=p+(r.left*cos(angle)+UP*sin(angle))*2.54
            g.beam(p+r.forward*.29,edge+r.forward*.30,.13,m["wood"])
            g.box(edge,(.47,.46,.43),m["brass"],r.yaw,bevel=.07)
        for h in (-1.35,-2.74):
            local_box(g,r,0,y,h,(4.6,3.8,.31),m["wood"],bevel=.08)
        for side in (-1,1):
            for a in (-2.0,2.0):
                g.beam(r.at(y+side*1.7,-8.6,a),r.at(y+side*1.7,5.5,a),.32,m["beam"])
    g.build("Detailed forge machinery, gears, copper lamps, and stonework")

def point_light(name, p, color, watts, distance):
    data = bpy.data.lights.new(PREFIX + name, "POINT")
    data.color = color
    data.energy = watts
    data.shadow_soft_size = distance
    obj = link(name, data, "LIGHT")
    obj.location = p
    # The addon interprets these two Blender values as STK intensity and radius.
    obj["game_light_energy"] = min(4.0, watts / 650)
    return obj


def mine_and_gold(m, clearance):
    g = Geometry()
    # Relief blocks, suspended trusses and low beams double as visible boundaries.
    for t in (6.33, 6.70, 7.05, 7.40, 7.80, 8.08, 8.42, 8.76, 9.12, 9.48, 9.86,
              10.20,10.56,10.96,11.36,11.76,12.15,12.52,12.93,13.22,13.53,13.86,14.20,14.53,14.86,15.20,15.48,15.78):
        r = row(t)
        hall = 7.6 < t < 12.35
        low = 13.07 < t < 15.14
        top = 13.7 if hall else 4.95 if low else 6.5
        w = r.width + (3.2 if hall else 1)
        for side in (-1,1):
            wide = cavern_extent(t,side)>10
            if clearance.distance(r.at(side*w))<1.5:
                continue
            if wide and round(t*100)%3 != 0:
                continue
            local_box(g,r,0,side*w,top*.51,(2.25,1.65,top+1.3),m["jade"] if hall else m["basalt"])
            local_box(g,r,0,side*w,top-.85,(2.51,1.9,.45),m["brass"] if hall else m["trim"])
            local_box(g,r,0,side*(w-.88),3.7,(.75,.16,1.24),m["fire"] if hall else m["window"])
            if hall and int(t*3)%2:
                point_light(f"Forge lamp {t:.2f} {side}",r.at(side*(w-.95),4.5),
                            (1,.52,.22),1880,23)
        if not hall or round(t*100)%3 == 0:
            local_box(g,r,0,0,top,(2.0,2*w,1.12),m["dressed"] if hall else m["basalt"])
        if low:
            local_box(g,r,-1.06,0,top-.24,(.14,2*w,.24),m["brass"])

    for t in (7.78, 8.36, 8.89):
        r = row(t)
        for side in (-1,1):
            y = side*(r.width+(14.0 if side<0 else 6.2))
            local_box(g,r,0,y,.07,(7.4,6.6,3.7),m["basalt"])
            local_box(g,r,0,y,3.25,(6.6,5.75,2.7),m["jade"])
            local_box(g,r,-3.34,y,3.05,(.21,3.7,2.0),m["fire"])
            local_box(g,r,0,y-side*2.92,2.9,(3.9,.18,1.72),m["lava"])
            local_box(g,r,0,y,6.95,(2.5,2.5,5.2),m["basalt"])
            g.cylinder(r.at(y,1.2,-5),2.8,1.45,m["basalt"],10)
            g.cylinder(r.at(y,1.98,-5),2.42,.14,m["fire"],10)
            point_light(f"Furnace {t:.2f} {side}",r.at(y-side*2.7,3.4),
                        (1,.31,.055),2200,24)

    for t in (10.25, 10.55, 10.87, 11.20, 11.53, 11.86, 12.18):
        r = row(t)
        for side in (-1,1):
            p = r.at(side * (r.width + 5.6), -1.15)
            if clearance.distance(p) < 3.8:
                continue
            shelf_depth = 3.8+cavern_extent(t,side)*.32
            g.box(p-UP*(shelf_depth/2+.12),(7.5,7.1,shelf_depth),m["rockdark"],r.yaw,m["basalt"])
            for i in range(27):
                a, b = RNG.uniform(-3.3,3.3), RNG.uniform(-3.3,3.3)
                z = 2.6*max(0, 1 - (a*a+b*b)/13)
                g.cylinder(p + r.forward*a+r.left*b+UP*z, RNG.uniform(.35,.87), RNG.uniform(.14,.42),
                           m["brass"], 8, (RNG.uniform(-.6,.6),RNG.uniform(-.6,.6),1), m["bullion"])
            for step in range(3):
                g.box(p + UP*(step*.55+.1), (5.2-step*1.05,5.1-step*.87,.71),
                      m["brass"], r.yaw + step*.26, m["bullion"])
        point_light(f"Gold reflection {t:.2f}",r.at(0,6),(1,.60,.22),1800,24)

    for t in (9.12, 9.47):
        r = row(t)
        for u in (-.80, .80):
            local_box(g,r,u,0,.04,(.16,2*(r.width+4),.095),m["brass"])
        for y in range(-12,13):
            local_box(g,r,0,y,.005,(2.5,.18,.10),m["wood"])
    for t in (6.22,6.54,6.93,7.28,12.6,13,13.4,13.8,14.2,14.6,15.0,15.4,15.74,16.1):
        r = row(t)
        point_light(f"Gallery light {t:.2f}",r.at(-r.width+.2,4),
                    (.99,.72,.37) if t>12 else (.46,.74,1),1050,19)
    sign("THE FORGES", row(7.38), 5.85, .83, m, along=-1.13)
    sign("MOLTEN GOLD HALL", row(10.20), 12.93, 1.28, m, along=-1.04)
    g.build("Forge machinery, gold hoards, rails and gallery architecture")



def ore_crystal(g, p, size, m, yaw):
    p=Vector(p)
    tilt=Vector((.18*cos(yaw),.18*sin(yaw),1))
    ring=[p+Vector((cos(yaw+j*pi/3)*size*.26,sin(yaw+j*pi/3)*size*.26,.25*size)) for j in range(6)]
    crown=[a+tilt*size*.48 for a in ring]
    g.prism(ring,crown,m["copper"])
    for i in range(6):
        g.face([crown[i],crown[(i+1)%6],p+tilt*size],m["crystal"] if i%3 else m["white"])


def dwarf(g, p, face, index, m):
    p, face = Vector(p),Vector(face).normalized()
    arms = UP.cross(face)
    yaw = atan2(face.y,face.x)
    cloth = m["bluecloth"] if index%2 else m["redcloth"]
    trim = m["copper"] if index%2 else m["brass"]

    # Boots and stubby legs.
    for side in (-1,1):
        leg = p+arms*side*.30
        g.cylinder(leg+UP*.44,.24,.58,cloth,8)
        g.box(leg+UP*.20+face*.10,(.62,.46,.30),m["beam"],yaw)
        g.box(leg+UP*.13+face*.26,(.50,.30,.19),m["beam"],yaw)

    # Tapered tunic with a flared hem, belt, buckle and belt pouches.
    hem = [p+arms*a+face*b+UP*.52 for a,b in
           (( -.78,-.44),(.78,-.44),(.78,.44),(-.78,.44))]
    shoulder = [p+arms*a+face*b+UP*1.44 for a,b in
                (( -.62,-.34),(.62,-.34),(.62,.34),(-.62,.34))]
    for i in range(4):
        j=(i+1)%4
        g.face([hem[i],hem[j],shoulder[j],shoulder[i]],
               cloth if i in (0,2) else m["beam"])
    g.face(hem[::-1],cloth)
    g.face(shoulder,cloth)
    g.cylinder(p+UP*.90,.68,.16,m["wood"],10)
    g.box(p+face*.68+UP*.90,(.17,.30,.23),trim,yaw)
    for side in (-1,1):
        g.box(p+arms*side*.54+face*.30+UP*.72,(.28,.22,.36),m["wood"],yaw)
        g.box(p+arms*side*.54+face*.43+UP*.70,(.20,.10,.20),trim,yaw)
    # Shoulder pauldrons and two-bone arms.
    for side in (-1,1):
        shoulder_pt = p+arms*side*.64+UP*1.38
        g.box(shoulder_pt,(.40,.44,.30),trim,yaw)
        elbow = p+arms*side*.80+face*.16+UP*1.06
        g.beam(shoulder_pt,elbow,.27,cloth)
        hand = p+arms*side*.74+face*.42+UP*.82
        g.beam(elbow,hand,.22,m["skin"])
        g.box(hand,(.25,.25,.24),m["skin"],yaw)
    # Faceted head, broad nose, eyes and heavy brows.
    g.box(p+UP*1.80,(.74,.62,.62),m["skin"],yaw,bevel=.10)
    g.box(p+face*.36+UP*1.76,(.20,.24,.22),m["skin"],yaw)
    for side in (-1,1):
        g.box(p+face*.32+arms*side*.17+UP*1.90,(.13,.08,.07),m["beam"],yaw)
        g.box(p+face*.31+arms*side*.17+UP*1.97,(.17,.07,.06),m["wood"],yaw)
    # Braided beard: a broad lower tier plus two hanging braids with rings.
    beard=[p+face*.34+UP*1.80+arms*.36,p+face*.34+UP*1.80-arms*.36,
           p+face*.30+UP*1.44-arms*.24,p+face*.24+UP*1.20,
           p+face*.30+UP*1.44+arms*.24]
    g.face(beard,m["beard"])
    g.face(beard[::-1],m["beard"])
    for side in (-1,1):
        top = p+face*.30+UP*1.66+arms*side*.21
        mid = p+face*.32+UP*1.30+arms*side*.26
        g.beam(top,mid,.15,m["beard"])
        g.beam(mid,mid-UP*.32+arms*side*.03,.12,m["beard"])
        g.cylinder(mid-UP*.16,.085,.09,trim,7)
    # Helmet variants: domed war-helm with nose guard, horned helm or
    # a riveted leather cap, cycling by dwarf index.
    variant = index % 3
    g.cylinder(p+UP*2.09,.37,.12,m["beam"],10)
    if variant == 0:
        g.cylinder(p+UP*2.25,.36,.24,m["copper"],10)
        g.cylinder(p+UP*2.38,.20,.16,trim,10)
        g.box(p+face*.33+UP*2.02,(.10,.12,.38),m["beam"],yaw)
    elif variant == 1:
        g.cylinder(p+UP*2.24,.33,.20,m["brass"],10)
        for side in (-1,1):
            horn = p+arms*side*.34+UP*2.24
            g.beam(horn,horn+arms*side*.46+UP*.30,.17,m["snow"])
            g.beam(horn+arms*side*.46+UP*.30,
                   horn+arms*side*.62+UP*.62,.10,m["snow"])
    else:
        g.cylinder(p+UP*2.20,.35,.18,m["wood"],9)
        for side in (-1,1):
            g.box(p+arms*side*.30+UP*2.26,(.09,.12,.09),trim,yaw)
    # Pick handle strapped across the back; the animated swing is separate.
    g.beam(p+arms*.53+UP*1.63,p+arms*.75+UP*1.17+face*.11,.35,m["wood"])
    # Local rotation keeps the shoulder fixed while the tool swings towards
    # the partly carved face. The exported objects are ghost scenery.
    swing=Geometry()
    hinge=p-arms*.49+UP*1.66
    swing.beam((0,0,0),(.32,0,.29),.33,m["redcloth"] if index%2 else m["bluecloth"])
    swing.beam((.32,0,.29),(.54,0,.45),.24,m["skin"])
    swing.beam((.38,0,.19),(.68,0,1.20),.11,m["wood"])
    swing.beam((.44,-.34,1.04),(.69,.40,1.19),.16,m["brass"])
    obj=swing.build(f"Carver {index+1} swinging pick","OBJECT")
    obj["interaction"]="ghost"
    for motion,frame in zip((-.20,-.65,-.82,.91,.42,-.20),(1,12,21,28,35,57+index*9)):
        obj.location=hinge
        obj.rotation_euler=(0,motion,yaw)
        obj.keyframe_insert(data_path="rotation_euler",frame=frame)
    action=obj.animation_data.action
    for curve in action.layers[0].strips[0].channelbag(obj.animation_data.action_slot).fcurves:
        for key in curve.keyframe_points:
            key.interpolation="LINEAR"
        curve.modifiers.new("CYCLES")


def speleothem(g, p, length, width, m, up=False, seed=0):
    """Faceted stalactite (up=False) or stalagmite (up=True)."""
    p = Vector(p)
    direction = UP if up else -UP
    rng = random.Random(seed)
    tilt = Vector((rng.uniform(-.12,.12), rng.uniform(-.12,.12), 0))
    steps = 4
    for i in range(steps):
        f = i/steps
        radius = width*(1 - .68*f)
        center = p + direction*length*(f + .5/steps) + tilt*(length*f*.34)
        g.cylinder(center, radius, length/steps*1.05,
                   m["rocklight"] if i%2 else m["rock"], 6)
    tip = p + direction*length + tilt*(length*.34)
    g.cylinder(tip, width*.14, length*.10, m["rockdark"], 5)


def vault_ceiling(r, lateral):
    """Height of the vault shell directly above a lateral offset.

    Mirrors vault()'s section polyline so stalactites can be anchored in the
    rock instead of hanging in the air under a rising dome.
    """
    open_hall = fade(7.0,7.7,r.t) * (1-fade(12.3,13.15,r.t))
    height = 6.2 + open_hall*15 + 6*fade(15.1,16.0,r.t)
    side = -1 if lateral < 0 else 1
    reach = cavern_extent(r.t, side)
    spread = r.width + 4.25 + open_hall*9.4 + reach
    crown = height + reach*.42
    sections = ((1.00, -2.3-reach*.27), (1.04, crown*.35), (.92, crown*.74),
                (.74, crown*.96), (.49, crown*.93), (.27, height*.93),
                (0.0, height+1.25))
    distance = abs(lateral)
    for (f0,z0),(f1,z1) in zip(sections, sections[1:]):
        d0, d1 = spread*f0, spread*f1
        if d1 <= distance <= d0:
            span = max(1e-6, d0-d1)
            return z0 + (z1-z0)*(d0-distance)/span
    return height + 1.25


def cavern_detail(m, main_grade):
    g=Geometry()
    # Hoists descend from the road overlook onto platforms in the north cavern.
    for t in (7.91,8.24,8.61,8.98):
        r=row(t)
        h=cavern_extent(t,-1)
        for side_y,z in ((-r.width-5.1,-2.7),(-r.width-14.2,-5.5),(-r.width-25.4,-8.5)):
            local_box(g,r,0,side_y,z,(10.4,5.3,.53),m["wood"])
            for u in (-4.8,4.8):
                for dy in (-2.16,2.16):
                    g.beam(r.at(side_y+dy,z+.28,u),r.at(side_y+dy,z-8.8,u),.36,m["beam"])
                g.beam(r.at(side_y-2.17,z-2.65,u),r.at(side_y+2.17,z-8.0,u),.28,m["wood"])
            for x in (-4.0,-1.8,.4,2.6,4.6):
                local_box(g,r,x,side_y-2.42,z+.69,(.17,.17,1.4),m["brass"])
            local_box(g,r,0,side_y-2.42,z+1.25,(10.0,.15,.15),m["beam"])
        hoist=-r.width-22
        for x in (-2.7,2.7):
            g.beam(r.at(hoist,-10,x),r.at(hoist,12,x),.77,m["wood"])
            g.beam(r.at(hoist,-7,x),r.at(hoist+4,11,x),.45,m["beam"])
        g.beam(r.at(hoist,11,-3.2),r.at(hoist,11,3.2),.76,m["beam"])
        g.cylinder(r.at(hoist,10.8),2.3,.63,m["brass"],16,r.forward)
        for x in (-.59,.59):
            g.beam(r.at(hoist,10.6,x),r.at(hoist,-3.6,x),.095,m["beam"])
        local_box(g,r,0,hoist,-4.0,(2.2,2.9,.58),m["wood"])
        for j in range(7):
            lateral=-r.width-18-h*.34-j*.49
            ore_crystal(g,r.at(lateral,-8.5,j-3),1.2+.34*(j%4),m,t*.7+j)
        point_light(f"Hoist cavern blue {t:.2f}",r.at(-r.width-23,1.8),(.31,.68,1),4300,33)
        point_light(f"Hoist lanterns {t:.2f}",r.at(-r.width-12,-.3),(1,.50,.19),2200,24)
    # Carvers work a series of rising ledges across the warm southern gallery.
    for index,t in enumerate((9.83,10.13,10.46,10.76)):
        r=row(t)
        y=r.width+8.2
        base_depth = 5.7+cavern_extent(t,1)*.31
        local_box(g,r,0,y+.3,-base_depth/2+.02,(6.35,3.42,base_depth),m["rockdark"])
        local_box(g,r,0,y,.03,(6.45,4.15,.56),m["stone"])
        local_box(g,r,0,y+8.07,-1.35,(6.6,12.6,12.9),m["rock"])
        local_box(g,r,0,y+1.85,2.66,(5.72,1.16,5.7),m["rock"])
        local_box(g,r,0,y+2.08,5.68,(5.95,1.51,.47),m["trim"])
        for right,size in ((4.7,3.1),(8.6,4.6),(12.1,4.2)):
            boulder(g,r.at(y+right,4.5),(3.4,size,size*1.12),m,t+right)
        # Recessed relief silhouette: beard, braids, helm and border bands.
        local_box(g,r,0,y+1.20,3.06,(3.01,.22,4.53),m["rockdark"])
        local_box(g,r,0,y+1.03,3.89,(1.35,.22,1.33),m["trim"])
        local_box(g,r,0,y+.84,4.53,(1.92,.24,.33),m["brass"])
        local_box(g,r,0,y+.89,3.6,(.41,.25,.33),m["stone"])
        for j in range(4):
            local_box(g,r,0,y+.94,3.36-j*.30,(1.42-j*.26,.23,.31),m["stone"])
        for x in (-1.59,1.59):
            local_box(g,r,x,y+.92,3.32,(.18,.22,4.25),m["trim"])
        dwarf(g,r.at(y-.5,.32,-1.06),r.left,index,m)
        for x in (1.25,1.88,2.45):
            boulder(g,r.at(y-1.10,.30,x),(.41,.40,.36),m,x)
        lantern(g,r.at(y-1.58,.33,2.7),m,2.9)
        point_light(f"Carving gallery {index+1}",r.at(y-2.3,4.3,-1.2),(1,.66,.38),RNG.uniform(2350,2900),23)

    # Faceted stalactites and far ore seams show the true depth of both chambers.
    for side,stations in ((-1,(7.71,8.05,8.40,8.72,9.05,9.32)),(1,(9.61,10.03,10.35,10.68,11.04))):
        for j,t in enumerate(stations):
            r=row(t)
            reach=cavern_extent(t,side)
            outside=r.width+14+reach*.54
            for i in range(3):
                p=r.at(side*(outside+i*2.2),20+reach*.16,(i-1)*2.2)
                g.cylinder(p-UP*2.0,1.2+i*.3,4.1,m["rock"],7)
                g.cylinder(p-UP*4.95,.8+i*.19,2.15,m["rockdark"],6)
                tip=p-UP*(7+i*.81)
                if i%2:
                    ore_crystal(g,tip,2.6,m,t+i)
            point_light(f"Ore seam {side} {j}",r.at(side*(outside-1),7.3),(.34,.74,.84),1850,28)
    # Service opening on the inside bend. Its timbers are visible from the road;
    # the dim rock slot beyond reads as a side passage.
    # A forest of speleothems frames the hall and the lower gallery:
    # stalactites descend from the vault, stalagmites rise from the floor and
    # a few full-height columns link the two.
    for t in (7.66, 7.96, 8.28, 8.60, 8.94, 9.28, 9.62, 9.96, 10.30, 10.64,
              10.98, 11.32, 11.66, 12.02, 12.46, 12.92, 13.38, 13.84, 14.30,
              14.76, 15.06):
        r = row(t)
        hall = t < 12.4
        side = -1 if t < 12 else 1
        reach = cavern_extent(t, side)
        if reach < 1.5:
            continue
        span = 3 + reach*.55
        for s in (-1, 1):
            # Big outer stalactites hang from the vault rim; the anchor sits a
            # little inside the rock so their tops never float free.
            lat = s*(r.width*.92 + 1.8 + span*.10)
            anchor = vault_ceiling(r, lat) + .45
            length = (5.1 + reach*.09 if hall else 1.45 + reach*.04) + RNG.uniform(-.5,.9)
            speleothem(g, r.at(lat, anchor), length, .72+reach*.016, m,
                       up=False, seed=round(t*100)+s)
            if hall:
                # A second row hangs over the shoulder, directly above the
                # racing line, so it is unmistakable from the cockpit.
                lat = s*(r.width*.55 + .8)
                anchor = vault_ceiling(r, lat) + .45
                speleothem(g, r.at(lat, anchor),
                           4.9 + reach*.08 + RNG.uniform(-.4,.7),
                           .55+reach*.010, m, up=False,
                           seed=round(t*100)+s*5+2)
            # Stalagmites climb out of the trench and rise past the shoulder.
            floor = -(2.35 + reach*.27) - .5
            lat2 = s*(r.width + .9)
            grow = (2.4 + reach*.30 if hall else 1.0 + reach*.34) + RNG.uniform(-.4,.9)
            speleothem(g, r.at(lat2, floor), grow, .6+reach*.014, m,
                       up=True, seed=round(t*100)+s*13+7)
    # Chunky columns in the north cavern, visible across the lava trenches.
    for t, off in ((8.08,9.5),(8.52,12.0),(9.00,10.5),(9.34,8.0)):
        r = row(t)
        floor = -(2.35 + cavern_extent(t,-1)*.27) - .5
        top = vault_ceiling(r, -off) + .45
        speleothem(g, r.at(-off, floor), (top-floor)*.56, 1.25, m,
                   up=True, seed=round(t*100)+31)
        speleothem(g, r.at(-off, top), (top-floor)*.48, 1.10, m,
                   up=False, seed=round(t*100)+47)
    mine=BRANCHES[2]
    for t in (12.72,13.19,13.65,14.10,14.43):
        r=mine.row(t)
        for side in (-1,1):
            y=side*(r.width+.68)
            if main_grade.at(r.at(y))[0] < 2.0:
                continue
            local_box(g,r,0,y,2.15,(.64,.57,4.6),m["wood"])
            local_box(g,r,0,y,4.31,(.81,.81,.3),m["brass"])
            if t != 13.65 and main_grade.at(r.at(side*(r.width+1.6)))[0] > 2.4:
                local_box(g,r,0,side*(r.width+1.6),.45,(2.2,.90,.88),m["basalt"])
        local_box(g,r,0,0,4.73,(.81,2*r.width+2.07,.77),m["beam"])
        point_light(f"Service tunnel {t:.2f}",r.at(0,3.72),(1,.66,.31),1040,15)
    g.build("Hoist cavern, dwarf reliefs and miners' service gallery")

def animate(obj, positions, frames, rotation=None):
    for i, (p, frame) in enumerate(zip(positions, frames)):
        obj.location = p
        obj.keyframe_insert(data_path="location", frame=frame)
        if rotation is not None:
            obj.rotation_euler = (rotation[i], 0, 0)
            obj.keyframe_insert(data_path="rotation_euler", frame=frame)
    action = obj.animation_data.action
    for fcurve in action.layers[0].strips[0].channelbag(obj.animation_data.action_slot).fcurves:
        for key in fcurve.keyframe_points:
            key.interpolation = "LINEAR"
        fcurve.modifiers.new("CYCLES")


def hazards_and_items(m):
    for i, t in enumerate((9.12,9.47)):
        r = row(t)
        g = Geometry()
        g.box((0,0,.84),(2.25,3.30,1.32),m["beam"],r.yaw)
        g.box((0,0,1.38),(2.48,3.53,.34),m["wood"],r.yaw)
        g.box((0,0,1.58),(1.7,2.7,.26),m["bullion"],r.yaw)
        for a in (-.94,.94):
            for b in (-.92,.92):
                g.cylinder(a*r.forward+b*r.left+UP*.42,.43,.22,m["brass"],10,r.forward)
        obj = g.build(f"Rail crossing cart {i+1}", "OBJECT")
        obj["interaction"], obj["shape"] = "explode", "box"
        side = (-1)**i
        # Leave a clear central approach between passes. The carts cross at
        # different phases and wait visibly on the off-road rail platforms.
        positions = [r.at(side * d, .02) for d in (12.5,12.5,-12.5,-12.5,12.5,12.5)]
        animate(obj, positions, (1, 40+i*31, 109+i*31, 183+i*24, 252+i*24, 340))

    for i, (t, side) in enumerate(((10.79,-1),(11.45,1),(11.88,-1),(11.57,1))):
        r = row(t)
        g = Geometry()
        g.cylinder((0,0,.12),.78,.32,m["brass"],12,UP,m["bullion"])
        g.cylinder((0,0,.30),.50,.06,m["bullion"],8,UP,m["brass"])
        obj = g.build(f"Falling gold coin {i+1}", "OBJECT")
        obj["interaction"], obj["shape"] = "flatten", "box"
        edge = r.width-1.65
        delay = i * 29
        frames = (1, 48+delay, 64+delay, 78+delay, 91+delay, 104+delay,
                  115+delay, 136+delay, 149+delay, 270)
        # Return offstage below the floor, then beyond the chamber wall and
        # over the roof. Each attack contains a single visible falling pass.
        positions = [r.at(side*x, h) for x, h in (
            (edge, 26), (edge, 26), (edge, 12), (edge, 6), (edge, .22),
            (edge, -14), (r.width+18, -14), (r.width+18, 26), (edge, 26), (edge, 26),
        )]
        animate(obj, positions, frames, (0,0,.21,pi*.65,pi*1.7,2*pi,2*pi,2*pi,2*pi,2*pi))

    for t in (.56,1.64,2.64,3.55,4.36,5.62,6.94,7.68,8.47,9.82,10.61,11.65,12.62,13.71,14.85,18.53):
        r = row(t)
        for f in (-.67,-.22,.22,.67):
            obj = link(f"Item {t} {f}", kind="item")
            obj.location = r.at(r.width*f, .32)
    for t, f in ((1.6,.47),(3.5,-.52),(5.58,.63),(7.85,-.59),(11.68,-.42),(13.5,.52),(15.58,.53)):
        r = row(t)
        obj = link(f"Nitro {t}", kind="nitro-small")
        obj.location = r.at(r.width*f,.42)


def scene_settings():
    scene = bpy.context.scene
    for key, value in {
        "is_stk_track": "true", "name": "Erebor & Dale - The Front Gate Run",
        "code": CODE, "track_version": 7, "groups": "addons", "designer": "hna and Codex",
        "music": "celtic.music", "screenshot": "screenshot.jpg", "sky_type": "box",
        "camera_far": "950", "smooth_normals": "false", "default_num_laps": 3,
        "shadows": "true", "duringday": "day", "reverse": "false", "precalculate_tangents": "true",
        "start_karts_per_row": "3", "start_forwards_distance": "2.15", "start_sidewards_distance": "2.2",
        "start_upwards_distance": "0.2",
    }.items():
        scene[key] = value
    for i, side in enumerate(("north","top","bottom","east","west","south"), 1):
        scene[f"sky_texture{i}"] = f"generic_lightblue_skybox_{side}.png"
    data = bpy.data.lights.new(PREFIX + "Late afternoon", "SUN")
    data.energy = 2.6
    data.angle = radians(8)
    data.color = (1.0,.84,.65)
    sun = link("Late afternoon", data, "SUN")
    sun.location = (-230,-330,390)
    sun.rotation_euler = (-sun.location).to_track_quat("-Z", "Y").to_euler()
    sun["ambient"] = "104 110 123"
    sun["diffuse"] = "238 211 176"
    sun["specular"] = "232 212 173"

    world = bpy.data.worlds.new(PREFIX + "Blue mountain air")
    scene.world = world
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    gradient = nodes.new("ShaderNodeValToRGB")
    gradient.color_ramp.elements[0].position = .0
    gradient.color_ramp.elements[0].color = (.31,.56,.74,1)
    gradient.color_ramp.elements[1].position = .56
    gradient.color_ramp.elements[1].color = (.08,.25,.46,1)
    coordinates = nodes.new("ShaderNodeTexCoord")
    separate = nodes.new("ShaderNodeSeparateXYZ")
    links.new(coordinates.outputs["Normal"], separate.inputs[0])
    links.new(separate.outputs["Z"], gradient.inputs[0])
    links.new(gradient.outputs[0], nodes.get("Background").inputs["Color"])
    nodes.get("Background").inputs["Strength"].default_value = .63
    scene.render.fps = 25


def render_camera(name, position, target, lens):
    data = bpy.data.cameras.new(PREFIX + name)
    data.lens = lens
    data.clip_end = 1200
    camera = link(name, data, "IGNORE")
    camera.location = position
    camera.rotation_euler = (Vector(target) - camera.location).to_track_quat("-Z", "Y").to_euler()
    return camera


def tools_module(name):
    """Import a shared helper from the repository's tools/ directory."""
    import sys
    path = str(TOOLS)
    if path not in sys.path:
        sys.path.insert(0, path)
    return __import__(name)


def export_track(stage):
    addon_utils.enable("io_antarctica_scene", default_set=True)
    addon_utils.enable("io_scene_spm", default_set=True)
    bpy.context.preferences.addons["io_antarctica_scene"].preferences.stk_assets_path = str(ASSETS)
    scene = bpy.context.scene
    lights = [o for o in scene.objects if "game_light_energy" in o]
    energy = [o.data.energy for o in lights]
    for o in lights:
        o.data.energy = o["game_light_energy"]
    result = bpy.ops.screen.stk_track_export(filepath=str(stage / CODE))
    for o, watts in zip(lights, energy):
        o.data.energy = watts
        o.data.shadow_soft_size = 1.1
    assert result == {"FINISHED"}, result
    required = ("track.xml","scene.xml","quads.xml","graph.xml","materials.xml",f"{CODE}_track.spm")
    for name in required:
        assert (stage / name).stat().st_size > 0, name

    ring = tools_module("stkexport").check_chain(str(stage / "scene.xml"),
                                                ahead=CHAIN_AHEAD)
    print(f"[checks] chain thickened: {len(ring)} groups, each gate arms the "
          f"next {CHAIN_AHEAD}")
    checkqa = tools_module("checkqa")
    if checkqa.main(["checkqa", str(stage)], verge=GATE_VERGE, offsets=8.0,
                    apex_top=8.0, shortcut_offsets=8.0,
                    excursions=(10.0, 16.0)) != 0:
        raise RuntimeError("checkqa: a sloppy line loses a lap - not exporting")


def main():
    RNG.seed(1447)
    scene = bpy.context.scene
    if scene.world and scene.world.name.startswith(PREFIX):
        scene.world = None
    for obj in list(bpy.data.objects):
        if obj.get("erebor_generated") or obj.name in ("Cube", "Camera", "Light") and bpy.data.filepath == "":
            bpy.data.objects.remove(obj, do_unlink=True)
    for collection in (bpy.data.meshes, bpy.data.curves, bpy.data.lights, bpy.data.cameras,
                       bpy.data.materials, bpy.data.worlds, bpy.data.actions):
        for block in list(collection):
            if block.name.startswith(PREFIX) and not block.users:
                collection.remove(block)
    for image in list(bpy.data.images):
        if image.name.startswith("erebor_") and not image.users:
            bpy.data.images.remove(image)

    line_rows, length = sample(4.0)
    road_rows, _ = sample(2.0)
    inside = sum((b.p-a.p).length for a,b in zip(road_rows,road_rows[1:]) if DOOR <= a.t < GATE)
    print(f"[route] {length:.1f} m, {inside:.1f} m underground ({inside/length:.0%}), {len(line_rows)} ladder rows")
    checks_and_driveline(line_rows)
    with tempfile.TemporaryDirectory(prefix="erebor-build-", dir=ROOT) as temporary:
        stage = Path(temporary)
        palette = materials(stage)
        clearance = RouteClearance(BRANCHES)
        entrance = EntranceCut()
        grade = MainRoadGrade(road_rows)
        branch_surfaces(palette, road_rows)
        road_and_chambers(road_rows, palette, clearance, entrance)
        terrain(road_rows, palette)
        mountain(palette, entrance)
        scree_tunnel(palette, grade)
        dale(road_rows, palette, clearance)
        town_detail(palette, clearance, road_rows)
        dale_landmarks(palette, grade)
        landscape_detail(palette, road_rows, clearance)
        mine_and_gold(palette, clearance)
        cavern_detail(palette, grade)
        forged_detail(palette, clearance)
        hazards_and_items(palette)
        scene_settings()
        scene = bpy.context.scene
        scene.frame_set(1)
        bpy.context.view_layer.update()
        print(f"[scene] {len(scene.objects)} objects, {sum(len(o.data.polygons) for o in scene.objects if o.type=='MESH')} faces")
        export_track(stage)

        # Render a real track preview from the same scene exported to the game.
        camera = render_camera("Valley preview", (-157,-222,89), (8,115,67), 26)
        gold = row(10.20)
        hall_camera = render_camera("Gold hall preview", gold.at(-2.8,3.7,-2), row(11.18).at(0,3.6), 29)
        market_camera = render_camera("Market preview", (76,-22,18),(140,1,8),25)
        forge = row(7.96)
        cavern_camera = render_camera("Hoist cavern preview",
                                      forge.at(1.6, 5.2, -1.5),
                                      row(8.64).at(-24, 2.0), 22)
        gallery = row(10.23)
        carvers_camera = render_camera("Carvers preview", gallery.at(gallery.width+1.95,4.7,-2.3),
                                       row(10.48).at(15.2,2.25), 24)
        scene.camera = camera
        scene.render.engine = "CYCLES"
        scene.cycles.samples = 12
        scene.cycles.use_denoising = True
        scene.render.threads_mode = "FIXED"
        scene.render.threads = 10
        scene.render.resolution_x = 960
        scene.render.resolution_y = 540
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "JPEG"
        scene.render.image_settings.quality = 92
        scene.render.filepath = str(stage / "screenshot.jpg")
        bpy.ops.render.render(write_still=True)
        for preview, filename in ((hall_camera,"gold_hall.jpg"), (market_camera,"dale_market.jpg"),
                                  (cavern_camera,"hoist_cavern.jpg"),(carvers_camera,"dwarf_carvers.jpg")):
            scene.camera = preview
            scene.render.filepath = str(ROOT / filename)
            bpy.ops.render.render(write_still=True)
        scene.camera = camera
        scene.render.filepath = "//export/screenshot.jpg"
        for material in palette.values():
            for node in material.node_tree.nodes:
                if node.type == "TEX_IMAGE":
                    node.image.filepath = "//export/" + Path(node.image.filepath).name

        destination = ROOT / "export"
        destination.mkdir(exist_ok=True)
        for stale in destination.glob("*.spm"):
            if stale.name.startswith(("Erebor - ", "Erebor | ")) and not (stage / stale.name).exists():
                stale.unlink()
        for file in stage.iterdir():
            if file.is_file():
                shutil.copy2(file, destination / file.name)
        bpy.context.preferences.filepaths.save_version = 0
        bpy.ops.wm.save_as_mainfile(filepath=str(ROOT / f"{CODE}.blend"), compress=True)


if __name__ == "__main__":
    main()
