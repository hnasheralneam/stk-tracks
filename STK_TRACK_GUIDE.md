# Making SuperTuxKart tracks with Blender (field notes)

Everything below was learned while building `umbc_campus` ("Retrievers on the
Hilltop") on this machine: Blender 5.3 + `stk-blender` exporters + stock STK 0.10.
It is written so the next track can skip the dead ends.

Companion material in this repo:

- `tracks/umbc_campus/build_track.py` — full worked example (scene props → route →
  driveline → checklines → road/terrain → buildings → export).
- `tracks/umbc_campus/notes.md` — design log, incl. the two playtest bugs.
- `tools/mapart.py` — turns a printed campus map into `ref/*.json` + ground texture.
- `tools/mapref.py` — the (superseded) OSM fitting pipeline; still has the reusable
  red-stroke extraction / polyline helpers.

---

## 1. TL;DR rules that actually matter

1. **Track-as-code.** The `.blend` is build output. One deterministic script must
   regenerate the whole track headlessly (`blender -b -P build_track.py`), and it
   must delete everything it made before rebuilding.
2. **The lap line is the driveline's first rung.** Its width is the driveline
   width, *not* the road width — if the driveline is narrower than the road, a kart
   hugging the outer edge never triggers the finish.
3. **Every route must cross every checkline group, in order.** Shortcuts are not
   "one extra gate": a shortcut needs a gate for **each** group it bypasses, all
   sharing the group names. Pairing only one silently kills lap counting for anyone
   who takes the shortcut (and they stay last forever).
4. **Export at `track_version = 7`** (int) — the 0.10 binary accepts 6–7.
5. **Test with `--profile-laps`** headless: it prints per-kart lap time, average and
   top speed and **rescue count**. That is the only automated drivability signal
   that has proven reliable here.
6. **Never launch a race with zero player karts** (`--aiNP=` alone): this build
   segfaults at race start, on stock tracks too.

---

## 2. Environment

| item | value |
| --- | --- |
| Blender | `/usr/bin/blender` 5.3.0 |
| add-ons | `io_scene_spm`, `io_antarctica_scene` in `~/.config/blender/5.3/scripts/addons/` |
| exporter sources (ground truth) | `~/.config/blender/5.3/scripts/addons/io_antarctica_scene/stk_track*.py`, `stkdata/*.xml` |
| STK assets used by the exporter | `/usr/share/supertuxkart/data` |
| game | `/usr/bin/supertuxkart` (0.10) |
| install target | `~/.local/share/supertuxkart/addons/tracks/<track_id>/` (no root) |
| in-game id | `addon_<track_id>` → `supertuxkart --track=addon_<track_id>` |

Driving a live Blender session from the agent: there is no MCP server; the BlenderMCP
add-on listens on a socket and `tools/bmcp.py` speaks to it.

```
python3 tools/bmcp.py scene                 # scene summary
python3 tools/bmcp.py shot out.png [size]   # viewport screenshot (offscreen render)
python3 tools/bmcp.py exec "exec(open('build_track.py').read())"
python3 tools/bmcp.py exec -   < code.py    # code on stdin (keeps payloads small)
```

One command per connection. If the socket refuses, retry once, then fall back to
headless `blender -b -P build_track.py`.

`/usr/share/supertuxkart/data/tracks/` is root-owned; user add-ons are the way.

---

## 3. Track as code: the build skeleton

```python
def clean_scene():
    # remove everything the previous run created: match an `stkgen` prop or a
    # name prefix, and remove leftover empties/meshes/materials/images
    ...

def main():
    clean_scene()
    set_scene_properties()
    mats   = build_materials()
    rows   = build_loop_rows(route)           # driveline samples, 4 m spacing
    alts   = [build_open_rows(a["points"], W) for a in route["alts"]]
    main_dl = build_driveline("driveline_main", rows, 6.7, "MAIN-DRIVELINE")
    for a in alts:
        build_driveline("driveline_%s" % a["id"], a, 4.4, "DRIVELINE")
    groups = build_checklines(rows, alt_specs)   # every group, both routes
    main_dl["activate"] = groups[0]["name"]
    build_roads(...); build_terrain(...); build_objects(...); build_items(...)
    do_export()

if __name__ == "__main__":
    main()
```

Rules:

- No random numbers without a fixed seed; no absolute timings; no manual edits in
  Blender that the script cannot reproduce.
- Re-running must produce byte-identical output (that is how you know the script is
  the source of truth).
- Keep every tuning number in one place near the top (`ROAD_W`, `LIP`,
  `TERRAIN_PAD`, `spacing=60.0`, …).

---

## 4. Scene properties (`bpy.data.scenes[0]`, all strings unless noted)

```python
"is_stk_track": "true",          # required for the export operator
"code": "<track_id>",            # required
"name": "Display Name",
"track_version": 7,              # INT, read directly by writeTrackFile
"groups": "standard",
"designer": "...",
"music": "kart_grand_prix.music",
"screenshot": "screenshot.jpg",
"sky_type": "box",
# sky_texture1..6 = north, top, bottom, east, west, south
"camera_far": "3200.0",
"default_num_laps": 2,
"smooth_normals": "false",
"shadows": "true",
"duringday": "day",
"fog": "false",
"is_wip_track": "false",         # true -> exporter writes into wip-tracks/
"start_karts_per_row": "3",
"start_forwards_distance": "1.5",
"start_sidewards_distance": "1.8",
"start_upwards_distance": "0.1",
```

Sky set that exists in the stock assets:
`generic_lightblue_skybox_{north,top,bottom,east,west,south}.png` (also
`generic_dark_skybox_*` and `blue_sky_*`).

`start_*` properties control the starting grid: they are how you get karts to line
up behind the lap line without touching the geometry.

---

## 5. Object tags

The exporter reads a custom property `obj["type"]`, case-insensitive:

| `type` | meaning |
| --- | --- |
| `MAIN-DRIVELINE` | the main loop for laps, AI and rescue |
| `DRIVELINE` | shortcut / alternate route strip |
| `CHECK` | checkline (mesh must be exactly 2 vertices / 1 edge) |
| `LAP`, `GOAL` | special check semantics |
| `OBJECT` | standalone model: gets its own `.spm` + scene.xml entry |
| `NONE` | plain track mesh: merged into `<code>_track.spm` |
| `IGNORE` | skipped |

Items are **empties** with `obj["type"]` = `item`, `nitro-big`, `nitro-small`,
`zipper`, … (see `ItemsExporter` in the add-on).

Checkline extras: `obj["name"]` = group name, `obj["activate"]` = next group name.
The last group activates the literal string `lap`.

---

## 6. Driveline: the "ladder"

A driveline is a wireframe quad strip: rows of **2 vertices** along the racing line.

- rails connect consecutive rows on each side;
- **rungs** connect the two vertices of a row, at every row **except row 0**;
- row 0 therefore has two vertices with exactly **one** neighbour each — the
  "antennas" the exporter looks for. Anything else (a rung at row 0, a closed strip,
  an extra dangling edge) makes the exporter abort with
  *"cannot find the two antennas"*.
- Faces are optional; if present, only between rows 1..N so the row-0 gap survives.
- **Row 0 sits on the start/finish line** and the line between its two vertices *is*
  the lap line. Width = 2 × driveline half-width → make it ≥ the road width there.
- Sample spacing ~3.5–4.5 m (4 m used here → 672 rows for 2.7 km).
- Each driveline (including every shortcut) is its own object; the main one gets
  `type="MAIN-DRIVELINE"` and `activate` = first checkline group.

Self-check that has caught every mistake so far:

```python
def check_antennae(ob):
    deg = {}
    for e in ob.data.edges:
        a, b = e.vertices
        deg[a] = deg.get(a, 0) + 1
        deg[b] = deg.get(b, 0) + 1
    ants = [v for v, d in deg.items() if d == 1]
    assert len(ants) == 2, "driveline %s has %d antennas" % (ob.name, len(ants))
```

The driveline mesh is also what STK uses for AI, wrong-way detection and rescue, so
it must be *on* the racing line, not merely near it.

---

## 7. Checklines, lap counting, and the shortcut trap

### The chain

- One group every ~60 m (`spacing / ds` rows). 60 m also sets the rescue spacing:
  a kart that falls off is dropped back at the last gate, so dense gates = short
  walks back.
- Each gate is a 2-vertex mesh spanning the road: `half = sm["w"]/2 + 1.5`.
- `activate` links them: group *k* activates group *k+1*; the last activates `lap`.
- The lap line (driveline row 0) activates the first group.

### The parallel-route rule (this is the one that bit us)

> A shortcut must have **one gate per group that it bypasses**, sharing the same
> group names as the main-route gates, in the same order.

Why: STK tracks one "current gate" per kart. Crossing the current gate advances to
the next. A shortcut that skips groups leaves the kart's current gate stranded: it
can drive the whole lap, never count it, and stay last.

Implementation that works:

```python
for alt in alts:
    jb, jr = idx(alt.branch_s), idx(alt.rejoin_s)
    span   = (jr - jb) % n
    inside = [k for k, g in enumerate(groups)
              if 1 < ((g["main"] - jb) % n) < span - 1]      # no 4-row margin!
    for j, k in enumerate(inside):
        frac = 0.10 + 0.80 * ((j + 0.5) / len(inside))        # keep off both ends
        groups[k]["alts"].append((alt, int(round(frac * (len(alt.rows) - 1)))))
```

Two subtleties that cost a lap each:

- A margin at the **rejoin** end (`span - 4`) silently drops the last group in the
  span, which is exactly the group the chain stalls on. Use `span - 1` and place the
  member at ≤ 90 % of the shortcut instead.
- Members must be *inside* the branch, not at the merge, or a kart on the main road
  can cross a future group's member early (harmless, but it makes debugging confusing
  because the gate set looks right).

