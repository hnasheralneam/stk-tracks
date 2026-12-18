# Mines of Moria — Khazad-dûm Track Plan

## Track Brief

```
track_id:        moria
name:            Mines of Moria — Khazad-dûm
groups:          standard
designer:        hna and Mistral Vibe
type:            race track (three-lap circuit)
theme & mood:    Dark underground dwarven kingdom — torchlit basalt halls,
                 mithril veins, lava falls, deep chasms, ancient stone bridges,
                 and the echoing grandeur of Khazad-dûm
target difficulty: Intermediate to Advanced
approx. lap length / time: ~2,200 m / 85-100 seconds
signature features:
  - Descent through the West-gate into the mines
  - The Bridge of Khazad-dûm (narrow stone bridge over a bottomless chasm)
  - Lava falls and molten channels (reset hazard)
  - Mithril vein shortcut through a crystal cavern
  - The Twenty-first Hall of Northmo (grand pillared hall)
  - Balin's Tomb chamber
  - The Deeping Wall and gate sequence
  - Escalator-style banked turns on dwarven staircases
  - Darkness sections with torch lighting
  - Collapsing floor tiles (visual only, or reset zones)
constraints:     Reuse stk-assets textures where possible, original geometry,
                 track_version=7, deterministic build script
```

---

## 1. Creative Vision

The Mines of Moria track should feel like racing through the greatest dwarven
kingdom ever built — now abandoned, dark, and dangerous. The player descends
from the holy West-gate of Moria into the deep halls of Khazad-dûm, navigating
ancient dwarven roadways, crossing the legendary Bridge over the chasm, and
racing past lava falls and mithril veins before emerging back to the surface.

**Key emotional beats:**
1. **Descent** — Entering the mines, torchlight fading, the weight of stone above
2. **Wonder** — The vast pillared halls, mithril glimmering in the dark
3. **Dread** — The Bridge of Khazad-dûm, narrow and exposed over the abyss
4. **Action** — Lava channels, falling debris, tight dwarven corridors
5. **Triumph** — Bursting out through the East-gate back into daylight

---

## 2. Track Layout — Sector by Sector

### Overview Map (top-down)

```
                         [East-gate Exit]
                               ^
                               |
    [West-gate Entry] --> [Descent Tunnel] --> [Grand Stair]
                               |                    |
                               v                    v
    [Balin's Tomb] <-- [Twenty-first Hall] <-- [Hall of Fire]
          |                   |                      |
          v                   v                      v
    [Mithril Vein] --> [Bridge Approach] --> [Bridge of Khazad-dûm]
          |                   |                      |
          v                   v                      v
    [Deeping Wall] <-- [Lower Galleries] <-- [Lava Falls]
          |
          v
    [East-gate Exit] (loop back)
```

### Sector Details

| # | Sector | Length | Elevation | Width | Features |
|---|--------|--------|-----------|-------|----------|
| 1 | **West-gate & Descent** | 180 m | 45m → 25m | 12m | Monumental dwarven gate, descending spiral tunnel, torch-lined walls |
| 2 | **The Grand Stair** | 150 m | 25m → 5m | 10m | Wide dwarven staircase, banked turns, carved balustrades |
| 3 | **Twenty-first Hall** | 280 m | 5m → 0m | 14m | Vast pillared hall, rows of massive columns, high vaulted ceiling, mithril veins in walls |
| 4 | **Hall of Fire** | 200 m | 0m → -5m | 11m | Lava falls on both sides, heat shimmer, narrow safe path, glowing orange light |
| 5 | **Bridge Approach** | 120 m | -5m → -8m | 9m | Narrowing corridor, warning carvings, torch sconces |
| 6 | **Bridge of Khazad-dûm** | 100 m | -8m | 7m | **NARROW** stone bridge over bottomless chasm, no guard rails, arch supports below |
| 7 | **Lower Galleries** | 220 m | -8m → -15m | 11m | Winding tunnels, support beams, mine cart rails, crystal formations |
| 8 | **Lava Falls** | 160 m | -15m → -10m | 10m | Crossing behind/under lava waterfalls, reset hazard on contact |
| 9 | **Balin's Tomb** | 140 m | -10m → -5m | 12m | Circular chamber, central tomb monument, dwarven carvings, ambient blue light |
| 10 | **Mithril Vein (Shortcut)** | 80 m | -5m → 0m | 6m | **SHORTCUT**: Narrow crystal tunnel, sparkling mithril, saves ~40m |
| 11 | **Deeping Wall** | 180 m | 0m → 15m | 12m | Massive defensive wall section, gate mechanisms, ascending ramp |
| 12 | **East-gate Ascent** | 200 m | 15m → 45m | 11m | Spiral ascent back to surface, increasing light, final straight |

