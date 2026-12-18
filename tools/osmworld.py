#!/usr/bin/env python3
"""Build the v5 reference data from OpenStreetMap + USGS 3DEP elevation.

Everything the track needs comes out of here as plain JSON/NPY so that
`build_track.py` stays a deterministic consumer:

  ref/loop.json      racing loop centreline (the Hilltop Circle ring), metres
  ref/roads.json     every drivable OSM road (name/class/width/points)
  ref/roundabouts.json  centre + radius + carriageway width
  ref/buildings.json OSM footprints with inferred heights
  ref/features.json  parking decks, pitches, water, grass + mapping metadata
  ref/dem.npy        USGS 3DEP elevations, 1.52 m/px, north-up
  ref/georef.json    affine artwork -> metres (QA overlay only)
"""
import json
import math
import os
import sys
from collections import defaultdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REF = os.path.join(ROOT, "tracks", "umbc_campus", "ref")
sys.path.insert(0, HERE)

import mapref as MR  # noqa: E402

COSLAT = math.cos(math.radians(MR.LAT0))
LAT0, LON0 = MR.LAT0, MR.LON0
DEM_HALF = 760.0            # metres from the origin covered by ref/dem.npy
LOOP_W = 16.0               # racing road width over the dual carriageway
DIP_W = 7.0                 # Center Road / Poplar Avenue: one lane, one way
LOOP_CLEAR = 14.0           # Hilltop Circle traces inside this stay in the ribbon

# OSM class -> carriageway width (m).  One-way carriageways are narrower.
WIDTH = {
    "motorway": 11.0, "motorway_link": 7.0, "trunk": 11.0, "trunk_link": 7.0,
    "primary": 10.0, "primary_link": 7.0, "secondary": 9.0,
    "secondary_link": 7.0, "tertiary": 8.0, "tertiary_link": 6.5,
    "residential": 7.0, "unclassified": 7.0, "living_street": 6.0,
    "service": 4.6, "track": 3.2, "road": 6.0,
}

# storeys by OSM building type, used when the object carries no height/levels
LEVELS = {
    "house": 2, "detached": 2, "garage": 1, "garages": 1, "shed": 1,
    "hut": 1, "carport": 1, "residential": 3, "apartments": 4,
    "dormitory": 5, "university": 4, "college": 4, "school": 2,
    "commercial": 3, "retail": 1, "office": 4, "industrial": 2,
    "warehouse": 1, "church": 3, "yes": 2, "roof": 1, "service": 1,
    "hotel": 5, "hospital": 4, "parking": 3,
}

# named campus heroes: storeys read off the UMBC map / known buildings
NAMED_LEVELS = {
    "The Commons": 4, "Albin O. Kuhn Library and Gallery": 5,
    "Chesapeake Employers Insurance Arena": 4,
    "Retriever Activities Center": 3,
    "Performing Arts & Humanities Building": 4, "Fine Arts": 3,
    "Engineering": 4, "Information Technology/Engineering": 4,
    "Sherman Hall": 4, "Sondheim Hall": 4, "University Center": 3,
    "Administration": 3, "Mathematics and Psychology": 3,
    "Mathematics/Psychology": 3, "Meyerhoff Hall": 3, "Physics": 4,
    "Public Policy": 2, "Interdisciplinary Life Sciences Building": 4,
    "True Grit's": 2, "Erickson Hall": 5, "Harbor Hall": 5,
    "Patapsco Hall": 5, "Chesapeake Hall": 5, "Susquehanna Hall": 5,
    "Potomac Hall": 5, "Walker Avenue Apartments": 4,
    "Administration Drive Garage": 4, "Walker Avenue Garage": 4,
    "Technology Research Center": 3, "Central Plant": 2,
    "Alumni House": 2, "Campus Police": 2, "Lecture Hall 1": 1,
    "Lecture Hall One": 1, "Biological Sciences": 4,
    "Chemistry": 4, "Mathematics & Psychology": 3,
}
LEVEL_H = 3.3
ROUND_W = 8.0


def to_enu(lat, lon):
    return ((lon - LON0) * MR.M_PER_DEG * COSLAT,
            (lat - LAT0) * MR.M_PER_DEG)


