#!/usr/bin/env python3
"""mapref.py -- turn the marked-up UMBC campus map into track geometry.

Inputs (all under tracks/<track>/ref/):
  map_marked.png          raster of the campus map with the race route drawn
                          in pure red (the user's markup)
  osm_buildings_raw.json  Overpass "out geom" of buildings
  osm_roads_raw.json      Overpass "out geom" of highways
  osm_features_raw.json   Overpass "out geom" of parking / water / pitches / green

Outputs (same dir):
  route.json      main loop + shortcut polylines, metres, Blender frame
                  (+X east, +Y north), resampled at 4 m, start line chosen
  buildings.json  footprints with names, heights, kinds
  features.json   parking / water / pitch / green polygons, campus road decals
  meta.json       georeference + QA numbers

Georeferencing works by fitting the red loop onto the real road network (the
loop follows Hilltop Circle).  A similarity transform (scale, angle, shift) is
found by robust ICP; the fit residual is the accuracy gate -- a good fit means
every metre of the digitised route lies on a real road.

Run:  python3 tools/mapref.py [--refit]
"""

import json
import math
import os
import sys
from collections import deque

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TRACK = os.path.join(ROOT, "tracks", "umbc_campus")
REF = os.path.join(TRACK, "ref")

LAT0, LON0 = 39.2554, -76.7113          # campus origin (near the Commons)
M_PER_DEG = 111320.0
RESAMPLE_M = 4.0                        # driveline spacing
DP_EPS_PX = 2.5                         # polyline simplification before smoothing
SMOOTH_ITERS = 2                        # Chaikin corner cutting passes


# ---------------------------------------------------------------- geo helpers
def to_local(lat, lon):
    return ((lon - LON0) * M_PER_DEG * math.cos(math.radians(LAT0)),
            (lat - LAT0) * M_PER_DEG)


def poly_area(pts):
    x = pts[:, 0]
    y = pts[:, 1]
    return 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))


def polyline_length(pts, closed=False):
    if len(pts) < 2:
        return 0.0
    p = np.vstack([pts, pts[:1]]) if closed else pts
    return float(np.linalg.norm(np.diff(p, axis=0), axis=1).sum())


def resample(pts, ds, closed):
    """Resample a polyline at fixed spacing; returns (n,2)."""
    p = np.vstack([pts, pts[:1]]) if closed else np.asarray(pts, float)
    seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
    s = np.concatenate([[0.0], np.cumsum(seg)])
    total = s[-1]
    n = max(2, int(round(total / ds)) + (0 if closed else 1))
    if closed:
        n = max(3, int(round(total / ds)))
    t = np.linspace(0, total if not closed else total, n, endpoint=not closed)
    t = np.clip(t, 0, total)
    x = np.interp(t, s, p[:, 0])
    y = np.interp(t, s, p[:, 1])
    return np.stack([x, y], 1), total


def douglas_peucker(pts, eps, closed=False):
    p = np.vstack([pts, pts[:1]]) if closed else np.asarray(pts, float)

    def rec(a, b):
        if b - a < 2:
            return [a, b]
        seg = p[b] - p[a]
        L = np.linalg.norm(seg)
        sub = p[a:b + 1]
        if L < 1e-9:
            d = np.linalg.norm(sub - p[a], axis=1)
        else:
            d = np.abs(seg[0] * (sub[:, 1] - p[a][1]) - seg[1] * (sub[:, 0] - p[a][0])) / L
        i = int(np.argmax(d))
        if d[i] > eps:
            left = rec(a, a + i)
            right = rec(a + i, b)
            return left[:-1] + right
        return [a, b]

    idx = rec(0, len(p) - 1)
    out = p[idx]
    if closed:
        out = out[:-1]
    return out


def chaikin(pts, closed, iters=2):
    p = np.asarray(pts, float)
    for _ in range(iters):
        n = len(p)
        if closed:
            e = np.vstack([p, p[:1]])
            q = np.empty((2 * n, 2))
            q[0::2] = 0.75 * e[:-1] + 0.25 * e[1:]
            q[1::2] = 0.25 * e[:-1] + 0.75 * e[1:]
            p = q
        else:
            q = [p[0]]
            for i in range(n - 1):
                q.append(0.75 * p[i] + 0.25 * p[i + 1])
                q.append(0.25 * p[i] + 0.75 * p[i + 1])
            q.append(p[-1])
            p = np.array(q)
    return p


