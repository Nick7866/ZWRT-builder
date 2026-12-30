#!/usr/bin/env python3
"""Apply minimal RAX3000Q/qualcommax compatibility and feature patches.

Patches applied to the upstream mix1988/openwrt-qualcommax-nss tree:
  1. package/network/config/wifi-scripts/.../iface.uc:
     The pinned LuCI feed (openwrt-25.12) exposes the 'sae-compat'
     (WPA2-PSK/WPA3-SAE Compatibility Mode) option, but the older wifi-scripts
     baseline in mix1988/openwrt-qualcommax-nss does not handle it. Treat it as
     the existing 'sae-mixed' / psk-sae mode so hostapd receives valid key
     management and passphrase parameters.
  2. target/linux/qualcommax/patches-6.18/0973..0975:
     Port kuncy7/openwrt-nss-edma's IPQ5018 CPU frequency scaling fixes:
       - detour the CPU through GPLL0 while the CPU PLL relocks;
       - drive the IPQ5018 CPU PLL with the Stromer Plus reset/relock path;
       - add the 1296 MHz operating point (1008 MHz idle / 1296 MHz boost).
  3. package/kernel/mac80211/files/qca-nss-pbuf.init and pbuf.uci:
     Add the optional pbuf.opt.scaling_max_freq boot-time CPU clock cap from
     kuncy7/openwrt-nss-edma, stop shipping scaling_governor=performance by
     default (so the kernel's schedutil scales 1008<->1296 MHz), and install a
     one-time uci-defaults migration that removes the old "performance" value
     from preserved /etc/config/pbuf on sysupgrade.
"""
from __future__ import annotations

import shutil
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

SCALING_MAX_FREQ_FUNC = """
# A ceiling for the CPU clock, in kHz, written to every cpufreq policy:
# 1008000 keeps an IPQ5018 or IPQ5000 at its rated clock, off the 1296 MHz
# OPP, for a chip that does not hold 1296 MHz at the fixed 1.1 V
# (kuncy7/openwrt-nss-edma#78). Unset, the governor uses every OPP.
set_scaling_max_freq() {

  local max_freq policy
  config_load pbuf
  config_get max_freq opt scaling_max_freq

  [ -n "$max_freq" ] || return 0
  case "$max_freq" in
    *[!0-9]*)
      logger -t $NAME -p user.error "scaling_max_freq '$max_freq' is not a number in kHz"
      return 0
      ;;
  esac

  for policy in /sys/devices/system/cpu/cpufreq/policy*; do
    [ -w "$policy/scaling_max_freq" ] || continue
    if echo "$max_freq" > "$policy/scaling_max_freq" 2> /dev/null; then
      logger -t $NAME -p user.notice "CPU clock capped at $(cat "$policy/scaling_max_freq") kHz (${policy##*/})"
    else
      logger -t $NAME -p user.error "could not cap ${policy##*/} at $max_freq kHz"
    fi
  done
}
"""

