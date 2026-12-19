"""Hardware tier detection (docs/ARCHITECTURE.md §2).

full: a real Vulkan GPU is present -> gamescope, Steam, Waydroid, live blur.
lite: no usable Vulkan (e.g. NVIDIA 320M on nouveau) -> cage, media only.
Override: kernel arg faction.tier=full|lite, or /etc/faction/tier.
Result cached per boot in $XDG_RUNTIME_DIR/faction/tier.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from faction.common import paths

SOFTWARE_DRIVERS = ("llvmpipe", "lavapipe", "swiftshader", "softpipe")


def _override() -> str | None:
    try:
        for arg in Path("/proc/cmdline").read_text().split():
            if arg.startswith("faction.tier="):
                v = arg.split("=", 1)[1]
                if v in ("full", "lite"):
                    return v
    except OSError:
        pass
    try:
        v = (paths.SYSTEM_CONFIG / "tier").read_text().strip()
        if v in ("full", "lite"):
            return v
    except OSError:
        pass
    return None


def parse_vulkaninfo(summary: str) -> bool:
    """True if `vulkaninfo --summary` lists at least one hardware (non-CPU) GPU."""
    devices: list[dict[str, str]] = []
    for line in summary.splitlines():
        line = line.strip()
        if re.match(r"^GPU\d+:$", line):
            devices.append({})
        elif devices and "=" in line:
            k, v = (s.strip() for s in line.split("=", 1))
            devices[-1][k] = v
    for d in devices:
        dtype = d.get("deviceType", "")
        name = d.get("deviceName", "").lower()
        if dtype and "CPU" not in dtype and not any(s in name for s in SOFTWARE_DRIVERS):
            return True
    return False


def has_vulkan_gpu() -> bool:
    try:
        out = subprocess.run(["vulkaninfo", "--summary"], capture_output=True,
                             text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return parse_vulkaninfo(out)


def detect(use_cache: bool = True) -> str:
    cache = paths.RUNTIME / "tier"
    if use_cache:
        try:
            return cache.read_text().strip()
        except OSError:
            pass
    tier = _override() or ("full" if has_vulkan_gpu() else "lite")
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(tier)
    except OSError:
        pass
    return tier


if __name__ == "__main__":
    print(detect(use_cache="--no-cache" not in sys.argv))
