#!/usr/bin/env python3
"""Post-processing helpers for an STK track export.

These run on the files the game actually loads (``scene.xml`` etc.), after the
Blender exporter has written them, and they must stay deterministic: running
them twice on the same file gives the same file back.
"""
import xml.etree.ElementTree as ET


def check_chain(scene_etree_or_path, ahead=2):
    """Let every checkline arm the next `ahead` groups, not just the next one.

    STK activates exactly the structures named in ``other-ids``, and the lap
    line is only re-armed when the *last* group fires.  So a single missed gate
    - the kart ran wide onto the verge, got pushed off, was birded just past a
    plane - and the lap never counts again, which from the driver's seat is "I
    lost a whole lap for nothing".  With two groups armed, one missed gate is
    skipped over and the chain continues; two in a row are still required, so
    cutting a whole section out of the lap is still caught.

    The exporter writes one ``other-ids`` per structure, so this is a
    deterministic post-process of its output rather than a property on the
    check objects.  Returns the ring of group ids, in chain order.
    """
    path = None
    if isinstance(scene_etree_or_path, str):
        path = scene_etree_or_path
        raw = open(path, encoding="utf-8").read()
        root = ET.fromstring(raw)
    else:
        raw = None
        root = scene_etree_or_path

    node = root.find("checks")
    if node is None:
        raise RuntimeError("exported scene.xml has no <checks> block")
    structs = list(node)
    ids = [[int(v) for v in (c.get("other-ids") or "").split()] for c in structs]
    group = [([int(v) for v in (c.get("same-group") or "").split()] or [i])[0]
             for i, c in enumerate(structs)]
    members = {}
    for i, g in enumerate(group):
        members.setdefault(g, []).append(i)

    # follow the exporter's own successor chain, so this works for any layout
    ring, g = [], 0
    while g not in ring:
        ring.append(g)
        succ = ids[members[g][0]]
        if not succ:
            raise RuntimeError("checkline group %d activates nothing" % g)
        g = group[succ[0]]
    if g != ring[0]:
        raise RuntimeError("checkline chain does not close back on the lap line")
    # structures outside the chain (a <cannon> trigger has no same-group and is
    # referenced by nobody) are fine, but nothing may point at them
    referenced = {i for row in ids for i in row}
    for g in members:
        if g not in ring and g in referenced:
            raise RuntimeError("checkline chain is not a single ring (%d of %d "
                               "groups, group %d is orphaned)"
                               % (len(ring), len(members), g))

    new = {}
    for k, g in enumerate(ring):
        target = []
        for step in range(1, ahead + 1):
            target.extend(members[ring[(k + step) % len(ring)]])
        new[g] = target

    if path is None:
        for i, c in enumerate(structs):
            if group[i] in new:
                c.set("other-ids", " ".join(str(v) for v in new[group[i]]))
        return ring

    # rewrite the attribute occurrences in file order, keeping the exporter's
    # hand-written formatting (names, p1/p2, same-group).  Only structures that
    # have an other-ids attribute appear on such a line, and structures outside
    # the chain (a <cannon>) keep theirs.
    order = [i for i, c in enumerate(structs) if c.get("other-ids") is not None]
    out, k = [], 0
    for line in raw.split("\n"):
        if "other-ids=" in line:
            if k >= len(order):
                raise RuntimeError("more other-ids lines than check structures")
            i = order[k]
            if group[i] in new:
                start = line.index('other-ids="')
                end = line.index('"', start + len('other-ids="'))
                line = (line[:start] + 'other-ids="%s"'
                        % " ".join(str(v) for v in new[group[i]]) +
                        line[end + 1:])
            k += 1
        out.append(line)
    if k != len(order):
        raise RuntimeError("rewrote %d of %d check structures" % (k, len(order)))
    open(path, "w", encoding="utf-8").write("\n".join(out))
    return ring