### Gate-width rules

- Gate width = local road width + 1.5 m each side, computed from the **same sample**
  the road ribbon used (including corner widening), so a gate can never be narrower
  than the road.
- The lap line is the exception: it comes from the driveline, so widen the driveline
  (13.4 m for a 13 m road) rather than trying to widen the lap line.

### Validator (catches the shortcut bug without launching the game)

Parse `export/scene.xml` and replay STK's gate logic for the main path and for a
"main + shortcut + main" path. Each path must advance through all groups in order
and arm the lap line.

```python
import json, xml.etree.ElementTree as ET
root = ET.parse('export/scene.xml').getroot()
entries = list(root.find('checks'))
group_of = {i: min(int(x) for x in (e.get('same-group') or str(i)).split())
            for i, e in enumerate(entries)}
nxt = {i: (group_of[int(e.get('other-ids').split()[0])]
           if e.get('other-ids') else None) for i, e in enumerate(entries)}

def simulate(path_ids, tag):
    cur, steps, laps = nxt[0], 0, 0
    for cid in path_ids:
        if cur is not None and group_of.get(cid) == cur:
            steps += 1
            cur = nxt[cid]
            if cur == 0:                 # last gate armed the lap line
                laps += 1
                cur = nxt[0]
    print(tag, "steps", steps, "laps", laps)

# path_ids = ids of every checkline the path crosses, in order
# (segment/segment intersection over the p1/p2 coordinates, y = z element)
```