def enu_to_ll(x, y):
    return (LAT0 + y / MR.M_PER_DEG, LON0 + x / (MR.M_PER_DEG * COSLAT))


def rls(points):
    return [[round(float(x), 2), round(float(y), 2)] for x, y in points]


def load_ways(path):
    d = json.load(open(path))
    out = []
    for w in d["elements"]:
        g = w.get("geometry") or []
        ids = w.get("nodes") or []
        if len(g) < 2:
            continue
        pts = [to_enu(p["lat"], p["lon"]) for p in g]
        out.append({"id": w["id"], "tags": w.get("tags") or {},
                    "ids": ids, "pts": pts})
    return out


def dedupe(pts, tol=0.01):
    out = [pts[0]]
    for p in pts[1:]:
        if abs(p[0] - out[-1][0]) > tol or abs(p[1] - out[-1][1]) > tol:
            out.append(p)
    return out


# ------------------------------------------------------------------------ loop
def build_loop(ways):
    """Hilltop Circle is mapped as two one-way carriageway rings.  The racing
    loop is their shared centreline, closed through the south-west roundabout."""
    hc = [w for w in ways if w["tags"].get("name") == "Hilltop Circle"]
    adj = defaultdict(list)
    geo = {}
    for w in hc:
        if len(w["ids"]) != len(w["pts"]):
            continue
        geo[w["id"]] = w["pts"]
        adj[w["ids"][0]].append((w["id"], +1))
        adj[w["ids"][-1]].append((w["id"], -1))

    def walk(start, track=False):
        cur, used, pts = start, set(), []
        while True:
            opts = [e for e in adj.get(cur, ()) if e[0] not in used]
            if not opts:
                break
            wid, sgn = opts[0]
            used.add(wid)
            seq = next(w["ids"] for w in hc if w["id"] == wid)
            seq = seq if sgn > 0 else seq[::-1]
            run = geo[wid] if sgn > 0 else geo[wid][::-1]
            pts.extend(run if not pts else run[1:])
            cur = seq[-1]
        return (pts, used) if track else pts

    ends = [n for n, v in adj.items() if len(v) == 1]
    chains = []
    seen = set()
    for e in ends:
        c, used = walk(e, track=True)
        key = frozenset(used)
        if key in seen:            # the other end of a chain we already walked
            continue
        seen.add(key)
        L = sum(math.hypot(c[i + 1][0] - c[i][0], c[i + 1][1] - c[i][1])
                for i in range(len(c) - 1))
        chains.append((L, c))
    chains.sort(key=lambda t: -t[0])
    if len(chains) < 2:
        raise SystemExit("Hilltop Circle is not a two-carriageway ring")
    L1, c1 = chains[0]
    L2, c2 = chains[1]
    print("[loop] carriageways: %.0f m and %.0f m" % (L1, L2))

    # resample both by arc length, flip c2 so both run the same way
    def arc(P):
        P = np.array(P, float)
        seg = np.hypot(*np.diff(P, axis=0).T)
        return P, np.concatenate([[0], np.cumsum(seg)])
    A, sa = arc(c1)
    B, sb = arc(c2)
    n = 600
    ta = np.linspace(0, sa[-1], n, endpoint=False)
    fa = np.stack([np.interp(ta, sa, A[:, 0]), np.interp(ta, sa, A[:, 1])], 1)
    tb = np.linspace(0, sb[-1], n, endpoint=False)
    fb = np.stack([np.interp(tb, sb, B[:, 0]), np.interp(tb, sb, B[:, 1])], 1)
    # pick the direction/origin of B that pairs points with A
    best = None
    for rev in (False, True):
        g = fb[::-1] if rev else fb
        for k in range(n):
            r = np.roll(g, k, 0)
            d = np.hypot(*(r - fa).T)
            sc = float(np.median(d))
            if best is None or sc < best[0]:
                best = (sc, r, k, rev)
    sep, fb2, _, _ = best
    mid = 0.5 * (fa + fb2)
    print("[loop] carriageway separation %.1f m -> centreline" % sep)

    # The averaged ring has exactly one long chord where the two carriageways
    # end (they stop at a roundabout).  Replace that chord with the
    # roundabout's own carriageway so the circuit drives around it.
    seg = np.hypot(*np.diff(np.vstack([mid, mid[:1]]), axis=0).T)
    k = int(seg.argmax())
    if seg[k] > 12.0:
        a, b = mid[k], mid[(k + 1) % len(mid)]
        # Follow the roundabout's circulating carriageway: pick the widest
        # roundabout near the chord, then sweep around it in the direction
        # the incoming road is turning (US = counter-clockwise).  Spiral the
        # radius in/out so the entry and exit lanes blend instead of kinking.
        c0 = (a + b) * 0.5
        best = None
        for w in ways:
            if (w["tags"] or {}).get("junction") != "roundabout":
                continue
            P = np.array(w["pts"], float)
            if len(P) < 5:
                continue
            c = P.mean(0)
            per = float(np.hypot(*np.diff(np.vstack([P, P[:1]]), axis=0).T).sum())
            rad = per / (2 * math.pi)
            if rad < 8.0 or rad > 45.0:
                continue
            fit = (abs(np.hypot(*(a - c)) - rad) +
                   abs(np.hypot(*(b - c)) - rad) +
                   0.15 * np.hypot(*(c - c0)))
            if best is None or fit < best[0]:
                best = (fit, c, rad)
        if best is not None:
            _, c, rad = best
            ra = float(np.hypot(*(a - c)))
            rb = float(np.hypot(*(b - c)))
            aa = math.atan2(a[1] - c[1], a[0] - c[0])
            ab = math.atan2(b[1] - c[1], b[0] - c[0])
            din = a - mid[k - 1]
            din = din / (np.hypot(*din) or 1.0)
            tccw = np.array([-math.sin(aa), math.cos(aa)])
            tcw = -tccw
            sgn = 1.0 if float(tccw @ din) >= float(tcw @ din) else -1.0
            d1 = ((ab - aa) if sgn > 0 else (aa - ab)) % (2 * math.pi)
            if d1 < 0.12:
                d1 = 2 * math.pi
            steps = max(8, int(round(d1 / math.radians(9.0))))
            pts = []
            for i2 in range(steps + 1):
                ang = aa + sgn * d1 * i2 / steps
                # blend the entry/exit lanes onto the circulating radius
                if i2 < 3:
                    r = ra + (rad - ra) * i2 / 3.0
                elif steps - i2 < 3:
                    r = rb + (rad - rb) * (steps - i2) / 3.0
                else:
                    r = rad
                pts.append(c + r * np.array([math.cos(ang), math.sin(ang)]))
            pts[0] = a
            pts[-1] = b
            mid = np.vstack([mid[:k + 1], pts[1:-1], mid[k + 1:]])
            print("[loop] chord %.0f m replaced by a %.0f m roundabout sweep"
                  % (seg[k], rad * d1))
        else:
            print("[loop] !! no roundabout found for the closing chord")

    # ------------------------------------------------------------------
    # The official campus route does not follow the north-east corner of
    # Hilltop Circle: it dives in past True Grit's along Center Road and
    # Poplar Avenue (the hand-drawn path on the marked map).  Splice that
    # chain of real OSM ways in place of the corner arc.
    dip = _campus_dip(ways, mid)
    dip_path = None
    if dip is not None:
        path, note = dip
        dip_path = path
        ia = int(np.argmin(np.hypot(*(mid - path[0]).T)))
        ib = int(np.argmin(np.hypot(*(mid - path[-1]).T)))
        n = len(mid)
        seg = np.hypot(*np.diff(np.vstack([mid, mid[:1]]), axis=0).T)
        fwd = float(seg[ia:ib].sum()) if ib > ia else float(seg[ia:].sum() + seg[:ib].sum())
        back = float(seg.sum()) - fwd
        if fwd <= back:          # the corner is the forward arc ia->ib
            keep = [mid[(ib + k) % n] for k in range(n - (ib - ia) % n)]
            mid = np.vstack([path, keep[1:]])
        else:                    # corner runs backwards: traverse the dip in reverse
            keep = [mid[(ia + k) % n] for k in range(n - (ia - ib) % n)]
            mid = np.vstack([path[::-1], keep[1:]])
        ded = [mid[0]]
        for q in mid[1:]:
            if np.hypot(*(q - ded[-1])) > 0.05:
                ded.append(q)
        mid = np.array(ded)
        print("[loop] NE corner replaced by %s" % note)

    ded = [mid[0]]
    for q in mid[1:]:
        if np.hypot(*(q - ded[-1])) > 0.30:
            ded.append(q)
    mid = round_corners(np.array(ded), radius=18.0)

    # width: 16 m over the dual carriageway (both lanes + median raceable),
    # 7 m through the campus dip -- Center Road and Poplar Avenue are real
    # one-lane, one-way campus streets, not a second boulevard
    widths = np.full(len(mid), LOOP_W)
    if dip_path is not None:
        for i, p in enumerate(mid):
            d = float(np.min(np.hypot(dip_path[:, 0] - p[0],
                                      dip_path[:, 1] - p[1])))
            if d < 6.0:
                widths[i] = DIP_W
        for _ in range(4):
            widths = np.r_[widths[-1], widths[:-1]] * 0.25 + widths * 0.5 + \
                     np.r_[widths[1:], widths[0]] * 0.25
    # uniform 3 m resample: kills the sub-metre zig-zag where the two
    # carriageways meet at the roundabout and makes widths trivially indexed
    mid = np.vstack([mid, mid[:1]])
    seg = np.hypot(*np.diff(mid, axis=0).T)
    sc = np.concatenate([[0.0], np.cumsum(seg)])
    L = float(sc[-1])
    m = max(64, int(round(L / 3.0)))
    tq = np.linspace(0.0, L, m, endpoint=False)
    px = np.interp(tq, sc, mid[:, 0])
    py = np.interp(tq, sc, mid[:, 1])
    wq = np.interp(tq, sc, np.r_[widths, widths[0]])
    mid = np.stack([px, py], 1)
    L = float(np.hypot(*np.diff(np.vstack([mid, mid[:1]]), axis=0).T).sum())
    print("[loop] centreline %.0f m" % L)
    return mid, L, wq


