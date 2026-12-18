"""mapart.py - build the track reference from the *marked campus map artwork*.

Why this exists
---------------
`tools/mapref.py` georeferences the hand-drawn route onto OpenStreetMap data.
That is great for real-world facts (names, heights) but it can never make the
track match the drawing: the printed map is stylised, and every similarity
transform leaves 30-60 m of local error, so OSM footprints land beside the
buildings the map shows and the route snaps onto the wrong service roads.

This module treats `ref/map_marked.png` itself as the authoritative geometry:

* the solid red stroke          -> main racing line (no snapping at all)
* the dashed red strokes        -> shortcuts
* the tan footprint artwork     -> extruded campus buildings
* the blue shapes               -> ponds (reset material)
* the grey/white artwork        -> one baked ground texture (roads, lots,
                                   paths, lawns) so the world reads as a campus

Everything is written in the same JSON schemas the existing `build_track.py`
already consumes, so the build script stays reference-driven.

Outputs (in tracks/<id>/ref/)
    route.json    points + alts, metres, +X east / +Y north
    buildings.json footprints with area/height/kind
    features.json water polygons + ground-texture extent + paved grid
    meta.json     scale, extent, counts
    overlay.png   QA: route, shortcuts, buildings, water, paving on the map
and tracks/<id>/textures/campus_ground.png
"""

import json
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import mapref as MR                                    # noqa: E402

TRACK = MR.TRACK
REF = MR.REF
TEX = os.path.join(TRACK, "textures")

MPP = 1.30               # metres per map pixel (decided on 2026-12-05)
PAD = 230.0              # ground slab beyond the circuit bbox
GROUND_TEX = 2048        # baked campus ground texture, square

# class ids
GRASS, LAWN, ROAD, LOT, BLDG, WATER, UNK = 0, 1, 2, 3, 4, 5, 9

CLS_COL = np.array([
    (104, 124, 70),      # GRASS   woodland / rough grass
    (126, 146, 86),      # LAWN    mown lawn
    (112, 112, 110),     # ROAD    asphalt
    (150, 150, 146),     # LOT     concrete / parking
    (172, 160, 134),     # BLDG    building roof footprint
    (70, 120, 150),      # WATER
    (126, 146, 86),      # UNK     (never appears after inpainting)
], np.uint8)


# --------------------------------------------------------------------- classify
def classify(path):
    """Map artwork colours to surface classes, then inpaint labels/icons/red."""
    a = np.asarray(Image.open(path).convert("RGB")).astype(np.int16)
    R, G, B = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    mx = a.max(2)
    mn = a.min(2)
    sat = mx - mn

    red = (R > 165) & (G < 110) & (B < 110) & (R - G > 70)
    blue = (B > R + 10) & (B > 140) & (B < 240) & (B - R < 90)
    # tan building artwork: warm, and green is not brighter than red
    # (that single test is what keeps the pale-green lawns out)
    tan = ((R - B > 25) & (R >= G - 2) & (B < 192) & (mx - mn > 24)
           & (R > 120) & (R < 236) & (G > 105))
    greyish = (sat <= 18) & (mx >= 172)
    white = (sat <= 12) & (mx >= 236)

    ids = np.full(a.shape[:2], UNK, np.uint8)
    # base greens: pale cream-green = lawn, olive = rough grass
    pale = (G >= R) & (mx > 200)
    ids[pale] = LAWN
    ids[(G > B + 6) & (R <= G + 4) & (mx <= 200)] = GRASS
    ids[(G > B + 6) & (R <= G + 6) & (mx > 200)] = LAWN
    ids[greyish & ~white] = LOT
    ids[white] = ROAD
    ids[tan & ~red] = BLDG
    ids[blue & ~red] = WATER
    ids[red] = UNK
    return ids


def _paint(ids, x0, y0, x1, y1, cls):
    ids[max(0, int(y0)):int(y1), max(0, int(x0)):int(x1)] = cls


