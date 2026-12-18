# Minas Tirith: The White City

- **Track ID**: `minas_tirith` (appears in SuperTuxKart as `addon_minas_tirith` under *Add-Ons*)
- **Designer**: hna and Antigravity
- **Type**: Three-lap mountain-fortress circuit
- **Theme**: Golden morning sunlight over gleaming white Gondorian limestone, black Númenórean outer wall, snow-capped Mount Mindolluin with a lit warning beacon, lush tall-grass Pelennor Fields, and the winding River Anduin with Osgiliath across the plain.
- **Music**: `minas_tirith.music` (custom, built by `gen_music.py`)
- **Length & Elevation**: 2,800.6 m centerline (`728` main driveline rows), climbing from `12 m` at the Great Gate to `134.5 m` in the Citadel (with the White Tower of Ecthelion rising to `258 m` and Mindolluin peaks to `520+ m`).

## Route & Seven Concentric Circles

1. **Start / Pelennor Causeway & Great Gate** (`z = 12 m`): Launch straight through the Black Wall of Númenor and iron-bound Great Gate.
2. **1st Circle** (`R = 260 m`, `12 → 28.5 m`): Hug the Black Wall heading SE into the 2nd Gate Barbican.
3. **2nd Circle** (`R = 224 m`, `28.5 → 50 m`): Sweep North across the Great Prow of Rock; **Shortcut 1: Pierced Prow Tunnel**.
4. **3rd Circle (Rath Celerdain / Lampwrights' Street)** (`R = 188 m`, `50 → 70.5 m`): Lantern-lined descent/sweep South across the Prow.
5. **4th Circle (Houses of Healing)** (`R = 152 m`, `70.5 → 91.5 m`): Cloistered courtyards and cypress gardens; **Shortcut 2: Healing Garden Cloister** (saves 68.1 m).
6. **5th Circle (Nobles' Quarter)** (`R = 118 m`, `91.5 → 113 m`): Grand colonnades, Gondor banners, panoramic eastern views over the Pelennor Fields and River Anduin.
7. **6th Circle (Stables & Citadel Guard)** (`R = 84 m`, `113 → 131.5 m`): Steep approach beneath the Citadel buttresses; **Shortcut 3: Guard's Buttress Vault** (saves 55.0 m).
8. **7th Circle (The Citadel)** (`R = 54 m`, `134 m`): Sweep around the **Citadel Prow Overlook**, **Court of the Fountain & White Tree of Gondor**, **Great Hall of the Kings**, and the **124 m White Tower of Ecthelion**, exiting through **Fen Hollen**.
9. **Rath Dínen & Mindolluin Descent** (`132 → 39 m`): Domed Tombs of the Kings, cypress alleys, banked cliffside sweepers; **Shortcut 4: Rath Dínen Catacomb** (saves 32.0 m).
10. **Pelennor Causeway Cannon Flight** (`39 → 12 m`): Full-width STK cannon soaring over the Pelennor Causeway chasm straight back into the Great Gate finish straight.

## Run & Regenerate

```sh
# Play in SuperTuxKart (installs add-on + launches 3-lap race)
tracks/minas_tirith/play.sh

# Regenerate .blend, textures, export, and checkqa validation
blender -b --python-exit-code 1 -P tracks/minas_tirith/build_track.py

# Render 5-second cockpit drive-through QA gallery
blender -b tracks/minas_tirith/minas_tirith.blend -P tracks/minas_tirith/drive_qa.py

# Run automated headless STK race suite
python3 tracks/minas_tirith/test_race.py
```

## Validation Results (2026-12-17)

- **Geometry**: 91,378 Blender faces, 6 Gondorian building archetypes in double staggered terrace rows, surgical shortcut junction cuts, grounded cypress planters, solid cannon abutments, 1,400+ Pelennor tall-grass fans.
- **Surface Continuity Probe**: `main=0`, `branches=0` misses.
- **Checkline State Machine (`tools/checkqa.py`)**: `OK - every tested line completes a lap` (25 gates in 22 groups, 2-ahead activation chain, 4.5 m verge, all racing/sloppy/apex/excursion/4-shortcut lines pass, zero corridor overlap).
- **Headless STK 3-Lap Races (difficulty 2, 0 track/texture warnings)**:
  - Normal (`tux,gnu`): `107.47 s/lap` (0 rescues), `110.65 s/lap` (1 rescue), `113.60 s/lap` (2 rescues)
  - Normal (`nolok,gnu`): `111.79 s/lap` (2 rescues), `115.50 s/lap` (0 rescues), `107.67 s/lap` (0 rescues)
  - Forced all 4 shortcuts (`gnu,tux`): `117.56 s/lap`, `119.36 s/lap`, `120.40 s/lap`