def round_corners(P, radius=18.0, closed=True):
    """Insert quadratic-arc fillets at sharp vertices (street corners)."""
    P = np.asarray(P, float)
    n = len(P)
    out = []
    for i in range(n):
        a, b, c = P[(i - 1) % n], P[i], P[(i + 1) % n]
        v1, v2 = b - a, c - b
        l1, l2 = float(np.hypot(*v1)), float(np.hypot(*v2))
        if l1 < 2.0 or l2 < 2.0:
            out.append(b)
            continue
        u1, u2 = v1 / l1, v2 / l2
        cs = float(np.clip(u1 @ u2, -1.0, 1.0))
        turn = math.acos(cs)
        if turn < math.radians(22.0):
            out.append(b)
            continue
        t = min(radius * math.tan(turn * 0.5), 0.45 * l1, 0.45 * l2)
        if t < 1.2:
            out.append(b)
            continue
        p0, p1 = b - u1 * t, b + u2 * t
        m = max(3, int(round(turn / 0.14)))
        for k in range(m + 1):
            s2 = k / m
            out.append((1 - s2) ** 2 * p0 + 2 * (1 - s2) * s2 * b + s2 ** 2 * p1)
    out = np.array(out)
    ded = [out[0]]
    for q in out[1:]:
        if np.hypot(*(q - ded[-1])) > 0.40:
            ded.append(q)
    return np.array(ded)