def _mask_decor(ids, log=print):
    """Erase the printed map furniture (frame, title, legend, compass, scale).

    Those areas are not campus: left in, they would be baked into the ground
    texture as a tan border, a white legend box and a floating 'UMBC' logo.
    """
    H, W = ids.shape
    before = ids.copy()
    _paint(ids, 0, 0, W, 40, UNK)           # top frame
    _paint(ids, 0, 1188, W, H, UNK)         # bottom strip + scale bar
    _paint(ids, 0, 0, 32, H, UNK)           # left frame
    _paint(ids, 1186, 0, W, H, UNK)         # right frame
    _paint(ids, 875, 38, W, 120, UNK)       # title block
    _paint(ids, 88, 762, 342, 1185, UNK)    # legend inset
    _paint(ids, 1060, 928, 1142, 1048, UNK)  # compass rose
    decor = (ids == UNK) & (before != UNK)
    log("[cls] erased printed frame / title / legend / compass")
    return ids, decor


def _drop_icons(ids, log=print):
    """Small blue blobs are facility icons (P, bike, bus), not ponds."""
    lab, n, areas, bboxes = label(ids == WATER)
    n_kill = 0
    for i in range(1, n + 1):
        if areas[i] < 200:
            ids[lab == i] = UNK
            n_kill += 1
    log("[cls] dropped %d facility icons" % n_kill)
    return ids


def _despeckle(ids, max_side=13, max_area=110, log=print):
    """Drop map lettering that the colour rules read as lawn.

    Labels are drawn in olive green, so without this they survive as green
    text printed on the parking decks and roofs of the ground texture.
    """
    n_kill = 0
    # buildings are compact: only icon-sized tan blobs go, not small sheds
    limits = {LAWN: (max_side, max_area), GRASS: (max_side, max_area),
              LOT: (max_side, max_area), ROAD: (max_side, max_area),
              BLDG: (9, 42)}
    for cls, (side, area) in limits.items():
        lab, n, areas, bboxes = label(ids == cls)
        for i in range(1, n + 1):
            if areas[i] > area:
                continue
            bx0, by0, bx1, by1 = bboxes[i]
            if bx1 - bx0 > side or by1 - by0 > side:
                continue
            ids[lab == i] = UNK
            n_kill += 1
    log("[cls] despeckled %d label blobs" % n_kill)
    return ids


def _inpaint(ids, passes=26, allowed=None, region=None, log=print):
    """Grow known classes into UNK (map labels, icons, the red markup)."""
    classes = list(range(6)) if allowed is None else list(allowed)
    mask = (ids == UNK) if region is None else ((ids == UNK) & region)
    n0 = int(mask.sum())
    for p in range(passes):
        if not mask.any():
            break
        score = np.zeros((len(classes),) + ids.shape, np.int16)
        for k, c in enumerate(classes):
            m = (ids == c).astype(np.int16)
            s = m.copy()
            s[1:, :] += m[:-1, :]
            s[:-1, :] += m[1:, :]
            s[:, 1:] += m[:, :-1]
            s[:, :-1] += m[:, 1:]
            score[k] = s
        best = score.argmax(0)
        take = mask & (score.max(0) > 0)
        ids[take] = np.array(classes, np.uint8)[best[take]]
        mask = (ids == UNK) if region is None else ((ids == UNK) & region)
    log("[cls] inpainted %d px in <=%d passes, %d left"
        % (n0, passes, int(mask.sum())))
    return ids


# ------------------------------------------------------------------- components
def label(mask):
    """4-connected run-length labelling.  Returns (labels, n, areas, bboxes)."""
    H, W = mask.shape
    m = mask.astype(bool)
    labels = np.zeros((H, W), np.int32)
    parent = []

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    prev = []                       # (c0, c1, id) of the previous row
    for y in range(H):
        row = np.flatnonzero(m[y])
        runs = []
        if len(row):
            cuts = np.flatnonzero(np.diff(row) > 1)
            starts = np.concatenate([[0], cuts + 1])
            ends = np.concatenate([cuts, [len(row) - 1]])
            for s, e in zip(starts, ends):
                c0 = int(row[s])
                c1 = int(row[e]) + 1
                rid = len(parent)
                parent.append(rid)
                # merge with overlapping runs of the previous row
                for (pc0, pc1, pid) in prev:
                    if pc0 < c1 and c0 < pc1:
                        union(pid, rid)
                runs.append((c0, c1, rid))
                labels[y, c0:c1] = rid + 1
        prev = runs
    # flatten roots
    roots = {}
    out = np.zeros_like(labels)
    n = 0
    for rid in range(len(parent)):
        r = find(rid)
        if r not in roots:
            roots[r] = n + 1
            n += 1
        roots[rid] = roots[r]
    lut = np.zeros(len(parent) + 1, np.int32)
    for rid in range(len(parent)):
        lut[rid + 1] = roots[rid]
    out = lut[labels]
    areas = np.bincount(out.ravel(), minlength=n + 1)
    bboxes = [None] * (n + 1)
    ys, xs = np.nonzero(out)
    lab = out[ys, xs]
    for i in range(1, n + 1):
        sel = lab == i
        if not sel.any():
            bboxes[i] = (0, 0, 0, 0)
            continue
        bboxes[i] = (int(xs[sel].min()), int(ys[sel].min()),
                     int(xs[sel].max()) + 1, int(ys[sel].max()) + 1)
    return out, n, areas, bboxes


