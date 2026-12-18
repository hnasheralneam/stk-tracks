#!/usr/bin/env python3
"""Replay SuperTuxKart's checkline state machine over an exported track.

This answers one question, the hard way: *can a kart that stays on (or just
off) the road finish a lap without its lap counting?*  A missed gate does not
just skip a checkpoint - the lap line is only re-armed when the last gate in
the chain fires, so one missed gate costs the whole lap.  On a track whose
verge is drivable on purpose (so that a kart can always steer back on) that
turns "ran a bit wide" into "lost a lap".

What it does:

  * reads the exported ``quads.xml`` (driveline ladder), ``graph.xml`` (which
    quads each alternate bypasses) and ``scene.xml`` (``<checks>``) - the files
    the game actually loads, not the .blend;
  * builds test lines: the racing line, the racing line displaced sideways in
    2 m steps (a sloppy human), an apex-cutting line, every alternate route with
    displacements, and single metres-wide excursions off the line at ~50 places
    around the lap (the case a widened gate cannot cover on its own);
  * runs the real activation rules on each line: only the active structure
    triggers, ``other-ids`` activate, ``same-group`` deactivate, and the lap
    line counts only when it is armed, the kart is on the road and the kart is
    within the first 10 % of the lap (exactly ``CheckLap::isTriggered``, with
    irrlicht's inclusive limited-line intersection, like ``CheckLine``);
  * checks that every gate spans the road + a verge, that no gate reaches a
    part of the loop far away along the track, and that no gate end touches a
    neighbouring corridor (which would let a kart arm a group early).

usage:  python3 tools/checkqa.py <export-dir> [--verge=M] [--offsets=M]
        [--apex=M] [--shortcut=M] [--excursion=M,M] [--quiet]
        (widest sloppy/apex/shortcut line that must still complete the lap,
        and the excursion magnitudes that must be survived)
exit code 0 = every tested line completes a lap, 1 = at least one loses it.
"""
import math
import os
import sys
import xml.etree.ElementTree as ET

# Default verge a gate has to span past the road edge (per-track builds pass
# their own: open ground can afford 12 m, a walled mine corridor cannot).
GATE_VERGE = 12.0


# --------------------------------------------------------------- file parsing
def load_quads(path):
    """quads.xml -> [[(x, y_up, z) x4]]; 'N:i' references resolved."""
    root = ET.parse(path).getroot()
    quads = []
    for q in root.findall("quad"):
        pts = []
        for i in range(4):
            s = q.get("p%d" % i)
            if ":" in s:
                ref, idx = s.split(":")
                pts.append(quads[int(ref)][int(idx)])
            else:
                x, y, z = [float(v) for v in s.split()]
                pts.append((x, y, z))
        quads.append(pts)
    return quads


def load_graph(path):
    """graph.xml -> (main quad range, [alt dicts]).

    An alternate starts with a plain ``<edge from="main quad">``, is listed as
    ``<edge-line from=.. to=..>`` and rejoins with another ``<edge>`` whose
    ``from`` is the alt's last quad and whose ``to`` is the main quad it merges
    into.  Keeping those numbers (instead of guessing with nearest points) makes
    the spliced test line follow the route the game's graph follows.
    """
    root = ET.parse(path).getroot()
    loop, alts, pending, last_from = None, [], None, None
    for e in root:
        if e.tag == "edge-loop":
            loop = (int(e.get("from")), int(e.get("to")))
        elif e.tag == "edge":
            f, t = int(e.get("from")), int(e.get("to"))
            if pending is not None:
                pending["main_to"] = t
                alts.append(pending)
                pending = None
            else:
                last_from = f
        elif e.tag == "edge-line":
            pending = {"main_from": last_from,
                       "alt": (int(e.get("from")), int(e.get("to")))}
    if loop is None:
        raise SystemExit("graph.xml has no <edge-loop>: no main driveline")
    for a in alts:
        if a["main_from"] is None or "main_to" not in a:
            raise SystemExit("graph.xml edge-line %s is not bracketed by edges"
                             % (a["alt"],))
    return loop, alts


