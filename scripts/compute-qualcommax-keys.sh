#!/usr/bin/env bash
set -euo pipefail

SRC_DIR="${1:?Usage: compute-qualcommax-keys.sh <qualcommax_dir> <config_file> [dockerfile]}"
CONFIG_FILE="${2:?Usage: compute-qualcommax-keys.sh <qualcommax_dir> <config_file> [dockerfile]}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
DOCKERFILE="${3:-${REPO_ROOT}/docker/Dockerfile}"

if [ ! -d "$SRC_DIR/.git" ]; then
  echo "ERROR: $SRC_DIR is not a git repository" >&2
  exit 1
fi

git_obj_hash() {
  git -C "$SRC_DIR" rev-parse "HEAD:${1}" 2>/dev/null || echo "missing"
}

SRC_SHA="$(git -C "$SRC_DIR" rev-parse HEAD)"
SRC_SHORT_SHA="$(git -C "$SRC_DIR" rev-parse --short=8 HEAD)"

KERNEL_PATCHVER="$(
  sed -n 's/^KERNEL_PATCHVER[[:space:]]*:=[[:space:]]*//p' "$SRC_DIR/target/linux/qualcommax/Makefile" 2>/dev/null \
    | head -n1 \
    | tr -d '[:space:]'
)"
KERNEL_PATCHVER="${KERNEL_PATCHVER:-6.18}"

KERNEL_REL_PATH=""
for candidate in \
  "target/linux/generic/kernel-${KERNEL_PATCHVER}" \
  "include/kernel-${KERNEL_PATCHVER}"; do
  if [ -f "$SRC_DIR/$candidate" ]; then
    KERNEL_REL_PATH="$candidate"
    break
  fi
done
if [ -z "$KERNEL_REL_PATH" ]; then
  echo "ERROR: Could not locate kernel-${KERNEL_PATCHVER} metadata file in $SRC_DIR" >&2
  exit 1
fi

TOOLS_TREE="$(git_obj_hash tools)"
TOOLCHAIN_TREE="$(git_obj_hash toolchain)"
KERNEL_BLOB="$(git_obj_hash "$KERNEL_REL_PATH")"
KVER_MK_BLOB="$(git_obj_hash include/kernel-version.mk)"
TC_BUILD_MK_BLOB="$(git_obj_hash include/toolchain-build.mk)"
HOST_BUILD_MK_BLOB="$(git_obj_hash include/host-build.mk)"
RULES_MK_BLOB="$(git_obj_hash rules.mk)"
CONFIG_BUILD_IN_BLOB="$(git_obj_hash config/Config-build.in)"
QCOM_TARGET_MK_BLOB="$(git_obj_hash target/linux/qualcommax/Makefile)"
IPQ50XX_TARGET_MK_BLOB="$(git_obj_hash target/linux/qualcommax/ipq50xx/target.mk)"

FEEDS_OVERLAY_TREE="$(git_obj_hash feeds)"
# Feed layout + pinned feed commits (feeds-state/README.md) + mix-tracked feeds overlay affect downloaded source / build outputs.
FEEDS_HASH="$(
  {
    sha256sum "$SRC_DIR/feeds.conf.default" | cut -d' ' -f1
    [ -f "$SRC_DIR/feeds-state/README.md" ] && sha256sum "$SRC_DIR/feeds-state/README.md" | cut -d' ' -f1
    [ -f "$SRC_DIR/feeds-state/packages-local-changes.diff" ] && sha256sum "$SRC_DIR/feeds-state/packages-local-changes.diff" | cut -d' ' -f1
    [ -f "$SRC_DIR/feeds-state/luci-local-changes.diff" ] && sha256sum "$SRC_DIR/feeds-state/luci-local-changes.diff" | cut -d' ' -f1
    printf '%s\n' "$FEEDS_OVERLAY_TREE"
  } | sha256sum | cut -c1-16
)"
KERNEL_HASH="$(printf '%s' "$KERNEL_BLOB" | sha256sum | cut -c1-12)"

