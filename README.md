# stk-maps — SuperTuxKart Tracks-as-Code

A collection of custom **SuperTuxKart** tracks generated procedurally and deterministically with **Blender** (`bpy`) and the [`stk-blender`](https://github.com/supertuxkart/stk-blender) exporter addons.

Every track treats its `build_track.py` as the single source of truth. The `.blend` scenes and game exports (`export/`) are build artifacts rather than hand-edited binaries — you can regenerate, modify, validate, and play every track straight from code.

## Tracks

| Track | ID | Length | Default Laps | Highlights |
| --- | --- | ---: | ---: | --- |
| **Rivendell — The Last Homely House** | `rivendell` | 2,470 m | 3 | Alpine valley, Bruinen single-arch bridge, skybridge, drive-through waterfall grotto, animated water, 2 hidden shortcuts ([notes](tracks/rivendell/notes.md)) |
| **Minas Tirith — The White City** | `minas_tirith` | 2,801 m | 3 | Seven concentric white limestone circles climbing from the Great Gate to the Citadel, White Tower of Ecthelion, Pelennor Fields cannon flight, custom music, 4 shortcuts ([notes](tracks/minas_tirith/notes.md)) |
| **Erebor & Dale — The Front Gate Run** | `erebor_dale` | 1,818 m | 3 | Slate-roofed Dale streets, underground forge & hoist cavern, animated dwarf carvers & mine carts, banked molten-gold hall, Front Gate cannon jump, hidden mountain shortcuts ([notes](tracks/erebor_dale/notes.md)) |
| **Mines of Moria — Khazad-dûm** | `moria` | 2,215 m | 3 | Torchlit underground circuit, Twenty-first Hall, Hall of Fire, Bridge of Khazad-dûm over the chasm, lava falls, Balin's Tomb, 2 enclosed tunnel shortcuts ([notes](tracks/moria/notes.md)) |
| **UMBC Campus — Retrievers on the Hilltop** | `umbc_campus` | ~3,004 m | 2 | Campus loop built from OpenStreetMap footprints and USGS 3DEP elevation data, custom procedural facades & signage, Hilltop Circle, pond jump, garage detour ([notes](tracks/umbc_campus/notes.md)) |

---

## Screenshots

> All screenshots below are Blender renders of the exported track scenes.

### Rivendell — The Last Homely House

| Valley Vista | Gorge Skybridge |
| :---: | :---: |
| ![Rivendell valley vista](docs/screenshots/rivendell_vista.jpg) | ![Rivendell skybridge](docs/screenshots/rivendell_skybridge.jpg) |
| **Drive-Through Waterfall Grotto** | **The Last Homely House** |
| ![Rivendell waterfall grotto](docs/screenshots/rivendell_grotto.jpg) | ![Homely House](docs/screenshots/rivendell_homely_house.jpg) |

### Minas Tirith — The White City

| The White City & Mindolluin | Great Gate Start |
| :---: | :---: |
| ![Minas Tirith overview](docs/screenshots/minas_tirith_city.jpg) | ![Minas Tirith Great Gate](docs/screenshots/minas_tirith_gate.jpg) |

### Erebor & Dale — The Front Gate Run

| Dale Market | Molten Gold Hall |
| :---: | :---: |
| ![Dale market](docs/screenshots/erebor_dale_market.jpg) | ![Molten Gold Hall](docs/screenshots/erebor_dale_gold_hall.jpg) |
| **Hoist Cavern** | |
| ![Erebor hoist cavern](docs/screenshots/erebor_dale_hoist_cavern.jpg) | |

### Mines of Moria — Khazad-dûm

| Lava Falls | Bridge of Khazad-dûm |
| :---: | :---: |
| ![Moria lava falls](docs/screenshots/moria_lava_falls.jpg) | ![Bridge of Khazad-dûm](docs/screenshots/moria_bridge.jpg) |

### UMBC Campus — Retrievers on the Hilltop

| Hilltop Approach | Aerial Overview |
| :---: | :---: |
| ![UMBC campus hilltop view](docs/screenshots/umbc_campus_hilltop.jpg) | ![UMBC campus overview](docs/screenshots/umbc_campus_overview.jpg) |

---

## Requirements

- **Blender 5.x** (`/usr/bin/blender`, tested on Blender 5.3.0) with both [`stk-blender`](https://github.com/supertuxkart/stk-blender) addons installed and enabled:
  - `io_scene_spm` — SPM mesh format exporter
  - `io_antarctica_scene` — SuperTuxKart track/scene exporter
- **SuperTuxKart** installed at `/usr/bin/supertuxkart` with shared game data at `/usr/share/supertuxkart/data`
- **Python 3** (with `numpy` and `Pillow` if regenerating `umbc_campus` procedural textures/signs via `tools/gentex.py`)
- *(Optional)* Live Blender session running the BlenderMCP addon on `127.0.0.1:9876` for interactive iteration with `tools/bmcp.py`

Tracks export as **track format version 7** and install as user add-ons — no root access is required.

---

## Usage

### 1. Build & export a track

Each track's `build_track.py` is idempotent and runs headlessly. It generates textures, builds the scene, saves `<track_id>.blend`, exports STK track files into `tracks/<track_id>/export/`, and runs `tools/checkqa.py` to verify checkline integrity.

```sh
blender -b --python-exit-code 1 -P tracks/rivendell/build_track.py
blender -b --python-exit-code 1 -P tracks/minas_tirith/build_track.py
blender -b --python-exit-code 1 -P tracks/erebor_dale/build_track.py
blender -b --python-exit-code 1 -P tracks/moria/build_track.py
blender -b --python-exit-code 1 -P tracks/umbc_campus/build_track.py
```

### 2. Install & play

Copy the exported files into SuperTuxKart's user add-ons directory:

```sh
TRACK=rivendell
mkdir -p "${XDG_DATA_HOME:-$HOME/.local/share}/supertuxkart/addons/tracks/$TRACK"
cp -a "tracks/$TRACK/export/." "${XDG_DATA_HOME:-$HOME/.local/share}/supertuxkart/addons/tracks/$TRACK/"
```

Then launch the track (it appears in-game under **Add-Ons** as `addon_<track_id>`):

```sh
supertuxkart --track="addon_$TRACK" --ai=tux,gnu --laps=3
```

For `rivendell` and `minas_tirith`, convenience launchers install and launch in one step:

```sh
tracks/rivendell/play.sh
tracks/minas_tirith/play.sh
```

> **Note:** On some SuperTuxKart builds, launching with zero player karts (`--aiNP=...`) crashes at race start even on stock tracks. Always include at least one `--ai=` kart when smoke-testing from the command line.

### 3. Validate a track

**Checkline state-machine replay** (automatically invoked during track exports, or run standalone):

```sh
python3 tools/checkqa.py tracks/erebor_dale/export
```

`checkqa.py` replays SuperTuxKart's checkline progression over the exported `quads.xml`, `graph.xml`, and `scene.xml` — testing the racing line, parallel wide offsets, apex cuts, excursions, and alternate routes to confirm no sloppy line can silently drop a lap.

**Automated headless AI race tests** (isolated temporary user directory, no graphics required):

```sh
python3 tracks/rivendell/test_race.py
python3 tracks/minas_tirith/test_race.py
python3 tracks/moria/test_race.py
```

**Render track preview galleries** (from the generated `.blend` files):

```sh
blender -b tracks/rivendell/rivendell.blend -P tracks/rivendell/gallery.py
blender -b tracks/minas_tirith/minas_tirith.blend -P tracks/minas_tirith/gallery.py
blender -b tracks/minas_tirith/minas_tirith.blend -P tracks/minas_tirith/drive_qa.py
blender -b tracks/moria/moria.blend -P tracks/moria/drive_through.py
```

### 4. Interactive Blender iteration (optional)

If you have Blender open with the BlenderMCP addon listening on `127.0.0.1:9876`, you can inspect the scene, grab viewport screenshots, or re-run build scripts without restarting Blender:

```sh
python3 tools/bmcp.py scene
python3 tools/bmcp.py shot preview.png 1280
python3 tools/bmcp.py exec "exec(open('tracks/umbc_campus/build_track.py').read())"
```

---

## Repository Layout

```text
stk-maps/
├── README.md                    # Overview, screenshots, and usage guide
├── AGENTS.md                    # Track-engineering workflow & verified STK exporter facts
├── STK_TRACK_GUIDE.md           # Field notes on building STK tracks with Blender
├── docs/
│   └── screenshots/             # Curated showcase renders for this README
├── tools/
│   ├── bmcp.py                  # Socket client for the BlenderMCP addon (127.0.0.1:9876)
│   ├── checkqa.py               # Checkline state-machine replay verifier
│   ├── stkexport.py             # Deterministic XML post-processing (2-ahead check chain)
│   ├── gentex.py                # Procedural campus texture & signage generator (numpy/PIL)
│   ├── mapart.py                # Extract track reference data from marked campus map art
│   ├── mapref.py                # Georeferencing / red-stroke extraction helpers
│   ├── matchloop.py             # Snap a drawn racing loop onto an OSM road graph
│   ├── osmworld.py              # Build UMBC reference JSON/DEM from OSM + USGS 3DEP
│   ├── register.py              # Register schematic map pixels to real-world metres
│   ├── qa_render.py             # Targeted Blender QA camera pass for umbc_campus
│   └── shots.py                 # Random/interval drive-along renderer for live MCP sessions
└── tracks/
    ├── erebor_dale/             # build_track.py, notes.md
    ├── minas_tirith/            # build_track.py, gen_music.py, music/, play.sh, test_race.py, gallery.py, drive_qa.py, notes.md
    ├── moria/                   # build_track.py, PLAN.md, test_race.py, drive_through.py, notes.md
    ├── rivendell/               # build_track.py, play.sh, test_race.py, gallery.py, notes.md
    └── umbc_campus/             # build_track.py, ref/, textures/, notes.md
```

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `bmcp.py` can't connect | Ensure Blender is running with the BlenderMCP addon listening on `127.0.0.1:9876`, or run headlessly with `blender -b -P ...`. |
| `"cannot find the two 'antennas'"` | The main driveline row 0 must not have a rung edge between its two start-line vertices. |
| `"Main driveline missing"` | The main driveline object needs `obj["type"] = "MAIN-DRIVELINE"`. |
| Laps don't count after going wide | Run `python3 tools/checkqa.py tracks/<id>/export`; ensure gates span the drivable verge and use `tools/stkexport.py`'s 2-ahead chain. |
| Missing textures in game | Texture basenames must exist in `/usr/share/supertuxkart/data/textures/` or be shipped alongside the exported track files. |
| Track missing from menu | Verify `export/*` is copied to `~/.local/share/supertuxkart/addons/tracks/<id>/` and check `track.xml` (`version="7"`, valid `groups`). |
| `libstdc++` conflict launching Blender/STK | Prefix the command with `env -i HOME="$HOME" PATH=/usr/bin:/bin`. |

## Further Reading

- [`STK_TRACK_GUIDE.md`](STK_TRACK_GUIDE.md) — detailed field notes on geometry, drivelines, checklines, materials, and pitfalls
- [`AGENTS.md`](AGENTS.md) — verified exporter behavior, object tags, and track brief template
- [Official SuperTuxKart Making Tracks guide](https://supertuxkart.net/Making_Tracks)