def _campus_dip(ways, mid):
    """Center Road -> Poplar Avenue: the official route past True Grit's."""
    sub = [w for w in ways if (w["tags"] or {}).get("name") in
           ("Center Road", "Poplar Avenue")]
    if not sub:
        return None
    adj = defaultdict(list)
    geo = {}
    name_of = {}
    for w in sub:
        if len(w["ids"]) != len(w["pts"]):
            continue
        geo[w["id"]] = np.array(w["pts"], float)
        name_of[w["id"]] = w["tags"].get("name")
        adj[w["ids"][0]].append((w["id"], +1))
        adj[w["ids"][-1]].append((w["id"], -1))

    M = np.array(mid, float)

    def way_end(wid, sgn):
        pts = geo[wid]
        return pts[0] if sgn > 0 else pts[-1]

    def d_loop(pt):
        return float(np.hypot(*(M - pt).T).min())

    # The dip leaves/returns to Hilltop Circle at these two junctions
    # (Center Road at the north, Poplar Avenue just west of True Grit's).
    def nearest_node(pt):
        best = None
        for nid in adj:
            for wid, sgn in adj[nid]:
                e = way_end(wid, sgn)
                d = math.hypot(e[0] - pt[0], e[1] - pt[1])
                if best is None or d < best[0]:
                    best = (d, nid)
        return best[1]

    start = nearest_node((282.0, 354.0))
    goal = nearest_node((445.0, -87.0))
    if start == goal:
        return None

    # Dijkstra over the small sub-graph, cheapest by length
    import heapq
    dist = {start: 0.0}
    prev = {}
    todo = [(0.0, start)]
    while todo:
        d, node = heapq.heappop(todo)
        if d > dist.get(node, 1e18):
            continue
        if node == goal:
            break
        for wid, sgn in adj.get(node, ()):
            pts = geo[wid]
            L = float(np.hypot(*np.diff(pts, axis=0).T).sum())
            far = None
            for w in sub:
                if w["id"] != wid:
                    continue
                far = w["ids"][-1] if sgn > 0 else w["ids"][0]
                break
            if far is None:
                continue
            nd = d + L
            if nd < dist.get(far, 1e18):
                dist[far] = nd
                prev[far] = (node, wid, sgn)
                heapq.heappush(todo, (nd, far))
    if goal not in prev:
        return None

    chain, node = [], goal
    while node != start:
        pnode, wid, sgn = prev[node]
        chain.append(geo[wid] if sgn > 0 else geo[wid][::-1])
        node = pnode
    chain.reverse()
    pts = []
    for run in chain:
        pts.extend(run if not pts else run[1:])
    pts = np.array(pts, float)
    if len(pts) < 4:
        return None

    # metric resample at 4 m, then Chaikin once to round the two sharp turns
    step = np.hypot(*np.diff(pts, axis=0).T)
    sc = np.concatenate([[0], np.cumsum(step)])
    tt = np.linspace(0, sc[-1], max(8, int(sc[-1] / 4.0)), endpoint=False)
    rs = np.stack([np.interp(tt, sc, pts[:, 0]), np.interp(tt, sc, pts[:, 1])], 1)
    rs = np.vstack([rs, rs[-1] + (rs[-1] - rs[-2])])
    ch = []
    for i in range(len(rs) - 1):
        a, b = rs[i], rs[i + 1]
        ch.append(a * 0.75 + b * 0.25)
        ch.append(a * 0.25 + b * 0.75)
    ch = np.array(ch)
    ch[0] = rs[0]
    ch[-1] = rs[-2]
    # drop duplicate consecutive points (they break np.interp later)
    keep = [ch[0]]
    for q in ch[1:]:
        if np.hypot(*(q - keep[-1])) > 0.05:
            keep.append(q)
    ch = np.array(keep)
    L = float(np.hypot(*np.diff(ch, axis=0).T).sum())
    return ch, "Center Road + Poplar Avenue (%.0f m past True Grit's)" % L