**Total: ~2,010 m centerline**

---

## 3. Elevation Profile

```
Elevation (m)
  45 |    ●West-gate                ●East-gate
     |   /    \                    /     /
  35 |  /      \                  /     /
     | /        \                /     /
  25 |/          ●Grand Stair   /     /
     |            /   \        /     /
  15 |           /     \      /     /
     |          /       ●Deep Wall /
   5 |         /       /    \     /
     |        /       /      \   /
   0 |       ●21st Hall      \ /
     |       /    \           ●
  -5 |      /      ●Hall of Fire
     |     /      /   \
  -8 |    /      /     ●Bridge
     |   /      /         \
 -10 |  /      ●Lava Falls  \
     | /      /              \
 -15 |/      ●Lower Galleries ●Balin's Tomb
     +------------------------------------->
       Distance along lap (m)
```

---

## 4. Driveline & Checkline Plan

### Main Driveline
- Sample spacing: ~4.0 m
- Road widths: 7m (bridge) to 14m (grand hall)
- Antenna gap at start/finish line (West-gate)
- ~500-550 quad rows for main driveline

### Checkline Groups (~20 groups)

| Group | Location | Notes |
|-------|----------|-------|
| `west_gate` | Start/finish line | Lap line, row 0 |
| `descent` | Mid-descent tunnel | |
| `grand_stair_top` | Top of Grand Stair | |
| `grand_stair_bottom` | Bottom of Grand Stair | |
| `21st_hall_entry` | Entering pillared hall | |
| `21st_hall_mid` | Middle of pillared hall | |
| `21st_hall_exit` | Leaving pillared hall | |
| `hall_of_fire` | Mid lava corridor | |
| `bridge_approach` | Before the bridge | |
| `bridge_start` | Onto the Bridge | Narrow gate |
| `bridge_end` | Off the Bridge | Narrow gate |
| `lower_galleries` | Winding tunnels | |
| `lava_falls` | Behind lava falls | |
| `balins_tomb` | Circular chamber | |
| `mithril_shortcut` | Shortcut route check | Paired with main |
| `deeping_wall` | Base of Deeping Wall | |
| `east_ascent` | Mid-ascent | |
| `east_gate` | Final straight | |
| `lap` | (activates lap) | Chain terminator |

### Shortcut Routes

1. **Mithril Vein** (t=~13.5 to ~14.5 on main scale)
   - Branches left from Lower Galleries
   - Narrow crystal tunnel (6m wide)
   - Rejoins at Balin's Tomb exit
   - Saves ~40m, but tight and technical
   - Hidden from minimap

2. **Dwarven Aqueduct** (t=~7.0 to ~8.0)
   - Upper ledge route bypassing part of Hall of Fire
   - Narrow ledge with lava below
   - Saves ~25m, risky
   - Visible but difficult

---

## 5. Visual Design

### Color Palette
| Element | Color | Texture |
|---------|-------|---------|
| Dwarven stone | Dark grey-basalt | `moria_basalt` (custom) |
| Carved stone | Lighter grey | `moria_carved` (custom) |
| Mithril | Silver-blue shimmer | `moria_mithril` (custom, emissive) |
| Lava | Bright orange-red | `moria_lava` (custom, emissive, reset) |
| Torch fire | Warm orange | `moria_fire` (custom, emissive) |
| Deep chasm | Near-black | `moria_abyss` (custom) |
| Wood beams | Dark brown | `moria_wood` (custom) |
| Gold trim | Dwarven gold | `moria_gold` (custom, metallic) |
| Crystal | Purple/blue | `moria_crystal` (custom, emissive) |

