#!/usr/bin/env bash
# Generate the effective OpenWrt .config for cmcc_rax3000q from the mix1988 baseline.
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "Usage: $0 <qualcommax_src_dir> <out_config>" >&2
  exit 2
fi

SRC_DIR="$1"
OUT_CONFIG="$2"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OVERLAY="${SCRIPT_DIR}/../configs/cmcc_rax3000q.config"

test -f "$SRC_DIR/.config" || { echo "ERROR: $SRC_DIR/.config not found" >&2; exit 1; }
test -f "$OVERLAY" || { echo "ERROR: $OVERLAY not found" >&2; exit 1; }

python3 "${SCRIPT_DIR}/apply-config-overrides.py" "$SRC_DIR/.config" "$OVERLAY" "$OUT_CONFIG"
