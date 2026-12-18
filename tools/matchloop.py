#!/usr/bin/env python3
"""Snap the drawn racing line onto the real OSM road graph.

The campus map is schematic, so no single rigid transform maps it onto OSM.
Instead:

  1. start from a rough similarity (fit_georef's coarse stage),
  2. walk the OSM road graph with the drawn line as a guide: at every junction
     take the outgoing edge that best continues the drawing (direction + the
     drawn points ahead),
  3. once the walk closes, re-fit the similarity between the drawn polyline and
     the matched road polyline and repeat.

Output: ref/loop.json (OSM centreline of the racing loop, metres),
        ref/loop_fit.json (final transform + residuals).
"""
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REF = os.path.join(ROOT, "tracks", "umbc_campus", "ref")
sys.path.insert(0, HERE)

import mapref as MR          # noqa: E402
import register as RG        # noqa: E402

COSLAT = math.cos(math.radians(MR.LAT0))


def to_enu(lat, lon):
    return ((lon - MR.LON0) * MR.M_PER_DEG * COSLAT,
            (lat - MR.LAT0) * MR.M_PER_DEG)


def load_graph(path):
    d = json.load(open(path))
    nodes = {}
    edges = []
    for w in d["elements"]:
        tags = w.get("tags") or {}
        if tags.get("highway") not in MR.DRIVABLE:
            continue
        if tags.get("area") == "yes":
            continue
        g = w.get("geometry") or []
        ids = w.get("nodes") or []
        if len(g) < 2 or len(ids) != len(g):
            continue
        for i in range(len(g) - 1):
            a = to_enu(g[i]["lat"], g[i]["lon"])
            b = to_enu(g[i + 1]["lat"], g[i + 1]["lon"])
            nodes[ids[i]] = a
            nodes[ids[i + 1]] = b
            edges.append({"u": ids[i], "v": ids[i + 1], "a": a, "b": b,
                          "w": w["id"], "tags": tags,
                          "len": math.hypot(b[0] - a[0], b[1] - a[1])})
    adj = {}
    for k, e in enumerate(edges):
        adj.setdefault(e["u"], []).append((k, +1))
        adj.setdefault(e["v"], []).append((k, -1))
    return nodes, edges, adj


def unit(dx, dy):
    L = math.hypot(dx, dy) or 1.0
    return dx / L, dy / L


def guided_walk(nodes, edges, adj, pts_m, start_edge):
    """Walk the graph from start_edge, following pts_m in order."""
    e = edges[start_edge]
    # orient the start edge with the route direction
    t0 = unit(pts_m[1][0] - pts_m[0][0], pts_m[1][1] - pts_m[0][1])
    d_fwd = unit(e["b"][0] - e["a"][0], e["b"][1] - e["a"][1])
    if d_fwd[0] * t0[0] + d_fwd[1] * t0[1] < 0:
        e = {"u": e["v"], "v": e["u"], "a": e["b"], "b": e["a"],
             "w": e["w"], "tags": e["tags"], "len": e["len"]}
    path = [(e["a"], e["v"], e["w"])]
    cur = e["v"]
    start_node = e["u"]
    used = {e["w"]}
    travelled = e["len"]
    for _ in range(4000):
        if cur == start_node and len(path) > 3:
            break
        cx, cy = nodes[cur]
        # index of the drawn point closest to the current node
        j = min(range(len(pts_m)),
                key=lambda k: (pts_m[k][0] - cx) ** 2 + (pts_m[k][1] - cy) ** 2)
        # look a little ahead along the drawing
        j2 = min(len(pts_m) - 1, j + 6)
        gx, gy = pts_m[j2]
        best = None
        for k, sign in adj.get(cur, ()):
            nb = edges[k]
            other = nb["v"] if sign > 0 else nb["u"]
            nx, ny = nodes[other]
            if other == cur:
                continue
            ux, uy = unit(nx - cx, ny - cy)
            vx, vy = unit(gx - cx, gy - cy)
            cosang = ux * vx + uy * vy
            # distance from the end of the candidate edge to the drawing ahead
            dist = min(math.hypot(pts_m[k2][0] - nx, pts_m[k2][1] - ny)
                       for k2 in range(j, min(len(pts_m), j + 14)))
            score = dist - 6.0 * cosang
            if nb["w"] in used and other != start_node:
                score += 8.0
            if best is None or score < best[0]:
                best = (score, other, nb["w"], nb["len"])
        if best is None:
            return None, travelled
        _, other, wid, ln = best
        used.add(wid)
        path.append((nodes[cur], other, wid))
        cur = other
        travelled += ln
    return path, travelled


