# Rivendell — The Last Homely House

- Track ID `rivendell`, Add-Ons (`addon_rivendell`), hna and Antigravity, forward three-lap race.
- Tolkien watercolor valley mood in crisp alpine sunlight, intermediate-challenging difficulty. Garden soundtrack.
- 2,469.5 m centerline (24 segments), 15–94 m elevation with multiple climbs/drops and curvature-proportional banking (±8.5%), 13.6–18 m paved width.
- Route: Homely House Courtyard → Bruinen Single-Arch Bridge (above foreground stepped waterfall) → Emerald Meadow & Silver Birch S-Bends → Ochre Cliff Switchbacks → Aqueduct Dip & Boost → High Cloister Overlook & Gorge Skybridge → **Drive-Through Waterfall & Wet Stone Cavern Grotto** (with boost exit) → Lower Gorge Cascade → South Birch Meadow Boost → Lantern Colonnade climb.
- Two hidden shortcuts: **Bruinen Ford** (saves 36.6 m across a splashing stepping-stone causeway + boost strip) and **Cascade Ledge** (saves 51.0 m ducking through a rock-framed side waterfall veil).
- Twenty-four checkline groups (27 gates total, 4 shared branch gates), 6 m gate verge, 2-group activation chain.

## Run from the repository root

```sh
tracks/rivendell/play.sh
```

This copies `tracks/rivendell/export/*` to `~/.local/share/supertuxkart/addons/tracks/rivendell/` and launches a three-lap race (`supertuxkart --track=addon_rivendell`).

## Regenerate and test

```sh
blender -b --python-exit-code 1 -P tracks/rivendell/build_track.py
blender -b tracks/rivendell/rivendell.blend -P tracks/rivendell/gallery.py
python3 tracks/rivendell/test_race.py
```

## Tolkien Overhaul & Waterfall Pass-Through Validation, 2026-12-17

- **Geometry**: 372,316 Blender faces (down from 794,575 while adding continuous sculpted pale-granite/ochre canyon walls, jagged snow-capped Misty Mountains, 6 distinct building archetypes with 22 prominent roadside Elvish buildings + unobstructed Last Homely House, grounded cliff-ridge trees, silver birches, wildflowers, and the vaulted waterfall grotto).
- **36-Frame Drive-Through Visual Audit**: Rendered 32 chase-cam frames (~3 s apart around the main lap) plus 4 shortcut frames; verified zero floating ridge/building trees, smooth fork-verge transitions with deep retaining walls, organic asymmetric grotto portals, Grotto Exit Sanctuary Arch, and open building sightlines across every sector.
- **Waterfalls & Flow Verification**: All 4 translucent RGBA waterfall layers (`wfall_core`, `wfall_foam`, `wfall_mist`, `wfall_curtain`) use `shader="alphablend"`, `ignore="Y"`, anisotropic vertical water-streak textures, native STK `<animated-texture>` entries, `waterfall.xml` / `gfx_smallWaterFlow.xml` particle emitters, and `waterfall_loop_2.ogg` / `river_loop.ogg` positional audio. Automated SPM polarity verification confirmed `cov(y_up, v_spm) < 0` paired with negative `dy` (`-0.70` to `-1.65`) so every waterfall flows strictly downward, and Bruinen rapids scroll downstream (`dy="-0.55"`).
- **Roadway & Clearance Probes**: 0 roadway obstacles or height steps across 480 main-line probes and 240 branch probes; grotto overhead clearance ≥ 6.4 m at ±4 m and ~11.8 m at center.
- **Checkline Replay (`tools/checkqa.py`)**: All 27 gates in 24 groups passed across racing line, ±8 m offsets, apex cuts, 10 m / 16 m excursions, and both shortcuts.
- **Headless STK Races (`test_race.py`)**: 3 difficulty-2 races (27 kart-laps total) completed with **0 rescues** and zero track/texture/XML warnings:

| Graph | Kart 1 | Kart 2 | Kart 3 |
|---|---:|---:|---:|
| Normal | 99.63 | 101.78 | 105.55 |
| Forced shortcuts | 92.07 | 97.16 | 95.02 |
| Normal | 100.88 | 106.76 | 99.45 |
