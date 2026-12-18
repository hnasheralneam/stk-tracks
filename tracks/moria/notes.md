# Mines of Moria — Khazad-dûm

- **Track ID**: `moria` (appears in SuperTuxKart as `addon_moria` under *Add-Ons*)
- **Designer**: hna and Mistral Vibe
- **Type**: Three-lap underground circuit
- **Theme**: The abandoned dwarven kingdom of Khazad-dûm — torchlit basalt halls, mithril veins, lava falls, the Bridge of Khazad-dûm over a bottomless chasm, and the echoing grandeur of the Twenty-first Hall.
- **Music**: `kart_grand_prix.music` (stock STK)
- **Difficulty**: Intermediate
- **Length**: 2,215 m centerline (580 driveline rows)
- **Elevation**: 45m (start/finish) down to -15m (Lower Galleries) and back to 45m
- **Faces**: ~38,000

## Route

1. **Start/Finish Straight** (z=45) — Isolated surface straight with West-gate monument
2. **East-gate Descent** (z=44→34) — Monumental gate, tunnel descending north with fade-in
3. **The Grand Stair** (z=27→12) — Banked descent with sweeping turns
4. **Twenty-first Hall** (z=6→-3) — Vast pillared chamber, 16 massive dwarven columns with mithril veins, crystal clusters, gold trim
5. **Hall of Fire** (z=-5→-8) — Lava channels on both sides (reset hazard)
6. **Bridge Approach** (z=-8) — Narrowing corridor
7. **Bridge of Khazad-dûm** (z=-8, width 3.5) — Narrow stone bridge with parapets, tall canyon walls, arch supports, bottomless chasm
8. **Lower Galleries** (z=-11→-14) — Winding tunnels with support beams, mine cart rails, crystal formations
9. **Lava Falls** (z=-12→-8) — Vertical lava falls crossing the tunnel (reset hazard)
10. **Balin's Tomb** (z=-6→-2) — Circular chamber with offset stone monument, pillars, crystal lights
11. **Deeping Wall** (z=2→15) — Defensive wall ascent with booster pad
12. **East-gate Ascent** (z=24→45) — Enclosed tunnel spiraling back to surface with fade-out
13. **Return & Merge** (z=45) — Surface return path merging onto start straight

## Shortcuts

- **Mithril Vein** (t=21→24): Crystal tunnel through the Lower Galleries, saves ~1.2m. Hidden from AI and minimap.
- **Dwarven Aqueduct** (t=13.5→16.5): Covered upper ledge bypassing the Hall of Fire, saves ~0.8m. Hidden from AI and minimap.

Both shortcuts have fully enclosed tunnel geometry (road + walls + vaulted ceiling + decorations).

## Built Features

- **Cavern system**: Double-sided walls and vaulted ceilings throughout underground sections, with per-sector reach/height, fade-in at entrance, fade-out at exit, and transition walls at dimension changes
- **Dwarven pillars**: 16 massive octagonal columns in the Twenty-first Hall with carved bases, capitals, gold trim rings, mithril vein accents, and crystal clusters
- **Bridge of Khazad-dûm**: Narrow span with parapets, 50m tall canyon walls blocking sky/other sections, arch supports descending into the chasm, dark abyss floor
- **Lava hazards**: Channels in Hall of Fire, vertical falls in Lava Falls section (reset on contact)
- **Torch sconces**: ~28 torch positions along underground walls with emissive flame planes (underground only, no floating torches)
- **Glow strips**: Emissive crystal strips along tunnel wall bases in dark sections for ambient lighting
- **Dwarven gates**: 3 monumental gates (West-gate, East-gate, Deeping Wall) with pillars, lintels, gold trim, torch brackets
- **Balin's Tomb**: Stone sarcophagus monument (offset from racing line) with flanking pillars and blue crystal lights
- **Mine props**: Support beams, mine cart rails, crystal formations, mithril vein deposits
- **Surface terrain**: Ground plane with rocks and conifer trees around start/finish
- **Items**: 22 item boxes and 4 nitro pads placed throughout
- **Textures**: 16 custom-generated materials (all exported to materials.xml) with normal maps

