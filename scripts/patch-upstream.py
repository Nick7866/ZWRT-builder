#!/usr/bin/env python3
"""Apply minimal, idempotent compatibility patches to the checked-out upstream fxfall/ZWRT tree.

Current patches:
  1. scripts/ubinize-image.sh:
     Fix `--part <name>=<image>[=<size>]` parsing when `<image>` contains `=`
     (e.g. `root.squashfs+pkg=<hash>` under CONFIG_TARGET_PER_DEVICE_ROOTFS=y,
     used by `Build/ubinize-rootfs-tar` for ZTE ZXHN G7615).
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

OLD_UBINIZE_BLOCK = """\t\timage="${part%%=*}"
\t\tif [ "${image#:}" != "$image" ]; then
\t\t\tvoltype=static
\t\t\timage="${image#:}"
\t\tfi
\t\tprev="$part"
\t\tpart="${part#*=}"
\t\t[ "$prev" = "$part" ] && part=
"""

NEW_UBINIZE_BLOCK = """\t\tif [ -f "${part#:}" ]; then
\t\t\timage="$part"
\t\t\tpart=
\t\telse
\t\t\tcand="${part%=*}"
\t\t\tif [ "$cand" != "$part" ] && [ -f "${cand#:}" ]; then
\t\t\t\timage="$cand"
\t\t\t\tpart="${part##*=}"
\t\t\telse
\t\t\t\timage="${part%%=*}"
\t\t\t\tprev="$part"
\t\t\t\tpart="${part#*=}"
\t\t\t\t[ "$prev" = "$part" ] && part=
\t\t\tfi
\t\tfi
\t\tif [ "${image#:}" != "$image" ]; then
\t\t\tvoltype=static
\t\t\timage="${image#:}"
\t\tfi
"""


def patch_ubinize_image(zwrt_dir: Path) -> None:
    target = zwrt_dir / "scripts" / "ubinize-image.sh"
    if not target.is_file():
        raise FileNotFoundError(f"Expected upstream script not found: {target}")

    content = target.read_text(encoding="utf-8")
    if NEW_UBINIZE_BLOCK in content or 'if [ -f "${part#:}" ]; then' in content:
        print(f"[OK] {target} already handles '=' in --part paths; skipping.")
        return

    if OLD_UBINIZE_BLOCK not in content:
        print(
            f"[WARN] {target} no longer matches expected upstream snippet "
            "(upstream may have already refactored it); skipping patch."
        )
        return

    updated = content.replace(OLD_UBINIZE_BLOCK, NEW_UBINIZE_BLOCK, 1)
    target.write_text(updated, encoding="utf-8")
    subprocess.run(["sh", "-n", str(target)], check=True)
    print(f"[OK] Patched {target} to handle '=' in --part image paths (PER_DEVICE_ROOTFS).")



MT7996_BACKPORTS_PATCH = "317-mt7996-match-mac80211-backports-6.18-and-wed.patch"


def install_mt7996_backports_618_patch(zwrt_dir: Path) -> None:
    """Backport upstream PR #807 for mt76 d51a5f8f on mac80211 6.18.67.

    Upstream master currently selects kmod-mt7996e for G100S-17N3 (and
    ALL_KMODS builds it everywhere), but mt76 d51a5f8f uses AP/beacon/QoS
    APIs newer than the packaged backports-6.18.67. PR #807 adds a
    self-contained compatibility patch limited to mt7996.
    """
    patch_dir = zwrt_dir / "package" / "kernel" / "mt76" / "patches"
    if not patch_dir.is_dir():
        print(f"[WARN] mt76 patch directory not found: {patch_dir}; skipping PR #807 patch.")
        return

    dst = patch_dir / MT7996_BACKPORTS_PATCH
    if dst.exists():
        print(f"[OK] {dst.name} already present; skipping PR #807 patch.")
        return

    src = Path(__file__).resolve().parent / "upstream-patches" / MT7996_BACKPORTS_PATCH
    if not src.is_file():
        raise FileNotFoundError(f"Bundled upstream patch not found: {src}")

    shutil.copyfile(src, dst)
    makefile = zwrt_dir / "package" / "kernel" / "mt76" / "Makefile"
    text = makefile.read_text(encoding="utf-8")
    match = re.search(r"^PKG_RELEASE:=(\d+)$", text, flags=re.MULTILINE)
    if match and int(match.group(1)) < 7:
        text = text[:match.start()] + "PKG_RELEASE:=7" + text[match.end():]
        makefile.write_text(text, encoding="utf-8")
    print(f"[OK] Installed upstream PR #807 mt7996 backports-6.18 compatibility patch ({dst.name}).")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <zwrt_dir>", file=sys.stderr)
        return 2

    zwrt_dir = Path(sys.argv[1])
    patch_ubinize_image(zwrt_dir)
    install_mt7996_backports_618_patch(zwrt_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