def choose_start(loop, L, min_rad=140.0):
    """Start/finish on the longest gentle stretch of the ring."""
    n = len(loop)
    ds = L / n
    k = max(2, int(round(50.0 / ds)))
    good = []
    for i in range(n):
        a, b, c = loop[(i - k) % n], loop[i], loop[(i + k) % n]
        ab = float(np.hypot(*(b - a)))
        bc = float(np.hypot(*(c - b)))
        ca = float(np.hypot(*(a - c)))
        sp = 0.5 * (ab + bc + ca)
        area = math.sqrt(max(sp * (sp - ab) * (sp - bc) * (sp - ca), 1e-9))
        rad = ab * bc * ca / (4.0 * area) if area > 1e-9 else 1e9
        good.append(rad)
    good = np.array(good)
    # longest run of samples that stay above min_rad
    best = (0, 0)
    i = 0
    while i < 2 * n:
        if good[i % n] >= min_rad:
            j = i
            while j < i + n and good[j % n] >= min_rad:
                j += 1
            if j - i > best[1]:
                best = (i, j - i)
            i = j
        else:
            i += 1
    start, run = best
    if run < 10:                      # fall back to the gentlest point
        i = int(good.argmax())
        return i, float(good[i])
    return (start + run // 2) % n, float(min(good[start:(start + run) % n + 1]
                                             if run else [good[start]]))