# ------------------------------------------------------------ red extraction
def extract_red(path):
    a = np.asarray(Image.open(path).convert("RGB")).astype(np.int16)
    R, G, B = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    mask = (R > 150) & (G < 80) & (B < 80)
    H, W = mask.shape

    def holes(comp_pts):
        """True if the stroke encloses background (closed rectangle/loop)."""
        x0, y0 = comp_pts.min(0) - 2
        x1, y1 = comp_pts.max(0) + 2
        x0, y0 = max(0, int(x0)), max(0, int(y0))
        x1, y1 = min(W - 1, int(x1)), min(H - 1, int(y1))
        sub = np.zeros((y1 - y0 + 1, x1 - x0 + 1), bool)
        pts = comp_pts - np.array([x0, y0])
        sub[pts[:, 1], pts[:, 0]] = True
        out = np.zeros_like(sub)
        dq = deque()
        for x in range(sub.shape[1]):
            for y in (0, sub.shape[0] - 1):
                if not sub[y, x] and not out[y, x]:
                    out[y, x] = True
                    dq.append((y, x))
        for y in range(sub.shape[0]):
            for x in (0, sub.shape[1] - 1):
                if not sub[y, x] and not out[y, x]:
                    out[y, x] = True
                    dq.append((y, x))
        while dq:
            y, x = dq.popleft()
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                yy, xx = y + dy, x + dx
                if 0 <= yy < sub.shape[0] and 0 <= xx < sub.shape[1] \
                        and not sub[yy, xx] and not out[yy, xx]:
                    out[yy, xx] = True
                    dq.append((yy, xx))
        return int((~sub & ~out).sum()) > 60

    seen = np.zeros(mask.shape, bool)
    comps = []
    ys, xs = np.nonzero(mask)
    for y0, x0 in zip(ys, xs):
        if seen[y0, x0]:
            continue
        q = deque([(y0, x0)])
        seen[y0, x0] = True
        pts = []
        while q:
            y, x = q.popleft()
            pts.append((x, y))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < H and 0 <= xx < W and mask[yy, xx] and not seen[yy, xx]:
                        seen[yy, xx] = True
                        q.append((yy, xx))
        p = np.array(pts)
        bb = (p[:, 0].min(), p[:, 0].max(), p[:, 1].min(), p[:, 1].max())
        comps.append({"n": len(pts), "pts": p, "bb": bb})

    # the UMBC wordmark is pure red too -- drop it by region
    comps = [c for c in comps if not (c["bb"][0] > 870 and c["bb"][3] < 135)]
    for c in comps:
        c["closed"] = holes(c["pts"]) if c["n"] > 200 else False
        c["extent"] = max(c["bb"][1] - c["bb"][0], c["bb"][3] - c["bb"][2])
        # small closed outlines are pre-existing map annotations, not markup
        c["marker"] = c["closed"] and c["extent"] < 300
    comps.sort(key=lambda c: -c["n"])

    loop = next(c for c in comps if not c["marker"])
    dashes = [c for c in comps
              if c is not loop and not c["closed"] and not c["marker"]
              and 50 <= c["n"] <= 600
              and (c["bb"][1] - c["bb"][0]) < 90 and (c["bb"][3] - c["bb"][2]) < 90]
    return loop, dashes