Diagnostic order when "laps don't count":

1. Does the lap line span the road? (driveline width)
2. Does every group have exactly one member on every path? (validator)
3. Are the gates in ascending group order along each path? (validator)
4. Does the main driveline have `activate` set to the first group?
5. Then, and only then, look at the game.

---

## 8. Materials and textures

The exporters only export a material if it has:

- a node literally named **`Principled BSDF`**, and
- an **Image Texture** node linked to **Base Color**.

The **image basename** becomes the STK material/texture name
(`campus_ground.png` → `<material name="campus_ground.png">`). Missing basenames in
the STK data dir = missing texture warnings at load.

Special props (on the material):

| prop | effect |
| --- | --- |
| `zipper="yes"` + `zipper_duration`, `zipper_max_speed_increase`, `zipper_fade_out_time`, `zipper_speed_gain`, `zipper_min_speed` | `<zipper/>` in materials.xml |
| `reset="yes"` | karts that touch it are rescued (birds) instead of getting stuck — used for pond water |

Materials without special props and without an image are skipped (game uses its
default shader) — that is why the export log prints
"No parameters configured for material 'X', skipping" for every plain material.
That message is harmless.

Practical notes:

- `gen_texture()` style helpers **cache by file existence**; if you change the
  generator you must delete the produced PNG or you will keep shipping the old one.