def _loops(comp):
    """Trace the outer boundary of a binary component (pixel-edge marching).

    Loops are returned in the input array's *corner* coordinates, where pixel
    (x, y) occupies [x, x+1] x [y, y+1] - i.e. a closed polygon around the
    footprint, pixel centres at half-integers.
    """
    ys, xs = np.nonzero(comp)
    if len(xs) == 0:
        return []
    x0, y0 = xs.min(), ys.min()
    sub = comp[y0:ys.max() + 1, x0:xs.max() + 1]
    h, w = sub.shape
    pad = np.zeros((h + 2, w + 2), bool)
    pad[1:-1, 1:-1] = sub
    edges = {}
    for (yy, xx) in zip(*np.nonzero(sub)):
        X, Y = xx + 1, yy + 1
        if not pad[Y - 1, X]:                       # north
            edges[(X, Y)] = (X + 1, Y)
        if not pad[Y, X + 1]:                       # east
            edges[(X + 1, Y)] = (X + 1, Y + 1)
        if not pad[Y + 1, X]:                       # south
            edges[(X + 1, Y + 1)] = (X, Y + 1)
        if not pad[Y, X - 1]:                       # west
            edges[(X, Y + 1)] = (X, Y)
    loops = []
    while edges:
        start = next(iter(edges))
        loop = [start]
        cur = edges.pop(start)
        guard = 0
        while cur != start and guard < 4 * len(edges) + 8:
            loop.append(cur)
            nxt = edges.pop(cur, None)
            if nxt is None:
                break
            cur = nxt
            guard += 1
        if len(loop) >= 4:
            loops.append(np.array(loop, float) - 1.0)
    loops.sort(key=len, reverse=True)
    return loops


# ---------------------------------------------------------------------- georef
class Ref:
    """Pixel -> metre, identity rotation, y flipped (north up)."""

    def __init__(self, cx, cy, mpp=MPP):
        self.cx, self.cy, self.s = cx, cy, mpp

    def px_to_m(self, pts):
        p = np.asarray(pts, float)
        return np.stack([(p[:, 0] - self.cx) * self.s,
                         (self.cy - p[:, 1]) * self.s], 1)

    def m_to_px(self, pts):
        p = np.asarray(pts, float)
        return np.stack([p[:, 0] / self.s + self.cx,
                         self.cy - p[:, 1] / self.s], 1)

    def as_dict(self):
        return {"m_per_px": self.s, "angle_deg": 0.0, "shift_m": [0.0, 0.0],
                "route_centroid_px": [self.cx, self.cy], "mode": "artwork"}


# ----------------------------------------------------------------------- route
def extract_route(path):
    comp, dashes = MR.extract_red(path)
    walk = MR.order_stroke(comp["pts"])
    closed = walk if np.linalg.norm(walk[0] - walk[-1]) > 12 else walk[:-1]
    closed = np.vstack([closed, closed[:1]])
    sim = MR.douglas_peucker(closed, MR.DP_EPS_PX, closed=True)
    smooth = MR.chaikin(sim, closed=True, iters=MR.SMOOTH_ITERS)
    return smooth[:-1], dashes


