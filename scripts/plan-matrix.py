#!/usr/bin/env python3
"""Plan the GitHub Actions build matrix for ZWRT-builder.

ZWRT devices (source = fxfall/ZWRT, ZX279133/ZX279132) share CONFIG_ALL_KMODS=y +
CONFIG_TARGET_PER_DEVICE_ROOTFS=y and compile in a single build job with strict per-device
rootfs package isolation:
  - Single device slug (e.g. zte_f7005mv3, zte_g7615av5, zte_zxslc-sr1010, ...)
  - Daily scheduled group: daily (reads configs/daily-targets.txt, one job per device)
  - Batch groups: pon-nowifi, pon-wifi, routers
  - Full build across all ZWRT devices: all

AX3000Q / RAX3000Q(QY) (source = qualcommax, mix1988/openwrt-qualcommax-nss) uses its own
source tree, toolchain cache and configuration overlay. It can be selected by slug or via
the daily target list and runs as an independent matrix job.
"""

import argparse
import json
import os
import sys
from pathlib import Path

SR1010_DUALSLOT_SLUG = "zte_zxslc-sr1010"
DAILY_TARGETS_FILE = "daily-targets.txt"
ZWRT_SOURCE = "zwrt"
QUALCOMMAX_SOURCE = "qualcommax"


def parse_bool(val: str) -> bool:
    return str(val).strip().lower() in ("1", "true", "yes", "on")


def device_source(dev: dict) -> str:
    return dev.get("source", ZWRT_SOURCE)


def device_subtarget(dev: dict) -> str:
    """Upstream ZTE subtarget (zx279133 or zx279132) for a device."""
    return dev.get("subtarget", "zx279133")


def split_by_subtarget(slugs: list[str], by_slug: dict[str, dict]) -> list[tuple[str, list[str]]]:
    """Split profiles into groups that share one upstream subtarget, preserving order."""
    groups: dict[str, list[str]] = {}
    order: list[str] = []
    for slug in slugs:
        subtarget = device_subtarget(by_slug[slug])
        if subtarget not in groups:
            groups[subtarget] = []
            order.append(subtarget)
        groups[subtarget].append(slug)
    return [(subtarget, groups[subtarget]) for subtarget in order]


