#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 3 || ( "$1" != gapps && "$1" != vanilla ) ]]; then
    echo 'Usage: prepare-gsi.sh gapps|vanilla WORK_DIRECTORY OUTPUT_DIRECTORY' >&2
    exit 2
fi

variant=$1
work=$2
output=$3
project=$(cd -- "$(dirname -- "$0")" && pwd)
mkdir -p -- "$work" "$output"
inputs=$(python3 - "$project/versions.json" "$variant" <<'PY'
import json
import sys
from pathlib import Path

version = json.loads(Path(sys.argv[1]).read_text())['lineageos-' + sys.argv[2]]
for field in ('url', 'compressed_sha256', 'system_sha256'):
    print(version[field])
PY
)
mapfile -t reference <<< "$inputs"
archive="$work/gsi.img.gz"
unpacked="$work/gsi-unpacked.img"
curl --fail --location --retry 3 "${reference[0]}" --output "$archive"
echo "${reference[1]}  $archive" | sha256sum -c -
gzip -dc "$archive" > "$unpacked"
rm -- "$archive"
system=$unpacked
if [[ "$(xxd -l 4 -p "$unpacked")" == 3aff26ed ]]; then
    system="$work/system.img"
    simg2img "$unpacked" "$system"
    rm -- "$unpacked"
fi
echo "${reference[2]}  $system" | sha256sum -c -
zstd -q -3 -T2 "$system" -o "$output/lineageos-$variant-system.img.zst"
(cd "$output" && sha256sum "lineageos-$variant-system.img.zst" > SHA256SUMS)
rm -- "$system"