def build_route(route_px, dashes, ref, log=print):
    route_m, _ = MR.resample(ref.px_to_m(route_px), MR.RESAMPLE_M, closed=True)
    # keep the drawn line: only take out residual hand-shake
    route_m = MR.smooth_polyline(route_m, passes=3, closed=True)
    # a 13 m wide ribbon cannot physically turn inside ~13 m
    route_m = MR.limit_curvature(route_m, min_radius=13.0, log=log)
    mr = MR._min_radius(route_m) if hasattr(MR, "_min_radius") else None
    lap = MR.polyline_length(route_m, closed=True)
    n = len(route_m)
    seg = np.linalg.norm(np.diff(np.vstack([route_m, route_m[:1]]), axis=0), axis=1)
    arc = np.concatenate([[0.0], np.cumsum(seg)])[:-1]
    log("[route] %d rows, %.0f m, bbox %.0f x %.0f m"
        % (n, lap, np.ptp(route_m[:, 0]), np.ptp(route_m[:, 1])))

    def project(p):
        return int(np.argmin(np.hypot(route_m[:, 0] - p[0], route_m[:, 1] - p[1])))

    chains = MR.chain_dashes(dashes)
    log("[alt] %d dash chains %s" % (len(chains), [len(c) for c in chains]))
    alts = []
    for k, ch in enumerate(chains):
        pts = ref.px_to_m(np.array(ch, float))
        pts, _ = MR.resample(MR.chaikin(pts, closed=False, iters=2), 3.0,
                             closed=False)
        ia, ib = project(pts[0]), project(pts[-1])
        dab = (arc[ib] - arc[ia]) % lap
        if dab > lap - dab:
            ia, ib = ib, ia
            pts = pts[::-1]
        alts.append({"id": "alt%d" % (k + 1), "i_branch": ia, "i_rejoin": ib,
                     "branch_s": float(arc[ia]), "rejoin_s": float(arc[ib]),
                     "run": pts})
        log("[alt] %s: branch idx %d (s=%.0f) -> rejoin %d (s=%.0f)"
            % (alts[-1]["id"], ia, arc[ia], ib, arc[ib]))

    i0, s0, _s, total = MR.choose_start(route_m, [(a["branch_s"], a["rejoin_s"])
                                                  for a in alts])
    route_m = MR.rolling(route_m, i0)
    log("[start] idx %d (s=%.0f), loop %.0f m" % (i0, s0, total))
    for a in alts:
        jb = (a.pop("i_branch") - i0) % n
        jr = (a.pop("i_rejoin") - i0) % n
        a["branch_s"] = float((a["branch_s"] - s0) % lap)
        a["rejoin_s"] = float((a["rejoin_s"] - s0) % lap)
        pts = np.vstack([route_m[jb], a.pop("run"), route_m[jr]])
        pts, _ = MR.resample(MR.chaikin(pts, closed=False, iters=1),
                             MR.RESAMPLE_M, closed=False)
        a["length_m"] = round(MR.polyline_length(pts), 1)
        a["points"] = [[round(float(x), 2), round(float(y), 2)] for x, y in pts]
        log("[alt] %s: %.0f m, %.0f -> %.0f m"
            % (a["id"], a["length_m"], a["branch_s"], a["rejoin_s"]))
    return route_m, alts


# -------------------------------------------------------------------- buildings
def build_buildings(ids, ref, log=print):
    mask = ids == BLDG
    lab, n, areas, bboxes = label(mask)
    out = []
    for i in range(1, n + 1):
        if areas[i] < 26:                       # < ~44 m^2 of artwork
            continue
        bx0, by0, bx1, by1 = bboxes[i]
        sub = lab[by0:by1, bx0:bx1] == i
        # fill small holes (map labels are drawn on top of footprints)
        for _ in range(2):
            sub = sub | (np.roll(sub, 1, 0) & np.roll(sub, -1, 0))
        loops = _loops(sub)
        if not loops:
            continue
        loop = loops[0]
        loop = MR.douglas_peucker(loop, 1.15, closed=True)
        if len(loop) < 4:
            continue
        # pixel corner coords -> pixel centres -> metres
        pl = np.asarray(loop, float) + [bx0, by0]
        pl = ref.px_to_m(pl)
        poly = [[round(float(x), 2), round(float(y), 2)] for x, y in pl]
        area = abs(MR.poly_area(pl))
        if area < 45.0 or area > 22000.0:
            continue
        h = min(26.0, max(5.0, 1.45 * math.sqrt(area)))
        kind = "hero" if area >= 1400 else ("residence" if area >= 380 else "general")
        out.append({"poly": poly, "area": round(area, 1),
                    "h": round(h, 1), "kind": kind})
    out.sort(key=lambda b: -b["area"])
    log("[bldg] %d footprints (>=45 m2) from artwork" % len(out))
    return out