## Build and play

```sh
# Regenerate .blend, textures, export, and checkqa validation
blender -b --python-exit-code 1 -P tracks/moria/build_track.py

# Install and play
cp -r tracks/moria/export/* ~/.local/share/supertuxkart/addons/tracks/moria/
supertuxkart -N --track=addon_moria --ai=tux,gnu --laps=3

# Drive-through screenshots (36 frames at 60m intervals)
blender -b tracks/moria/moria.blend -P tracks/moria/drive_through.py
```

Note: If your shell has conflicting C++ runtime libraries, prefix Blender or
SuperTuxKart commands with `env -i HOME="$HOME" PATH=/usr/bin:/bin`.

## Validation Results (2026-12-17)

- **Geometry**: 75 objects, 37,942 faces
- **Materials**: All 16 exported to materials.xml
- **Checkline State Machine (`tools/checkqa.py`)**: OK — every tested line completes a lap (20 gates in 20 groups, 2 shortcut alternatives, 2-ahead activation chain, 5m verge)
- **Headless STK 3-Lap Races (difficulty 2, 4 karts)**:
  - tux: 109s/lap, 7 rescues
  - gnu: 113s/lap, 8 rescues
  - nolok: 114s/lap, 8 rescues
  - konqi: 107s/lap, 6 rescues
  - Rescues are from lava hazard contact and the narrow bridge (expected gameplay)

## Drive-Through Analysis (2026-12-17)

Rendered 36 screenshots at 60m intervals (~3 seconds at 20 m/s). Issues found and fixed:

| Issue | Fix |
|-------|-----|
| Missing materials (abyss, beam, gold) | Added `high_adhesion="true"` — exporter requires non-default property |
| Underground pitch black | Added glow strips, brighter emissive materials, point lights in preview script |
| Floating torches on surface | Restricted torch placement to underground sections only |
| Sky hole in cavern ceiling | Double-sided ceiling/wall faces + transition walls at dimension changes |
| Cavern ending abruptly at t=33 | Extended cavern through East Ascent with fade-out to t=38.5 |
| Sky visible through bridge chasm | Added 50m tall canyon walls on both sides |
| Floating cavern geometry from bridge | Taller canyon walls (50m, minimal outward angle) |
| Ugly purple sky | Changed to dark blue-gray |
| Shortcuts crashed STK | Fully enclosed tunnel geometry (road + walls + ceiling) |

### Remaining known issues

- Some sky may be visible at extreme angles from the bridge (canyon walls help but don't fully enclose)
- Transition walls appear bright in Cycles previews (point light artifact, not a geometry issue)
- Surface terrain is minimal (small ground plane near start/finish only)
- AI rescue count is moderate (6-8 per 3 laps) due to lava hazards and narrow bridge

## Development Log

### 2026-12-17 — Build, debug, and polish

- Created PLAN.md with full design document (13 sectors, ~2,200m)
- Built core track: 43 control points, Catmull-Rom spline, driveline with antenna topology, 20 checkline groups
- Designed track layout with isolated start/finish straight to prevent checkline interference
- Scaled from 4,418m to 2,215m (0.5x X/Y scale)

### Crash debugging

- **Root cause**: STK exporter only exports materials with at least one non-default property, normal map, or special feature. Materials with only default properties are silently skipped.
- **Fix**: Added `high_adhesion="true"` to abyss, beam, gold materials.
- **Branch crashes**: Branch road geometry outside cavern walls caused STK crashes. Fixed with fully enclosed tunnel geometry.
- **Surface terrain crashes**: Large terrain grids caused crashes. Kept terrain minimal.

### Drive-through analysis and fixes

- Rendered 36 screenshots, identified 7 issue categories
- Fixed: lighting (glow strips + point lights), floating torches, ceiling holes (double-siding + transition walls), cavern coverage (extended to t=38.5), bridge chasm (canyon walls), sky color
- Verified each fix with STK headless races and test renders
