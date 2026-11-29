#!/usr/bin/env bash
# Full Android 14 GSI compilation, optionally followed by R10D image packaging.
# This pipeline has not yet completed a full source build on this machine.
set -eo pipefail
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
rom=''; variant=gapps; workspace=''; inputs=''; output=''; plan=false; update_image=false
while (($#)); do
  case "$1" in
    --rom) rom=$2; shift 2;;
    --variant) variant=$2; shift 2;;
    --workspace) workspace=$2; shift 2;;
    --inputs) inputs=$2; shift 2;;
    --out) output=$2; shift 2;;
    --plan) plan=true; shift;;
    --update-img) update_image=true; shift;;
    -h|--help)
      echo 'compile-system.sh --rom lineageos --variant gapps|vanilla --workspace /linux/path [--inputs DIR --out NEW_DIR] [--update-img] [--plan]'
      exit 0;;
    *) echo "Unknown argument: $1" >&2; exit 2;;
  esac
done
case "$rom:$variant" in lineageos:gapps|lineageos:vanilla) :;; *) echo 'Supported: LineageOS GApps/Vanilla' >&2; exit 2;; esac
[[ -n "$workspace" ]] || { echo '--workspace is required' >&2; exit 2; }
if [[ -n "$inputs" || -n "$output" ]]; then
  [[ -n "$inputs" && -n "$output" ]] || { echo 'Use --inputs and --out together' >&2; exit 2; }
fi
if $update_image && [[ -z "$inputs" ]]; then
  echo '--update-img requires --inputs and --out' >&2
  exit 2
fi
if $plan; then
  echo "Full-source build plan: $rom / $variant"
  echo "Source workspace: $workspace; lock configuration: $script_dir/source-lock.json"
  echo 'Init pinned manifest -> sync source -> apply upstream Treble patches -> build systemimage -> save resolved manifest'
  [[ -z "$inputs" ]] || echo "Then package with device inputs $inputs into $output"
  if $update_image; then echo 'Then wrap and roundtrip-verify Rockchip RKFW/RKAF upgrade/update.img'; fi
  echo 'No source sync, compilation, package write or USB access performed in plan mode.'
  exit 0
fi
[[ $(id -u) != 0 ]] || { echo 'Build as a normal Linux user; use setup-host.sh for dependencies' >&2; exit 2; }
[[ $(uname -m) == x86_64 ]] || { echo 'This recipe requires Linux x86_64' >&2; exit 2; }
for cmd in repo git git-lfs python3 make ccache; do command -v "$cmd" >/dev/null || { echo "Missing $cmd; run setup-host.sh" >&2; exit 2; }; done
workspace=$(realpath -m -- "$workspace")
case "$workspace" in /mnt/*) echo 'Use the WSL Linux filesystem for Android source, such as ~/r10d-source/lineageos' >&2; exit 2;; esac
if [[ -e "$workspace" && ! -f "$workspace/.r10d-managed-source" ]]; then
  echo 'Refusing to reuse an unmanaged source directory: upstream patch scripts reset managed checkout files.' >&2
  exit 2
fi
if [[ -f "$workspace/.r10d-managed-source" && $(cat "$workspace/.r10d-managed-source") != "$rom" ]]; then
  echo 'The managed workspace belongs to a different ROM; choose a separate directory' >&2
  exit 2
fi
mkdir -p "$workspace"
printf '%s\n' "$rom" > "$workspace/.r10d-managed-source"
available=$(df -Pk "$workspace" | awk 'NR==2 {print $4}')
(( available >= 400*1024*1024 )) || { echo 'At least 400 GiB free space is required for this full-source recipe' >&2; exit 2; }
mem=$(awk '/MemTotal:/ {print $2}' /proc/meminfo)
(( mem >= 24*1024*1024 )) || { echo 'This recipe requires at least 24 GiB RAM; 32-64 GiB is recommended' >&2; exit 2; }
[[ -z "$inputs" ]] || inputs=$(realpath -- "$inputs")
[[ -z "$output" ]] || output=$(realpath -m -- "$output")
cd "$workspace"
mkdir -p r10d-logs r10d-artifacts
exec > >(tee -a r10d-logs/build.log) 2>&1
value() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]][sys.argv[3]])' "$script_dir/source-lock.json" "$rom" "$1"; }
clone_pin() {
  local url=$1 commit=$2 dest=$3
  if [[ ! -d "$dest/.git" ]]; then
    git init "$dest"
    git -C "$dest" remote add origin "$url"
    git -C "$dest" fetch --depth=1 origin "$commit"
    git -C "$dest" checkout --detach FETCH_HEAD
  fi
  [[ $(git -C "$dest" rev-parse HEAD) == "$commit" ]] || { echo "Unexpected helper revision in $dest" >&2; return 1; }
}
if [[ ! -d .repo ]]; then
  repo init -u "$(value manifest_url)" -b "$(value manifest_commit)" \
    --depth=1 --no-clone-bundle --git-lfs --repo-rev=v2.45
fi
[[ $(git -C .repo/manifests rev-parse HEAD) == "$(value manifest_commit)" ]] || { echo 'Manifest checkout differs from the pinned top-level revision' >&2; exit 2; }
export USE_CCACHE=1 CCACHE_COMPRESS=1
export CCACHE_DIR="$workspace/.ccache"
export R10D_BUILD_JOBS=${R10D_BUILD_JOBS:-8}
export R10D_SYNC_JOBS=${R10D_SYNC_JOBS:-6}
export NINJA_HIGHMEM_NUM_JOBS=${NINJA_HIGHMEM_NUM_JOBS:-2}
ccache -M "${R10D_CCACHE_SIZE:-30G}"
clone_pin "$(value builder_url)" "$(value builder_commit)" lineage_build_unified
clone_pin "$(value patches_url)" "$(value patches_commit)" lineage_patches_unified
python3 "$script_dir/prepare-lineage-helper.py" lineage_build_unified/build_unified.sh r10d-build-lineage.sh
export R10D_ARTIFACT_DIR="$workspace/r10d-artifacts"
target=64GN; product=gsi_arm64_gN
[[ "$variant" != vanilla ]] || { target=64VN; product=gsi_arm64_vN; }
# Upstream handles local manifests, sync, repopick, patch groups and system compilation.
bash r10d-build-lineage.sh treble "$target"
image=$(find "$R10D_ARTIFACT_DIR" -maxdepth 1 -name "lineage-*-${product}.img" -printf '%T@ %p\n' | sort -nr | head -n1 | cut -d' ' -f2-)

[[ -n "$image" && -s "$image" ]] || { echo 'Build returned without a system image' >&2; exit 1; }
repo manifest -r -o "$workspace/r10d-logs/resolved-manifest.xml"
cp "$script_dir/source-lock.json" "$workspace/r10d-logs/top-level-lock.json"
sha256sum "$image" > "$workspace/r10d-artifacts/system.SHA256SUMS"
echo "System compiled: $image"
if [[ -n "$inputs" ]]; then
  extra=()
  if $update_image; then extra+=(--update-img); fi
  python3 "$script_dir/package.py" --rom "$rom" --variant "$variant" --inputs "$inputs" \
    --out "$output" --system "$image" --custom-system "${extra[@]}"
fi
