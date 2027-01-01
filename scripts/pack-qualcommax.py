#!/usr/bin/env python3
"""Pack RAX3000Q/QY (AX3000Q) firmware outputs from mix1988/openwrt-qualcommax-nss."""
import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def human_size(n: int) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024.0
    return f"{n} B"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--devices", required=True)
    ap.add_argument("--job-id", required=True)
    ap.add_argument("--profiles", required=True)
    ap.add_argument("--source-sha", required=True)
    ap.add_argument("--source-branch", default="main")
    ap.add_argument("--kernel-ver", required=True)
    args = ap.parse_args()

    src_dir = Path(args.src_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    devices = {d["slug"]: d for d in json.loads(Path(args.devices).read_text(encoding="utf-8"))["devices"]}

    target_bin = src_dir / "bin" / "targets" / "qualcommax" / "ipq50xx"
    if not target_bin.is_dir():
        print(f"ERROR: target output dir not found: {target_bin}", file=sys.stderr)
        return 1

    short_sha = args.source_sha[:8]
    profiles = [p.strip() for p in args.profiles.split(",") if p.strip()]
    buildinfo_files = [
        target_bin / name
        for name in ("config.buildinfo", "feeds.buildinfo", "version.buildinfo", "profiles.json")
        if (target_bin / name).is_file()
    ]

    zip_checksums: list[str] = []
    for slug in profiles:
        dev = devices.get(slug)
        if not dev:
            print(f"ERROR: Unknown device slug: {slug}", file=sys.stderr)
            return 1

        images = sorted(
            p for p in target_bin.glob(f"*{slug}*")
            if p.is_file() and p.stat().st_size > 0 and (
                p.name.endswith("-squashfs-sysupgrade.bin")
                or p.name.endswith("-squashfs-factory.ubi")
                or p.name.endswith("-squashfs-sysupgrade.ubi")
                or p.name.endswith("-initramfs.itb")
                or p.name.endswith("-squashfs-factory.bin")
            )
        )
        if not images:
            print(f"ERROR: no firmware images found for {slug} in {target_bin}", file=sys.stderr)
            print("Available files:", file=sys.stderr)
            for item in sorted(target_bin.iterdir()):
                print(f"  {item.name}", file=sys.stderr)
            return 1

        zip_name = f"zwrt-{slug}-{short_sha}.zip"
        zip_path = out_dir / zip_name
        inner_sums: list[str] = []
        for image in images:
            inner_sums.append(f"{sha256_file(image)}  {image.name}")

        readme_lines = [
            f"{dev['name']} — OpenWrt 固件整合包",
            "=" * 72,
            f"设备 slug     : {slug}",
            f"源码仓库      : https://github.com/mix1988/openwrt-qualcommax-nss",
            f"源码分支/提交 : {args.source_branch} @ {args.source_sha}",
            f"Linux 内核    : {args.kernel_ver}",
            "",
            "整合包内容:",
        ]
        for image in images:
            readme_lines.append(f"  - {image.name} ({human_size(image.stat().st_size)})")
        readme_lines += [
            "  - sha256sums.txt",
            "  - README.txt",
            "  - buildinfo/ (config.buildinfo, feeds.buildinfo, version.buildinfo, profiles.json)",
            "",
            "固件说明:",
            "  - 设备: 中国移动 RAX3000Q / RAX3000QY，市场型号 AX3000Q（IPQ5018 + QCN6122，ath11k 开源 Wi-Fi + NSS 加速）。",
            "  - 源码基线: mix1988/openwrt-qualcommax-nss（非 fxfall/ZWRT），每日自动跟踪该仓库 main 分支。",
            "  - 保留 mix1988 基线默认配置，并按其他构建机型的自定义项补充:",
            "      EasyTier Pro (luci-app-easytier-pro)、LuCI ttyd、UPnP、WoL、curl、firewall4。",
            "  - CPU 调频: 已移植 kuncy7 的 IPQ5018 0973/0974/0975 内核补丁并补充 0976 启动上限补丁，",
            "      提供 504 / 768 / 1008 / 1104 / 1200 / 1320 / 1416 / 1512 MHz 八个频点；",
            "      默认 CPU 调频器为 schedutil，默认待机 CPU 最小频率 504 MHz，",
            "      默认最大 Turbo Boost CPU 频率 1008 MHz；开机及服务重置时上限也为 1008 MHz，",
            "      更高频点仍可在页面中手动选择；",
            "      已增加 pbuf.opt.scaling_max_freq 限频支持，并提供 LuCI 页面",
            "      System -> CPU 性能优化调节 (luci-app-cpu-perf) 进行调节；",
            "      页面已改为 ZWRT CPU Freq 风格并移至系统栏（仅保留工作模式、最小/最大频率），",
            "      并移除无用的 PCIe ASPM、Ondemand、Conservative 配置项。",
            "  - 概览页: 已隐藏 luci-app-cpu-perf 自带的 CPU Frequency 区块，并去掉",
            "      原有重复的「温度」行；System -> Architecture 行显示架构与实时",
            "      CPU 频率、CPU 温度及 2.4G/5G Wi-Fi 温度，例如 ARMv8 Cortex-A53",
            "      x 2 (1008MHz, CPU 52.0°C, Wi-Fi 48.0/50.0°C)，随概览轮询刷新。",
            "  - ZMesh: 已集成 fxfall/zmesh（zmeshd / zmeshd-ir / zmesh-ctl /",
            "      luci-app-zmesh），LuCI 入口为 Network -> Mesh Network。",
            "  - Wi-Fi: 使用完整版 wpad-mbedtls（支持 EAP、802.11k/v）；已修复上游",
            "      wifi-scripts 不识别 sae-compat 导致 5G 无法启动的问题。",
            "  - LuCI 主题: 已保留 Argon 主题（luci-theme-argon 源码随构建注入）。",
            "  - 已移除旧版 NSS/mac80211 MESH 组网、FRR 路由组网、IPTV、ZeroTier",
            "      与 OpenVPN 相关软件包 (msd_lite / rtp2httpd / zerotier / openvpn 等)。",
            "",
            "刷机提示:",
            "  - 原厂 U-Boot / TFTP 救砖方式通常使用 *-squashfs-factory.ubi；",
            "  - 已刷 OpenWrt 的设备可在 LuCI / sysupgrade 中使用 *-squashfs-sysupgrade.bin；",
            "  - 请先核对设备为 RAX3000Q/QY 再刷机，并自行保留原厂备份。",
            "",
            "测试声明:",
            "  - mix1988 仓库声明其历史版本已在 RAX3000Q/QY 实机验证；",
            "  - 本自动构建包由 ZWRT-builder CI 使用上游源码重新编译，维护者未对当次构建逐包实测。",
            "",
        ]

        with zipfile.ZipFile(zip_path, mode="w") as zf:
            for image in images:
                zf.write(image, arcname=image.name, compress_type=zipfile.ZIP_STORED)
            zf.writestr("sha256sums.txt", "\n".join(inner_sums) + "\n", compress_type=zipfile.ZIP_DEFLATED)
            zf.writestr("README.txt", "\n".join(readme_lines), compress_type=zipfile.ZIP_DEFLATED)
            for bi in buildinfo_files:
                zf.write(bi, arcname=f"buildinfo/{bi.name}", compress_type=zipfile.ZIP_DEFLATED)

        zhash = sha256_file(zip_path)
        zip_checksums.append(f"{zhash}  {zip_name}")
        print(f"[OK] Packed {zip_name} ({human_size(zip_path.stat().st_size)}) "
              f"with {len(images)} image(s) from {target_bin}")

    (out_dir / f"{args.job_id}.sha256sums").write_text(
        "\n".join(sorted(zip_checksums, key=lambda line: line.split()[-1])) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