- Reuse `<assets>/textures/*`: `racetrack_asphalt.jpg`, `racetrack_grass.jpg`,
  `city_asphalt_1.jpg`, `city_grass.png`, `jungleWater.png`, `beige_bricks.jpg`,
  `city_bricks.png`, `city_concrete.png`, `concrete_plain.png`.
- Keep an `_IMG_CACHE` keyed by absolute path so rebuilds in a live Blender session
  do not pile up `image.001`, `image.002`, …

---

## 9. Coordinates, scale, ground

- Blender is **Z-up**; the SPM/scene/quads writers emit `(x, z, y)`. Model normally
  and never hand-swap; a swapped track looks fine in the viewport and is wrong in game.
- 1 unit ≈ 1 m. Kart ≈ 1.5–2 m wide, stock roads 10–15 m wide. A 13 m road plus a
  16 m verge reads correctly at speed.
- **Flat road slabs.** Banking digs the low edge into the terrain grid and grass
  pokes through the asphalt. If you want banking, build the terrain from the road,
  not the other way round.
- Ground rule that fixed "you fall off anywhere and can't get back":

  | zone | height |
  | --- | --- |
  | under the road corridor | road surface − 10 cm (the road skirt seals the lip) |
  | next ~16 m | falls away by only ~30 cm → drivable verge |
  | beyond | blends into the campus base plane over ~22 m |

  The one deliberate drop is the pond; its material has `reset="yes"` so a kart in
  the water is rescued instead of trapped.
- Heightfield resolution ~8 m is enough for gentle campus undulation; anything
  sharper fights the road.
- Every driveline quad needs solid ground under it. Either derive the ground from
  the route samples (what this track does: the terrain follows `ROUTES`), or ray
  cast down along the whole route at build time and assert every hit is the road
  surface (that check found 3,380/3,380 hits in the earlier terrain-driven build).

---

## 10. Export

```python
bpy.ops.screen.stk_track_export(filepath=<output dir>)
```

Requirements: `is_stk_track="true"`, `code` set, both add-ons enabled
(`addon_utils.enable("io_antarctica_scene")`). Output (one dir per track):

```
scene.xml  track.xml  quads.xml  graph.xml  materials.xml
<code>_track.spm     (+ one .spm per OBJECT-tagged model)
screenshot.jpg       (the exporter renders it — usually replace it)
<every used texture>.png/.jpg
```

`track_version` must be an int (7). `scene.xml` holds the checkline block; the gate
ids are assigned in object-creation order, and `other-ids` lists **all** members of
the next group — which is how parallel routes work.

Install = copy that directory to
`~/.local/share/supertuxkart/addons/tracks/<track_id>/`, then
`supertuxkart --track=addon_<track_id>`.

The menu thumbnail is `screenshot.jpg`. The exporter's own render is usually a flat,
unlit-looking shot; rendering a proper 1024×768 aerial in EEVEE and overwriting the
file is worth it, but note a rebuild re-exports it — re-copy after each export.

---

## 11. Testing: what works, what lies

### The one reliable automated test

```bash
supertuxkart --profile-laps=1 -N --track=addon_<id> --laps=1 \
             --ai=tux,gnu --no-graphics
# exit code 0 = race finished, then:
[verbose] profile: konqi Skidding 1 1 170.42 15.75 42.00 3.96 0 0 ...   # time avg top skid rescues
```

`--profile-laps=N` puts the **player kart under AI control**, so the race can
complete with nobody at the keyboard, and it prints per-kart telemetry at exit:

