#!/usr/bin/env bash
# Install the pinned Argon LuCI theme source package for the RAX3000Q build only.
set -euo pipefail

QUALCOMMAX_DIR="${1:?Usage: install-qualcommax-argon.sh <qualcommax_dir>}"
ARGON_REPO="${ARGON_REPO:-https://github.com/jerrykuku/luci-theme-argon.git}"
ARGON_SHA="${ARGON_SHA:-2480bac3c54b6dddcbef463b7bb106230deac9ae}"

DEST_ROOT="${QUALCOMMAX_DIR}/package/custom"
DEST="${DEST_ROOT}/luci-theme-argon"

TMP_WORK="$(mktemp -d)"
trap 'rm -rf "$TMP_WORK"' EXIT

echo "=== Fetching luci-theme-argon (${ARGON_REPO} @ ${ARGON_SHA:0:8}) ==="
git -C "$TMP_WORK" init -q
git -C "$TMP_WORK" remote add origin "$ARGON_REPO"
fetched=0
for attempt in 1 2 3 4 5; do
  if git -C "$TMP_WORK" fetch -q --depth=1 origin "$ARGON_SHA"; then
    fetched=1
    break
  fi
  echo "[WARN] Argon fetch attempt ${attempt}/5 failed; retrying..." >&2
  sleep $((attempt * 3))
done
[ "$fetched" = "1" ] || { echo "ERROR: failed to fetch Argon ${ARGON_SHA}" >&2; exit 1; }
git -C "$TMP_WORK" checkout -q --detach FETCH_HEAD

test -f "$TMP_WORK/Makefile" || { echo "ERROR: Argon Makefile not found" >&2; exit 1; }
grep -q 'luci.mk' "$TMP_WORK/Makefile" || { echo "ERROR: not an OpenWrt LuCI package" >&2; exit 1; }

mkdir -p "$DEST_ROOT"
rm -rf "$DEST"
cp -a "$TMP_WORK" "$DEST"
rm -rf "$DEST/.git"
echo "[OK] Installed luci-theme-argon@${ARGON_SHA:0:8} -> ${DEST}"