def order_stroke(pts, step=5.0):
    """Greedy walk along a thick stroke -> ordered polyline."""
    P = pts.astype(np.float64)
    cell = 8.0
    grid = {}
    for i, (x, y) in enumerate(P):
        grid.setdefault((int(x // cell), int(y // cell)), []).append(i)
    used = np.zeros(len(P), bool)

    def near(px, py, rad):
        out = []
        r = int(math.ceil(rad / cell))
        cx, cy = int(px // cell), int(py // cell)
        for gx in range(cx - r, cx + r + 1):
            for gy in range(cy - r, cy + r + 1):
                for i in grid.get((gx, gy), ()):
                    if not used[i] and (P[i, 0] - px) ** 2 + (P[i, 1] - py) ** 2 <= rad * rad:
                        out.append(i)
        return out

    s = int(np.argmin(P[:, 0] + P[:, 1]))
    path = [P[s]]
    used[s] = True
    d = np.array([1.0, 1.0]) / math.sqrt(2)
    while True:
        p = path[-1]
        cand = near(p[0], p[1], step * 1.4)
        if not cand:
            break
        best, bsc = None, -2.0
        for i in cand:
            v = P[i] - p
            n = np.linalg.norm(v)
            if n < 1e-6:
                used[i] = True
                continue
            sc = float(np.dot(v / n, d))
            if sc > bsc:
                bsc, best = sc, i
        if best is None:
            break
        v = P[best] - p
        d = 0.6 * d + 0.4 * (v / np.linalg.norm(v))
        d /= np.linalg.norm(d)
        for i in near(P[best, 0], P[best, 1], step * 0.9):
            used[i] = True
        path.append(P[best])
    return np.array(path)


def chain_dashes(dashes, max_gap=70.0):
    """Group dash blobs into polylines by nearest-neighbour chaining."""
    cent = np.array([d["pts"].mean(0) for d in dashes])
    n = len(cent)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            if np.linalg.norm(cent[i] - cent[j]) <= max_gap:
                parent[find(i)] = find(j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    chains = []
    for idx in groups.values():
        if len(idx) < 3:
            continue
        pts = cent[idx]
        c = pts.mean(0)
        u = np.linalg.svd(pts - c, full_matrices=False)[2][0]
        t = (pts - c).dot(u)
        if pts[np.argmax(t), 0] < pts[np.argmin(t), 0]:
            t = -t
        order = np.argsort(t)
        chains.append(pts[order])
    chains.sort(key=len, reverse=True)
    return chains


# ------------------------------------------------------------ georeferencing
def building_fill_points(buildings_json, max_m=900.0, step=2.0):
    """Sample the interior of every building footprint on a lattice (metres)."""
    d = json.load(open(buildings_json))
    pts = []
    for w in d["elements"]:
        g = w.get("geometry") or []
        if len(g) < 3:
            continue
        poly = np.array([to_local(p["lat"], p["lon"]) for p in g])
        if np.abs(poly).max() > max_m:
            continue
        x0, y0 = poly.min(0)
        x1, y1 = poly.max(0)
        xs = np.arange(x0 + step * 0.5, x1, step)
        ys = np.arange(y0 + step * 0.5, y1, step)
        if len(xs) == 0 or len(ys) == 0:
            continue
        gx, gy = np.meshgrid(xs, ys)
        q = np.stack([gx.ravel(), gy.ravel()], 1)
        # ray casting point-in-polygon
        inside = np.zeros(len(q), bool)
        n = len(poly)
        for i in range(n):
            x1p, y1p = poly[i]
            x2p, y2p = poly[(i + 1) % n]
            if y1p == y2p:
                continue
            cond = ((q[:, 1] >= y1p) != (q[:, 1] >= y2p))
            xint = (x2p - x1p) * (q[:, 1] - y1p) / (y2p - y1p) + x1p
            inside ^= cond & (q[:, 0] < xint)
        pts.append(q[inside])
    return np.vstack(pts) if pts else np.zeros((0, 2))


def tan_mask(path):
    a = np.asarray(Image.open(path).convert("RGB")).astype(np.int16)
    R, G, B = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    m = ((np.abs(R - 177) < 15) & (np.abs(G - 161) < 15) & (np.abs(B - 127) < 18)) | \
        ((np.abs(R - 216) < 14) & (np.abs(G - 184) < 14) & (np.abs(B - 137) < 16))
    # close small gaps (building labels are drawn on top of the fill)
    for _ in range(2):
        m = (m | np.roll(m, 1, 0) | np.roll(m, -1, 0) | np.roll(m, 1, 1) | np.roll(m, -1, 1))
    return m


def fit_georef_buildings(marked_png, buildings_json, log=print):
    """Similarity transform map pixels -> metres, fitted on building footprints.

    The road network alone is degenerate (the loop can slide onto a different
    street and still fit).  Buildings are unique in size and position, so
    aligning the OSM footprints with the tan footprint artwork pins both scale
    and offset.  Rotation is constrained to the printed north arrow.
    """
    from numpy.fft import rfft2, irfft2
    mask = tan_mask(marked_png)
    H, W = mask.shape
    BIN = 3.0
    shape = (int(H / BIN) + 2, int(W / BIN) + 2)

    team = building_fill_points(buildings_json)
    log("[georef] %d building interior samples" % len(team))

    def raster(cols, rows):
        g = np.zeros(shape, np.float32)
        ix = np.clip((np.asarray(cols) / BIN).astype(int), 0, shape[1] - 1)
        iy = np.clip((np.asarray(rows) / BIN).astype(int), 0, shape[0] - 1)
        np.add.at(g, (iy, ix), 1.0)
        return g

    def blur(g, r=1):
        k = np.ones((2 * r + 1, 2 * r + 1), np.float32)
        k /= k.sum()
        return irfft2(rfft2(g) * rfft2(k, s=g.shape), s=g.shape)

    ys_, xs_ = np.nonzero(mask)
    M = blur(raster(xs_, ys_), 1)
    FM = rfft2(M)
    cx, cy = W / 2.0, H / 2.0

    best = None
    for deg in np.arange(-13.5, -8.4, 1.0):
        th = math.radians(deg)
        c, sn = math.cos(th), math.sin(th)
        for s in np.arange(1.10, 1.46, 0.02):
            # buildings projected at t=0, centred on the image
            xi = (c * team[:, 0] - sn * team[:, 1]) / s
            yi = (-sn * team[:, 0] - c * team[:, 1]) / s
            O = blur(raster(cx + xi, cy + yi), 1)
            corr = irfft2(FM * np.conj(rfft2(O)), s=shape)
            i = np.unravel_index(np.argmax(corr), corr.shape)
            score = float(corr[i]) / math.sqrt(max(float(O.sum()), 1.0))
            if best is None or score > best[0]:
                best = (score, s, deg, i, float(O.sum()))
    score, s, deg, (iy, ix), osum = best

    def wrap(v, n):
        return v - n if v > n // 2 else v

    d = np.array([wrap(ix, shape[1]), wrap(iy, shape[0])], float) * BIN
    th = math.radians(deg)
    c, sn = math.cos(th), math.sin(th)
    # px = c_img + R_eff*(m - t)/s   with R_eff = [[c,-sn],[-sn,-c]] (y flip folds in)
    Reff = np.array([[c, -sn], [-sn, -c]])
    t = -s * Reff.dot(d)
    log("[georef] buildings: scale %.3f m/px  angle %.1f deg  score %.4f  d=(%.0f,%.0f)px"
        % (s, deg, score, d[0], d[1]))
    return GeoRef(s, deg, t, np.array([cx, cy]), 0.0, 0.0)


def nearest_polyline_dist(pts, poly, cell=10.0):
    """Distance from each point to a polyline (px units), brute force on a grid."""
    grid = {}
    for i, (x, y) in enumerate(poly):
        grid.setdefault((int(x // cell), int(y // cell)), []).append(i)
    out = np.empty(len(pts))
    for k, (px, py) in enumerate(pts):
        cx, cy = int(px // cell), int(py // cell)
        best = 1e18
        for r in (1, 2, 3, 4):
            for gx in range(cx - r, cx + r + 1):
                for gy in range(cy - r, cy + r + 1):
                    for i in grid.get((gx, gy), ()):
                        dd = (poly[i][0] - px) ** 2 + (poly[i][1] - py) ** 2
                        if dd < best:
                            best = dd
            if best < 1e17:
                break
        out[k] = math.sqrt(best)
    return out


def smooth_polyline(pts, passes=8, closed=True, weight=0.5):
    """Low-pass filter: kill the pixel/road-sample jitter, keep the layout."""
    r = np.array(pts, float)
    for _ in range(passes):
        sm = (1.0 - weight) * r + 0.5 * weight * np.roll(r, 1, 0) \
            + 0.5 * weight * np.roll(r, -1, 0)
        if closed:
            r = sm
        else:
            sm[0], sm[-1] = r[0], r[-1]
            r = sm
    return r


def limit_curvature(route_m, min_radius=25.0, log=print):
    """Relax corners that are too tight for a road of finite width."""
    r = np.array(route_m, float)
    n = len(r)
    for it in range(200):
        back = 4
        a = np.roll(r, back, 0)
        b = r
        c = np.roll(r, -back, 0)
        ab = np.linalg.norm(b - a, axis=1)
        bc = np.linalg.norm(c - b, axis=1)
        ca = np.linalg.norm(a - c, axis=1)
        sp = 0.5 * (ab + bc + ca)
        area = np.sqrt(np.maximum(sp * (sp - ab) * (sp - bc) * (sp - ca), 1e-9))
        rad = ab * bc * ca / (4.0 * area)
        bad = rad < min_radius
        if not bad.any():
            break
        sm = 0.5 * r + 0.25 * np.roll(r, 1, 0) + 0.25 * np.roll(r, -1, 0)
        r[bad] = sm[bad]
        if it % 40 == 39:
            r, _ = resample(r, RESAMPLE_M, closed=True)
            n = len(r)
    r, _ = resample(r, RESAMPLE_M, closed=True)
    log("[curve] min radius relaxed to %.0f m after %d passes" % (min_radius, it + 1))
    return r


def road_distance_stats(pts, roads, clip=60.0):
    cell = 20.0
    grid = {}
    for i, (x, y) in enumerate(roads):
        grid.setdefault((int(x // cell), int(y // cell)), []).append(i)
    ds = []
    for q in pts:
        cx, cy = int(q[0] // cell), int(q[1] // cell)
        best = 1e18
        for r in (1, 2, 3):
            for gx in range(cx - r, cx + r + 1):
                for gy in range(cy - r, cy + r + 1):
                    for i in grid.get((gx, gy), ()):
                        dd = (roads[i][0] - q[0]) ** 2 + (roads[i][1] - q[1]) ** 2
                        if dd < best:
                            best = dd
            if best < 1e17:
                break
        ds.append(min(math.sqrt(best), clip))
    ds = np.array(ds)
    return {"mean": float(ds.mean()), "median": float(np.median(ds)),
            "p90": float(np.percentile(ds, 90))}



def snap_to_roads(route_m, roads, closed=True, iters=80, log=print,
                  max_disp=14.0):
    """Pull a digitised (hand-drawn) route onto the real road centre lines.

    The campus map is an illustration: buildings and even road bends are drawn
    by hand and are not uniform in scale.  OSM is the metric truth, so the red
    markup is treated as a topological guide -- which roads to use -- and the
    geometry is then relaxed onto the actual centre lines.
    """
    cell = 20.0
    grid = {}
    for i, (x, y) in enumerate(roads):
        grid.setdefault((int(x // cell), int(y // cell)), []).append(i)

    def near(q):
        cx, cy = int(q[0] // cell), int(q[1] // cell)
        best = (1e18, -1)
        for r in (1, 2, 3):
            for gx in range(cx - r, cx + r + 1):
                for gy in range(cy - r, cy + r + 1):
                    for i in grid.get((gx, gy), ()):
                        dd = (roads[i][0] - q[0]) ** 2 + (roads[i][1] - q[1]) ** 2
                        if dd < best[0]:
                            best = (dd, i)
            if best[1] >= 0:
                break
        return roads[best[1]] if best[1] >= 0 else q

    r = np.array(route_m, float)
    origin = r.copy()
    for it in range(iters):
        alpha = 0.35 * (1.0 - it / iters) + 0.05
        tgt = np.array([near(p) for p in r])
        v = tgt - r
        d = np.linalg.norm(v, axis=1, keepdims=True)
        v = np.where(d > 6.0, v * (6.0 / np.maximum(d, 1e-9)), v)
        r = r + alpha * v
        # never wander far from the hand-drawn line: it is the design intent
        off = r - origin
        d2 = np.linalg.norm(off, axis=1, keepdims=True)
        r = np.where(d2 > max_disp, origin + off * (max_disp / np.maximum(d2, 1e-9)), r)
        if closed:
            r = 0.72 * r + 0.14 * np.roll(r, 1, 0) + 0.14 * np.roll(r, -1, 0)
        else:
            sm = 0.72 * r + 0.14 * np.roll(r, 1, 0) + 0.14 * np.roll(r, -1, 0)
            sm[0], sm[-1] = r[0], r[-1]
            r = sm
    r, _ = resample(r, RESAMPLE_M, closed=closed)
    qa = road_distance_stats(r, roads)
    log("[snap] route now mean %.2f m / median %.2f m / p90 %.2f m from road centre lines"
        % (qa["mean"], qa["median"], qa["p90"]))
    return r


DRIVABLE = {
    "primary", "primary_link", "secondary", "secondary_link", "tertiary",
    "tertiary_link", "residential", "unclassified", "service", "living_street",
    "track", "road", "motorway", "motorway_link", "trunk", "trunk_link",
}


def road_samples(roads_json, limit=1000.0, ds=3.0, drivable_only=True):
    d = json.load(open(roads_json))
    out = []
    for w in d["elements"]:
        g = w.get("geometry") or []
        if len(g) < 2:
            continue
        if drivable_only and w["tags"].get("highway") not in DRIVABLE:
            continue
        pts = np.array([to_local(p["lat"], p["lon"]) for p in g])
        if np.abs(pts).max() > limit:
            continue
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            k = max(1, int(np.linalg.norm(b - a) / ds))
            for t in range(k):
                out.append(a + (b - a) * t / k)
    return np.array(out)


class GeoRef:
    def __init__(self, scale, angle_deg, shift, centroid, residual, median):
        self.s = scale
        self.deg = angle_deg
        self.t = np.asarray(shift, float)
        self.c = np.asarray(centroid, float)
        self.residual = residual
        self.median = median

    def px_to_m(self, pts):
        th = math.radians(self.deg)
        c, sn = math.cos(th), math.sin(th)
        X = (pts[:, 0] - self.c[0]) * self.s
        Y = (pts[:, 1] - self.c[1]) * self.s
        return np.stack([self.t[0] + c * X - sn * Y,
                         self.t[1] - (sn * X + c * Y)], 1)

    def m_to_px(self, pts):
        th = math.radians(self.deg)
        c, sn = math.cos(th), math.sin(th)
        X = pts[:, 0] - self.t[0]
        Y = -(pts[:, 1] - self.t[1])
        xi = c * X + sn * Y
        yi = -sn * X + c * Y
        return np.stack([xi / self.s + self.c[0], yi / self.s + self.c[1]], 1)

    def as_dict(self):
        return {"m_per_px": self.s, "angle_deg": self.deg,
                "shift_m": [float(v) for v in self.t],
                "route_centroid_px": [float(v) for v in self.c],
                "fit_mean_m": self.residual, "fit_median_m": self.median}


def fit_georef(route_px, roads, log=print, deg_range=(-13.5, -8.0),
               scale_range=(1.30, 1.30)):
    """Robust ICP of the red loop onto the real road network.

    The map artwork (buildings, labels) is stylised and not to scale, so the
    road network -- plus the printed north arrow -- is the only metric truth.
    The search is bounded so it cannot lock onto a mirrored or parallel street.
    """
    rc = route_px.mean(0)
    P = roads
    cell = 20.0
    grid = {}
    for i, (x, y) in enumerate(P):
        grid.setdefault((int(x // cell), int(y // cell)), []).append(i)

    def nearest(q):
        cx, cy = int(q[0] // cell), int(q[1] // cell)
        best = (1e18, -1)
        for r in (1, 2, 3):
            for gx in range(cx - r, cx + r + 1):
                for gy in range(cy - r, cy + r + 1):
                    for i in grid.get((gx, gy), ()):
                        dd = (P[i, 0] - q[0]) ** 2 + (P[i, 1] - q[1]) ** 2
                        if dd < best[0]:
                            best = (dd, i)
            if best[1] >= 0:
                break
        return math.sqrt(best[0]), best[1]

    def transform(s, deg, t):
        th = math.radians(deg)
        c, sn = math.cos(th), math.sin(th)
        X = (route_px[:, 0] - rc[0]) * s
        Y = (route_px[:, 1] - rc[1]) * s
        return np.stack([t[0] + c * X - sn * Y, t[1] - (sn * X + c * Y)], 1)

    def iterate(s, deg, t, iters):
        t = np.array(t, float)
        best = (1e18, None, None)
        for _ in range(iters):
            T = transform(s, deg, t)
            ds, vecs = [], []
            for q in T:
                dd, i = nearest(q)
                ds.append(dd)
                vecs.append(P[i] - q)
            ds = np.array(ds)
            t = t + np.median(np.array(vecs), axis=0)
            m = float(np.mean(np.minimum(ds, 50.0)))
            if m < best[0]:
                best = (m, t.copy(), float(np.median(ds)))
        return best

    dd, i = nearest(np.zeros(2))
    t0 = P[i]
    coarse = (1e18, None, None, None)
    # rotation is pinned to the printed north arrow (about 11-12 deg clockwise);
    # an unconstrained search finds mirror-image optima that ride other streets
    for deg in np.arange(deg_range[0], deg_range[1] + 1e-6, 0.5):
        for s in np.linspace(scale_range[0], scale_range[1],
                             max(1, int(round((scale_range[1] - scale_range[0]) / 0.01)) + 1)):
            m, t, med = iterate(s, deg, t0, 3)
            if m < coarse[0]:
                coarse = (m, s, deg, t)
    m, s, deg, t = coarse
    for d2 in np.arange(deg - 1.0, deg + 1.01, 0.25):
        for s2 in np.linspace(max(scale_range[0], s - 0.02),
                             min(scale_range[1], s + 0.02),
                             max(1, int(round((scale_range[1] - scale_range[0]) / 0.005)) + 1)):
            mm, tt, med = iterate(s2, d2, t, 10)
            if mm < coarse[0]:
                coarse = (mm, s2, d2, tt)
    m, s, deg, t = coarse
    m, t, med = iterate(s, deg, t, 25)
    log("[georef] scale %.4f m/px  angle %.1f deg  mean %.2f m  median %.2f m"
        % (s, deg, m, med))
    return GeoRef(s, deg, t, rc, m, med)


# ---------------------------------------------------------------- OSM export
LEVEL_H = 4.0            # metres per storey
NAMED_H = {              # storeys for hero buildings we care about
    "The Commons": 4, "Albin O. Kuhn Library and Gallery": 5,
    "Chesapeake Employers Insurance Arena": 4, "Retriever Activities Center": 3,
    "Performing Arts & Humanities": 4, "Fine Arts": 3, "Engineering": 4,
    "Information Technology/Engineering": 4, "Sherman Hall": 4,
    "Sondheim Hall": 4, "University Center": 3, "Administration": 3,
    "Mathematics & Psychology": 3, "Meyerhoff Hall": 3, "Physics": 4,
    "Public Policy": 2, "Interdisciplinary Life Sciences Building": 4,
    "True Grit's": 2, "Erickson Hall": 5, "Harbor Hall": 5,
    "Patapsco Hall": 5, "Chesapeake Hall": 5, "Susquehanna Hall": 5,
    "Potomac Hall": 5, "Walker Avenue Apartments I": 4,
    "Walker Avenue Apartments II": 4, "Walker Avenue Apartments III": 4,
    "Administration Drive Garage": 4, "Walker Avenue Garage": 4,
    "bwtech@UMBC": 3, "Technology Research Center": 3, "Central Plant": 2,
    "Alumni House": 2, "Campus Police": 2, "Lecture Hall One": 1,
}


def load_buildings(path, geo, max_m=900.0):
    d = json.load(open(path))
    out = []
    for w in d["elements"]:
        g = w.get("geometry") or []
        if len(g) < 3:
            continue
        pts = np.array([to_local(p["lat"], p["lon"]) for p in g])
        if np.abs(pts).max() > max_m:
            continue
        area = poly_area(pts)
        if area < 25.0:
            continue
        name = w["tags"].get("name") or None
        levels = w["tags"].get("building:levels")
        if levels:
            try:
                h = float(levels) * LEVEL_H
            except ValueError:
                h = 3 * LEVEL_H
        elif name in NAMED_H:
            h = NAMED_H[name] * LEVEL_H
        elif area > 3000:
            h = 3 * LEVEL_H
        elif area > 800:
            h = 2 * LEVEL_H
        else:
            h = 1.5 * LEVEL_H
        kind = "hero" if name in NAMED_H else (
            "residence" if w["tags"].get("building") in
            ("dormitory", "apartments", "residential") else "general")
        simp = douglas_peucker(pts, 0.35, closed=True)
        out.append({"name": name, "kind": kind, "h": round(h, 1),
                    "area": round(area, 1),
                    "poly": [[round(float(x), 2), round(float(y), 2)] for x, y in simp]})
    out.sort(key=lambda b: -b["area"])
    return out


def load_features(path, geo):
    d = json.load(open(path))
    feats = []
    for w in d["elements"]:
        g = w.get("geometry") or []
        if len(g) < 3:
            continue
        pts = np.array([to_local(p["lat"], p["lon"]) for p in g])
        if np.abs(pts).max() > 1000.0:
            continue
        tags = w["tags"]
        kind = ("parking" if tags.get("amenity") == "parking" else
                "water" if tags.get("natural") == "water" else
                "pitch" if tags.get("leisure") in ("pitch", "track", "playground") else
                "green" if tags.get("landuse") in ("grass", "forest", "meadow",
                                                   "recreation_ground", "village_green") else
                "park" if tags.get("leisure") in ("park", "garden") else None)
        if kind is None:
            continue
        simp = douglas_peucker(pts, 0.5, closed=True)
        if len(simp) < 3:
            continue
        feats.append({"kind": kind, "name": tags.get("name"),
                      "sport": tags.get("sport"),
                      "poly": [[round(float(x), 2), round(float(y), 2)] for x, y in simp]})
    return feats


ROAD_KINDS = {
    "primary": 14.0, "secondary": 12.0, "tertiary": 10.0, "residential": 9.0,
    "unclassified": 8.0, "service": 6.0, "living_street": 7.0,
    "footway": 2.5, "path": 2.5, "cycleway": 3.0, "pedestrian": 4.0,
    "steps": 2.5, "track": 3.0, "motorway_link": 7.0,
}


def load_road_decals(path, geo):
    d = json.load(open(path))
    out = []
    for w in d["elements"]:
        hw = w["tags"].get("highway")
        if hw not in ROAD_KINDS:
            continue
        g = w.get("geometry") or []
        if len(g) < 2:
            continue
        pts = np.array([to_local(p["lat"], p["lon"]) for p in g])
        if np.abs(pts).max() > 1000.0:
            continue
        simp = douglas_peucker(pts, 0.5, closed=False)
        out.append({"kind": hw, "width": ROAD_KINDS[hw],
                    "name": w["tags"].get("name"),
                    "pts": [[round(float(x), 2), round(float(y), 2)] for x, y in simp]})
    return out


# --------------------------------------------------------------------- start
def choose_start(loop_m, alt_spans):
    """Pick the start line: a straight, outside every shortcut span.

    alt_spans: list of (s_branch, s_rejoin) in metres along the loop.
    """
    n = len(loop_m)
    seg = np.linalg.norm(np.diff(np.vstack([loop_m, loop_m[:1]]), axis=0), axis=1)
    s = np.concatenate([[0.0], np.cumsum(seg)])[:-1]
    total = seg.sum()

    def blocked(sv):
        for a, b in alt_spans:
            if a <= b:
                if a - 150.0 <= sv <= b + 30.0:
                    return True
            else:                       # span wraps the origin
                if sv >= a - 150.0 or sv <= b + 30.0:
                    return True
        return False

    best = None
    for i in range(n):
        sv = s[i]
        if blocked(sv):
            continue
        # straightness over the next 140 m
        j = i
        acc = 0.0
        while acc < 140.0:
            j = (j + 1) % n
            acc += np.linalg.norm(loop_m[j] - loop_m[(j - 1) % n])
        d0 = loop_m[(i + 3) % n] - loop_m[i]
        d1 = loop_m[j] - loop_m[(j - 3) % n]
        d0 /= np.linalg.norm(d0) + 1e-9
        d1 /= np.linalg.norm(d1) + 1e-9
        score = float(np.dot(d0, d1))
        if best is None or score > best[0]:
            best = (score, i, sv)
    if best is None:
        raise SystemExit("no start-line window outside the shortcut spans")
    return best[1], best[2], s, total


def rolling(loop_m, i0):
    """Rotate a closed loop so index i0 becomes 0."""
    return np.vstack([loop_m[i0:], loop_m[:i0]])


# ---------------------------------------------------------------------- main
def main():
    os.makedirs(REF, exist_ok=True)
    log = print
    loop_comp, dashes = extract_red(os.path.join(REF, "map_marked.png"))
    log("[red] loop %d px, %d dash blobs" % (loop_comp["n"], len(dashes)))

    walk = order_stroke(loop_comp["pts"])
    closed_px = walk if np.linalg.norm(walk[0] - walk[-1]) > 12 else walk[:-1]
    closed_px = np.vstack([closed_px, closed_px[:1]])
    sim = douglas_peucker(closed_px, DP_EPS_PX, closed=True)
    smooth = chaikin(sim, closed=True, iters=SMOOTH_ITERS)
    mark_px = smooth
    log("[red] loop polyline: %d -> %d verts" % (len(closed_px), len(sim)))

    roads_fit = road_samples(os.path.join(REF, "osm_roads_raw.json"),
                             drivable_only=False)
    roads = road_samples(os.path.join(REF, "osm_roads_raw.json"))
    geo = fit_georef(sim, roads_fit, log=log)

    route_m, _ = resample(smooth, RESAMPLE_M, closed=True)
    route_m = geo.px_to_m(route_m)

    # QA before snapping: how far the hand-drawn line sits from real tarmac
    qa = road_distance_stats(route_m, roads_fit)
    log("[qa] hand-drawn route vs roads: mean %.2f m, median %.2f m, p90 %.2f m"
        % (qa["mean"], qa["median"], qa["p90"]))
    route_m = snap_to_roads(route_m, roads, closed=True, max_disp=8.0, log=log)
    route_m = smooth_polyline(route_m, passes=10, closed=True)
    route_m = snap_to_roads(route_m, roads, closed=True, iters=20, max_disp=10.0,
                            log=lambda *a: None)
    route_m = smooth_polyline(route_m, passes=6, closed=True)
    route_m = limit_curvature(route_m, min_radius=22.0, log=log)
    # how far the final line sits from the user's markup (fidelity check)
    route_px = geo.m_to_px(route_m)
    fid = nearest_polyline_dist(route_px, mark_px) * geo.s
    log("[fit] route vs red markup: mean %.1f m, p90 %.1f m, max %.1f m"
        % (fid.mean(), np.percentile(fid, 90), fid.max()))
    lap_len = polyline_length(route_m, closed=True)
    log("[route] %d rows, %.0f m lap, bbox %.0f x %.0f m"
        % (len(route_m), lap_len, np.ptp(route_m[:, 0]), np.ptp(route_m[:, 1])))

    # ---- shortcuts -------------------------------------------------------
    # The dashed markup is a *topological* hint too: snap each dash chain onto
    # the real road, then extend both ends to the loop to get exact branch and
    # rejoin points.
    chains = chain_dashes(dashes)
    log("[alt] %d dash chains: %s" % (len(chains), [len(c) for c in chains]))

    n = len(route_m)
    seg = np.linalg.norm(np.diff(np.vstack([route_m, route_m[:1]]), axis=0), axis=1)
    arc = np.concatenate([[0.0], np.cumsum(seg)])[:-1]
    tot = lap_len

    def project(p_m):
        return int(np.argmin(np.hypot(route_m[:, 0] - p_m[0],
                                      route_m[:, 1] - p_m[1])))

    alts = []
    for k, ch in enumerate(chains):
        pts_m = resample(geo.px_to_m(ch), 3.0, closed=False)[0]
        pts_m = snap_to_roads(pts_m, roads, closed=False, iters=30,
                              max_disp=12.0, log=lambda *a: None)
        ia, ib = project(pts_m[0]), project(pts_m[-1])
        # a shortcut replaces the *shorter* of the two loop arcs between its
        # ends (its own length is shorter still), so branch = earlier end
        dab = (arc[ib] - arc[ia]) % tot
        if dab > tot - dab:
            ia, ib = ib, ia
            pts_m = pts_m[::-1]
        alts.append({"id": "alt%d" % (k + 1), "i_branch": ia, "i_rejoin": ib,
                     "branch_s": float(arc[ia]), "rejoin_s": float(arc[ib]),
                     "run": [[round(float(x), 2), round(float(y), 2)]
                             for x, y in chaikin(pts_m, closed=False, iters=2)]})
        log("[alt] %s: branch idx %d (s=%.0f) -> rejoin idx %d (s=%.0f); loop arc %.0f m"
            % (alts[-1]["id"], ia, arc[ia], ib, arc[ib], dab))

    i0, s0, s_arr, total = choose_start(route_m, [(a["branch_s"], a["rejoin_s"])
                                                  for a in alts])
    route_m = rolling(route_m, i0)
    log("[start] index %d (%.0f m along the raw loop); loop length %.1f m"
        % (i0, s0, total))

    # express everything in the rolled frame, and rebuild the alt polylines so
    # they start and end exactly on the driveline
    for a in alts:
        jb, jr = (a.pop("i_branch") - i0) % n, (a.pop("i_rejoin") - i0) % n
        a["branch_s"] = float((a["branch_s"] - s0) % tot)
        a["rejoin_s"] = float((a["rejoin_s"] - s0) % tot)
        run = np.array(a.pop("run"))
        pts = np.vstack([route_m[jb], run, route_m[jr]])
        pts, _ = resample(chaikin(pts, closed=False, iters=1), RESAMPLE_M,
                          closed=False)
        a["length_m"] = round(polyline_length(pts), 1)
        a["points"] = [[round(float(x), 2), round(float(y), 2)] for x, y in pts]
        log("[alt] %s: %.0f m, branch %.0f m -> rejoin %.0f m"
            % (a["id"], a["length_m"], a["branch_s"], a["rejoin_s"]))

    buildings = load_buildings(os.path.join(REF, "osm_buildings_raw.json"), geo)
    feats = load_features(os.path.join(REF, "osm_features_raw.json"), geo)
    decals = load_road_decals(os.path.join(REF, "osm_roads_raw.json"), geo)
    log("[osm] %d buildings (%d hero), %d features, %d road decals"
        % (len(buildings), sum(1 for b in buildings if b["kind"] == "hero"),
           len(feats), len(decals)))

    json.dump({"points": [[round(float(x), 2), round(float(y), 2)] for x, y in route_m],
               "closed": True, "length_m": round(lap_len, 1),
               "resample_m": RESAMPLE_M,
               "start_s": 0.0,
               "alts": alts},
              open(os.path.join(REF, "route.json"), "w"), indent=1)
    json.dump(buildings, open(os.path.join(REF, "buildings.json"), "w"), indent=1)
    json.dump({"features": feats, "road_decals": decals},
              open(os.path.join(REF, "features.json"), "w"), indent=1)

    # ---- QA overlay
    im = Image.open(os.path.join(REF, "map_marked.png")).convert("RGB")
    dr = ImageDraw.Draw(im)
    for b in buildings:
        q = geo.m_to_px(np.array(b["poly"]))
        dr.polygon([tuple(p) for p in q], outline=(0, 90, 255))
    for f in feats:
        if f["kind"] in ("water", "pitch", "parking"):
            q = geo.m_to_px(np.array(f["poly"]))
            dr.polygon([tuple(p) for p in q],
                       outline=(0, 190, 190) if f["kind"] != "parking" else (150, 150, 30))
    for d in decals:
        if d["kind"] in ("residential", "service", "tertiary", "secondary", "primary"):
            q = geo.m_to_px(np.array(d["pts"]))
            dr.line([tuple(p) for p in q], fill=(120, 60, 200), width=1)
    for a in alts:
        q = geo.m_to_px(np.array(a["points"]))
        dr.line([tuple(p) for p in q], fill=(200, 0, 200), width=3)
    dr.line([tuple(p) for p in geo.m_to_px(route_m)], fill=(0, 170, 0), width=3)
    sp = geo.m_to_px(route_m[:1])[0]
    dr.ellipse([sp[0] - 7, sp[1] - 7, sp[0] + 7, sp[1] + 7], outline=(255, 140, 0), width=3)
    im.save(os.path.join(REF, "overlay.png"))

    meta = geo.as_dict()
    meta.update({"lap_m": round(lap_len, 1),
                 "bbox_m": [round(float(np.ptp(route_m[:, 0])), 1),
                            round(float(np.ptp(route_m[:, 1])), 1)],
                 "start_s": 0.0, "alts": len(alts),
                 "buildings": len(buildings),
                 "src_px": list(Image.open(os.path.join(REF, "map_marked.png")).size)})
    json.dump(meta, open(os.path.join(REF, "meta.json"), "w"), indent=1)
    log("[out] ref/route.json, buildings.json, features.json, meta.json, overlay.png")


if __name__ == "__main__":
    main()
