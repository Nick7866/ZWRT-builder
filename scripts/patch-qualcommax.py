#!/usr/bin/env python3
"""Apply minimal RAX3000Q/qualcommax compatibility and feature patches.

Patches applied to the upstream mix1988/openwrt-qualcommax-nss tree:
  1. package/network/config/wifi-scripts/.../iface.uc:
     The pinned LuCI feed (openwrt-25.12) exposes the 'sae-compat'
     (WPA2-PSK/WPA3-SAE Compatibility Mode) option, but the older wifi-scripts
     baseline in mix1988/openwrt-qualcommax-nss does not handle it. Treat it as
     the existing 'sae-mixed' / psk-sae mode so hostapd receives valid key
     management and passphrase parameters.
  2. target/linux/qualcommax/patches-6.18/0973..0976:
     Port kuncy7/openwrt-nss-edma's IPQ5018 CPU frequency scaling fixes:
       - detour the CPU through GPLL0 while the CPU PLL relocks;
       - drive the IPQ5018 CPU PLL with the Stromer Plus reset/relock path;
       - add 504, 768, 1104, 1200, 1320, 1416 and 1512 MHz operating points
         alongside the rated 1008 MHz OPP;
       - cap the initial max QoS request from DT so boot stays at or below
         1008 MHz until luci-app-cpu-perf applies the configured policy.
  3. package/kernel/mac80211/files/qca-nss-pbuf.init and pbuf.uci:
     Add the optional pbuf.opt.scaling_max_freq boot-time CPU clock cap from
     kuncy7/openwrt-nss-edma, stop shipping scaling_governor=performance by
     default (so the kernel's schedutil scales across the available OPPs), and
     install a one-time uci-defaults migration that removes the old
     "performance" value from preserved /etc/config/pbuf on sysupgrade.
  4. LuCI Overview cleanup and Architecture row (RAX3000Q build only):
     - remove luci-app-cpu-perf's status-overview include (19_cpu-perf.js) so
       the separate "CPU Frequency" block disappears while the Services ->
       CPU Performance page stays available;
     - extend the cr8808 rpcd status response with archlabel/archdetail and
       patch 10_system.js so the Architecture row shows
       "ARMv8 Cortex-A53 x 2 (1008MHz, CPU 52.0°C, Wi-Fi 48.0/50.0°C)" and
       refreshes with the overview page poll;
     - remove the standalone duplicate 温度 row from 10_system.js since CPU
       and Wi-Fi temperatures now live in the Architecture row.
  5. CPU Performance LuCI page (RAX3000Q build only):
     - restyle luci-app-cpu-perf's cpu-perf.js after ZWRT's luci-app-cpufreq
       view (single "CPU Freq Settings" form with one policy tab and
       governor / min-freq / max-freq fields);
     - rename its menu entry to CPU 性能优化调节 (CPU Freq) and move it from
       Services to System (admin/system/cpu-perf);
     - drop the unused PCIe ASPM, Conservative governor and Ondemand governor
       sections from the UI and default UCI config, and clean stale sections
       on sysupgrade via uci-defaults;
     - cap the cpu-perf stop/reset ceiling at 1008 MHz and order min/max
       writes so raising above the default ceiling works.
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
# 1008000 keeps an IPQ5018 or IPQ5000 at its rated clock, off the boost
# OPPs, for a chip that does not hold the highest clock at the fixed 1.1 V
# (kuncy7/openwrt-nss-edma#78). Unset, the governor uses every OPP
# below the kernel's initial ceiling.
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
NEW_PBUF_UCI_LINES = """  # Unset by default: CPU governor/min/max defaults are managed by
  # luci-app-cpu-perf (schedutil, 504000..1008000 kHz). Uncomment to force
  # a specific governor from pbuf instead.
  # option scaling_governor 'performance'
  # Optional boot-time ceiling for the CPU clock in kHz. Unset leaves the
  # ceiling at the luci-app-cpu-perf default (1008000 kHz).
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
    patches = sorted(source_dir.glob("097[3456]-*.patch"))
    if len(patches) != 4:
        raise RuntimeError(
            f"expected 4 IPQ5018 CPU frequency patches in {source_dir}, found {len(patches)}"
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


CPU_PERF_OVERVIEW_INCLUDE = (
    "package/custom/luci-app-cpu-perf/htdocs/luci-static/resources/view/"
    "status/include/19_cpu-perf.js"
)
OVERVIEW_SYSTEM_JS = (
    "feeds/luci/modules/luci-mod-status/htdocs/luci-static/resources/view/"
    "status/include/10_system.js"
)
CR8808_RPCD = "target/linux/qualcommax/base-files/usr/libexec/rpcd/cr8808"


def remove_cpu_perf_overview(src_dir: Path) -> None:
    """Drop the standalone CPU Frequency block from Status -> Overview.

    luci-app-cpu-perf still provides the Services -> CPU Performance page and
    its rpcd backend; only its status-overview include is removed.
    """
    include = src_dir / CPU_PERF_OVERVIEW_INCLUDE
    if not include.exists():
        print(f"[OK] {include} already absent; skipping overview include removal.")
        return
    include.unlink()
    print(f"[OK] Removed {include} (CPU Frequency overview block).")
    for directory in (include.parent, include.parent.parent, include.parent.parent.parent):
        try:
            directory.rmdir()
        except OSError:
            break


TEMP_ROW_BLOCK = """\t\t/* temperature row goes between Architecture and Target Platform */
\t\tif (cr8808.tempinfo)
\t\t\tfields.splice(6, 0, '温度', cr8808.tempinfo);

"""


def patch_overview_architecture(src_dir: Path) -> None:
    """Show details in Architecture row and drop the duplicate temperature row."""
    view = src_dir / OVERVIEW_SYSTEM_JS
    if not view.is_file():
        raise FileNotFoundError(f"LuCI status overview view not found: {view}")
    content = view.read_text(encoding="utf-8")
    changed = []

    if "cr8808.archdetail" not in content:
        if "callCr8808Status" not in content or "cr8808" not in content:
            raise RuntimeError(
                f"{view} does not contain the mix1988 cr8808 overview hook; "
                "cannot wire Architecture row details."
            )
        old_line = "\t\t\t_('Architecture'),     boardinfo.system,\n"
        new_line = (
            "\t\t\t_('Architecture'),     "
            "(cr8808.archlabel || boardinfo.system || '?') + "
            "(cr8808.archdetail ? ' (' + cr8808.archdetail + ')' : ''),\n"
        )
        if old_line not in content:
            raise RuntimeError(
                f"{view} does not contain expected Architecture field line; "
                "cannot wire Architecture row details."
            )
        content = content.replace(old_line, new_line, 1)
        changed.append("archlabel/archdetail in Architecture row")

    if "cr8808.tempinfo" in content:
        if TEMP_ROW_BLOCK not in content:
            raise RuntimeError(
                f"{view} references cr8808.tempinfo but the temperature row block "
                "does not match the expected snippet; cannot remove duplicate row."
            )
        content = content.replace(TEMP_ROW_BLOCK, "", 1)
        changed.append("removed standalone 温度 row")

    if not changed:
        print(f"[OK] {view} already has Architecture details and no duplicate 温度 row; skipping.")
        return

    view.write_text(content, encoding="utf-8")
    print(f"[OK] Patched {view}: " + "; ".join(changed) + ".")


CR8808_ARCH_HELPERS = r"""
# --- architecture label + realtime CPU frequency -----------------------------
cpu_arch_label() {
	local arch impl part cores label
	[ -r "$PROC/cpuinfo" ] || return 0
	cores=$(grep -c '^processor[[:space:]]*:' "$PROC/cpuinfo" 2>/dev/null)
	arch=$(awk -F: '/^CPU architecture[[:space:]]*:/ { gsub(/[[:space:]]/, "", $2); print $2; exit }' "$PROC/cpuinfo" 2>/dev/null)
	impl=$(awk -F: '/^CPU implementer[[:space:]]*:/ { gsub(/[[:space:]]/, "", $2); print tolower($2); exit }' "$PROC/cpuinfo" 2>/dev/null)
	part=$(awk -F: '/^CPU part[[:space:]]*:/ { gsub(/[[:space:]]/, "", $2); print tolower($2); exit }' "$PROC/cpuinfo" 2>/dev/null)
	[ -n "$arch" ] || arch=8
	case "${impl}:${part}" in
		# IPQ5018 reports Qualcomm MIDR 0x51/0x801 (Cortex-A53 core)
		0x41:0xd03|0x51:0x801) label="ARMv${arch} Cortex-A53" ;;
		0x41:0xc09) label="ARMv${arch} Cortex-A9" ;;
		*) label="" ;;
	esac
	[ -n "$label" ] && [ "$cores" -gt 0 ] && printf '%s x %s' "$label" "$cores"
}

cpu_freq_mhz() {
	local f v
	for f in \
		"$SYS/devices/system/cpu/cpufreq/policy0/cpuinfo_cur_freq" \
		"$SYS/devices/system/cpu/cpufreq/policy0/scaling_cur_freq"; do
		v=$(cat "$f" 2>/dev/null)
		case "$v" in ''|*[!0-9]*) continue ;; esac
		[ "$v" -gt 0 ] || continue
		echo $(( (v + 500) / 1000 ))
		return 0
	done
	v=$(cat "$SYS/kernel/debug/clk/cpu/clk_rate" 2>/dev/null)
	case "$v" in ''|*[!0-9]*) return 1 ;; esac
	[ "$v" -gt 0 ] || return 1
	echo $(( (v + 500000) / 1000000 ))
}

fmt_temp_or_dash() {
	if [ -n "$1" ]; then
		fmt1 "$1"
	else
		printf '%s' '-'
	fi
}
"""


OLD_CR8808_FMT = """# milli-degrees -> "52.0"
fmt1() { printf '%s.%s' "$(( $1 / 1000 ))" "$(( ($1 % 1000) / 100 ))"; }
"""
NEW_CR8808_FMT = OLD_CR8808_FMT + CR8808_ARCH_HELPERS

OLD_CR8808_BAND_FALLBACK = """		else
			b=$n
		fi
		echo "$n $b" >> "$BANDS"
"""
NEW_CR8808_BAND_FALLBACK = """		elif [ "$n" = phy0 ]; then
			b=2.4G
		elif [ "$n" = phy1 ]; then
			b=5G
		else
			b=$n
		fi
		echo "$n $b" >> "$BANDS"
"""

OLD_CR8808_SENSOR_RESET = """	SENSORS_JSON=""
	TEMP_CPU=""
	WIFI_TEMPS=""
"""
NEW_CR8808_SENSOR_RESET = """	SENSORS_JSON=""
	TEMP_CPU=""
	WIFI_TEMPS=""
	TEMP_24=""
	TEMP_5G=""
"""

OLD_CR8808_ADD_SENSOR = r"""	add_sensor() {   # $1 label, $2 milli-degrees (micro-degrees tolerated), $3 kind
		l=$(txt "$1"); t=$(num "$2")
		[ "$t" -gt 0 ] || return 0
		[ "$t" -gt 200000 ] && t=$(( t / 1000 ))
		[ "$t" -ge 1000 ] && [ "$t" -le 150000 ] || return 0

		[ -n "$SENSORS_JSON" ] && SENSORS_JSON="$SENSORS_JSON,"
		SENSORS_JSON="$SENSORS_JSON{\"label\":\"$l\",\"temp\":$(( t / 1000 ))}"

		case "$3" in
			cpu)  [ -z "$TEMP_CPU" ] && TEMP_CPU=$t ;;
			phy)  WIFI_TEMPS="$WIFI_TEMPS $t" ;;
		esac
	}
"""
NEW_CR8808_ADD_SENSOR = r"""	add_sensor() {   # $1 label, $2 milli-degrees (micro-degrees tolerated), $3 kind, $4 band
		l=$(txt "$1"); t=$(num "$2")
		[ "$t" -gt 0 ] || return 0
		[ "$t" -gt 200000 ] && t=$(( t / 1000 ))
		[ "$t" -ge 1000 ] && [ "$t" -le 150000 ] || return 0

		[ -n "$SENSORS_JSON" ] && SENSORS_JSON="$SENSORS_JSON,"
		SENSORS_JSON="$SENSORS_JSON{\"label\":\"$l\",\"temp\":$(( t / 1000 ))}"

		case "$3" in
			cpu)  [ -z "$TEMP_CPU" ] && TEMP_CPU=$t ;;
			phy)
				WIFI_TEMPS="$WIFI_TEMPS $t"
				case "$4" in
					2.4G) [ -z "$TEMP_24" ] && TEMP_24=$t ;;
					5G)   [ -z "$TEMP_5G" ] && TEMP_5G=$t ;;
				esac
				;;
		esac
	}
"""

OLD_CR8808_HWMON = """		n=$(cat "$h/name" 2>/dev/null)
		p=""; kind=other
		case "$dev" in */phy[0-9]*) p=${dev##*/}; kind=phy ;; esac
		if [ -n "$p" ]; then
			label="$(band_of "$p") ($p)"
		else
			label=$n
		fi
		for f in "$h"/temp*_input; do
			[ -r "$f" ] || continue
			add_sensor "$label" "$(cat "$f" 2>/dev/null)" "$kind"
			break
		done
"""
NEW_CR8808_HWMON = """		n=$(cat "$h/name" 2>/dev/null)
		p=""; kind=other; band=""
		case "$dev" in */phy[0-9]*) p=${dev##*/}; kind=phy; band=$(band_of "$p") ;; esac
		if [ -n "$p" ]; then
			label="$band ($p)"
		else
			label=$n
		fi
		for f in "$h"/temp*_input; do
			[ -r "$f" ] || continue
			add_sensor "$label" "$(cat "$f" 2>/dev/null)" "$kind" "$band"
			break
		done
"""

OLD_CR8808_STATUS_HEAD = """		status)
			band_map
			build_sensors

			set -- $(cpu_usage)
"""
NEW_CR8808_STATUS_HEAD = """		status)
			band_map
			build_sensors

			# Architecture row details:
			# "ARMv8 Cortex-A53 x 2 (1008MHz, CPU 52.0°C, Wi-Fi 48.0/50.0°C)"
			archlabel=$(cpu_arch_label)
			freq=$(cpu_freq_mhz 2>/dev/null)
			if [ -n "$freq" ]; then
				archdetail="${freq}MHz"
			else
				archdetail="-"
			fi
			if [ -n "$TEMP_CPU" ]; then
				archdetail="$archdetail, CPU $(fmt1 "$TEMP_CPU")°C"
			else
				archdetail="$archdetail, CPU -"
			fi
			archdetail="$archdetail, Wi-Fi $(fmt_temp_or_dash "$TEMP_24")/$(fmt_temp_or_dash "$TEMP_5G")°C"

			set -- $(cpu_usage)
"""

OLD_CR8808_PRINTF = """			printf '{"cpuusage":"%s","tempinfo":"%s"' "$cpuusage" "$tempinfo"
			printf ',"cpu":{"usage":%s,"hwe":%s},"sensors":[%s]' "$u" "$h" "$SENSORS_JSON"
"""
NEW_CR8808_PRINTF = """			printf '{"cpuusage":"%s","tempinfo":"%s"' "$cpuusage" "$tempinfo"
			printf ',"archlabel":"%s","archdetail":"%s"' "$archlabel" "$archdetail"
			printf ',"cpu":{"usage":%s,"hwe":%s},"sensors":[%s]' "$u" "$h" "$SENSORS_JSON"
"""


def patch_cr8808_status(src_dir: Path) -> None:
    """Add architecture label and realtime clock/temperature detail to cr8808.status."""
    script = src_dir / CR8808_RPCD
    if not script.is_file():
        raise FileNotFoundError(f"qualcommax cr8808 rpcd script not found: {script}")
    content = script.read_text(encoding="utf-8")
    if '"archdetail"' in content:
        print(f"[OK] {script} already provides archlabel/archdetail; skipping.")
        return
    replacements = [
        ("fmt/arch helpers", OLD_CR8808_FMT, NEW_CR8808_FMT),
        ("band fallback", OLD_CR8808_BAND_FALLBACK, NEW_CR8808_BAND_FALLBACK),
        ("sensor reset", OLD_CR8808_SENSOR_RESET, NEW_CR8808_SENSOR_RESET),
        ("add_sensor", OLD_CR8808_ADD_SENSOR, NEW_CR8808_ADD_SENSOR),
        ("hwmon loop", OLD_CR8808_HWMON, NEW_CR8808_HWMON),
        ("status head", OLD_CR8808_STATUS_HEAD, NEW_CR8808_STATUS_HEAD),
        ("status printf", OLD_CR8808_PRINTF, NEW_CR8808_PRINTF),
    ]
    for label, old, new in replacements:
        if old not in content:
            raise RuntimeError(
                f"{script} no longer matches expected {label} block; cannot patch Architecture details."
            )
        content = content.replace(old, new, 1)
    script.write_text(content, encoding="utf-8")
    script.chmod(0o755)
    print(f"[OK] Patched {script} to emit archlabel/archdetail.")


CPU_INITIAL_MAX_FREQ_DTS = (
    "target/linux/qualcommax/files/arch/arm64/boot/dts/qcom/"
    "ipq5018-rax3000q.dts"
)
CPU_INITIAL_MAX_FREQ_KHZ = 1008000


def patch_cpu_initial_max_freq(src_dir: Path) -> None:
    """Keep boot-time cpufreq at the rated 1008 MHz OPP on RAX3000Q."""
    dts = src_dir / CPU_INITIAL_MAX_FREQ_DTS
    if not dts.is_file():
        raise FileNotFoundError(f"RAX3000Q board DTS not found: {dts}")
    content = dts.read_text(encoding="utf-8")
    if "linux,initial-max-freq-khz" in content:
        print(f"[OK] {dts} already caps the initial CPU frequency; skipping.")
        return
    if content and not content.endswith("\n"):
        content += "\n"
    content += (
        "\n&cpu0 {\n"
        f"\tlinux,initial-max-freq-khz = <{CPU_INITIAL_MAX_FREQ_KHZ}>;\n"
        "};\n"
    )
    dts.write_text(content, encoding="utf-8")
    print(f"[OK] Added initial CPU max frequency ceiling to {dts}.")


CPU_PERF_PKG_DIR = "package/custom/luci-app-cpu-perf"
CPU_PERF_VIEW = CPU_PERF_PKG_DIR + "/htdocs/luci-static/resources/view/cpu-perf.js"
CPU_PERF_CONFIG = CPU_PERF_PKG_DIR + "/root/etc/config/cpu-perf"
CPU_PERF_MENU = (
    CPU_PERF_PKG_DIR + "/root/usr/share/luci/menu.d/luci-app-cpu-perf.json"
)
CPU_PERF_CLEANUP = CPU_PERF_PKG_DIR + "/root/etc/uci-defaults/97_cpu_perf_cleanup"
CPU_PERF_INIT = CPU_PERF_PKG_DIR + "/root/etc/init.d/cpu-perf"

CPU_PERF_CONFIG_TEMPLATE = """config main 'config'
\toption enabled '1'

config cpu_freq_policy 'policy0'
\toption scaling_governor 'schedutil'
\toption scaling_min_freq '504000'
\toption scaling_max_freq '1008000'
"""

CPU_PERF_MENU_JSON = """{
	"admin/system/cpu-perf": {
		"title": "CPU Freq",
		"order": 90,
		"action": {
			"type": "view",
			"path": "cpu-perf"
		},
		"depends": {
			"acl": [ "luci-app-cpu-perf" ],
			"uci": { "cpu-perf": true }
		}
	}
}
"""

CPU_PERF_CLEANUP_SCRIPT = """#!/bin/sh
# Remove retired luci-app-cpu-perf sections left in preserved /etc/config and
# seed missing default policy settings (schedutil, 504 MHz min, 1008 MHz max).
while uci -q delete cpu-perf.@module[0]; do :; done
while uci -q delete cpu-perf.@governor[0]; do :; done
while uci -q delete cpu-perf.@kernel[0]; do :; done
[ -n "$(uci -q get cpu-perf.policy0)" ] || uci set cpu-perf.policy0='cpu_freq_policy'
[ -n "$(uci -q get cpu-perf.policy0.scaling_governor)" ] || uci set cpu-perf.policy0.scaling_governor='schedutil'
[ -n "$(uci -q get cpu-perf.policy0.scaling_min_freq)" ] || uci set cpu-perf.policy0.scaling_min_freq='504000'
[ -n "$(uci -q get cpu-perf.policy0.scaling_max_freq)" ] || uci set cpu-perf.policy0.scaling_max_freq='1008000'
uci -q commit cpu-perf
exit 0
"""

CPU_PERF_ZH_STRINGS = {
    "CPU Freq": "CPU 性能优化调节",
    "CPU Freq Settings": "CPU 性能优化调节设置",
    "Set CPU Scaling Governor to Max Performance or Balance Mode": "设置路由器的 CPU 性能模式（高性能/均衡省电）",
    "<h4>Apply for CPU %s.</h4>": "<h4>应用于 CPU %s。</h4>",
    "CPU Scaling Governor": "CPU 工作模式",
    "Min Idle CPU Freq": "待机 CPU 最小频率",
    "Max Turbo Boost CPU Freq": "最大 Turbo Boost CPU 频率",
    "Expecting: %s": "请输入：%s",
    "Max CPU Freq cannot be lower than Min CPU Freq.": "最大 CPU 频率不能低于最小 CPU 频率。",
    "Unsupported device!": "不支持的设备！",
    "Your device/kernel does not support CPU frequency scaling.": "您的 设备/内核 不支持 CPU 动态调频。",
}


def patch_cpu_perf_ui(src_dir: Path) -> None:
    """Restyle CPU Performance after ZWRT cpufreq and drop dead options."""
    pkg_dir = src_dir / CPU_PERF_PKG_DIR
    view = src_dir / CPU_PERF_VIEW
    config = src_dir / CPU_PERF_CONFIG
    menu = src_dir / CPU_PERF_MENU
    cleanup = src_dir / CPU_PERF_CLEANUP
    init = src_dir / CPU_PERF_INIT
    po = pkg_dir / "po/zh_Hans/cpu-perf.po"
    source_view = (
        Path(__file__).resolve().parent.parent
        / "scripts/qualcommax-files/cpu-perf.js"
    )
    source_init = (
        Path(__file__).resolve().parent.parent
        / "scripts/qualcommax-files/cpu-perf.init"
    )
    for path in (view, config, menu, init, po, source_view, source_init):
        if not path.is_file():
            raise FileNotFoundError(f"required CPU Performance file not found: {path}")

    source_js = source_view.read_text(encoding="utf-8")
    if view.read_text(encoding="utf-8") != source_js:
        view.write_text(source_js, encoding="utf-8")
        print(f"[OK] Replaced {view} with ZWRT cpufreq-style CPU Freq page.")
    else:
        print(f"[OK] {view} already uses the ZWRT cpufreq-style page; skipping.")

    source_init_content = source_init.read_text(encoding="utf-8")
    if init.read_text(encoding="utf-8") != source_init_content:
        init.write_text(source_init_content, encoding="utf-8")
        init.chmod(0o755)
        print(f"[OK] Patched {init} for safe frequency ordering and reset ceiling.")
    else:
        init.chmod(0o755)
        print(f"[OK] {init} already has safe frequency handling; skipping.")

    if config.read_text(encoding="utf-8") != CPU_PERF_CONFIG_TEMPLATE:
        config.write_text(CPU_PERF_CONFIG_TEMPLATE, encoding="utf-8")
        print(f"[OK] Removed unused sections from {config}.")
    else:
        print(f"[OK] {config} already minimal; skipping.")

    if menu.read_text(encoding="utf-8") != CPU_PERF_MENU_JSON:
        menu.write_text(CPU_PERF_MENU_JSON, encoding="utf-8")
        print(f"[OK] Moved CPU Freq menu to System and renamed it in {menu}.")
    else:
        print(f"[OK] {menu} already uses System -> CPU Freq; skipping.")

    if not cleanup.exists() or cleanup.read_text(encoding="utf-8") != CPU_PERF_CLEANUP_SCRIPT:
        cleanup.parent.mkdir(parents=True, exist_ok=True)
        cleanup.write_text(CPU_PERF_CLEANUP_SCRIPT, encoding="utf-8")
        cleanup.chmod(0o755)
        print(f"[OK] Installed {cleanup} to clean stale UCI sections.")
    else:
        print(f"[OK] {cleanup} already present; skipping.")

    content = po.read_text(encoding="utf-8")
    added = []
    for msgid, msgstr in CPU_PERF_ZH_STRINGS.items():
        if f'msgid "{msgid}"' in content:
            continue
        if content and not content.endswith("\n"):
            content += "\n"
        content += f'\nmsgid "{msgid}"\nmsgstr "{msgstr}"\n'
        added.append(msgid)
    if added:
        po.write_text(content, encoding="utf-8")
        print(f"[OK] Added zh_Hans translations to {po}: {', '.join(added)}")
    else:
        print(f"[OK] {po} already contains ZWRT cpufreq-style translations; skipping.")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <qualcommax_dir>", file=sys.stderr)
        return 2
    src_dir = Path(sys.argv[1])
    patch_sae_compat(src_dir)
    install_cpu_freq_patches(src_dir)
    patch_cpu_initial_max_freq(src_dir)
    patch_pbuf_scaling(src_dir)
    remove_cpu_perf_overview(src_dir)
    patch_cpu_perf_ui(src_dir)
    patch_overview_architecture(src_dir)
    patch_cr8808_status(src_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
