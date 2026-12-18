# STK Track Guide

Short reference for building SuperTuxKart tracks in Blender with `io_scene_spm` and `io_antarctica_scene` (track format version 7). Ground truth lives in the addon source (`~/.config/blender/5.3/scripts/addons/io_antarctica_scene/`) and stock exports under `/usr/share/supertuxkart/data/tracks/`.

## Core rules

- Keep `build_track.py` idempotent and deterministic (fixed seeds, clean previous generated objects first). `.blend` and `export/` are build outputs.
- Model in Blender Z-up. Exporters convert to `(x, z, y)` automatically; never hand-swap axes.
- Scale: 1 unit = 1 m. Karts are ~1.5 to 2 m wide; roads are usually 10 to 15 m wide.
- Every driveline quad needs solid ground beneath it. If you bank a road, build the terrain from the road so grass does not poke through.
- Export with `track_version = 7` (int). Install by copying `export/*` to `~/.local/share/supertuxkart/addons/tracks/<id>/` (appears as `addon_<id>`).

## Scene properties

Set custom properties on `bpy.data.scenes[0]` (strings except `track_version` and `default_num_laps`):

```python
"is_stk_track": "true",          # required
"code": "<track_id>",            # required
"name": "Display Name",
"track_version": 7,              # int
"groups": "addons",              # or "standard"
"designer": "...",
"music": "kart_grand_prix.music",
"screenshot": "screenshot.jpg",
"sky_type": "box",               # sky_texture1..6 = north, top, bottom, east, west, south
"camera_far": "3200.0",
"default_num_laps": 3,
"smooth_normals": "false",
"shadows": "true",
"duringday": "day",
"start_karts_per_row": "3",
"start_forwards_distance": "1.5",
"start_sidewards_distance": "1.8",
"start_upwards_distance": "0.1",
```

Stock skybox sets in `/usr/share/supertuxkart/data/textures/`: `generic_lightblue_skybox_*.png`, `generic_dark_skybox_*.png`, `blue_sky_*.png`.

## Object tags

Set `obj["type"]` (case-insensitive):

- `MAIN-DRIVELINE`: main loop (laps, AI, rescue)
- `DRIVELINE`: shortcut or alternate route
- `CHECK`: checkline mesh (exact 2 vertices, 1 edge)
- `LAP`, `GOAL`: special checkline types
- `OBJECT`: standalone mesh (own `.spm` + `scene.xml` entry)
- `NONE`: static mesh merged into `<code>_track.spm`
- `IGNORE`: skipped

Items (`item`, `nitro-big`, `nitro-small`, `zipper`, etc.) are empty objects with `obj["type"]`.

## Driveline topology

A driveline is a wireframe quad-strip ("ladder") of 2-vertex rows along the racing line, spaced ~3.5 to 4.5 m:

- Connect consecutive rows with rail edges on both sides.
- Connect the two vertices of each row with a rung edge at every row **except row 0**.
- Row 0 sits on the start/finish line and its two vertices each have degree 1 (the two "antennas" required by the exporter). Anything else causes `"cannot find the two 'antennas'"`.
- Faces are optional; if added, skip row 0 so the antenna gap stays open.
- The lap line width equals the driveline width, not the road width. Keep row 0 at least as wide as the road.
- The main driveline sets `obj["activate"] = "<first checkline group>"`.

## Checklines and shortcuts

- Place 2-vertex gates spanning the road plus drivable verge (~4.5 to 6 m extra per side, up to 12 m on open grass).
- Each gate sets `obj["name"] = "<group>"` and `obj["activate"] = "<next group>"`. The last group activates `"lap"`.
- **Shortcuts must have one gate for every group they bypass**, sharing the same group names in order. Otherwise a kart taking the shortcut skips a required group and stops counting laps.
- Keep shortcut gates inside the branch (`1 < offset < span - 1`, placed around 10% to 90% of the branch length). Do not leave a large margin at the rejoin end or the last bypassed group gets dropped.
- After export, run `tools/stkexport.py`'s `check_chain()` on `scene.xml` so each group arms the next 2 groups (one missed gate will not kill a lap; two in a row still stop it).
- Always run `python3 tools/checkqa.py tracks/<id>/export` to replay STK's checkline state machine across racing lines, wide offsets, apex cuts, excursions, and shortcuts.

## Materials and textures

A material exports only if it has a node named `Principled BSDF` with an Image Texture linked to Base Color. The image basename becomes the STK texture name and must exist in `/usr/share/supertuxkart/data/textures/` or be copied into `export/`.

Useful material custom properties:

- `zipper="yes"` (with optional `zipper_duration`, `zipper_max_speed_increase`, `zipper_fade_out_time`, `zipper_speed_gain`, `zipper_min_speed`)
- `reset="yes"` (rescues karts on contact, used for water/lava hazards)

Note: the exporter silently skips materials with only default properties. That log message is normal for plain textured meshes.

## Export and testing

Export with:

```python
bpy.ops.screen.stk_track_export(filepath=<output_dir>)
```

Verify headless drivability with `--profile-laps` (always include at least one `--ai=` kart; `--aiNP=` alone crashes at race start on some builds):

```sh
supertuxkart --profile-laps=1 -N --track=addon_<id> --laps=1 --ai=tux,gnu --no-graphics
```

It prints per-kart `time`, `average_speed`, `top_speed`, `skid_time`, and `rescue_count`. Use `pkill -x supertuxkart` (not `pkill -f`) to stop stray runs.

Replace the exporter's default `screenshot.jpg` after export if you want a better menu thumbnail.