`start_position end_position time average_speed top_speed skid_time rescue_time
rescue_count ...`

Use `rescue_count == 0` and a lap time close to `lap_length / average_speed` as the
gate. `rescue_count > 0` means a kart went somewhere it could not recover from.
Absurdly large `time`/`explosion_time` values mean a kart sat stuck for a long time.

Caveats:

- **`--aiNP=` with no player kart segfaults** at race start in this build (stock
  tracks too). Always keep one player kart (`--aiNP=` with a player is fine, or
  `--ai=tux,gnu`).
- **`--benchmark` ignores `--track`** and plays a stock replay — it segfaults with
  the aiNP crash and proves nothing about your track.
- `--check-debug` is rejected; `--track-debug` / `--ai-debug` are accepted.
- Headless still costs real time: ~170 s of race time per lap plus startup, and the
  sim can run slower than real time on a busy box. 1 lap ≈ 3–4 min here; 2 laps can
  exceed a 15-minute timeout, so test 1 lap and trust the chain validator for the
  rest.

### Windowed capture on this desktop (gamescope/Xwayland)

- `ffmpeg -f x11grab` of `:0` gives black frames; **`SDL_VIDEODRIVER=x11`** plus
  `import -window <xid>` works.
- Find the window id with `xdotool`/the small helper in `/tmp/opencode/xkey.py`
  (it also sets input focus and sends keys via XTest, which is enough to poke a kart
  down a straight).
- **FPS changes the physics speed.** At 3–20 FPS the race clock advances slower than
  wall time, so a screenshot taken after 5 minutes may still show lap 1 of 2 — that
  is the box struggling, not a broken track. Never diagnose lap counting from
  wall-clock screenshots.
- `artist_debug_mode` in `~/.config/supertuxkart/config-0.10/config.xml` adds a
  stats overlay (poly count, complexity) and disables LOD shortcuts (visible
  complexity jumped to 114 k); switch it back off after measuring.

### Shell hazards

- `pkill -f "supertuxkart"` matches **the agent's own command line** if the same
  command also launches the game → the shell kills itself (exit 143). Use
  `pkill -x supertuxkart`, in a command that does not also contain the launch path.
- A killed `timeout` process still leaves the game running; check
  `pgrep -x supertuxkart` before starting another test, otherwise you are measuring
  two races' worth of CPU contention.

---

## 12. Building a track from a real-world map

Two approaches were tried; the difference matters.

### OSM fit (tried, abandoned here)

Digitise the route from a marked map, fit an affine georeference to OSM, snap the
route to OSM roads, extrude OSM building footprints. It fails badly when the map
artwork and OSM disagree: footprints landed 30–60 m off the drawn buildings and
snapping dragged the route onto service roads. If the artwork is the requirement,
do not georeference to OSM at all.

### Artwork IS the geometry (what shipped)

Pipeline (`tools/mapart.py`):

1. **Classify** colours on the printed map: building tan, road white, parking grey,
   lawn pale green, rough grass olive, water blue, red markup = unknown.
2. **Mask the printed furniture** (frame, title block, legend inset, compass, scale
   bar) and drop facility icons + label speckle by component size.
3. **Inpaint** everything unknown by iteratively growing the nearest known class —
   this removes the red pen and the text so they do not become geometry. Restrict
   the inpaint classes for the frame/legend region (greens only) or the campus
   grows a tan border.
4. **Trace the red stroke** with no snapping: extract red pixels, order the stroke,
   Douglas–Peucker simplify, Chaikin smooth, then relax the minimum radius to
   ~13 m (a ribbon cannot corner much tighter than its own width). Fidelity achieved:
   mean 0.61 m / p90 0.80 m to the pen stroke.
5. **Extract buildings** as tan blobs ≥ 45 m²; height heuristic
   `h = clamp(1.45·sqrt(area), 5, 26)` gives sensible 2–8 storey blocks.
6. **Bake one ground texture** from the classified artwork, world-aligned, and give
   the terrain mesh UVs that map exactly that rectangle. Roads, lots, paths and ponds
   then line up with the buildings by construction, and no road decals are needed.
