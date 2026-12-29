#!/usr/bin/env python3
"""Apply key=value / '# CONFIG_X is not set' overrides to an OpenWrt .config.

Overrides replace any existing assignment for the same symbol (regardless of whether
the base file had it enabled or disabled) and are appended in the overlay's order.
"""
import re
import sys
from pathlib import Path

KEY_RE = re.compile(r"^(?:CONFIG_[A-Za-z0-9_-]+)=|^# (CONFIG_[A-Za-z0-9_-]+) is not set$")


def parse_key(line: str) -> str | None:
    m = re.match(r"^(CONFIG_[A-Za-z0-9_-]+)=", line)
    if m:
        return m.group(1)
    m = re.match(r"^# (CONFIG_[A-Za-z0-9_-]+) is not set$", line)
    if m:
        return m.group(1)
    return None


def main() -> int:
    if len(sys.argv) != 4:
        print(f"Usage: {sys.argv[0]} <base.config> <overlay.config> <out.config>", file=sys.stderr)
        return 2

    base_path, overlay_path, out_path = map(Path, sys.argv[1:4])
    overrides: dict[str, str] = {}
    order: list[str] = []
    for raw in overlay_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        key = parse_key(line)
        if not key:
            continue
        if key not in overrides:
            order.append(key)
        overrides[key] = line

    kept: list[str] = []
    replaced: set[str] = set()
    for raw in base_path.read_text(encoding="utf-8").splitlines():
        key = parse_key(raw.strip())
        if key and key in overrides:
            if key not in replaced:
                kept.append(overrides[key])
                replaced.add(key)
            continue
        kept.append(raw)

    for key in order:
        if key not in replaced:
            kept.append(overrides[key])

    out_path.write_text("\n".join(kept) + "\n", encoding="utf-8")
    new_keys = [k for k in order if k not in replaced]
    changed = [k for k in order if k in replaced]
    print(f"Applied {len(order)} override entries to {out_path} "
          f"({len(changed)} replaced, {len(new_keys)} added).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