FLAG_FILES=("$CONFIG_FILE")
TOOLS_FLAGS_HASH="$(
  grep -hE '^CONFIG_(DEVEL|CCACHE|SDK|USE_MOLD|BPF_TOOLCHAIN|BUILD_ALL_HOST_TOOLS|TARGET_INITRAMFS_COMPRESSION|GCC_|MUSL|GLIBC)' "${FLAG_FILES[@]}" 2>/dev/null \
    | sort -u \
    | sha256sum \
    | cut -c1-12
)"

if [ -f "$DOCKERFILE" ]; then
  DOCKER_ENV_HASH="$(sha256sum "$DOCKERFILE" | cut -c1-12)"
else
  DOCKER_ENV_HASH="host-fallback"
fi

TOOLCHAIN_HASH="$(
  printf '%s\n%s\n%s\n%s\n%s\n%s\n%s\n%s\n%s\n%s\n%s\n%s\nqca-docker-ubuntu2404-x86_64-%s\n' \
    "$TOOLS_TREE" \
    "$TOOLCHAIN_TREE" \
    "$KERNEL_PATCHVER" \
    "$KERNEL_BLOB" \
    "$KVER_MK_BLOB" \
    "$TC_BUILD_MK_BLOB" \
    "$HOST_BUILD_MK_BLOB" \
    "$RULES_MK_BLOB" \
    "$CONFIG_BUILD_IN_BLOB" \
    "$QCOM_TARGET_MK_BLOB" \
    "$IPQ50XX_TARGET_MK_BLOB" \
    "$TOOLS_FLAGS_HASH" \
    "$DOCKER_ENV_HASH" \
    | sha256sum \
    | cut -c1-16
)"
TOOLCHAIN_KEY="qca-tc-ubuntu2404-x86_64-${TOOLCHAIN_HASH}"
CONFIG_HASH="$(sha256sum "$CONFIG_FILE" | cut -c1-16)"

ESCAPED_PATCHVER="${KERNEL_PATCHVER//./\\.}"
LINUX_MINOR="$(sed -n "s/^LINUX_VERSION-${ESCAPED_PATCHVER}[[:space:]]*=[[:space:]]*//p" "$SRC_DIR/$KERNEL_REL_PATH" | head -n1 | tr -d '[:space:]')"
KERNEL_VERSION="${KERNEL_PATCHVER}${LINUX_MINOR}"

echo "QUALCOMMAX_SHA=${SRC_SHA}"
echo "QUALCOMMAX_SHORT_SHA=${SRC_SHORT_SHA}"
echo "KERNEL_PATCHVER=${KERNEL_PATCHVER}"
echo "KERNEL_VERSION=${KERNEL_VERSION}"
echo "KERNEL_HASH=${KERNEL_HASH}"
echo "FEEDS_HASH=${FEEDS_HASH}"
echo "DOCKER_ENV_HASH=${DOCKER_ENV_HASH}"
echo "CONFIG_HASH=${CONFIG_HASH}"
echo "TOOLCHAIN_KEY=${TOOLCHAIN_KEY}"

if [ -n "${GITHUB_OUTPUT:-}" ]; then
  {
    echo "qualcommax_sha=${SRC_SHA}"
    echo "qualcommax_short_sha=${SRC_SHORT_SHA}"
    echo "qualcommax_kernel_patchver=${KERNEL_PATCHVER}"
    echo "qualcommax_kernel_version=${KERNEL_VERSION}"
    echo "qualcommax_kernel_hash=${KERNEL_HASH}"
    echo "qualcommax_feeds_hash=${FEEDS_HASH}"
    echo "qualcommax_config_hash=${CONFIG_HASH}"
    echo "qualcommax_toolchain_key=${TOOLCHAIN_KEY}"
  } >> "$GITHUB_OUTPUT"
fi
