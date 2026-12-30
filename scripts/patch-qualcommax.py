#!/usr/bin/env python3
"""Apply minimal RAX3000Q/qualcommax compatibility patches to the upstream source tree.

Current patches:
  1. package/network/config/wifi-scripts/.../iface.uc:
     The pinned LuCI feed (openwrt-25.12) exposes the 'sae-compat'
     (WPA2-PSK/WPA3-SAE Compatibility Mode) option, but the older wifi-scripts
     baseline in mix1988/openwrt-qualcommax-nss does not handle it. Treat it as
     the existing 'sae-mixed' / psk-sae mode so hostapd receives valid key
     management and passphrase parameters.
"""

from __future__ import annotations

import sys
from pathlib import Path

OLD_BLOCK = """\tcase 'psk3-mixed':
\tcase 'sae-mixed':
\t\tconfig.auth_type = 'psk-sae';
\t\tbreak;
"""

NEW_BLOCK = """\tcase 'psk3-mixed':
\tcase 'sae-mixed':
\tcase 'sae-compat':
\t\tconfig.auth_type = 'psk-sae';
\t\tbreak;
"""


def patch_sae_compat(src_dir: Path) -> None:
    candidates = [
        src_dir / "package/network/config/wifi-scripts/files-ucode/usr/share/ucode/wifi/iface.uc",
        src_dir / "package/network/config/wifi-scripts/files/usr/share/ucode/wifi/iface.uc",
    ]
    target = next((p for p in candidates if p.is_file()), None)
    if target is None:
        raise FileNotFoundError(
            "wifi-scripts iface.uc not found under package/network/config/wifi-scripts/"
        )

    content = target.read_text(encoding="utf-8")
    if "case 'sae-compat':" in content:
        print(f"[OK] {target} already handles 'sae-compat'; skipping.")
        return

    if OLD_BLOCK not in content:
        raise RuntimeError(
            f"{target} no longer matches expected wifi-scripts encryption switch; "
            "cannot apply sae-compat compatibility patch."
        )

    target.write_text(content.replace(OLD_BLOCK, NEW_BLOCK, 1), encoding="utf-8")
    print(f"[OK] Patched {target} to treat 'sae-compat' as psk-sae (WPA2/WPA3 mixed).")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <qualcommax_dir>", file=sys.stderr)
        return 2

    patch_sae_compat(Path(sys.argv[1]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