# ---------------------------------------------------------------------- roads
def build_roads(ways, loop=None, loop_ways=("Hilltop Circle",)):
    out = []
    for w in ways:
        t = w["tags"]
        hw = t.get("highway")
        if hw not in MR.DRIVABLE or t.get("area") == "yes":
            continue
        if t.get("name") in loop_ways and loop is None:
            continue                      # covered by the racing ribbon
        if t.get("name") in loop_ways and loop is not None:
            # the racing loop no longer covers the whole ring: keep the
            # stretches that fall outside the ribbon (the NE corner)
            P = np.array(w["pts"], float)
            d = np.hypot(*(P[:, None, :] - np.array(loop)[None, :, :]).T)
            outside = np.sqrt((P[:, None, 0] - np.array(loop)[None, :, 0]) ** 2 +
                              (P[:, None, 1] - np.array(loop)[None, :, 1]) ** 2)
            far = outside.min(1) > LOOP_CLEAR
            runs = []
            i = 0
            while i < len(far):
                if not far[i]:
                    i += 1
                    continue
                j = i
                while j + 1 < len(far) and far[j + 1]:
                    j += 1
                if j - i >= 2:
                    runs.append(P[max(0, i - 1):j + 2])
                i = j + 1
            for run in runs:
                L = float(np.hypot(*np.diff(run, axis=0).T).sum())
                if L < 14.0:
                    continue
                out.append({"id": w["id"], "name": t.get("name", ""),
                            "class": hw, "w": 6.5, "bridge": False,
                            "tunnel": False, "pts": rls(dedupe(run.tolist()))})
            continue
        if t.get("junction") == "roundabout":
            continue                      # emitted separately
        # the campus world stops well inside the DEM; the interstate and its
        # ramps are multi-level structures we do not model
        NET_R = 620.0
        if not all(-NET_R < x < NET_R and -NET_R < y < NET_R
                   for x, y in w["pts"]):
            continue
        if hw in ("motorway", "motorway_link", "trunk", "trunk_link"):
            continue
        if t.get("bridge") is not None or t.get("tunnel") is not None:
            continue
        wd = WIDTH.get(hw, 6.0)
        if t.get("oneway") == "yes" and hw in ("residential", "service",
                                               "unclassified", "tertiary"):
            wd *= 0.75
        out.append({"id": w["id"], "name": t.get("name", ""),
                    "class": hw, "w": round(wd, 2),
                    "bridge": t.get("bridge") is not None,
                    "tunnel": t.get("tunnel") is not None,
                    "pts": rls(dedupe(w["pts"]))})
    return out


def build_roundabouts(ways):
    pending = [w for w in ways if w["tags"].get("junction") == "roundabout"]
    out = []
    while pending:
        way = pending.pop(0)
        chain = way["ids"][:]
        points = way["pts"][:]
        while chain[0] != chain[-1]:
            match = next((other for other in pending if other["ids"][0] == chain[-1]), None)
            if match is None:
                break
            pending.remove(match)
            chain.extend(match["ids"][1:])
            points.extend(match["pts"][1:])
        if chain[0] != chain[-1]:
            continue
        # Fit a single circle to the complete way chain. Individual OSM ways
        # are frequently just arcs split at entrances or tagging boundaries.
        points = np.array(points[:-1], float)
        if len(points) < 3:
            continue
        mean = points.mean(0)
        x, y = (points - mean).T
        a, b, _ = np.linalg.lstsq(np.column_stack([x, y, np.ones(len(x))]),
                                  x * x + y * y, rcond=None)[0]
        center = mean + np.array([a, b]) * 0.5
        rad = float(np.median(np.linalg.norm(points - center, axis=1)))
        if not all(-DEM_HALF < f < DEM_HALF for f in center):
            continue
        raw_width = way["tags"].get("width", ROUND_W)
        width = float(str(raw_width).removesuffix(" m"))
        out.append({"id": way["id"], "name": way["tags"].get("name", ""),
                    "c": rls([center])[0], "r": round(rad, 2),
                    "w": round(min(width, rad * 1.30), 2)})
    return out