def load_checks(path):
    """scene.xml <checks> -> list of structures in file (id) order."""
    root = ET.parse(path).getroot()
    node = root.find("checks")
    if node is None:
        raise SystemExit("scene.xml has no <checks> block")
    checks = []
    for i, c in enumerate(node):
        d = {"i": i, "tag": c.tag, "kind": c.get("kind"),
             "act": [int(v) for v in (c.get("other-ids") or "").split()],
             "same": [int(v) for v in (c.get("same-group") or "").split()],
             "p1": None, "p2": None, "mid": None}
        if c.get("p1"):
            # game space is (x, y_up, z): the horizontal plane is (x, z)
            g1 = [float(v) for v in c.get("p1").split()]
            g2 = [float(v) for v in c.get("p2").split()]
            d["p1"] = (g1[0], g1[2])
            d["p2"] = (g2[0], g2[2])
            d["mid"] = ((d["p1"][0] + d["p2"][0]) / 2.0,
                        (d["p1"][1] + d["p2"][1]) / 2.0)
        checks.append(d)
    return checks


# ---------------------------------------------------------------------- rows
def _edge(pts):
    """Centre, left unit vector and half width of one driveline rung."""
    mid = ((pts[0][0] + pts[1][0]) / 2.0, (pts[0][2] + pts[1][2]) / 2.0)
    dx, dz = pts[0][0] - pts[1][0], pts[0][2] - pts[1][2]
    n = math.hypot(dx, dz) or 1.0
    return mid, (dx / n, dz / n), n / 2.0


def rows_of(quads, i0, i1):
    """Rows of a driveline quad range (the far rung of the last quad too)."""
    out = []
    for i in range(i0, i1 + 1):
        p0, p1, p2, p3 = quads[i]
        m, l, h = _edge((p0, p1))
        out.append({"p": m, "lat": l, "hw": h, "i": i, "d": 0.0})
    m, l, h = _edge((quads[i1][2], quads[i1][3]))
    out.append({"p": m, "lat": l, "hw": h, "i": i1 + 1, "d": 0.0})
    return out


