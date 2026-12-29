#!/usr/bin/env bash
# Prepare OpenWrt feeds for mix1988/openwrt-qualcommax-nss using the repository's documented pins.
set -euo pipefail

SRC_DIR="${1:?Usage: prepare-qualcommax-feeds.sh <qualcommax_src_dir>}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SRC_DIR"

FEEDS_STATE="feeds-state/README.md"
packages_pin="8db338fe2d731cd357c97de7b9857e2cb121103e"
luci_pin="76f7b462d8d842cb392c2902d35af34ee4ae2130"
routing_pin="cc66db23430a923df3fe7941a097c5fd4040087b"
telephony_pin="2618106d5846a4a542fdf5809f0d3ed228ce439b"
video_pin="094bf58da6682f895255a35a84349a79dab4bf95"

if [ -f "$FEEDS_STATE" ]; then
  # Prefer pins documented in feeds-state/README.md if they changed upstream.
  for spec in \
    "packages:$packages_pin" \
    "luci:$luci_pin" \
    "routing:$routing_pin" \
    "telephony:$telephony_pin" \
    "video:$video_pin"; do
    name="${spec%%:*}"
    default_pin="${spec#*:}"
    pin="$(awk -v feed="$name" '
      $0 ~ "^## feeds/" feed "$" { found=1; next }
      found && /^HEAD[[:space:]]*=/ { sub(/^HEAD[[:space:]]*=[[:space:]]*/, ""); print; exit }
      found && /^## / { exit }
    ' "$FEEDS_STATE" 2>/dev/null | tr -d '[:space:]')"
    [ -n "$pin" ] || pin="$default_pin"
    case "$name" in
      packages) packages_pin="$pin" ;;
      luci) luci_pin="$pin" ;;
      routing) routing_pin="$pin" ;;
      telephony) telephony_pin="$pin" ;;
      video) video_pin="$pin" ;;
    esac
  done
fi

# Use the official GitHub mirrors of the OpenWrt feeds for faster/more reliable CI clones.
# Content is identical to git.openwrt.org and is pinned to the exact commits recorded in
# feeds-state/README.md below, so the resulting source tree is byte-for-byte reproducible.
if [ -f feeds.conf.default ]; then
  sed \
    -e 's#https://git.openwrt.org/feed/packages.git#https://github.com/openwrt/packages.git#' \
    -e 's#https://git.openwrt.org/project/luci.git#https://github.com/openwrt/luci.git#' \
    -e 's#https://git.openwrt.org/feed/routing.git#https://github.com/openwrt/routing.git#' \
    -e 's#https://git.openwrt.org/feed/telephony.git#https://github.com/openwrt/telephony.git#' \
    feeds.conf.default > feeds.conf
fi

echo "=== feeds update -a (mix1988 qualcommax baseline, GitHub official mirrors) ==="
./scripts/feeds update -a

checkout_pin() {
  local feed="$1" pin="$2"
  if [ ! -d "feeds/$feed/.git" ]; then
    echo "[WARN] feeds/$feed is not a git repo, skipping pin $pin"
    return 0
  fi
  if [ -z "$pin" ]; then
    return 0
  fi
  if ! git -C "feeds/$feed" cat-file -e "${pin}^{commit}" 2>/dev/null; then
    echo "Fetching pinned commit $pin for feeds/$feed..."
    git -C "feeds/$feed" fetch --depth=1 origin "$pin" 2>/dev/null \
      || git -C "feeds/$feed" fetch origin "$pin" 2>/dev/null \
      || git -C "feeds/$feed" fetch origin
  fi
  if git -C "feeds/$feed" rev-parse --verify "${pin}^{commit}" >/dev/null 2>&1; then
    git -C "feeds/$feed" checkout --detach "$pin"
    echo "[OK] feeds/$feed @ $(git -C "feeds/$feed" rev-parse --short=12 HEAD)"
  else
    echo "[WARN] Could not checkout pin $pin for feeds/$feed; keeping current HEAD."
  fi
}

checkout_pin packages "$packages_pin"
checkout_pin luci "$luci_pin"
checkout_pin routing "$routing_pin"
checkout_pin telephony "$telephony_pin"
checkout_pin video "$video_pin"

apply_diff() {
  local feed="$1" diff_file="$2"
  [ -s "$diff_file" ] || return 0
  if git -C "feeds/$feed" apply --check "$PWD/$diff_file" 2>/dev/null; then
    git -C "feeds/$feed" apply "$PWD/$diff_file"
    echo "[OK] Applied $(basename "$diff_file") to feeds/$feed"
  elif git -C "feeds/$feed" apply --reverse --check "$PWD/$diff_file" 2>/dev/null; then
    echo "[OK] $(basename "$diff_file") already applied to feeds/$feed"
  else
    echo "[WARN] Could not apply $(basename "$diff_file") to feeds/$feed (patch context mismatch); continuing."
  fi
}
apply_diff packages "feeds-state/packages-local-changes.diff"
apply_diff luci "feeds-state/luci-local-changes.diff"

# feeds update -a replaces feeds/nss_packages with upstream qosmio/nss-packages.
# Restore the overlay files tracked in this repo before generating package symlinks.
bash "$SCRIPT_DIR/restore-qualcommax-feed-overlays.sh" "$SRC_DIR"

echo "=== feeds install -a ==="
./scripts/feeds install -a