### Architecture Elements
- **Dwarven columns**: Massive square pillars with carved bases and capitals
- **Arches**: Rounded dwarven arches with keystone details
- **Balustrades**: Carved stone railings with geometric patterns
- **Torch sconces**: Wall-mounted brackets with animated flame planes
- **Staircases**: Wide steps with worn centers
- **Gate mechanisms**: Portcullis-style gates, winches, chains
- **Mine cart rails**: Metal rails embedded in stone
- **Banners**: Tattered dwarven cloth hangings

### Lighting Mood
- Dark ambient with warm torch points
- Orange glow from lava areas
- Blue-silver glimmer from mithril
- Bright daylight at both gates (entrance/exit)
- Sky: Dark underground (use dark skybox or enclosed geometry)

---

## 6. Hazards & Features

| Hazard | Location | Type | Effect |
|--------|----------|------|--------|
| Lava channel | Hall of Fire | Reset material | Kart resets to last checkline |
| Lava falls | Lava Falls sector | Reset material | Kart resets |
| Bottomless chasm | Bridge of Khazad-dûm | Fall zone | Kart rescued to bridge start |
| Narrow bridge | Bridge of Khazad-dûm | Width constraint | 7m wide, no rails |
| Low ceiling | Descent tunnel | Visual | Atmospheric only |
| Collapsing tiles | Lower Galleries | Visual | Cosmetic dust effect |

### Item Box Placement
- Grand Stair: Row of item boxes on wide section
- 21st Hall: Scattered between pillars
- Bridge approach: Single row before narrow section
- Lower Galleries: Banking turn reward
- Balin's Tomb: Center chamber

### Nitro/Boost Pads
- Grand Stair bottom: Boost onto straight
- After Bridge: Reward for clean crossing
- Deeping Wall ascent: Boost up the ramp
- Final straight: Boost to finish

---

## 7. Technical Implementation Plan

### Phase 1: Core Geometry
1. Define control points for centerline (x, y, z, half-width)
2. Implement Catmull-Rom spline interpolation
3. Build main driveline ladder mesh with antenna topology
4. Place checklines with activation chain
5. Build road ribbon mesh

### Phase 2: Underground Environment
6. Build cavern shell (walls, ceiling, floor)
7. Create pillar instances for 21st Hall
8. Build Bridge of Khazad-dûm with arch supports
9. Create lava channels and falls
10. Build chasm geometry (dark abyss below bridge)

### Phase 3: Detail Pass
11. Add torch sconces with flame planes
12. Create dwarven architectural details (carvings, trim)
13. Add mine cart rails and props
14. Place item boxes and boost pads
15. Create Balin's Tomb monument

### Phase 4: Shortcuts
16. Build Mithril Vein shortcut tunnel
17. Build Dwarven Aqueduct alternate route
18. Add paired checklines for shortcuts

### Phase 5: Polish
19. Generate custom textures
20. Set up scene properties
21. Export and validate
22. Playtest and iterate

---

## 8. File Structure

```
tracks/moria/
├── PLAN.md           # This document
├── notes.md          # Brief, playtest log, TODOs
├── build_track.py    # Main build script (single source of truth)
├── textures/         # Generated textures (if any persistent)
└── export/           # Export output (gitignored)
```

---

## 9. Quality Gates

- [ ] Driveline antenna topology correct (exactly 2 one-neighbor vertices)
- [ ] All checklines cross driveline
- [ ] Activation chain complete (no orphan checks)
- [ ] `tools/checkqa.py` passes (all test lines complete lap)
- [ ] AI karts complete 3 laps without falling/stuck
- [ ] No missing textures
- [ ] Scene properties complete
- [ ] Screenshot present
- [ ] Export completes with zero errors

---

## 10. References

- **Books**: Fellowship of the Ring — "A Journey in the Dark", "The Bridge of Khazad-dûm"
- **Films**: LOTR: Fellowship — Moria sequence
- **Key locations**: West-gate, 21st Hall, Bridge of Khazad-dûm, Balin's Tomb, East-gate
- **Existing tracks**: `erebor_dale` (underground mine sections), `minas_tirith` (grand architecture)
