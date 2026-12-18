# Track Brief + Design: umbc_campus "Retrievers on the Hilltop"

## v7.8: a wide line no longer costs a lap (2026-12-09)

Feedback that drove this pass:

> *"there are scenarios when if you go a bit off path, you miss an entire loop
> and fall behind everyone else"*

### What was actually happening

A gate is only triggered when the kart's **frame-to-frame segment crosses the
finite p1–p2 segment** (`CheckLine::isTriggered` → irrlicht
`getIntersectionWithLimitedLine`, inclusive of the end points). And the lap line
is only **re-armed when the last group in the chain fires** (`CheckLap` needs
the line active + `isOnRoad` + first 10 % of the lap). So one gate missed
anywhere on the lap means *the lap never counts again* (exactly "I missed an
entire loop"), even though nothing else in the game punishes going wide: the
verge is drivable on purpose and only the pond rescues.

The gates were sized from the asphalt (`w/2 + 1.2 m`). In the 7 m one-lane dip
that is ±4.7 m, so a line 3.6 m off centre was already outside the gate.

### Fix 1: gates span the drivable corridor

`asphalt_gate_extent()` now unions the tarmac measurement with
`±(road half width + GATE_VERGE)`, `GATE_VERGE = 12.0 m` (the distance a kart
can be off the road and still be on the 30 cm-drop verge the ground rule
provides. Only a kart properly out in the grass can miss a gate now. The
asymmetric junction walk and the 30 m cap stay, so a gate next to a wide
junction grows on the wide side only. 5 gates reach past the verge (junction
tarmac): `c008 3.5→30.0 m`, `c021 8.0→30.0 m`, `c021_east 5.0→21.9 m`,
`c032 4.8→30.0 m`, `c033 4.7→21.4 m`.

Widening alone is not enough on its own: a kart sent into the grass by a
bump or a birded rescue can still skip one plane. Hence:

### Fix 2: the chain tolerates one miss

`thicken_check_chain()` (in `tools/stkexport.py`, shared by both tracks)
post-processes the exported `scene.xml`: every structure's `other-ids` arms the
**next two** groups (ring order taken from the exporter's own chain), instead of
only the next one. One missed gate is then skipped over and the chain continues;
**two in a row still stop it**, so cutting a whole section out of the lap is
still caught. `same-group` is untouched, so triggering a shortcut's parallel
member still retires the main-route member, so route order cannot break
(`CheckStructure::trigger` only deactivates its own group and activates the
listed ids).

### Fix 3: the build now proves it

`tools/checkqa.py` replays the game's state machine over the **exported**
`quads.xml` + `scene.xml` (real activation rules: only the active structure
triggers, `other-ids` arm, `same-group` deactivates, the lap line needs
armed + on-road + first 10 % of the lap). `do_export()` calls it and **refuses
to export** if any line loses a lap. Lines tested per build:

- racing line, ±2…±14 m parallel lines (ramped in over 60 m, like a real drift);
- apex-cutting lines ±4…±12 m, scaled by curvature (straights untouched);
- both alternate routes (the east shortcut and the roundabout bypass), each
  ±4…±12 m;
- **single excursions** 10 m (inside the corridor) and 26 m (properly in the
  grass, misses a gate outright) at 50 positions around the lap (50 excursions
  at 26 m: **49/50 survive** (the single one is the start line itself, where the
  excursion is ramped in and no gate is skipped). For comparison the same
  excursions with the old single-group chain: 38/50 at 20 m, **2/50 at 26 m**;
- every gate spans road + 12 m verge, no gate end comes within 2 m of another
  part of the lap (>150 m away along the track; the closest main-loop approach
  more than 200 m apart along the loop is 127 m), no gate end touches a
  neighbouring corridor (which could arm a group early), and no lap can count
  before the line has actually been driven.

### v7.8 verification

- Build clean: 1,503 rows / 3,003 m, 49 groups / 56 checklines, 3 drivelines
  with antennae=2, exporter clean, no missing textures.
- `checkqa` on the export: **97 test lines, every one completes the lap**, gate
  coverage, gate reach, gate clearance and the early-lap check all pass.
- Headless AI (`--track=addon_umbc_campus --ai=tux,gnu,konqi --profile-laps=2
  --no-graphics`): **2 laps in 223.8–230.5 s, 0 rescues, every lap counted**, no
  checkline, driveline or texture warnings in the log.
- Installed to `~/.local/share/supertuxkart/addons/tracks/umbc_campus/`
  (track id `addon_umbc_campus`).

## v7.7: clean shortcut fork, junction-wide checklines, detailed trees (2026-12-09)

Feedback that drove this pass:

> *"on the umbc map, at the point where the shortcut branches off the shortcut
> road appears in the middle of the main road and it looks odd. there is a place
> where if you don't go through the road exactly, you can have it registered and
> fall behind other people even if you didn't cut anything. i also want more
> detailed trees"*

### The fork paint

The shortcut centreline starts and ends *on* the main line, so its first and
last ~25 m lie inside the main carriageway. They were built at full width, which
stamped a second, narrower road with its own edge lines and centre dashes across
the middle of the boulevard (the "shortcut appearing in the middle of the main
road".

- **Tapered mouths.** `build_alt` now ramps each alt strip from **30 %** of its
  width at the first row to full width over **26 m** at both ends. The paved
  surface is the union of the strips, so the taper *is* the junction throat and
  there is no wedge of extra asphalt at the mouth.
- **Paint only where there is verge.** `build_alt_detail` draws an edge line
  only where the tarmac just outside the line is *not* road (and the row centre
  is clear of the main corridor); centre dashes are suppressed inside the main
  corridor. Shortcut markings fell from 2×107 + 21 quads to **46 edge segments**
  + 21 dashes, and the fork/rejoin now read as one road splitting and merging.

### The registration miss

Not a shortcut problem: checkline gates were sized `road width / 2 + 1.5`, but
at a junction the drivable surface is the **union of the strips**; the shortcut
fork/rejoin, the dip entry (Center Road meeting Hilltop Circle) and the
roundabout approaches are 20-35 m of asphalt while one strip there is 7-16 m. A
kart on a normal wide line at those planes passed outside the segment, so its
checkpoint group never advanced and it was scored a lap down without cutting.

- `build_checklines` now sizes every gate from the real tarmac at that section:
  the pavement strips that cross the gate plane (main, both alts, the
  roundabout rings and all 230 joining roads) **plus** a contiguous walk of the
  finished surface, so junction triangles and side-street mouths are included.
- The extent is **asymmetric** and capped at 30 m, so a gate next to a wide
  junction grows only on the wide side instead of reaching 30 m into the verge
  on the other.
- 12 gates widened, e.g. `c008 5.0 → 30.0 m`, `c017 5.0 → 15.4 m`,
  `c032 6.3 → 30.0 m` (roundabout entry), `c021_east 6.5 → 21.9 m`.
- **Verification** (replays the real geometry through the check objects and
  validates the activation chain): main line, shortcut line, roundabout line and
  ±4 m sloppy lines all cross **all 49 groups with 0 chain breaks and no group
  crossed twice**. Only the ±6 m test lines break, and only through the 7 m dip,
  where 6 m off centre is genuinely off the road. *(Superseded by v7.8: the
  verge is drivable on purpose, so that "genuinely off the road" line is
  exactly the reported "I missed a whole loop" case.)*

### Trees

- **Silhouette.** The single ellipsoid canopy is replaced by a cluster of
  **4-6 lobes** at staggered heights plus a core mass and two crown clumps, all
  individually roughened, so the outline is scalloped instead of a green ball.
- **Structure.** Root flare, two-segment trunk, and 4-6 tapered limbs running
  from the trunk *into* their lobe (tips kept inside the foliage so no branch
  spikes out).
- **Conifers** went from 4 well-separated cones to **7 tightly overlapping
  tiers** with azimuth wobble, on a tapered trunk; pine and spruce are wider and
  shorter so they no longer read as black spikes.
- **Textures** regenerated at **512 px** (`tools/gentex.py`): a tileable leaf
  mask draws ~4,200 individual elliptical leaves plus a finer clump layer, so a
  canopy 3 m away shows leaves rather than noise. Leaves and needles are
  brightened ~20 %; needles are now smooth-shaded like the canopies.
- Cost: props went from ~400k to **720k faces** (`leaf_dark` 257k, ground 145k);
  the exported `umbc_campus_track.spm` is 39 MB.

### Verification

- Build: 1,503 rows / 3,004 m, 49 check groups / 56 checklines, 230 joining
  roads, exporter clean, no missing textures.
- Headless AI (`--profile-laps`, `--no-graphics`): **1 lap 111-117 s, 0
  rescues**; **2 laps 219-223 s, 0 rescues**, both laps counted, no checkline or
  driveline warnings.
- QA renders in `/tmp/opencode/v77` (fork/rejoin top-down + kart-eye, gate
  coverage, tree close-ups); `screenshot.jpg` re-rendered from the new build.

## v7.6: narrower roads, a real one-lane dip, every junction re-checked (2026-12-08)

Feedback that drove this pass:

> *"The roads are still not correct. I would like them to be thinner,
> especially in front of the true grits area which is a single-lane
> single-direction road, and for the roads that connect to the loop all be
> present and accurate."*

- **The dip was never actually narrow.** `tools/osmworld.py` wrote
  `ref/loop.json` after rotating the loop points so index 0 is the start
  line, but it did not rotate the parallel `widths` array. The 13 m campus-dip
  widths therefore landed on the **north arc** (the start straight) and the
  road past True Grit's stayed at the full 20 m boulevard width. The widths are
  now rolled with the points, and the dip mask is recomputed against the
  rotated centreline: the narrow zone is the Center Road + Poplar Avenue chain
  again, indices 164-391, contiguous.
- **Thinner.** The dual carriageway is now **16 m** (the real Hilltop Circle
  is two 6.5 m carriageways plus a median, not a 20 m motorway), and Center
  Road / Poplar Avenue are **7 m**, a true single-lane campus street. Width
  gradient limiting is loosened from 0.10 to 0.30 m per 2 m row so the 16 -> 7
  drop is a ~60 m junction taper instead of being smeared over half the dip.
  The whole loop now stays between 7.0 and 16.0 m.
- **One-way paint.** Centre dashes are suppressed wherever the row is narrower
  than 12 m, so the dip reads as one lane in one direction instead of a
  two-way street. Edge lines, sidewalks and junction paint are unchanged.
- **Connector roads.** Mouth trimming is a 1.0 m tuck (was 1.5 m), which keeps
  the seam hidden without letting a 5 m side street punch 1.5 m into a 7 m
  lane. With the narrower asphalt the build now keeps **230** OSM roads
  (was 227); only the three Center Road/Poplar way segments that the race loop
  itself follows and the two 8 m median crossovers (fully under the ribbon)
  are dropped. The build now prints `[net]` totals plus any mouth under 6 m,
  so a missing connector can be spotted from the log.
- **Verification.** 1,503 rows / 3,004 m. Headless 1-lap profile with three
  AI karts: **106.3 / 111.8 / 113.9 s, 0 rescues**; 2 laps: **217.5 / 220.0 /
  223.0 s, 0 rescues**, both laps counted. No missing-texture, driveline or
  checkline warnings. A 13,527-ray sweep over the whole racing corridor puts
  the first hit **6 cm below** the road at worst (0 intrusions). Exporter
  clean; QA renders in `/tmp/opencode/v73` (top-down + kart-eye through the
  dip).

## v7.5: real lawn texture, full-width closures, buried foundations (2026-12-07)

Feedback that drove this pass:

> *"add much more texture to the grass"*
> *"i want the barricades to block the whole way, currently they're small and can
> be driven past"*
> *"there's also an apartment to the right of the road the moment before you turn
> to the road in front of true grits, and the apartment has a gap between it and
> the ground."*

- **Grass.** The lawns were a 256 px stock texture tiled every 12 m, which read
  as one flat green sheet. `tools/gentex.py` now builds seamless 1024 px sets:
  broad patches, clump noise, mottling and a stretched blade grain, plus irregular
  straw patches: `grass_lawn`, `grass_meadow` (clover flowers, deeper green),
  `grass_dry` and mow-striped `grass_field`. Fixed `tile_noise`'s bilerp corner
  order, so the tile genuinely wraps (the old code crossed the two gradients and
  left a seam). The ground tiles grass at ~7 m instead of 12 m, large flat faces
  pick the meadow material from a ~90 m noise mask (24,491 triangles), and steep
  banks get the dry set. Added 846 tall-grass tufts along the verges and
  fallen-leaf drifts under the autumn trees, so the lawn has relief at kart
  height and the tiling no longer reads.
- **Barricades.** `_barricade()` had its width and tangent swapped: one 8.5 m
  board laid *along* a single 6.5 m carriageway of the 13–20 m racing surface,
  so karts drove past either end. It now spans the full closed corridor
  (22.8 m / 8 panels) across the lateral axis, with three striped rails, a post
  at every joint sunk to the ground, a cone taper on the closed side and the
  ROAD CLOSED / DETOUR boards at both ends. Width is measured from every
  carriageway end of Hilltop Circle inside 42 m, not from one lane.
- **Foundations.** Buildings took the ground height at the footprint centroid
  and buried the plinth 2.5 m, so any hillside building hung in the air on its
  downhill side: the apartment row on the west side of Center Road (Breton,
  Deep Creek, Sideling, Casselman, Elk, Pocomoke) is exactly that case. The
  plinth is now measured from the lowest ground anywhere under the footprint
  (vertices, edge quarter points and centroid) and buried 1.8 m below it.
  307 hillside footprints were corrected; the 14 footprints that sit on
  map-edge DEM artefacts (>14 m step) are skipped instead of getting a 40 m
  plinth. A build-time `[buildings]` report prints the worst pre-fix gaps.
- **QA.** `tools/qa_render.py` renders the current feedback set (kart-eye lawn,
  Center Road descent, apartment row, both closures from three angles) and saves
  `/tmp/opencode/umbc_qa.blend`, so camera iteration is a 25 s render instead of
  a full rebuild.

## v7.4: flush shoulders, complete roundabouts, Lot 3 cut

- **Course.** Medium-difficulty 3.01 km race loop, approximately two minutes per
  lap. The route still follows the campus grades and the Center Road and Poplar
  Avenue detour.
- **Recovery and alignment.** Asphalt, parking and grass use a single triangulated
  surface. Adjacent materials share vertices along road edges, eliminating the
  vertical road skirts. The grading carries the road elevation onto the verge
  and tapers back into the campus terrain. Parking and roadside props sit on the
  finished surface, with clearance checks at the junctions and alternate routes.
- **Roundabouts.** OpenStreetMap ways that share endpoints are combined before
  fitting the circle. This yields seven rings, including the main campus
  entrance and the smaller service roundabout connected to it. The main race
  follows the northeast arc at the entrance. The southwest arc has its own
  driveline, and both have parallel checks where required. The entrance island
  retains the UMBC monument and has planted edges and yield pavement markings
  on the approaches. The entry curve was widened and the nearest boost moved
  away from the approach after the first race runs.
- **Shortcut.** A signed 10 m-wide cut crosses Lot 3. It saves approximately 84 m
  between the actual graph connections. Both ends blend into the main road and
  the shortcut has its own driveline and six parallel lap checks.
- **Detail.** Added planted verge beds and fuller shrub clusters. The track
  selection image shows the rebuilt entrance roundabout.
- **Verification.** The 1,698 exported quads have consistent winding. All
  49 checkpoint groups replay in order on the main route, the Lot 3 cut and the
  outer roundabout route. All 15,327 race-route surface samples and all 7,560
  ring samples hit asphalt. In six three-lap profiles on the system STK build
  (three normal races and three time trials), four karts finished every run
  without a rescue. The exported files are installed as `addon_umbc_campus`.

## v7.3: 3-second drive-through, shortcut, roundabout ring, real side roads (2026-12-06)

Feedback that drove this pass:

> *"take a screenshot every three seconds along the map ... add 1-2 shortcuts
> ... the roundabouts fixed, currently you only cross it on one side, it should
> be possible to go from both sides ... the roads extending off the track to
> exist, the real roads, just not have them be paths that you should go on."*

### The 3-second pass
`tools/shots.py:sequence(20 m/s, 3 s)` renders one frame every 60 m of racing
line (50 frames / 3,005 m).  Reviewed as contact sheets plus the suspicious
frames full size.  Found and fixed:

- **side roads stopped at the sidewalk.** `road_rows` trimmed to the nearest
  OSM node with a `hw + width/2 + 0.8` margin, so a mouth could stop 1-20 m
  short; many short junction stubs were then dropped (`L < 8 m`).  The trim now
  interpolates the exact crossing at `hw - 0.35` (mouth tucked 4 cm under the
  loop), and stubs down to 2.5 m are kept: **220 → 227 roads**, Park Road and
  the other real junction mouths now meet the track.
- **crosswalks with no road / stop signs facing the wrong way.**  The zebra is
  painted on the sidewalk line 2.4 m out (not on the tarmac) and the stop sign
  now faces the side-street approach (it read mirrored from the side road).
- **bus shelters** used the dark navy curtain-wall texture; they are light
  glass now.
- the dark blobs/sticks on the asphalt are lamp/building shadows, manholes and
  tar seams (re-rendered with the props hidden); the white road glare is the
  low Blender sun on the asphalt shader, not the track material.

### Shortcut 1: the east service cut
A 10 m asphalt service road from s = 998 to s = 1,370 across the east parking
deck (the only interior cut on the convex loop with real savings): **232 m of
new road vs 372 m of loop, ~140 m shorter**.  It has its own `DRIVELINE`, edge
lines and centre dashes, a yellow `SHORTCUT →` sign on the approach
(`sign_shortcut.png`), and **6 parallel checklines** (c016-c021) so a lap still
counts when you take it.  Cars/stalls/aprons are cleared off it (`race_clear` +
the new alt rows enter the terrain/tree avoid grids).

### Shortcut 2: the roundabout far side
The circuit only grazes the campus-entrance roundabout at (-270, -405), so the
island had asphalt on one side only.  There is now a **full 8.5 m drivable ring**
around the island (r 10.75 → 19.25) at the loop's height, with the far side
covered by its own `DRIVELINE`; the existing monument stays on the island.  The
ring is welded into the main graph (`graph.xml`: edge 1004→1629 … →1007), so a
kart can go either way round the island and stay on road.

### Verification
- exporter clean, 49 groups / 55 checklines, 227 roads, 50 material meshes;
- checkline replay over the exported geometry: **main 49/49, shortcut 49/49,
  roundabout 49/49 groups in activation order, no repeats**;
- ray sweep over the full asphalt (main, shortcut, ring): only road/paint
  hits; 2 samples at the shortcut's outer edge are 8 cm of grid interpolation;
- shortcut cleared of parked cars (whole-footprint `race_clear` test retained);
- build: 1,503 rows / 3,004 m, 5 boosters, 4 signals, 1,263 cars;
- headless 1-lap profile (3 AI karts): 110.5 / 112.6 / 115.0 s, 1 racing
  rescue (gnu), no missing-texture, driveline or checkline warnings.

## v7.2: rescue points, road polish, real trees (2026-12-06)

Playtest feedback that drove this pass:

> *"the reset points are too far away from each other, if you go off track you
> get set back a huge amount, there are a bunch of visual bugs in the road, and
> the trees are super low poly, and the green doesn't even touch the trunks.
> increase the overall quality."*

This pass builds on v7.1 (full-width boosters, parking stalls, traffic signals).

### The reset-point problem was the driveline, not checkline spacing
STK's rescue does **not** use checklines: `LinearWorld::getRescuePositionIndex()`
rescues to `TrackSector::rescue()` (the last *valid graph node* minus two
predecessors. There is one graph node per **driveline quad**, and a node is only
valid while the kart centre is inside that quad (`findRoadSector`). The driveline
was a fixed `loop.half - 0.6` = 9.4 m half width while the tarmac is 13-22 m
wide, so an outside line on a widened corner was *off road*; the last valid node
could be a corner (or a whole grass excursion) behind the kart. That is the
"set back a huge amount".

- driveline half width is now **per row**: `min(w/2 + 1.2, 12.8)` m, so the whole
  asphalt plus a small shoulder counts as on-road and the last valid node
  follows the kart;
- row spacing **4 m → 2 m** (1,503 quads), which halves the rescue step (two
  predecessors) from 8 m to **4 m** and removes 4 m chords on the 8 m hairpins;
- checkline spacing stays 60 m (they gate laps, they do not place rescues).

### Road visual bugs (all verified gone)
| was | now |
| --- | --- |
| stock `racetrack_asphalt.jpg` has white lane lines baked into its top/bottom rows; tiling it painted **ghost stripes** across the road | seamless `asphalt.png` (gentex), world-scaled UVs |
| hard width cap + 0.25 m rounding made adjacent rows differ by **up to 1 m** → stepped kerb | soft-min cap, 40 smoothing passes, gradient limit: max step **0.18 m**, no step > 0.3 m |
| terrain could sit **0.42 m above the tarmac** at road edges (a graded road lifted the ground) | `ground_at` uses only the closest roads (0.75 m), the loop wins in its own corridor, 10 cm extra clearance under the slab; ray test **0 intrusions / 27,999 samples** |
| 0.5 m kerb cliff around the lap + a floating 1 m concrete apron | ground 0.25 m under the road, apron removed |
| parked cars / stall paint / lot polygons **on the racing surface** | nothing within `w/2 + 4 m` of the loop; ray test hits only road, paint, zipper |
| random `pav_asphalt` rectangles across the road | removed; thin road-aligned tar seams |
| sidewalks deleted on narrow sections by a constant-width test (pale stubs on the grass); short side-road fragments | local-width test; fragments < 16 m dropped |
| gantry banner at **absolute z = 5.15 m**, i.e. buried ~70 m under the real start line | banner, beam and legs are relative to the road surface |
| per-face 76 % grass threshold → 6 m checkerboard | dry grass only on banks (slope > 10 %) |

### Trees
- canopies were 7-segment/3-ring blobs whose lowest ring sat above the trunk top
  (sky between green and wood); conifer cones started 12 % of their height above
  the trunk.
- now the trunk is tapered and runs **into** the flattened canopy underside; two
  lobes break the silhouette; broadleaf canopies are 10 seg x 5 rings (8 x 4 for
  small trees); conifers are 4 closed, overlapping 10-segment tiers.
- new 256 px clumpy leaf textures (value-noise octaves) and 3.3 m UV tiling
  instead of 7.7 m. 1,527 trees, one mesh per material, 322 k prop faces.

### v7.2 verification
- build: 1,503 rows / 3,004 m, 49 check groups, 5 booster zones (65 rows),
  1,263 cars, 4 signal poles, exporter clean, 30 textures;
- 27,999 downward rays across the full road (1 m lateral every 2 m): **every
  first hit is the road**, 0 intrusions;
- headless profile (`--profile-laps=1 --no-graphics --ai=tux,gnu`):
  **1 lap 108-115 s, 0 rescues**; 2 laps 217/225 s, 0 rescues, laps count once;
- QA renders in `preview_v7_*.png`; menu screenshot re-rendered from the new
  scene (`screenshot.jpg`, 1280x640).

## v7.1: screenshots, full-width boosters, parked cars, traffic signals (2026-12-06)

Feedback that drove this pass:

> *"open the track at random points and take screenshots, then find the visual
> issues and fix them. i'd also [like] the speed bumps to cross the whole track,
> and the cars need to be actually up against the curb, not in them. there needs
> to be stoplight where there are actually stop lights on campus."*

### Boosters cross the whole road
The painted chevron pads were 7.5 m of a 20 m road, so a kart had to choose
between the boost and the racing line.  They are now `min(width) - 1.6` m wide
(curb to curb, just inside the white edge line).  5 zones / 65 rows on the
straights; the zipper physics covers exactly the painted pad.

### Parking rebuilt: stalls that fit, rows that follow the lot
The old stall grid was axis-aligned (2.3 x 2.6 m) and a car is 4.3 x 1.78 m, so
every car overhung its stall, the row 3.1 m behind it, and the curb at the lot
edge; on a diagonal lot the whole row was 45 degrees to the aisle.

`build_parking_detail` now:

- aligns rows with the lot's longest perimeter edge (the aisle), car length
  square to it;
- uses 2.7 x 5.4 m stalls on a 6.4 m row pitch (0.55 m bumper clearance at the
  curb, 2.1 m between facing rows);
- tests the **whole car footprint** against the lot boundary, the ponds and the
  racing surface (`LOOP.half_width_at + 0.8`), so nothing parks on grass,
  sidewalk, curb or tarmac;
- paints a divider on every stall and spreads 40 occupied stalls evenly over
  each deck; **1,263 cars**, minimum centre distance 2.62 m (no overlaps).

### Traffic signals where the campus actually has them
OSM has four `crossing=traffic_signals` crossings in the campus core, all at the
Hilltop Circle / Hilltop Road junction (two of them cross the circuit, one per
carriageway).  Four US-style mast-arm poles are built there: 6.55 m pole on the
verge, 5.2 m arm over the inner lane, three-lamp head (red/amber/green,
`lamp_*.png`) facing the approaching direction.  No other junction gets a
signal, because the real campus has none.

### Screenshot pass
`tools/shots.py` renders drive-eye views at `frac` of the lap, plus oblique
aerials (`shoot_top`) for lots/kerbs.  18 random + targeted frames were checked;
the only real defects found were the narrow boosters, the parking layout and the
missing signals.  The dark blobs/streaks on the road are lamp-post and building
shadows (verified by re-rendering the same spots without the props) and the
manhole/tar-seam decals, not geometry.

### Verification
- exporter clean; `asphalt.png`, `lamp_{red,amber,green}.png` in `export/`;
- 1,503 driveline rows / 3,004 m loop, 49 checklines, 1,263 cars, 4 signal poles;
- no car centre within 9 m of the racing centreline; boosters full width;
- headless build passes `assert` antenna + export, 321,696 prop faces.


### v6b: roundabout / barricade / lap fixes verified (final playtest build)

- **Roundabout (SW):** the loop now sweeps the roundabout in the travel
  direction with a *single* raised kerbed island (radius ~10 m inside the 22 m
  racing ribbon), no folded ribbon and no bypass ring overlapping the racing
  surface.  A bypass ring is only built when it physically fits inside the
  ribbon (it does not here, so it is skipped rather than z-fighting).
- **Roadblock:** striped barricades + cones + ROAD CLOSED/DETOUR signs sit at
  both ends of the closed NE corner of Hilltop Circle; the racing line turns
  into Center Road toward True Grit's in front of them.
- **Lap counting:** first checkline 70 m *after* the lap line (was on it, which
  swallowed the crossing and doubled every lap).  Headless: 217 s per lap,
  **0 rescues** with the broken east shortcut disabled.
- **Pickups:** 12 evenly spaced rows of 3 across the road + 6 nitro rows in the
  gaps; minimum pickup separation 6.2 m (nothing stacked).
- **Boosters:** painted chevron pads, curb-to-curb, arrows along the direction
  of travel; 5 zones, none on the start checker.
- **Road artifacts:** the folding was the loop doubling back around the
  roundabout; the wide-crosswalk zebras across the racing line and the radial
  edge-line sunburst at the small roundabout are gone.  Verified: 0 reversed
  tangents, 0 flipped adjacent road quads, no terrain poke-through.
- **2 m sampling** (ROAD_DS=2) for the driveline/road edges, width gradient
  limited so the kerb is a clean curve.
- Parked cars only in paved lots (lots now paved out to 470 m from the line).

## v6: the official path, correct laps, clean road (2026-12-06)

Playtest feedback that drove this pass:

> *"you didn't get the roundabouts correct, there should be a road block at the
> intersection where you have to turn into the circle that goes to true grits,
> the road has a bunch of weird artifacts, you have to do the lap twice for it
> to count as one lap, the powerups are not evenly spaced and often stacked,
> and the speed boost areas are facing the wrong direction."*

### The route now follows the marked official path
The hand-drawn route does not simply circle Hilltop Circle: it cuts the north-east
corner and dives in **past True Grit's along Center Road and Poplar Avenue**.
`tools/osmworld.py` now splices that 672 m chain of real OSM ways into the ring:

- the ring (average of the two one-way carriageways) for the rest of the campus;
- `Center Road` south from the Hilltop Circle junction, then `Poplar Avenue`
  east in front of True Grit's, then back onto Hilltop Circle;
- loop 3,003 m, 20 m wide on the boulevard and 13 m through the campus dip.

### Roundabout and road fixes
- **The SW roundabout doubled back.** Replacing the closing chord with an OSM
  roundabout arc picked a direction at random on a "peanut" (two arcs sharing
  both end nodes), so the loop folded through itself and the ribbon folded too.
  The chord is now replaced with a *circle sweep around the big roundabout in
  the travel direction* (spiral entry/exit lanes), verified: zero reversals,
  zero flipped adjacent road quads.
- **Stray white spokes** around the small roundabout were the approach roads'
  edge lines converging on it; network roads now stop at a roundabout's outer
  edge and crosswalks/stop signs stay 26 m clear.
- **Crosswalks are painted on the side roads**, never across the 20 m racing
  surface (the old ones read as giant zebras at every junction).
- **Raised kerbed islands** (grass + 30 cm kerb + shrubs) replace the flat green
  discs; no island is ever placed on the racing surface.
- **Roadblock at the dip:** the NE corner of Hilltop Circle is closed for the
  event, with striped barricades, cones and ROAD CLOSED / DETOUR signs at both
  ends of the cut so the route has to turn in toward True Grit's.

### Laps, pickups and boosters
- **Lap counted twice:** the first checkline sat exactly on the lap line, so the
  lap line activated its group in the same frame the kart crossed it and that
  crossing was ignored, so every lap needed two circuits. The first checkline now
  sits 70 m after the start; headless profile: **207 s per lap** (one circuit).
- **Pickups:** 12 evenly spaced rows of three across the road (two on the narrow
  dip) plus 6 nitro rows in the gaps, skipping booster zones. No pickup shares a
  station with another.
- **Boosters:** whole-road zipper faces replaced with painted chevron pads
  (`zipper_pad.png`) whose arrows point along the direction of travel; 7.5 m
  wide, two per zone, six zones on the straights.
- **Detail pass kept:** species-varied low-poly trees (maple/oak/elm/beech/birch/
  blossom/pine/spruce), 2,400+ shrubs, brick/brick/tan/concrete/glass/stainless
  facades with real floor tiling, window textures, roof plant, entrance canopies,
  name signs (Kuhn Library, True Grit's, ...), sidewalks, parking with 1,000
  parked cars, athletics fields/courts, True Grit bronze statue, Commons fountain.

### Verification this pass
- loop: 3,003 m, no reversals, min corner radius 7.8 m with width capped to the
  turn radius so the inner edge never folds;
- road ray test along the racing line: asphalt first hit everywhere; remaining
  hits are paint/sidewalk within 0.1 m, no terrain poke-through;
- exporter clean, 50 checklines, 0 warnings;
- headless AI: 1 lap 207 s, 0 rescues; lap 2 profiled separately (no double laps).



## Brief

- track_id: `umbc_campus`
- name: Retrievers on the Hilltop
- groups: standard
- designer: Hamza Nasher-Alneam
- type: race track
- theme: sunny fall afternoon on the UMBC campus
- difficulty: medium
- length: 2,880 m loop (20 m wide), 2 laps by default
- constraints: reuse stk-assets textures; deterministic build script; drivable ground
  everywhere on the racing line

Feedback that drove v3 (2026-12-05): the old layout "is not even close to accurate,
is missing a ton of buildings, the reset points are spaced way too far between, the
track is too easy to fall off and difficult to get back onto, and it should be
larger."

## v5: real OSM world + USGS elevation (2026-12-06)

Playtest #3 verdict: *"go back and make the map accurate, because currently it's
missing intersections, buildings, and elevation ... and roundabouts."*  So v5
throws the map-artwork geometry away again (it is a schematic: a rigid fit of the
drawn loop to Hilltop Circle is off by 6 m median / 25 m p90, and the artwork's
buildings are 30-60 m off OSM) and builds the world from real data instead:

| source | what it gives |
| --- | --- |
| OSM (`ref/osm_*_raw.json`) | every drivable way, 1,826 building footprints, parking/pitches/water/grass |
| USGS 3DEP (`ref/dem.npy`) | 1.52 m/px bare-earth DEM over 1,520 x 1,520 m |
| Hilltop Circle ways | the racing loop: the two one-way carriageway rings are averaged into one 2,880 m centreline |

`tools/osmworld.py` produces the reference data; `build_track.py` only consumes it.

- **Racing loop**: mean of the two carriageway rings (9.0 m apart), closed
  through the south-west roundabout's own arc. 20 m of asphalt, so both
  carriageways and the median are raceable; the drawn artwork is only used to
  confirm which loop is meant (`ref/register_overlay.png`).
- **Road network**: 224 OSM ways, 15.7 km of carriageway, each its own ribbon
  with the class width (service 4.6 m up to 10 m primaries). 24 side-road
  endpoints land on the racing corridor, so the circuit has real T junctions.
  Motorways/ramps, bridges and tunnels are excluded (they are multi-level and
  the campus does not need them); the network stops 620 m from the origin.
- **Roundabouts**: `junction=roundabout` ways are built as 48-segment rings with
  a raised kerbed island. The one the circuit passes through only needs the
  island - the racing ribbon already lays its carriageway.
- **Elevation**: terrain is the DEM (smoothed 5-tap twice, 7 m mesh). Road
  ribbons take their height from the DEM with ~26 m of smoothing, so the lap
  climbs 39 m between 47 m and 86 m. The ground is *graded* to every road:
  9 m flat shelf at road level -0.5 m, then a 10 m drivable verge dropping
  25 cm, then a 14 m blend back to the bare earth. Only the closest road
  decides a ground vertex's level, otherwise a road 30 m away lifted the
  terrain over the racing surface and buried it.
- **Buildings**: 344 of 383 OSM footprints (37 hero, 197 general, 110
  residence), heights from `height`/`building:levels`/type, plinths buried
  2.5 m so hillside footprints never float. Only footprints intruding on the
  racing corridor are dropped - being close to a side street is normal.
- **Water**: 7 OSM ponds, sunk 1.2 m below their lowest bank, exported with
  `<reset/>` so a kart that ends up in one is rescued.

### v5 verification

- headless auto-drive profile, 1 lap: **189.8 s, avg 15.0 m/s, top 42 m/s,
  0 rescues, 0 brake events** (the earlier build measured 188.8 s);
- exporter clean (track.xml, scene.xml with 47 checklines + lap line, quads,
  graph, materials, 17 textures);
- terrain ray test along the racing line: the asphalt is the first hit
  everywhere; remaining intrusions are <= 8 cm z-fighting at the edge.

### v5 known gaps

- building facades are still the flat brick/tan/glass palette (no window maps);
- the DEM stops at +-760 m, so roads right at that edge had to be dropped;
- a fresh in-game screenshot was not possible this session (the game's GL init
  stalls on this loaded desktop), so the visual proof is the Blender renders.

## v4: artwork-driven layout (2026-12-06)

Playtest #2 verdict on v3: *"the map you are playtesting still does not have the osm
improvements yet, buildings are missing and the track is not the correct shape."*
The OSM fit was the problem: the georeferenced footprints sat 30–60 m away from the
building artwork, and `mapref.snap_to_roads` dragged the digitised route onto
service roads (bottom-left cul-de-sac, east/north bulges). No amount of tuning fixes
a 30–60 m systematic offset.

So v4 drops OSM from the pipeline entirely and treats **the marked map artwork as
the geometry** (`tools/mapart.py`):

1. classify artwork colours → road / lot / lawn / grass / building / water
2. erase printed furniture (frame, title, legend, compass, scale bar), drop
   facility icons and label speckle, then inpaint labels + red markup by growing
   the nearest class
3. trace the solid red line **with no snapping** (DP + Chaikin + a 13 m minimum
   radius, because a 13 m ribbon cannot turn tighter)
4. extrude every tan footprint ≥ 45 m² to a building; blue artwork becomes ponds
5. bake one 2048² ground texture from the classified artwork and hand the paving
   grid to the build so trees avoid tarmac
6. world georef = identity rotation, origin at the route bbox centre, 1.30 m/px,
   +Y north (`ref/meta.json["mode"] = "artwork"`)

Fidelity check (route vs. the drawn line): **mean 0.61 m, p90 0.80 m, max 6.65 m**,
0 points further than 10 m; the loop *is* the pen stroke now.

| file | contents |
| --- | --- |
| `ref/route.json` | main loop 673 rows @ 4 m / 2,693 m + 2 shortcut polylines |
| `ref/buildings.json` | 116 artwork footprints with area-driven height (5–26 m) |
| `ref/features.json` | paving grid, ponds, ground-texture extent |
| `ref/meta.json` | artwork georef, lap length, bbox |
| `textures/campus_ground.png` | 2048² campus ground baked from the artwork |
| `ref/overlay.png` | QA overlay: route + footprints + ponds on the map |

Build numbers: 672 rows / 2,683 m main loop, alt1 437 m, alt2 312 m, 45 check
groups / 47 checklines, **96 buildings** (25 hero, 30 residence, 41 general),
5 ponds, 1,300 trees, 32 k faces of props.

Buildings that the pen was drawn across are slid (and if necessary shrunk) clear of
the corridor instead of being deleted; refusing anything within 12 m of the racing
line used to throw away 20 of the 116 footprints in the campus core. 8 still cannot
fit between the two close route branches and are dropped.

Trees are two stacked cones with a green canopy texture (v3's single orange cone
read as a traffic cone).

### v4 verification

- artwork route faithful to the pen stroke (numbers above);
- exporter clean: `track.xml`, `scene.xml`, `quads.xml`, `graph.xml`,
  `materials.xml`, `umbc_campus_track.spm` + 18 textures, 47 checklines + the lap line;
- headless auto-drive profile (`--profile-laps=1 --no-graphics`, player kart
  auto-driven): **1 lap in 180.19 s, avg 14.9 m/s, top 42.0 m/s, 0 rescues**;
- same run with 2 AI karts: `gnu` finishes in 188.1 s, 0 rescues.

### v4.1 fix: shortcut checkline chain (playtest #3)

Report: *"the checkpoints are not placed correctly, I've driven multiple times but
remain last."*

Cause: a shortcut needs a checkline for **every** group that it bypasses, all
sharing the same group names as the main-route members, so the activation chain
runs in the same order on either path. v4 paired only **one** group per shortcut,
so a kart that took a shortcut stopped advancing at the first bypassed group: no
lap ever counted and the position display stayed last (the auto-drive, which keeps
to the main driveline, never showed it).

Fixes:

1. every main group inside a shortcut's span now gets a member on the shortcut,
   evenly spaced between 10 % and 90 % of its length (18 extra checklines);
2. the lap line was 12.8 m wide on a 13 m road, so the main driveline is now 6.7 m
   half-width (13.4 m) so a kart hugging the outer edge still triggers the finish;
3. `ref/checks_overlay.png` draws every gate (green = main, orange = shortcut pair)
   over the marked map.

Validated by replaying STK's gate logic over the exported `scene.xml` for all
three paths (main, via alt1, via alt2): each crosses exactly one member per group,
in order, 45 steps then the lap line (3/3 complete). Headless auto-drive re-check:
1 lap in 170.4 s, 0 rescues.

## v3: reference-driven layout (superseded)

The layout is no longer hand-authored. `tools/mapref.py` digitises the marked-up
campus map (`ref/map_marked.png`: solid red = main lap, dashed red = shortcuts),
fits it to OpenStreetMap, and writes:

| file | contents |
| --- | --- |
| `ref/route.json` | main loop (676 rows @ 4 m) + 2 shortcut polylines, metres, +X east / +Y north |
| `ref/buildings.json` | 725 OSM footprints with name / kind / height / area |
| `ref/features.json` | 47 parking, 27 pitches, 13 water, 84 park/green polygons + 1,728 road decals |
| `ref/meta.json` | georeference (1.30 m/px, −12.75°), lap length, bbox, fit error |
| `ref/overlay.png` | QA overlay: digitised route over the marked map |

`build_track.py` then only has to turn that reference into geometry:

1. smooth the route 3× (binomial, closed), since pixel tracing leaves ~0.5 m of lateral
   noise, which used to show up as a saw-toothed road edge. Min corner radius 13.7 →
   20.5 m.
2. road width 13 m + up to 6 m extra through corners, tapered over 24 smoothing
   passes (raw per-row curvature changed the width by up to 3 m between rows).
3. driveline 6.4 m half-width, antenna topology verified at build time.
4. checklines every 60 m (45 groups / 47 checklines) + one parallel checkline per
   shortcut; activation chain auto-generated; last group activates `lap`.
5. terrain: 8 m heightfield, 1,192 × 1,257 m, flush with the road.
6. buildings: 86 OSM footprints (26 hero, 21 residence, 39 general), footprint
   tested against the racing line (a centroid test let a 20 m tall hall overhang
   the road).
7. features: parking decks, athletic pitches, pond water, 9,025 campus road-decal
   quads so the world reads as a road network rather than a ribbon on a lawn.
8. 837 trees, 38 lamp posts, start/finish gantry, "STADIUM CLOSED / DETOUR"
   barricade + cones + signs 9 m off the line (decoration only, off the racing line).

### Route

Start/finish on the **west straight**, deliberately outside both shortcut spans so
the lap always counts. The lap runs clockwise around the UMBC core: north along
Hilltop Circle past the residence halls, east across the north side, the Stadium /
Walker Ave side with the two shortcut branches, south around the arena, and back up
the west side.

Shortcuts (`ref/route.json["alts"]`):

| id | branch → rejoin | length | saves |
| --- | --- | --- | --- |
| alt1 | 504 m → 1,232 m | 442 m | 286 m |
| alt2 | 1,471 m → 1,879 m | 300 m | 108 m |

Both are real roads (Walker Ave through the residence halls, and the east loop past
LOT 2), 10 m wide asphalt, with a small-nitro and a shared checkline group so they
count as the same lap position.

### Ground rule (the fix for "you fall off anywhere and can't get back")

- ground inside the road corridor sits **10 cm under** the road surface, so the road
  slab is never pierced and its skirt seals the lip;
- for the next **16 m** the ground falls away by only 30 cm → a drivable grass verge
  you can simply steer back onto;
- beyond that it blends into the campus plane over 22 m.
- the road is flat (no banking): a banked slab digs its low edge into the 8 m terrain
  grid, which is what used to make grass poke through the asphalt.
- the only real drop is the pond; its water material is exported as
  `<material name="jungleWater.png" water-splash="Y" reset="Y" falling-effect="Y"/>`
  so a kart that ends up in it is birded instead of stuck.

Verified at build time: 3,380 ray casts down the full racing line, **0** hits that
are not the road surface.

## Build / QA status

- [x] 2026-12-05 v1: hand-authored ring, ~911 m.
- [x] 2026-12-05 v2: 22 buildings, invented 317 × 230 m rectangle (not the real
      campus), 0 barriers, 12 checklines (worst gap 160 m).
- [x] 2026-12-05 v3: reference-driven rebuild (this file's design section).
      Build log: 676 rows / 2,699 m main loop, alt1 442 m, alt2 300 m, 45 check
      groups, 86 buildings, 9,025 road decals, 837 trees, 108 objects, exporter
      clean (track.xml, scene.xml, quads.xml, graph.xml, materials.xml,
      `umbc_campus_track.spm`, screenshot.jpg).
- [x] Driveline antennae: 2 per driveline (main + both alts), checked every build.
- [x] Road vs terrain: 3,380/3,380 rays land on the road.
- [x] glTF/SPM textures: all basenames resolve inside the game data dir.
- [x] 2026-12-06 v4: artwork-driven rebuild (this file's v4 section). Lap 2,683 m,
      96 buildings, baked campus ground texture, green two-tier trees.
- [x] Headless auto-drive lap proof (`--profile-laps --no-graphics`): 180.2 s,
      0 rescues; `gnu` 188.1 s.
- [ ] Playtest #3 (user).

## Playtest #3 checklist

Installed on the **normal system installation** as a user add-on, so it shows up in
the game as `addon_umbc_campus`:

    ~/.local/share/supertuxkart/addons/tracks/umbc_campus/   (copy of export/)
    supertuxkart --track=addon_umbc_campus
    # or launch supertuxkart and pick it under the Add-Ons track group

(The beta `stk-balanceSTK2` copy was removed; the user asked to keep the normal build
only.)

When launching from a shell, pass at least one `--ai=` kart: `--aiNP=` (zero player
karts) crashes at race start in this build on **stock tracks too**. Track loading,
materials, drivelines and checklines are warning-free in the log.

1. **Laps count**: cross the start line, 2 laps, no "wrong way".
2. **Layout**: the loop must now sit exactly on the red markup of
   `ref/map_marked.png` (mean 0.61 m); check it against the in-game minimap.
3. **Buildings**: campus should be densely built (96 footprints traced from the
   map artwork), not empty lawn.
4. **Fall-off**: you can leave the road onto grass and drive straight back on
   anywhere; there is no 1 m cliff at the road edge.
5. **Rescues**: falling in a pond birds you back to the last checkline; checklines
   are ~60 m apart, so no long walks back.
6. **AI**: AI karts complete laps without getting stuck at the merges, the east
   junction, or the pond.
7. **Console**: report any `Cannot find texture`, driveline, or checkline warnings.

## Notes / easter eggs

- Start gantry banner: "16 > 1 / NEVER FORGET 2018".
- Road-closed scene at s = 60 m: striped barricade, cones, "STADIUM CLOSED: GAME
  DAY / DETOUR: CAMPUS TOUR ROUTE →" and "→ DETOUR" signs.
- Campus roads, parking lots, lawns and ponds are the map artwork itself, baked
  into `textures/campus_ground.png`, so the world matches the printed map by
  construction.
