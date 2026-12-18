#!/bin/bash
set -eu
source_dir="$(cd "$(dirname "$0")" && pwd)/export"
target="${XDG_DATA_HOME:-$HOME/.local/share}/supertuxkart/addons/tracks/rivendell"
if [[ -e "$target" && ! -f "$target/rivendell_track.spm" ]]; then
    echo "Cannot install over unrelated directory $target" >&2
    exit 1
fi
mkdir -p "$target"
cp -a "$source_dir/." "$target/"
exec /usr/bin/supertuxkart --track=addon_rivendell --ai=tux,gnu --laps=3 "$@"