# ---------------------------------------------------------------------- water
def build_water(ids, ref, log=print):
    mask = ids == WATER
    lab, n, areas, bboxes = label(mask)
    out = []
    for i in range(1, n + 1):
        if areas[i] < 220:                      # drop P/bike icons and drips
            continue
        bx0, by0, bx1, by1 = bboxes[i]
        sub = lab[by0:by1, bx0:bx1] == i
        loops = _loops(sub)
        if not loops:
            continue
        loop = MR.douglas_peucker(loops[0], 1.5, closed=True)
        if len(loop) < 4:
            continue
        pl = ref.px_to_m(np.asarray(loop, float) + [bx0, by0])
        if abs(MR.poly_area(pl)) < 700.0:
            continue
        out.append({"kind": "water", "name": None, "sport": None,
                    "poly": [[round(float(x), 2), round(float(y), 2)]
                             for x, y in pl]})
    log("[water] %d ponds" % len(out))
    return out


# ---------------------------------------------------------------------- ground
def ground_texture(ids, ref, bounds, path):
    """Bake the classified artwork into one ground texture, world-aligned."""
    x0, x1, y0, y1 = bounds
    w = int(round((x1 - x0) / MPP))
    h = int(round((y1 - y0) / MPP))
    # pixel window on the map
    p0 = ref.m_to_px(np.array([[x0, y0]]))[0]
    p1 = ref.m_to_px(np.array([[x1, y1]]))[0]
    px0, px1 = int(max(0, p0[0])), int(min(ids.shape[1], p1[0]))
    py0, py1 = int(max(0, p1[1])), int(min(ids.shape[0], p0[1]))
    crop = ids[py0:py1, px0:px1].copy()
    crop[crop == UNK] = GRASS
    img = CLS_COL[crop]
    # resample to the output grid (nearest is fine at ~0.6 m/px)
    n = GROUND_TEX
    ys = (np.arange(n) * (crop.shape[0] / n)).astype(int).clip(0, crop.shape[0] - 1)
    xs = (np.arange(n) * (crop.shape[1] / n)).astype(int).clip(0, crop.shape[1] - 1)
    img = img[ys][:, xs]
    cls = crop[ys][:, xs]
    # per-pixel grain so large lawns are not flat colour: fine speckle plus a
    # low-frequency blotch, stronger on grass than on tarmac
    n = GROUND_TEX
    yy, xx = np.mgrid[0:n, 0:n]
    fine = (np.sin(xx * 12.9898 + yy * 78.233) * 43758.5453) % 1.0 - 0.5
    blotch = (np.sin(xx * 0.31 + 1.3) * np.sin(yy * 0.29) +
              0.5 * np.sin((xx + yy) * 0.17))
    soft = (cls == GRASS) | (cls == LAWN)
    amp = np.where(soft, 15.0, 7.0)
    noise = fine * amp + blotch * amp * 0.35
    img = np.clip(img.astype(np.float32) + noise[:, :, None], 0, 255).astype(np.uint8)
    Image.fromarray(img).save(path)
    print("[tex] %s %dx%d, world %.0f..%.0f x %.0f..%.0f"
          % (os.path.basename(path), n, n, x0, x1, y0, y1))


def paved_grid(ids, ref, bounds, cell=6.0):
    x0, x1, y0, y1 = bounds
    paved = (ids == ROAD) | (ids == LOT)
    nx = int((x1 - x0) / cell) + 1
    ny = int((y1 - y0) / cell) + 1
    pts = []
    for iy in range(ny):
        for ix in range(nx):
            x = x0 + (ix + 0.5) * cell
            y = y0 + (iy + 0.5) * cell
            p = ref.m_to_px(np.array([[x, y]]))[0]
            cx, cy = int(p[0]), int(p[1])
            if 0 <= cy < paved.shape[0] and 0 <= cx < paved.shape[1]:
                if paved[cy, cx]:
                    pts.append([round(x, 1), round(y, 1)])
    print("[paved] %d cells of %d" % (len(pts), nx * ny))
    return {"cell": cell, "pts": pts}


