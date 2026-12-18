#!/usr/bin/env python3
"""Register the marked-up campus map (pixels) to real-world metres.

The artwork is a stylised campus map: its *roads* are drawn close to true
shape, its buildings and labels are not.  So the registration is fitted on the
road network only:

  * the solid red loop gives 100+ sample points around the campus circuit;
  * OSM road centrelines give the metric truth;
  * a similarity transform (scale, rotation, translation) is found by a coarse
    grid search (score = mean distance from the drawn loop to OSM roads, read
    from a chamfer distance field) and then refined with trimmed ICP, which
    also re-estimates scale and rotation at every iteration.

Output: ref/georef.json  (s, theta, t, residual stats)
        ref/register_overlay.png  (OSM roads drawn on top of the artwork)
"""
import json
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REF = os.path.join(ROOT, "tracks", "umbc_campus", "ref")
sys.path.insert(0, HERE)

import mapref as MR  # noqa: E402

LAT0, LON0 = MR.LAT0, MR.LON0
COSLAT = math.cos(math.radians(LAT0))


def to_enu(lat, lon):
    return ((lon - LON0) * MR.M_PER_DEG * COSLAT,
            (lat - LAT0) * MR.M_PER_DEG)


# --------------------------------------------------------------------- inputs
def osm_road_points(path, max_m=1500.0, ds=3.0):
    """Densified drivable-road samples in ENU metres."""
    d = json.load(open(path))
    out = []
    for w in d["elements"]:
        tags = w.get("tags") or {}
        if tags.get("highway") not in MR.DRIVABLE:
            continue
        area = tags.get("area") == "yes"
        if area:
            continue
        g = w.get("geometry") or []
        if len(g) < 2:
            continue
        pts = np.array([to_enu(p["lat"], p["lon"]) for p in g], float)
        if np.abs(pts).max() > max_m:
            continue
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            L = float(np.hypot(*(b - a)))
            k = max(1, int(L / ds))
            for t in range(k):
                out.append(a + (b - a) * t / k)
    return np.array(out)


def red_route_px(path):
    comp, dashes = MR.extract_red(path)
    walk = MR.order_stroke(comp["pts"])
    closed = walk if np.linalg.norm(walk[0] - walk[-1]) > 12 else walk[:-1]
    closed = np.vstack([closed, closed[:1]])
    sim = MR.douglas_peucker(closed, MR.DP_EPS_PX, closed=True)
    smooth = MR.chaikin(sim, closed=True, iters=MR.SMOOTH_ITERS)
    return smooth[:-1]


# ------------------------------------------------------- chamfer distance field
class DistField:
    """Distance to the nearest road sample, bilinear-sampled."""

    def __init__(self, pts, cell=3.0, half=1300.0):
        self.cell = cell
        self.half = half
        n = int(2 * half / cell) + 1
        self.n = n
        ix = ((pts[:, 0] + half) / cell).astype(int).clip(0, n - 1)
        iy = ((pts[:, 1] + half) / cell).astype(int).clip(0, n - 1)
        occ = np.zeros((n, n), bool)
        occ[iy, ix] = True
        # two-pass chamfer (3-4 metric approximation)
        big = 1e6
        d = np.where(occ, 0.0, big)
        a, b = 1.0, math.sqrt(2.0)
        for y in range(n):
            row = d[y]
            if y:
                up = d[y - 1]
                row = np.minimum(row, up + a)
                row[1:] = np.minimum(row[1:], up[:-1] + b)
                row[:-1] = np.minimum(row[:-1], up[1:] + b)
            # forward along x
            for x in range(1, n):
                if row[x - 1] + a < row[x]:
                    row[x] = row[x - 1] + a
            d[y] = row
        for y in range(n - 1, -1, -1):
            row = d[y]
            if y < n - 1:
                dn = d[y + 1]
                row = np.minimum(row, dn + a)
                row[1:] = np.minimum(row[1:], dn[:-1] + b)
                row[:-1] = np.minimum(row[:-1], dn[1:] + b)
            for x in range(n - 2, -1, -1):
                if row[x + 1] + a < row[x]:
                    row[x] = row[x + 1] + a
            d[y] = row
        self.d = d * cell

    def at(self, q):
        """q: (N,2) metres -> distance (N,)"""
        f = (q + self.half) / self.cell
        fx = np.clip(f[:, 0], 0, self.n - 1.001)
        fy = np.clip(f[:, 1], 0, self.n - 1.001)
        x0 = fx.astype(int)
        y0 = fy.astype(int)
        tx = fx - x0
        ty = fy - y0
        d = self.d
        return ((d[y0, x0] * (1 - tx) + d[y0, x0 + 1] * tx) * (1 - ty) +
                (d[y0 + 1, x0] * (1 - tx) + d[y0 + 1, x0 + 1] * tx) * ty)