7. Hand the paving cells to the dressing pass so trees never grow out of tarmac.

No scipy/cv2/skimage here: connected components (run-length + union-find),
contouring and simplification are all hand-rolled with numpy + PIL. A
0.5 s/pass component labeller is enough for a 1200² map.

### Building placement vs. the racing line

- Test the **footprint edges**, not the centroid: a big building can have its middle
  25 m from the line and still overhang the road.
- Refusing anything within 12 m of the racing line threw away 20 of 116 real campus
  buildings. Better: **slide** the footprint away from the line until it clears, and
  if the gap between two close route branches is too tight, **shrink** it
  (0.85 / 0.72 / 0.6 / 0.5 scale steps), and only then drop it.
- A tree scatter of ~1 per 500 m² with 1.3k trees reads as a campus; keep them
  ≥ 24 m from the racing line and out of the paving grid / footprints / water.

---

## 13. Playtest checklist for the human

1. Laps count on the **main loop** and once through **each shortcut**; position
   changes when you pass someone.
2. No "wrong way", no rescue loop, no kart stuck at a merge.
3. Road edge: you can leave the road onto the verge and drive back on anywhere.
4. AIs finish; nobody ends up in last place doing laps.
5. Console (or `~/.config/supertuxkart/config-0.10/stdout.log`) has no
   `Cannot find texture`, driveline or checkline warnings.

---

## 14. Failure modes

| Symptom | Cause |
| --- | --- |
| "Driveline not found" | main driveline missing `type="MAIN-DRIVELINE"` |
| "cannot find the two 'antennas'" | rung edge at row 0, closed strip, extra dangling edge |
| "Main driveline missing, using first driveline as main!" | tag typo (needs MAIN-DRIVELINE / MAINDRIVELINE / MAINDL) |
| Laps never count, kart stays last | a group is missing a member on the path taken (shortcut!), or the lap line is narrower than the road |
| Lap counts on the main loop but not via a shortcut | shortcut has only one paired gate instead of one per bypassed group |
| Lap counts backwards / "wrong way" | driveline row order reversed vs. the direction of travel |
| "does not activate any checkline" warning | `main_dl["activate"]` not set / group name typo |
| Karts rescued to weird places | gates too sparse or not crossing the road; rescue uses the last gate |
| Karts fall through the road | no terrain under the driveline quads, or quads below the surface |
| Grass through the asphalt | banked road slab digging into the terrain grid |
| Black/missing textures | image basename not resolvable in STK data; use stock textures or copy in |
| Menu thumbnail looks stale | `screenshot.jpg` from the exporter; replace it after each export |
| Kart spins/bounces at a corner | corner radius near or below the road width: the ribbon folds into itself |
| AI karts cluster and stop | a kart parked in a choke point, or a shortcut graph edge that leads nowhere |
| Export traceback | read the traceback literally; it names the object and the property |

---

## 15. Quick reference: the commands used in this project

```bash
# rebuild + export from source
cd tracks/umbc_campus && blender -b -P build_track.py

# headless drivability + lap-time test (1 lap, ~3 min)
supertuxkart --profile-laps=1 -N --track=addon_umbc_campus --laps=1 \
             --ai=tux,gnu --no-graphics

# windowed capture (Wayland/gamescope safe)
SDL_VIDEODRIVER=x11 setsid nohup supertuxkart --windowed --screensize=1024x600 \
  --track=addon_umbc_campus --profile-laps=1 --laps=1 >/tmp/stk.log 2>&1 &

# install the export as a user add-on
cp tracks/umbc_campus/export/* \
   ~/.local/share/supertuxkart/addons/tracks/umbc_campus/

# stop a stray game safely (does not match your own command line)
pkill -x supertuxkart
```

QA images worth producing every build (they caught both playtest bugs): route drawn
over the source map (`ref/overlay.png`), every gate drawn over the map
(`ref/checks_overlay.png`), a top-down render of the built scene, and a kart-height
render down the start straight.