def load_daily_targets(devices_path: str) -> list[str]:
    """Read daily build device slugs from configs/daily-targets.txt (beside devices.json)."""
    path = Path(devices_path).with_name(DAILY_TARGETS_FILE)
    if not path.is_file():
        raise SystemExit(f"ERROR: Daily target list not found: {path}")
    slugs: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            slugs.append(line)
    if not slugs:
        raise SystemExit(f"ERROR: Daily target list is empty: {path}")
    return slugs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--devices", required=True, help="Path to configs/devices.json")
    ap.add_argument("--target", required=True, help="Device slug, group, or 'all'")
    ap.add_argument("--wifi-driver", default="mt76", choices=("mt76", "none"))
    ap.add_argument("--publish-apk-repo", default="true")
    ap.add_argument("--build-ib", default="false")
    args = ap.parse_args()

    reg = json.loads(Path(args.devices).read_text(encoding="utf-8"))
    devices = reg["devices"]
    by_slug = {d["slug"]: d for d in devices}

    want_apk = parse_bool(args.publish_apk_repo)
    build_ib = parse_bool(args.build_ib)
    wifi_driver = args.wifi_driver
    target = args.target.strip()

    zwrt_devices = [d for d in devices if device_source(d) == ZWRT_SOURCE]
    all_slugs = [d["slug"] for d in zwrt_devices]
    pon_nowifi = [d["slug"] for d in zwrt_devices if d["group"] == "pon-nowifi"]
    pon_wifi = [d["slug"] for d in zwrt_devices if d["group"] == "pon-wifi"]
    pon_wifi_ath12k = [d["slug"] for d in zwrt_devices if d["group"] == "pon-wifi-ath12k"]
    router_dualslot = [d["slug"] for d in zwrt_devices if d["group"] == "router-dualslot"]
    router_ubi = [d["slug"] for d in zwrt_devices if d["group"] == "router-ubi"]

    jobs = []

    def add_job(
        job_id: str,
        label: str,
        mode: str,
        profiles: list[str],
        wifi: str,
        cache_scope: str | None = None,
        apk_repo: bool = False,
        source: str = ZWRT_SOURCE,
        subtarget: str = "zx279133",
    ) -> None:
        if cache_scope is None:
            cache_scope = subtarget if source == ZWRT_SOURCE else "qualcommax"
        # Upstream zte_zxslc-sr1010 uses embedded initramfs (no `with-initrd` in FIT recipe).
        # In multi-profile SEPARATE_INITRAMFS builds, rebuild sr1010's initramfs.itb in a quick
        # post-step inside the same job after all packages and the APK repo are staged.
        sr1010_embedded = (
            mode == "multi"
            and SR1010_DUALSLOT_SLUG in profiles
            and source == ZWRT_SOURCE
            and subtarget == "zx279133"
        )
        jobs.append(
            {
                "id": job_id,
                "label": label,
                "mode": mode,
                "profiles": ",".join(profiles),
                "wifi": wifi,
                "subtarget": subtarget,
                "cache_scope": cache_scope,
                "apk_repo": apk_repo,
                "build_ib": build_ib,
                "sr1010_embedded_initramfs": sr1010_embedded,
                "source": source,
            }
        )

    def add_zwrt_group_jobs(
        base_id: str,
        slug_list: list[str],
        label_fn,
        wifi: str,
        apk_repo: bool,
    ) -> None:
        parts = split_by_subtarget(slug_list, by_slug)
        if len(parts) == 1:
            subtarget, part = parts[0]
            add_job(
                job_id=base_id,
                label=label_fn(subtarget, part),
                mode="multi",
                profiles=part,
                wifi=wifi,
                apk_repo=apk_repo,
                subtarget=subtarget,
            )
            return
        for subtarget, part in parts:
            add_job(
                job_id=f"{base_id}-{subtarget}",
                label=label_fn(subtarget, part),
                mode="multi",
                profiles=part,
                wifi=wifi,
                apk_repo=apk_repo,
                subtarget=subtarget,
            )

    def add_qualcommax_job(dev: dict, job_id: str) -> None:
        tested_tag = "" if dev["tested_by_maintainer"] else " [untested]"
        add_job(
            job_id=job_id,
            label=f"{dev['name']} (mix1988 qualcommax NSS, ath11k 开源){tested_tag}",
            mode="single",
            profiles=[dev["slug"]],
            wifi="ath11k",
            cache_scope="qualcommax",
            apk_repo=False,
            source=QUALCOMMAX_SOURCE,
            subtarget="qualcommax",
        )

    if target == "all":
        tag = "mt76 开源" if wifi_driver == "mt76" else "no-wifi"
        add_zwrt_group_jobs(
            "all",
            all_slugs,
            lambda st, part: f"All {len(all_slugs)} ZWRT Devices [{st}] ({len(part)} boards, Per-Device Rootfs, Wi-Fi 6: {tag})",
            wifi_driver,
            want_apk,
        )
    elif target == "pon-nowifi":
        add_zwrt_group_jobs(
            "pon-nowifi",
            pon_nowifi,
            lambda st, part: f"PON ONUs without Wi-Fi [{st}] ({len(part)} boards, incl. F7005MV3)",
            "none",
            want_apk,
        )
    elif target == "routers":
        routers = router_dualslot + router_ubi
        add_zwrt_group_jobs(
            "routers",
            routers,
            lambda st, part: f"ZTE SR1010 DSA Routers [{st}] ({len(part)} boards, Per-Device Rootfs) [untested]",
            "none",
            want_apk,
        )
    elif target == "daily":
        daily_slugs = load_daily_targets(args.devices)
        unknown = [s for s in daily_slugs if s not in by_slug]
        if unknown:
            print(f"ERROR: Unknown daily target(s): {', '.join(unknown)}", file=sys.stderr)
            return 1
        first_zwrt_idx = next(
            (i for i, s in enumerate(daily_slugs) if device_source(by_slug[s]) == ZWRT_SOURCE),
            None,
        )
        for idx, slug in enumerate(daily_slugs):
            dev = by_slug[slug]
            if device_source(dev) == QUALCOMMAX_SOURCE:
                add_qualcommax_job(dev, slug)
                continue
            if dev["wifi"]:
                wifi = wifi_driver
                tag = "mt76 开源" if wifi == "mt76" else "no-wifi"
                jid = f"{slug}-{wifi}" if wifi != "none" else slug
                label = f"{dev['name']} ({tag}) [untested]"
            else:
                wifi = "none"
                jid = slug
                tested_tag = "" if dev["tested_by_maintainer"] else " [untested]"
                builtin = dev.get("wifi_builtin")
                builtin_tag = f" ({builtin} 内置)" if builtin else ""
                label = f"{dev['name']}{builtin_tag}{tested_tag}"
            add_job(
                job_id=jid,
                label=label,
                mode="single",
                profiles=[slug],
                wifi=wifi,
                apk_repo=(want_apk and idx == first_zwrt_idx),
                subtarget=device_subtarget(dev),
            )
    elif target == "pon-wifi":
        wifi_boards = pon_wifi + pon_wifi_ath12k
        tag = "mt76 开源" if wifi_driver == "mt76" else "no-wifi"
        add_zwrt_group_jobs(
            "pon-wifi",
            wifi_boards,
            lambda st, part: (
                f"PON ONUs with Wi-Fi 6/7 [{st}] ({len(part)}/{len(wifi_boards)} boards, "
                f"MT7916: {tag}) [untested]"
            ),
            wifi_driver,
            want_apk,
        )
    elif target in by_slug:
        dev = by_slug[target]
        if device_source(dev) == QUALCOMMAX_SOURCE:
            add_qualcommax_job(dev, target)
        elif dev["wifi"]:
            tag = "mt76 开源" if wifi_driver == "mt76" else "no-wifi"
            jid = f"{target}-{wifi_driver}" if wifi_driver != "none" else target
            add_job(
                job_id=jid,
                label=f"{dev['name']} ({tag}) [untested]",
                mode="single",
                profiles=[target],
                wifi=wifi_driver,
                apk_repo=want_apk,
                subtarget=device_subtarget(dev),
            )
        else:
            tested_tag = "" if dev["tested_by_maintainer"] else " [untested]"
            builtin = dev.get("wifi_builtin")
            builtin_tag = f" ({builtin} 内置)" if builtin else ""
            add_job(
                job_id=target,
                label=f"{dev['name']}{builtin_tag}{tested_tag}",
                mode="single",
                profiles=[target],
                wifi="none",
                apk_repo=want_apk,
                subtarget=device_subtarget(dev),
            )
    else:
        valid = ["all", "daily", "pon-nowifi", "pon-wifi", "routers"] + sorted(by_slug.keys())
        print(f"ERROR: Unknown target '{target}'. Valid targets: {', '.join(valid)}", file=sys.stderr)
        return 1

    deploy_pages = any(j["apk_repo"] for j in jobs)
    has_qualcommax = any(j["source"] == QUALCOMMAX_SOURCE for j in jobs)
    multi_job = len(jobs) > 1
    matrix_json = json.dumps({"include": jobs}, ensure_ascii=False)

    print(f"Target:       {target}")
    print(f"Wi-Fi driver: {wifi_driver}")
    print(f"Jobs ({len(jobs)}):")
    for j in jobs:
        print(
            f"  - {j['id']:24s} | src={j['source']:11s} | mode={j['mode']:6s} | wifi={j['wifi']:6s} | "
            f"subtarget={j['subtarget']:11s} | apk_repo={str(j['apk_repo']):5s} | "
            f"sr1010_initrd={str(j['sr1010_embedded_initramfs']):5s} | profiles={j['profiles']}"
        )
    print(f"Deploy Pages: {deploy_pages}")

    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as fh:
            fh.write(f"matrix={matrix_json}\n")
            fh.write(f"deploy_pages={'true' if deploy_pages else 'false'}\n")
            fh.write(f"multi_job={'true' if multi_job else 'false'}\n")
            fh.write(f"job_count={len(jobs)}\n")
            fh.write(f"has_qualcommax={'true' if has_qualcommax else 'false'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
