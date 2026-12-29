#!/usr/bin/env bash
# mix1988/openwrt-qualcommax-nss tracks a partial feeds/nss_packages overlay
# (qca-nss-drv Makefile + patches, qca-nss-ecm patch). `feeds update -a`
# deletes that directory and clones upstream qosmio/nss-packages, dropping
# the overlay (including the qca-nss-drv CFLAGS_MODULE fix required on
# Linux 6.18). Re-apply the files tracked in the mix repo's HEAD afterwards.
set -euo pipefail

SRC_DIR="${1:?Usage: restore-qualcommax-feed-overlays.sh <qualcommax_src_dir>}"
cd "$SRC_DIR"

if ! git -C "$SRC_DIR" rev-parse --verify HEAD >/dev/null 2>&1; then
  echo "ERROR: $SRC_DIR is not a git checkout; cannot restore feeds overlays" >&2
  exit 1
fi

if ! git -C "$SRC_DIR" cat-file -e HEAD:feeds 2>/dev/null; then
  echo "[INFO] mix repo has no tracked feeds/ overlay; nothing to restore."
  exit 0
fi

# Restore only. Untracked files from the upstream feed clone (e.g. extra
# qca-nss-drv patches) are intentionally preserved.
git -C "$SRC_DIR" archive HEAD feeds | tar -x -C "$SRC_DIR"

count="$(git -C "$SRC_DIR" ls-tree -r --name-only HEAD feeds | wc -l)"
echo "[OK] Restored $count mix-tracked feed overlay files from HEAD into $SRC_DIR/feeds:"
git -C "$SRC_DIR" ls-tree -r --name-only HEAD feeds | sed 's/^/  - /'