def main():
    ways = load_ways(os.path.join(REF, "osm_roads_raw.json"))
    print("[osm] %d ways loaded" % len(ways))
    loop, L, widths = build_loop(ways)
    start_i, radius = choose_start(loop, L)
    loop = np.roll(loop, -start_i, 0)
    widths = np.roll(widths, -start_i, 0)
    print("[start] idx 0 on the straightest stretch (radius %.0f m)" % radius)

    roads = build_roads(ways, loop)
    rounds = build_roundabouts(ways)
    bw = load_ways(os.path.join(REF, "osm_buildings_raw.json"))
    blds = build_buildings(bw)
    fw = load_ways(os.path.join(REF, "osm_features_raw.json"))
    feats = build_features(fw)
    print("[osm] %d roads, %d roundabouts, %d buildings, %d features"
          % (len(roads), len(rounds), len(blds), len(feats)))

    # ---- elevation
    dem = np.load(os.path.join(REF, "dem.npy"))
    H, W = dem.shape
    cell = 2 * DEM_HALF / W
    feat = {"buildings_height_note": "levels*3.3 or tag height",
            "dem": {"x0": -DEM_HALF, "y0": -DEM_HALF, "cell": cell,
                    "nx": W, "ny": H}, "features": feats}
    # elevation along the loop (smoothed) for sanity
    def dem_at(x, y):
        gx = (x + DEM_HALF) / cell
        gy = (H - 1) - (y + DEM_HALF) / cell
        x0, y0 = int(np.clip(gx, 0, W - 2)), int(np.clip(gy, 0, H - 2))
        fx, fy = gx - x0, gy - y0
        return float((dem[y0, x0] * (1 - fx) + dem[y0, x0 + 1] * fx) * (1 - fy) +
                     (dem[y0 + 1, x0] * (1 - fx) + dem[y0 + 1, x0 + 1] * fx) * fy)
    # sample the DEM densely along the loop, then smooth over ~24 m only:
    # a longer window would float the road off the hillside
    P = np.array(loop, float)
    seg = np.hypot(*np.diff(np.vstack([P, P[:1]]), axis=0).T)
    fine_n = int(seg.sum() / 2.0)
    tt = np.linspace(0, seg.sum(), fine_n, endpoint=False)
    sc = np.concatenate([[0], np.cumsum(seg)])
    fx = np.interp(tt, sc, np.r_[P[:, 0], P[0, 0]])
    fy = np.interp(tt, sc, np.r_[P[:, 1], P[0, 1]])
    zf = np.array([dem_at(x, y) for x, y in zip(fx, fy)])
    k = 13                      # ~26 m window
    pad = np.r_[zf[-k:], zf, zf[:k]]
    zf_s = np.convolve(pad, np.ones(k) / k, "same")[k:-k]
    # back onto the actual loop samples: after the campus dip the points are
    # NOT uniformly spaced, so query their true arc lengths
    qs = np.concatenate([[0.0], np.cumsum(seg)])[:-1]
    zs = np.interp(qs, tt, zf_s)
    err = float(np.abs(zs - np.array([dem_at(x, y) for x, y in loop])).max())
    print("[dem] loop elevation %.1f..%.1f m, climb %.0f m, max offset from DEM %.1f m"
          % (zs.min(), zs.max(), float(np.abs(np.diff(zs)).sum()), err))

    json.dump({"points": rls(loop), "length_m": round(L, 1),
               "width": LOOP_W,
               "widths": [round(float(v), 2) for v in widths],
               "start_radius_m": round(radius, 1),
               "z": [round(float(v), 2) for v in zs]},
              open(os.path.join(REF, "loop.json"), "w"))
    json.dump(roads, open(os.path.join(REF, "roads.json"), "w"))
    json.dump(rounds, open(os.path.join(REF, "roundabouts.json"), "w"))
    json.dump(blds, open(os.path.join(REF, "buildings.json"), "w"))
    json.dump(feat, open(os.path.join(REF, "features.json"), "w"))
    print("[out] ref/{loop,roads,roundabouts,buildings,features}.json")
    print("[out] loop %.0f m, %d buildings, %d roads"
          % (L, len(blds), len(roads)))


if __name__ == "__main__":
    main()