OLD_PBUF_UCI_LINE = "  option scaling_governor 'performance'\n"
NEW_PBUF_UCI_LINES = """  # Unset by default: the kernel's schedutil scales 1008 MHz idle to 1296 MHz
  # under load on IPQ5018. Uncomment to force a specific governor.
  # option scaling_governor 'performance'
  # Optional boot-time ceiling for the CPU clock in kHz. Unset uses every OPP;
  # 1008000 keeps the rated 1008 MHz for a chip that is not stable at 1296 MHz.
  # option scaling_max_freq '1008000'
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


def install_cpu_freq_patches(src_dir: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    source_dir = repo_root / "scripts/qualcommax-kernel-patches"
    target_dir = src_dir / "target/linux/qualcommax/patches-6.18"
    if not target_dir.is_dir():
        raise FileNotFoundError(f"qualcommax 6.18 patch directory not found: {target_dir}")
    patches = sorted(source_dir.glob("097[345]-*.patch"))
    if len(patches) != 3:
        raise RuntimeError(
            f"expected 3 IPQ5018 CPU frequency patches in {source_dir}, found {len(patches)}"
        )
    for src in patches:
        dst = target_dir / src.name
        if dst.exists():
            if dst.read_bytes() == src.read_bytes():
                print(f"[OK] {dst.name} already present; skipping.")
                continue
            raise RuntimeError(
                f"{dst} already exists with different content; upstream patch conflict"
            )
        shutil.copy2(src, dst)
        print(f"[OK] Installed {dst.name} into {target_dir}")


def patch_pbuf_scaling(src_dir: Path) -> None:
    files_dir = src_dir / "package/kernel/mac80211/files"
    init_path = files_dir / "qca-nss-pbuf.init"
    uci_path = files_dir / "pbuf.uci"
    makefile_path = src_dir / "package/kernel/mac80211/Makefile"
    defaults_src = (
        Path(__file__).resolve().parent.parent
        / "scripts/qualcommax-kernel-files/pbuf-governor.defaults"
    )
    for path in (init_path, uci_path, makefile_path, defaults_src):
        if not path.is_file():
            raise FileNotFoundError(f"required pbuf file not found: {path}")

    init = init_path.read_text(encoding="utf-8")
    if "set_scaling_max_freq()" not in init:
        marker = "\nstart() {\n"
        if marker not in init:
            raise RuntimeError(f"{init_path} does not contain expected start() function")
        init = init.replace(marker, SCALING_MAX_FREQ_FUNC + marker, 1)
        old_call = "start() {\n\n  set_scaling_governor\n  set_stats_disable\n"
        new_call = "start() {\n\n  set_scaling_governor\n  set_scaling_max_freq\n  set_stats_disable\n"
        if old_call not in init:
            raise RuntimeError(f"{init_path} does not contain expected start() body")
        init = init.replace(old_call, new_call, 1)
        init_path.write_text(init, encoding="utf-8")
        print(f"[OK] Added scaling_max_freq support to {init_path}")
    else:
        print(f"[OK] {init_path} already handles scaling_max_freq; skipping.")

    uci = uci_path.read_text(encoding="utf-8")
    if OLD_PBUF_UCI_LINE in uci:
        uci = uci.replace(OLD_PBUF_UCI_LINE, NEW_PBUF_UCI_LINES, 1)
        uci_path.write_text(uci, encoding="utf-8")
        print(f"[OK] Removed performance governor default from {uci_path}")
    elif "option scaling_max_freq" in uci:
        print(f"[OK] {uci_path} already documents scaling_max_freq; skipping.")
    else:
        raise RuntimeError(
            f"{uci_path} does not contain expected scaling_governor=performance line"
        )

    defaults_dst = files_dir / defaults_src.name
    if not defaults_dst.exists() or defaults_dst.read_bytes() != defaults_src.read_bytes():
        shutil.copy2(defaults_src, defaults_dst)
        print(f"[OK] Installed {defaults_dst}")
    else:
        print(f"[OK] {defaults_dst} already present; skipping.")

    makefile = makefile_path.read_text(encoding="utf-8")
    if "pbuf-governor.defaults" not in makefile:
        old_install_dir = (
            "\t$(INSTALL_DIR) $(1)/etc/init.d $(1)/etc/config $(1)/usr/bin "
            "$(1)/etc/hotplug.d/net\n"
        )
        new_install_dir = (
            "\t$(INSTALL_DIR) $(1)/etc/init.d $(1)/etc/config $(1)/usr/bin "
            "$(1)/etc/hotplug.d/net $(1)/etc/uci-defaults\n"
        )
        old_pbuf_line = "\t$(INSTALL_DATA) ./files/pbuf.uci $(1)/etc/config/pbuf\n"
        new_pbuf_line = (
            old_pbuf_line
            + "\t$(INSTALL_DATA) ./files/pbuf-governor.defaults "
              "$(1)/etc/uci-defaults/95_pbuf_governor\n"
        )
        if old_install_dir not in makefile or old_pbuf_line not in makefile:
            raise RuntimeError(
                f"{makefile_path} does not contain expected ath11k install block"
            )
        makefile = makefile.replace(old_install_dir, new_install_dir, 1)
        makefile = makefile.replace(old_pbuf_line, new_pbuf_line, 1)
        makefile_path.write_text(makefile, encoding="utf-8")
        print(f"[OK] Installed pbuf governor uci-defaults migration in {makefile_path}")
    else:
        print(f"[OK] {makefile_path} already installs pbuf-governor.defaults; skipping.")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <qualcommax_dir>", file=sys.stderr)
        return 2
    src_dir = Path(sys.argv[1])
    patch_sae_compat(src_dir)
    install_cpu_freq_patches(src_dir)
    patch_pbuf_scaling(src_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
