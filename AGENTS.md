# AGENTS.md

SuperTuxKart (STK) track engineering repo. Every track is generated deterministically from `tracks/<id>/build_track.py` using Blender (`bpy`) and the `stk-blender` addons (`io_scene_spm`, `io_antarctica_scene`). `.blend` and `export/` are build outputs.

## Environment

- Blender: `/usr/bin/blender` (5.3.0), addons in `~/.config/blender/5.3/scripts/addons/`
- STK binary and assets: `/usr/bin/supertuxkart`, `/usr/share/supertuxkart/data`
- User add-on install path: `~/.local/share/supertuxkart/addons/tracks/<id>/` (appears as `addon_<id>`)
- Export format: `track_version = 7` (int)
- Optional live Blender socket: `python3 tools/bmcp.py {scene|shot|exec}` on `127.0.0.1:9876`. If it fails, retry once, then run `blender -b -P tracks/<id>/build_track.py`.

## Ground truth

Check these instead of guessing:

- Exporter addon source: `~/.config/blender/5.3/scripts/addons/io_antarctica_scene/`
- Stock tracks: `/usr/share/supertuxkart/data/tracks/*/`
- Track building rules: `STK_TRACK_GUIDE.md`
- Official tutorial: https://supertuxkart.net/Making_Tracks

## Rules

- Keep build scripts idempotent: delete previously generated objects before rebuilding.
- Fold every interactive change back into `build_track.py`.
- Model in Blender Z-up; do not hand-swap Y/Z.
- Driveline row 0 must have no rung edge (exactly two degree-1 antenna vertices) and sit on the start line, at least as wide as the road.
- Main driveline needs `obj["type"] = "MAIN-DRIVELINE"` and `obj["activate"] = "<first checkline group>"`.
- Shortcut routes need one paired checkline per bypassed group, using the same group names in order.
- Run `tools/stkexport.py`'s `check_chain()` after export and pass `tools/checkqa.py` before accepting an export.
- Smoke-test headless with at least one `--ai=` kart (`--aiNP=` alone segfaults at race start):
  `supertuxkart --profile-laps=1 -N --track=addon_<id> --laps=1 --ai=tux,gnu --no-graphics`
- Only use stock STK assets or original/license-compatible assets.
- Diagnose from actual logs and tracebacks, not guesses.

## Workflow

1. Fill in a short brief (`track_id`, `name`, `groups`, `designer`, length, difficulty, features).
2. Build centerline, drivelines, and checklines first; verify topology.
3. Add road, terrain (solid ground under all driveline quads), objects, and items.
4. Set scene properties and export to `tracks/<id>/export/`.
5. Run `checkqa.py` and headless `--profile-laps` tests, then fix and repeat.

## Done criteria

- Export finishes with zero errors and no missing-texture warnings.
- `tools/checkqa.py` passes on `tracks/<id>/export/`.
- AI karts finish 3 laps cleanly with no stuck loops or unexpected rescues.
- `screenshot.jpg` and scene properties are set.