def nearest_points(q, pts, cell=12.0):
    """Exact nearest road sample for each query point (grid rings)."""
    grid = {}
    for i, (x, y) in enumerate(pts):
        grid.setdefault((int(x // cell), int(y // cell)), []).append(i)
    out = np.zeros_like(q)
    for k, (qx, qy) in enumerate(q):
        cx, cy = int(qx // cell), int(qy // cell)
        best = (1e18, -1)
        for r in range(1, 30):
            for gx in range(cx - r, cx + r + 1):
                for gy in range(cy - r, cy + r + 1):
                    if max(abs(gx - cx), abs(gy - cy)) != r:
                        continue
                    for i in grid.get((gx, gy), ()):
                        dd = (pts[i, 0] - qx) ** 2 + (pts[i, 1] - qy) ** 2
                        if dd < best[0]:
                            best = (dd, i)
            if best[1] >= 0:
                break
        out[k] = pts[best[1]]
    return out


# ------------------------------------------------------------------ transform
def apply(U, s, theta, t):
    c, sn = math.cos(theta), math.sin(theta)
    return np.stack([t[0] + s * (c * U[:, 0] - sn * U[:, 1]),
                     t[1] + s * (sn * U[:, 0] + c * U[:, 1])], 1)


def procrustes(U, Q):
    """Similarity (s, theta, t) mapping U -> Q, least squares."""
    up, qp = U.mean(0), Q.mean(0)
    X, Y = U - up, Q - qp
    a = float((X * Y).sum())
    b = float((X[:, 0] * Y[:, 1] - X[:, 1] * Y[:, 0]).sum())
    den = float((X * X).sum())
    theta = math.atan2(b, a)
    s = math.hypot(a, b) / max(den, 1e-9)
    c, sn = math.cos(theta), math.sin(theta)
    t = qp - s * np.array([c * up[0] - sn * up[1], sn * up[0] + c * up[1]])
    return s, theta, t


def main():
    roads = osm_road_points(os.path.join(REF, "osm_roads_raw.json"))
    route_px = red_route_px(os.path.join(REF, "map_marked.png"))
    print("[reg] %d road samples, %d route points" % (len(roads), len(route_px)))

    cx, cy = route_px.mean(0)
    U = np.stack([route_px[:, 0] - cx, cy - route_px[:, 1]], 1)
    U = U[::6]                       # ~30 m spacing is plenty for the search
    field = DistField(roads)

    # ---- coarse search: scale, rotation, translation on a 20 m lattice
    best = (1e9, None)
    trans = np.arange(-260, 261, 20.0)
    TX, TY = np.meshgrid(trans, trans)
    T = np.stack([TX.ravel(), TY.ravel()], 1)
    for deg in np.arange(-30.0, 30.01, 1.0):
        th = math.radians(deg)
        for s in np.arange(1.18, 1.42, 0.02):
            c, sn = math.cos(th), math.sin(th)
            base = s * np.stack([c * U[:, 0] - sn * U[:, 1],
                                 sn * U[:, 0] + c * U[:, 1]], 1)
            q = base[None, :, :] + T[:, None, :]
            d = field.at(q.reshape(-1, 2)).reshape(len(T), -1)
            score = np.minimum(d, 60.0).mean(1)
            k = int(score.argmin())
            if score[k] < best[0]:
                best = (float(score[k]), s, deg, T[k].copy())
    score, s, deg, t = best
    print("[reg] coarse: s=%.3f deg=%.1f t=(%.0f,%.0f) score=%.2f"
          % (s, deg, t[0], t[1], score))

    # ---- refine: trimmed ICP re-estimating similarity every iteration
    th = math.radians(deg)
    for it in range(40):
        q = apply(U, s, th, t)
        Q = nearest_points(q, roads)
        d = np.hypot(*(Q - q).T)
        keep = d <= np.percentile(d, 82)
        s, th, t = procrustes(U[keep], Q[keep])
        if it % 10 == 9:
            print("[reg] icp %2d: median %.2f m  p90 %.2f  s=%.4f deg=%.2f"
                  % (it + 1, np.median(d), np.percentile(d, 90), s,
                     math.degrees(th)))
    q = apply(U, s, th, t)
    Q = nearest_points(q, roads)
    d = np.hypot(*(Q - q).T)
    print("[reg] FINAL median %.2f m  mean %.2f  p90 %.2f  max %.2f"
          % (np.median(d), d.mean(), np.percentile(d, 90), d.max()))

    out = {"cx": float(cx), "cy": float(cy), "m_per_px": float(s),
           "theta_deg": math.degrees(th), "t_m": [float(t[0]), float(t[1])],
           "ref_median_m": float(np.median(d)),
           "ref_p90_m": float(np.percentile(d, 90)),
           "ref_max_m": float(d.max()),
           "lat0": LAT0, "lon0": LON0}
    json.dump(out, open(os.path.join(REF, "georef.json"), "w"), indent=1)
    print("[reg] wrote ref/georef.json")

    # ---- overlay: OSM roads in pixel space on the artwork
    im = Image.open(os.path.join(REF, "map_marked.png")).convert("RGB")
    dr = ImageDraw.Draw(im)
    c, sn = math.cos(th), math.sin(th)
    rel = roads - t
    ux = (c * rel[:, 0] + sn * rel[:, 1]) / s
    uy = (-sn * rel[:, 0] + c * rel[:, 1]) / s
    px = np.stack([ux + cx, cy - uy], 1)
    keep = (px[:, 0] > -20) & (px[:, 0] < im.size[0] + 20) & \
           (px[:, 1] > -20) & (px[:, 1] < im.size[1] + 20)
    px = px[keep]
    for (x, y) in px[::2]:
        dr.point((float(x), float(y)), fill=(0, 110, 255))
    im.save(os.path.join(REF, "register_overlay.png"))
    print("[reg] wrote ref/register_overlay.png")


if __name__ == "__main__":
    main()