# ------------------------------------------------------------------------ main
def main():
    os.makedirs(REF, exist_ok=True)
    os.makedirs(TEX, exist_ok=True)
    log = print
    map_png = os.path.join(REF, "map_marked.png")

    ids = classify(map_png)
    ids, decor = _mask_decor(ids, log=log)
    # the printed furniture is outside the campus: let only greens grow back
    ids = _inpaint(ids, passes=90, allowed=[GRASS, LAWN], region=decor, log=log)
    ids = _drop_icons(ids, log=log)
    ids = _despeckle(ids, log=log)
    ids = _inpaint(ids, passes=40, log=log)
    route_px, dashes = extract_route(map_png)

    # world origin = route bbox centre, so coordinates stay small and readable
    rr = route_px
    cx = float((rr[:, 0].min() + rr[:, 0].max()) * 0.5)
    cy = float((rr[:, 1].min() + rr[:, 1].max()) * 0.5)
    ref = Ref(cx, cy)

    route_m, alts = build_route(route_px, dashes, ref, log=log)
    buildings = build_buildings(ids, ref, log=log)
    water = build_water(ids, ref, log=log)

    xs = np.concatenate([route_m[:, 0], *[
        np.array([[p[0] for p in b["poly"]], [p[1] for p in b["poly"]]]).T[:, 0]
        for b in buildings]]) if buildings else route_m[:, 0]
    x0 = route_m[:, 0].min() - PAD
    x1 = route_m[:, 0].max() + PAD
    y0 = route_m[:, 1].min() - PAD
    y1 = route_m[:, 1].max() + PAD
    bounds = (float(x0), float(x1), float(y0), float(y1))
    ground_texture(ids, ref, bounds, os.path.join(TEX, "campus_ground.png"))
    paved = paved_grid(ids, ref, bounds)

    lap = MR.polyline_length(route_m, closed=True)
    json.dump({"points": [[round(float(x), 2), round(float(y), 2)]
                          for x, y in route_m],
               "closed": True, "length_m": round(lap, 1),
               "resample_m": MR.RESAMPLE_M, "start_s": 0.0, "alts": alts},
              open(os.path.join(REF, "route.json"), "w"), indent=1)
    json.dump(buildings, open(os.path.join(REF, "buildings.json"), "w"), indent=1)
    json.dump({"features": water, "road_decals": [],
               "ground": {"tex": "campus_ground.png",
                          "x0": round(bounds[0], 1), "x1": round(bounds[1], 1),
                          "y0": round(bounds[2], 1), "y1": round(bounds[3], 1)},
               "paved": paved},
              open(os.path.join(REF, "features.json"), "w"), indent=1)

    # ---- QA overlay ------------------------------------------------------
    im = Image.open(map_png).convert("RGB")
    dr = ImageDraw.Draw(im)
    for b in buildings:
        q = ref.m_to_px(np.array(b["poly"]))
        dr.polygon([tuple(p) for p in q], outline=(0, 90, 255))
    for f in water:
        q = ref.m_to_px(np.array(f["poly"]))
        dr.polygon([tuple(p) for p in q], fill=(0, 220, 255))
    for a in alts:
        q = ref.m_to_px(np.array(a["points"]))
        dr.line([tuple(p) for p in q], fill=(200, 0, 200), width=5)
    rp = ref.m_to_px(route_m)
    dr.line([tuple(p) for p in rp] + [tuple(rp[0])], fill=(0, 160, 0), width=4)
    dr.ellipse([rp[0][0] - 9, rp[0][1] - 9, rp[0][0] + 9, rp[0][1] + 9],
               outline=(255, 140, 0), width=4)
    im.save(os.path.join(REF, "overlay.png"))

    meta = ref.as_dict()
    meta.update({"lap_m": round(lap, 1),
                 "bbox_m": [round(float(np.ptp(route_m[:, 0])), 1),
                            round(float(np.ptp(route_m[:, 1])), 1)],
                 "start_s": 0.0, "alts": len(alts),
                 "buildings": len(buildings), "water": len(water),
                 "ground_tex": "campus_ground.png",
                 "src_px": list(Image.open(map_png).size)})
    json.dump(meta, open(os.path.join(REF, "meta.json"), "w"), indent=1)
    print("[out] ref/{route,buildings,features,meta}.json overlay.png, "
          "textures/campus_ground.png")


if __name__ == "__main__":
    main()
