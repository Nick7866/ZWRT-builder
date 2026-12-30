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
LOCAL_ECM_PATCH_DIR="$SCRIPT_DIR/qualcommax-ecm-patches"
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

# Upstream qosmio still ships the old qca-nss-ecm 0025 patch, which conflicts
# with mix's replacement 0025-ecm-ppp-lockless-all.patch (applied on top of
# the same source hunks and rejected by quilt). Remove the obsolete copy.
rm -f "$SRC_DIR/feeds/nss_packages/qca-nss-ecm/patches/0025-ecm_interface-fix-ppp-deadlock-use-lockless-functions.patch"

# qca-nss-ecm's upstream OpenWrt Makefile still passes flags via the
# pre-6.15 EXTRA_CFLAGS= module variable (ignored by Linux 6.18 kbuild), and
# its source needs the same warning suppressions that mix carries in its
# untracked 0026-ecm-append-extra-cflags.patch. Adapt the package Makefile
# after restoring the feed overlay so the build matches the mix tree.
ECM_MAKEFILE="$SRC_DIR/feeds/nss_packages/qca-nss-ecm/Makefile"
if [ -f "$ECM_MAKEFILE" ]; then
  if grep -q 'EXTRA_CFLAGS="\$(EXTRA_CFLAGS)"' "$ECM_MAKEFILE"; then
    sed -i 's|EXTRA_CFLAGS="\$(EXTRA_CFLAGS)"|CFLAGS_MODULE="$(EXTRA_CFLAGS)" CFLAGS_KERNEL="$(EXTRA_CFLAGS)"|' "$ECM_MAKEFILE"
    echo "[OK] Adapted qca-nss-ecm Makefile to pass EXTRA_CFLAGS via CFLAGS_MODULE/CFLAGS_KERNEL"
  fi
  if ! grep -q 'Wno-missing-prototypes' "$ECM_MAKEFILE"; then
    sed -i '/^define Build\/Compile/i EXTRA_CFLAGS+= -Wno-missing-declarations -Wno-missing-prototypes -Wno-empty-body -Wno-unused-variable' "$ECM_MAKEFILE"
    echo "[OK] Added warning suppressions to qca-nss-ecm EXTRA_CFLAGS"
  fi
  # qca-nss-ecm's bonding offload calls QCA-specific bond_cb APIs that are
  # not present in the Linux 6.18 kernel used by mix1988's tree (the 6.18
  # target only carries the bond->id patch). Disable ECM bond offload so
  # ecm_bond_notifier.c is excluded; normal kernel bonding still works.
  if grep -q 'ECM_INTERFACE_BOND_ENABLE=y' "$ECM_MAKEFILE"; then
    sed -i 's/ECM_INTERFACE_BOND_ENABLE=y/ECM_INTERFACE_BOND_ENABLE=n/' "$ECM_MAKEFILE"
    echo "[OK] Disabled qca-nss-ecm bonding offload (bond_cb API absent on Linux 6.18)"
  fi
fi

# qca-nss-clients also passes its include paths and compat.h through
# EXTRA_CFLAGS=, which Linux 6.18 kbuild ignores. Forward the same flags via
# CFLAGS_MODULE/CFLAGS_KERNEL so headers like nss_api_if.h are found.
CLIENTS_MAKEFILE="$SRC_DIR/feeds/nss_packages/qca-nss-clients/Makefile"
if [ -f "$CLIENTS_MAKEFILE" ]; then
  if grep -q 'EXTRA_CFLAGS="\$(EXTRA_CFLAGS) -include \$(PKG_BUILD_DIR)/compat.h"' "$CLIENTS_MAKEFILE"; then
    sed -i 's|EXTRA_CFLAGS="\$(EXTRA_CFLAGS) -include \$(PKG_BUILD_DIR)/compat.h"|CFLAGS_MODULE="$(EXTRA_CFLAGS) -include $(PKG_BUILD_DIR)/compat.h" CFLAGS_KERNEL="$(EXTRA_CFLAGS) -include $(PKG_BUILD_DIR)/compat.h"|' "$CLIENTS_MAKEFILE"
    echo "[OK] Adapted qca-nss-clients Makefile to pass EXTRA_CFLAGS via CFLAGS_MODULE/CFLAGS_KERNEL"
  fi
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

if [ -d "$LOCAL_ECM_PATCH_DIR" ]; then
  shopt -s nullglob
  ecm_patches=("$LOCAL_ECM_PATCH_DIR"/*.patch)
  shopt -u nullglob
  if [ "${#ecm_patches[@]}" -gt 0 ]; then
    dst="$SRC_DIR/feeds/nss_packages/qca-nss-ecm/patches"
    mkdir -p "$dst"
    cp -f "${ecm_patches[@]}" "$dst/"
    for p in "${ecm_patches[@]}"; do
      echo "[OK] Installed builder patch feeds/nss_packages/qca-nss-ecm/patches/$(basename "$p")"
    done
  fi
fi

LOCAL_CLIENTS_PATCH_DIR="$SCRIPT_DIR/qualcommax-clients-patches"
if [ -d "$LOCAL_CLIENTS_PATCH_DIR" ]; then
  shopt -s nullglob
  clients_patches=("$LOCAL_CLIENTS_PATCH_DIR"/*.patch)
  shopt -u nullglob
  if [ "${#clients_patches[@]}" -gt 0 ]; then
    dst="$SRC_DIR/feeds/nss_packages/qca-nss-clients/patches"
    mkdir -p "$dst"
    cp -f "${clients_patches[@]}" "$dst/"
    for p in "${clients_patches[@]}"; do
      echo "[OK] Installed builder patch feeds/nss_packages/qca-nss-clients/patches/$(basename "$p")"
    done
  fi
fi

LOCAL_FILE_DIR="$SCRIPT_DIR/qualcommax-feed-files"
if [ -d "$LOCAL_FILE_DIR" ]; then
  cp -a "$LOCAL_FILE_DIR"/. "$SRC_DIR/feeds/nss_packages/"
  echo "[OK] Installed builder feed files from $LOCAL_FILE_DIR:"
  find "$LOCAL_FILE_DIR" -type f -printf '  - %P\n' | sort
fi