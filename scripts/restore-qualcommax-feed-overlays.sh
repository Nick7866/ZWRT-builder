#!/usr/bin/env bash
# mix1988/openwrt-qualcommax-nss tracks a partial feeds/nss_packages overlay
# (qca-nss-drv Makefile + patches, qca-nss-ecm patch). `feeds update -a`
# deletes that directory and clones upstream qosmio/nss-packages, dropping
# the overlay (including the qca-nss-drv CFLAGS_MODULE fix required on
# Linux 6.18). Re-apply the files tracked in the mix repo's HEAD afterwards,
# then add builder-local patches kept in this repository.
set -euo pipefail

SRC_DIR="${1:?Usage: restore-qualcommax-feed-overlays.sh <qualcommax_src_dir>}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOCAL_PATCH_DIR="$SCRIPT_DIR/qualcommax-patches"
cd "$SRC_DIR"

if ! git -C "$SRC_DIR" rev-parse --verify HEAD >/dev/null 2>&1; then
  echo "ERROR: $SRC_DIR is not a git checkout; cannot restore feeds overlays" >&2
  exit 1
fi

if git -C "$SRC_DIR" cat-file -e HEAD:feeds 2>/dev/null; then
  # Restore only. Untracked files from the upstream feed clone (e.g. extra
  # qca-nss-drv patches) are intentionally preserved.
  git -C "$SRC_DIR" archive HEAD feeds | tar -x -C "$SRC_DIR"

  count="$(git -C "$SRC_DIR" ls-tree -r --name-only HEAD feeds | wc -l)"
  echo "[OK] Restored $count mix-tracked feed overlay files from HEAD into $SRC_DIR/feeds:"
  git -C "$SRC_DIR" ls-tree -r --name-only HEAD feeds | sed 's/^/  - /'
else
  echo "[INFO] mix repo has no tracked feeds/ overlay; skipping archive restore."
fi

if [ -d "$LOCAL_PATCH_DIR" ]; then
  shopt -s nullglob
  patches=("$LOCAL_PATCH_DIR"/*.patch)
  shopt -u nullglob
  if [ "${#patches[@]}" -gt 0 ]; then
    dst="$SRC_DIR/feeds/nss_packages/qca-nss-drv/patches"
    mkdir -p "$dst"
    cp -f "${patches[@]}" "$dst/"
    for p in "${patches[@]}"; do
      echo "[OK] Installed builder patch feeds/nss_packages/qca-nss-drv/patches/$(basename "$p")"
    done
  fi
fi

LOCAL_FILE_DIR="$SCRIPT_DIR/qualcommax-feed-files"
if [ -d "$LOCAL_FILE_DIR" ]; then
  cp -a "$LOCAL_FILE_DIR"/. "$SRC_DIR/feeds/nss_packages/"
  echo "[OK] Installed builder feed files from $LOCAL_FILE_DIR:"
  find "$LOCAL_FILE_DIR" -type f -printf '  - %P\n' | sort
fi