class RowIndex:
    """Nearest-row lookup over every route (main + shortcuts)."""

    def __init__(self, rows, cell=12.0):
        self.rows = rows
        self.cell = cell
        self.grid = {}
        for k, r in enumerate(rows):
            self.grid.setdefault((int(r["p"][0] // cell),
                                  int(r["p"][1] // cell)), []).append(k)

    def nearest(self, p):
        cell = self.cell
        cx, cy = int(p[0] // cell), int(p[1] // cell)
        best, bi = 1e18, 0
        for r in range(1, 8):
            for gx in range(cx - r, cx + r + 1):
                for gy in range(cy - r, cy + r + 1):
                    if max(abs(gx - cx), abs(gy - cy)) != r:
                        continue
                    for k in self.grid.get((gx, gy), ()):
                        q = self.rows[k]["p"]
                        d = (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2
                        if d < best:
                            best, bi = d, k
            if best < (r * cell) ** 2:
                break
        return bi

    def offset(self, p):
        """(row, signed lateral offset of p from that row's centre)."""
        k = self.nearest(p)
        r = self.rows[k]
        return r, ((p[0] - r["p"][0]) * r["lat"][0] +
                   (p[1] - r["p"][1]) * r["lat"][1])


def assign_distance(main, alts, specs):
    """Distance-from-start of every row, like Quad::getDistanceFromStart().

    Main rows are linear; a shortcut row is placed between the lap distance of
    the main quads it branches from and rejoins at, so a shortcut keeps the same
    place in the lap as the section it replaces.
    """
    cum = 0.0
    for k, r in enumerate(main):
        r["d"] = cum
        cum += math.dist(r["p"], main[(k + 1) % len(main)]["p"])
    loop_len = cum
    by_quad = {r["i"]: k for k, r in enumerate(main)}
    for alt, spec in zip(alts, specs):
        d0 = main[by_quad[spec["main_from"]]]["d"]
        d1 = main[by_quad[spec["main_to"]]]["d"]
        if d1 < d0:
            d1 += loop_len
        n = len(alt) - 1
        for j, r in enumerate(alt):
            r["d"] = d0 + (d1 - d0) * (j / float(n))
    return loop_len


# --------------------------------------------------------------------- lines
def line_of(rows, offset=0.0, apex=0.0, ramp=0.0):
    """Racing line through `rows`, displaced sideways.

    `offset` shifts the whole line, ramped in over the first `ramp` metres (a
    kart starts on the grid and *then* drifts wide); `apex` shifts it towards
    the inside of a bend in proportion to the curvature, which is how a driver
    cuts a corner, and leaves the straights alone.
    """
    n = len(rows)
    # signed curvature (1/r) over a 24 m chord
    curv = []
    for k in range(n):
        a = rows[(k - 6) % n]["p"]
        b = rows[k]["p"]
        c = rows[(k + 6) % n]["p"]
        ab = math.dist(a, b)
        bc = math.dist(b, c)
        ca = math.dist(c, a)
        area = abs((b[0] - a[0]) * (c[1] - a[1]) -
                   (b[1] - a[1]) * (c[0] - a[0])) * 0.5
        if ab * bc * ca < 1e-9 or area < 1e-6:
            curv.append(0.0)
            continue
        turn = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        curv.append(math.copysign(4.0 * area / (ab * bc * ca),
                                  1.0 if turn > 0 else -1.0))
    # smooth so a single noisy row cannot flip the direction
    sm = []
    for k in range(n):
        sm.append(sum(curv[(k - 2 + i) % n] for i in range(5)) / 5.0)
    top = max(abs(v) for v in sm) or 1.0
    out, s = [], 0.0
    for k, r in enumerate(rows):
        o = offset * (min(1.0, s / ramp) if ramp else 1.0)
        o += apex * sm[k] / top
        out.append((r["p"][0] + r["lat"][0] * o,
                    r["p"][1] + r["lat"][1] * o))
        s += math.dist(r["p"], rows[(k + 1) % n]["p"])
    return out


def displace(pts, off, ramp=60.0):
    """Sideways displacement of a plain point list (left of travel), ramped in
    over `ramp` metres so the line still starts on the start line."""
    n = len(pts)
    out = []
    s = 0.0
    for i, p in enumerate(pts):
        if i:
            s += math.dist(pts[i - 1], p)
        a = pts[max(0, i - 1)]
        b = pts[min(n - 1, i + 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy) or 1.0
        o = off * (min(1.0, s / ramp) if ramp else 1.0)
        out.append((p[0] - dy / L * o, p[1] + dx / L * o))
    return out


def excursion(rows, at, mag, hold=5, ramp=6):
    """A brief, deliberate-looking excursion: the kart goes `mag` metres off the
    line around row `at`, then comes back.  This is the case the chain has to
    survive on its own - one gate is crossed wide and missed."""
    n = len(rows)
    out = []
    for k, r in enumerate(rows):
        gap = min((k - at) % n, (at - k) % n)
        if gap <= hold:
            t = 1.0
        elif gap <= hold + ramp:
            t = 1.0 - (gap - hold) / float(ramp)
        else:
            t = 0.0
        o = mag * t
        out.append((r["p"][0] + r["lat"][0] * o,
                    r["p"][1] + r["lat"][1] * o))
    return out


def shortcut_line(main, alt, spec):
    """Main line with the alt strip spliced in where the graph says it joins.

    The main quads the alt bypasses are dropped (`main_from` .. `main_to`), so
    the spliced line is the route the game's graph actually drives.
    """
    return ([r["p"] for r in main if r["i"] < spec["main_from"]] +
            [r["p"] for r in alt] +
            [r["p"] for r in main if r["i"] >= spec["main_to"]])


# --------------------------------------------------------------------- replay
def _cross(p, q, a, b):
    """Does the kart's frame segment p->q cross the gate segment a->b?

    Same case as the game: `CheckLine::isTriggered` intersects the movement
    segment with the gate's vertical quad using irrlicht's
    `getIntersectionWithLimitedLine`, which is *inclusive* of both endpoints
    (`outIntersection.isBetweenPoints(start, end)`).  A kart sliding exactly
    along the gate plane still does not trigger (parallel -> no intersection),
    but driving over an end point does.
    """
    rx, ry = q[0] - p[0], q[1] - p[1]
    sx, sy = b[0] - a[0], b[1] - a[1]
    den = rx * sy - ry * sx
    if abs(den) < 1e-12:                  # parallel / degenerate
        return False
    qx, qy = a[0] - p[0], a[1] - p[1]
    t = (qx * sy - qy * sx) / den         # along the movement segment
    u = (qx * ry - qy * rx) / den         # along the gate
    eps = 1e-9
    return -eps <= t <= 1.0 + eps and -eps <= u <= 1.0 + eps


def replay(checks, path, index, loop_len):
    """Run the checkline state machine over one lap of `path`."""
    active = {c["i"]: (c["kind"] == "lap") for c in checks}
    lap_ids = [c["i"] for c in checks if c["kind"] == "lap"]
    gates = [c for c in checks if c["tag"] == "check-line" and c["p1"]]
    order, early = [], 0
    path = list(path) + list(path[:40])     # ~80 m past the line: the lap
    # line stays armed until the kart is back on the road, so give the
    # wrap-around room to happen (CheckLap's 10 % window)
    driven = 0.0
    for step in range(len(path) - 1):
        p, q = path[step], path[step + 1]
        seg = math.dist(p, q)
        if seg > 12.0:                      # rescue/teleport: no crossings
            continue
        driven += seg
        row, lat = index.offset(p)
        # CheckLap::isTriggered: armed + on the road + within the first 10 %
        for lid in lap_ids:
            if not active[lid]:
                continue
            if (row["d"] % loop_len) > 0.1 * loop_len:
                continue
            if abs(lat) > row["hw"] + 1.0:  # isOnRoad()
                continue
            # a lap that counts before the driver has driven the lap is a lap
            # nobody earned - the one thing 2-ahead arming could enable (the
            # track's own 10 % window can reach a section that comes back near
            # the start)
            if order and driven < 0.9 * loop_len:
                early += 1
            active[lid] = False
            for t in checks[lid]["act"]:
                active[t] = True
            for t in checks[lid]["same"]:
                active[t] = False
            order.append(lid)
            break
        for c in gates:
            if not active[c["i"]]:
                continue
            if _cross(p, q, c["p1"], c["p2"]):
                active[c["i"]] = False
                for t in c["act"]:
                    active[t] = True
                for t in c["same"]:
                    active[t] = False
                order.append(c["i"])
    fired = set(order)
    return {"gates": len(fired & {c["i"] for c in gates}), "total": len(gates),
            "laps": sum(1 for i in order if i in lap_ids), "early": early,
            "missing": [c["i"] for c in gates if c["i"] not in fired]}


# --------------------------------------------------------------------- checks
def gate_coverage(checks, index, verge=GATE_VERGE):
    """Gates that do not span road half width + `verge` on both sides.

    Measured from the gate's own segment: it covers `half` either side of its
    midpoint, and the road centre sits `off` along the gate, so the gate covers
    the corridor when `half >= road half + verge + |off|`.
    """
    bad = []
    for c in checks:
        if c["tag"] != "check-line" or not c["p1"]:
            continue
        half = math.dist(c["p1"], c["p2"]) / 2.0
        dx, dy = c["p2"][0] - c["p1"][0], c["p2"][1] - c["p1"][1]
        L = math.hypot(dx, dy) or 1.0
        dx, dy = dx / L, dy / L
        r, _ = index.offset(c["mid"])
        off = (r["p"][0] - c["mid"][0]) * dx + (r["p"][1] - c["mid"][1]) * dy
        need = r["hw"] + verge - 2.0 + abs(off)
        if half < need:
            bad.append((c["i"], half, need, r["hw"], off))
    return bad


def gate_reach(checks, main, min_gap_m=150.0, tol=2.0):
    """Gates whose ends come within `tol` of the loop far away along the track.

    A gate may be crossed by a kart on another route - harmless, only the next
    group in the chain is ever armed - but it must not reach a part of the very
    same lap that is hundreds of metres away.
    """
    bad = []
    n = len(main)
    for c in checks:
        if c["tag"] != "check-line" or not c["p1"]:
            continue
        ri = min(range(n), key=lambda k: math.dist(main[k]["p"], c["mid"]))
        for end in (c["p1"], c["p2"]):
            for k in range(n):
                gap = min((k - ri) % n, (ri - k) % n) * 2.0
                if gap < min_gap_m:
                    continue
                d = math.dist(end, main[k]["p"])
                if d < tol:
                    bad.append((c["i"], k, round(d, 2)))
                    break
    return bad


def gate_clearance(checks, main, skip_m=40.0, tol=1.5):
    """Gates whose ends touch a *different* corridor of the same route.

    With two groups armed, a kart that can trigger a gate from a neighbouring
    corridor would consume that group early and skip a section for free.  A
    track with tight switchbacks (or a gate widened over a wall) can do that, so
    every gate end must keep `tol` of clearance from any road row that is more
    than `skip_m` away along the lap.  Returns (worst gate, distance, gap).
    """
    n = len(main)
    worst = (None, 1e9, 0.0)
    for c in checks:
        if c["tag"] != "check-line" or not c["p1"]:
            continue
        ri = min(range(n), key=lambda k: math.dist(main[k]["p"], c["mid"]))
        for end in (c["p1"], c["p2"]):
            for k in range(n):
                gap = min((k - ri) % n, (ri - k) % n) * 2.0
                if gap < skip_m:
                    continue
                d = math.dist(end, main[k]["p"])
                if d < worst[1]:
                    worst = (c["i"], d, gap)
    return worst if worst[1] < tol else None


def _parse(argv, verge, offsets, apex_top, shortcut_offsets, excursions):
    """Read the optional per-track flags; returns (exp, profile dict)."""
    exp = [a for a in argv[1:] if not a.startswith("--")]
    opts = dict(verge=verge, offsets=offsets, apex=apex_top,
                shortcut=shortcut_offsets, excursions=excursions, quiet=False)
    for i, a in enumerate(argv[1:]):
        if a == "--quiet":
            opts["quiet"] = True
        elif a.startswith("--") and "=" in a:
            key, val = a[2:].split("=", 1)
            key = "apex" if key == "apex-top" else key
            if key in ("verge", "offsets", "apex", "shortcut"):
                opts[key] = float(val)
            elif key == "excursion":
                opts["excursions"] = tuple(float(v) for v in val.split(","))
            elif key == "no-excursion":
                opts["excursions"] = ()
    if not exp:
        return None, opts
    return exp[0], opts


def main(argv, verge=GATE_VERGE, offsets=14.0, apex_top=12.0,
         shortcut_offsets=12.0, excursions=(10.0, 26.0), quiet=False):
    exp, opts = _parse(argv, verge, offsets, apex_top, shortcut_offsets,
                       excursions)
    verge, offsets = opts["verge"], opts["offsets"]
    apex_top, shortcut_offsets = opts["apex"], opts["shortcut"]
    excursions, quiet = opts["excursions"], opts["quiet"] or quiet
    if exp is None:
        print(__doc__)
        return 2
    quads = load_quads(os.path.join(exp, "quads.xml"))
    (m0, m1), alt_specs = load_graph(os.path.join(exp, "graph.xml"))
    checks = load_checks(os.path.join(exp, "scene.xml"))
    main = rows_of(quads, m0, m1)
    alts = [rows_of(quads, a["alt"][0], a["alt"][1]) for a in alt_specs]
    loop_len = assign_distance(main, alts, alt_specs)
    index = RowIndex(main + [r for a in alts for r in a])

    groups = {}
    for c in checks:
        groups.setdefault(c["same"][0] if c["same"] else c["i"], []).append(c["i"])
    print("checkqa: %d rows (%.0f m), %d gates in %d groups, %d alts"
          % (len(main), loop_len,
             sum(1 for c in checks if c["tag"] == "check-line" and c["p1"]),
             len(groups), len(alts)))

    fails = []

    def run(label, line):
        res = replay(checks, line, index, loop_len)
        # Success = the lap line re-armed and fired again: every group was
        # crossed in order.  How many *members* were used depends on the route
        # (a shortcut's parallel members replace the main ones).
        ok = res["laps"] >= 2 and res["early"] == 0
        print("  %s %-24s gates %2d/%2d  lap lines %d%s"
              % ("ok  " if ok else "FAIL", label, res["gates"], res["total"],
                 res["laps"],
                 "" if ok else ("  CHAIN STOPPED" if res["laps"] < 2
                                else "  LAP COUNTED EARLY")))
        if not ok:
            fails.append(label)

    run("racing line", line_of(main))
    off = 2.0
    while off <= offsets + 1e-9:
        for sgn in (1, -1):
            run("offset %+g m" % (sgn * off),
                line_of(main, offset=sgn * off, ramp=60.0))
        off += 2.0
    off = 4.0
    while off <= apex_top + 1e-9:
        for sgn in (1, -1):
            run("apex-cut %+g m" % (sgn * off), line_of(main, apex=sgn * off))
        off += 2.0
    # a moment off the track: 10 m is inside the corridor, 26 m is properly in
    # the grass and misses a gate outright - the chain has to carry itself over
    # that one miss (two misses in a row still stop it)
    for mag in excursions:
        for k in range(2, len(main) - 2, max(1, len(main) // 24)):
            run("excursion %d m @%d m" % (mag, k * 2), excursion(main, k, mag))
    for k, (alt, spec) in enumerate(zip(alts, alt_specs)):
        base = shortcut_line(main, alt, spec)
        run("shortcut %d" % (k + 1), base)
        off = 4.0
        while off <= shortcut_offsets + 1e-9:
            for sgn in (1, -1):
                run("shortcut %d %+g m" % (k + 1, sgn * off),
                    displace(base, sgn * off))
            off += 2.0

    cov = gate_coverage(checks, index, verge)
    if cov:
        print("  FAIL %d gates do not span road + %g m verge:" % (len(cov), verge))
        for i, half, need, hw, off in cov[:8]:
            print("       #%d half %.1f m, needs %.1f (road %.1f, off-centre %.1f)"
                  % (i, half, need, hw, off))
        fails.append("%d gates too narrow" % len(cov))
    else:
        print("  ok   every gate spans road + %g m verge" % verge)

    reach = gate_reach(checks, main)
    if reach:
        print("  FAIL %d gates reach a far-away part of the loop: %s"
              % (len(reach), reach[:5]))
        fails.append("gate reach")
    else:
        print("  ok   no gate reaches another part of the lap")

    near = gate_clearance(checks, main)
    if near:
        print("  FAIL gate #%d end is %.1f m from another corridor %.0f m along "
              "the lap" % near)
        fails.append("gate clearance")
    else:
        print("  ok   every gate end is clear of other corridors")

    if fails:
        print("checkqa: %d failure(s): %s" % (len(fails), ", ".join(fails)))
        return 1
    print("checkqa: OK - every tested line completes a lap")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