def main():
    nodes, edges, adj = load_graph(os.path.join(REF, "osm_roads_raw.json"))
    rp = RG.red_route_px(os.path.join(REF, "map_marked.png"))
    print("[match] graph: %d nodes, %d edges, %d start points"
          % (len(nodes), len(edges), len(rp)))

    # rough transform from fit_georef's coarse stage (see notes.md, v3)
    s, deg = 1.40, -17.0
    t = np.array([-60.0, 20.0])
    cx, cy = rp.mean(0)
    U = np.stack([rp[:, 0] - cx, cy - rp[:, 1]], 1)

    best = None
    for it in range(4):
        th = math.radians(deg)
        q = RG.apply(U, s, th, t)
        # start edge = nearest edge to the first drawn point
        p0 = q[0]
        cand = []
        for k, e in enumerate(edges):
            ax, ay = e["a"]
            bx, by = e["b"]
            vx, vy = bx - ax, by - ay
            L2 = vx * vx + vy * vy or 1e-9
            u = max(0.0, min(1.0, ((p0[0] - ax) * vx + (p0[1] - ay) * vy) / L2))
            px, py = ax + vx * u, ay + vy * u
            cand.append((math.hypot(p0[0] - px, p0[1] - py), k))
        cand.sort()
        print("[match] iteration %d: nearest edge %.1f m away"
              % (it + 1, cand[0][0]))
        start_k = cand[0][1]
        path, travelled = guided_walk(nodes, edges, adj, q, start_k)
        if not path:
            print("[match] walk failed")
            return
        loop = np.array([p[0] for p in path], float)
        closed = np.vstack([loop, loop[:1]])
        print("[match] walk: %d edges, %.0f m" % (len(path), travelled))

        # re-fit: drawn polyline -> matched polyline (nearest point on it)
        N = 400
        def resample_closed(P, N):
            Q = np.vstack([P, P[:1]])
            seg = np.hypot(*np.diff(Q, axis=0).T)
            sc = np.concatenate([[0], np.cumsum(seg)])
            tt = np.linspace(0, sc[-1], N + 1)[:-1]
            return np.stack([np.interp(tt, sc, Q[:, 0]),
                             np.interp(tt, sc, Q[:, 1])], 1)
        target = resample_closed(closed, N)
        Qp = RG.nearest_points(q, target)
        d = np.hypot(*(Qp - q).T)
        keep = d <= np.percentile(d, 90)
        s, th, t = RG.procrustes(U[keep], Qp[keep])
        deg = math.degrees(th)
        print("[match] refit: s=%.4f deg=%.2f  median %.1f m  p90 %.1f m"
              % (s, deg, np.median(d), np.percentile(d, 90)))
        best = (loop, s, deg, t, d, path)
        if np.median(d) < 6.0:
            break

    loop, s, deg, t = best[0], best[1], best[2], best[3]
    rp_ = rp
    th = math.radians(deg)
    q = RG.apply(U, s, th, t)
    d = np.hypot(*(RG.nearest_points(q, loop) - q).T)

    # orient + roll the loop so that it starts at the drawn start point
    N = 512
    def resample_closed(P, N):
        Q = np.vstack([P, P[:1]])
        seg = np.hypot(*np.diff(Q, axis=0).T)
        sc = np.concatenate([[0], np.cumsum(seg)])
        tt = np.linspace(0, sc[-1], N + 1)[:-1]
        return np.stack([np.interp(tt, sc, Q[:, 0]),
                         np.interp(tt, sc, Q[:, 1])], 1)
    loopf = resample_closed(loop, N)
    k = int(np.argmin(np.hypot(*(loopf - q[0]).T)))
    loopf = np.roll(loopf, -k, 0)
    for rev in (False, True):
        cand = loopf[::-1] if rev else loopf
        fwd = np.hypot(*(np.roll(cand, -4, 0) - cand).T).sum()
        pass
    # forward direction = the one whose tangent matches the drawing's start
    tang = unit(loopf[2][0] - loopf[0][0], loopf[2][1] - loopf[0][1])
    dt = unit(q[2][0] - q[0][0], q[2][1] - q[0][1])
    if tang[0] * dt[0] + tang[1] * dt[1] < 0:
        loopf = loopf[::-1]

    L = float(np.hypot(*np.diff(np.vstack([loopf, loopf[:1]]), axis=0).T).sum())
    print("[match] FINAL loop %.0f m, %d pts, drawn->osm median %.1f m"
          % (L, len(loopf), np.median(d)))
    json.dump({"points": loopf.tolist(), "length_m": L},
              open(os.path.join(REF, "loop.json"), "w"))
    json.dump({"m_per_px": s, "theta_deg": deg, "t_m": t.tolist(),
               "cx": float(cx), "cy": float(cy),
               "residual_median_m": float(np.median(d)),
               "residual_p90_m": float(np.percentile(d, 90))},
              open(os.path.join(REF, "loop_fit.json"), "w"), indent=1)
    print("[match] wrote ref/loop.json, ref/loop_fit.json")


if __name__ == "__main__":
    main()
