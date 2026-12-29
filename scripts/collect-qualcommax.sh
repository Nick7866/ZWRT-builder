#!/usr/bin/env bash
set -euo pipefail

# Usage: collect-qualcommax.sh <src_dir> <out_dir> <job_id> <profiles_csv> <source_sha> <kernel_ver> [source_branch]
SRC_DIR="${1:?Missing src_dir}"
OUT_DIR="${2:?Missing out_dir}"
JOB_ID="${3:?Missing job_id}"
PROFILES_CSV="${4:?Missing profiles_csv}"
SOURCE_SHA="${5:?Missing source_sha}"
KERNEL_VER="${6:?Missing kernel_ver}"
SOURCE_BRANCH="${7:-main}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

python3 "${SCRIPT_DIR}/pack-qualcommax.py" \
  --src-dir "$SRC_DIR" \
  --out-dir "$OUT_DIR" \
  --devices "${REPO_ROOT}/configs/devices.json" \
  --job-id "$JOB_ID" \
  --profiles "$PROFILES_CSV" \
  --source-sha "$SOURCE_SHA" \
  --source-branch "$SOURCE_BRANCH" \
  --kernel-ver "$KERNEL_VER"

echo "=== Output bundles for job '${JOB_ID}' ==="
ls -lh "$OUT_DIR"
