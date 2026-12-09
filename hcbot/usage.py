# SPDX-License-Identifier: AGPL-3.0-or-later
"""RAM, CPU and GPU memory of one bot, read from its systemd unit's cgroup."""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

CGROUP_ROOT = Path("/sys/fs/cgroup")
MICROSECONDS_PER_SECOND = 1_000_000
PERCENT = 100
VRAM_REGION_END = "/vram"


@dataclass(frozen=True)
class Usage:
    memory_current: int
    memory_peak: int
    anon: int
    file_cache: int
    cpu_percent: float
    vram: int
    processes: int


def unit_cgroup(unit: str) -> Path:
    path = subprocess.run(
        ["systemctl", "--user", "show", unit, "-p", "ControlGroup", "--value"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    if not path:
        raise RuntimeError(f"{unit} has no cgroup; does it run?")
    return CGROUP_ROOT / path.lstrip("/")


def parse_flat_keyed(text: str) -> dict[str, int]:
    """Lines of 'key value' (memory.stat, cpu.stat)."""
    values = {}
    for line in text.splitlines():
        key, _, value = line.partition(" ")
        if value.strip().isdigit():
            values[key] = int(value)
    return values


def parse_dmem(text: str) -> int:
    """Device memory in bytes from dmem.current: lines of '<region> <bytes>', such as
    'drm/0000:03:00.0/vram 2363875328'. Only VRAM regions count."""
    return sum(
        int(amount)
        for region, _, amount in (line.partition(" ") for line in text.splitlines())
        if region.endswith(VRAM_REGION_END) and amount.strip().isdigit()
    )


def cgroup_pids(cgroup: Path) -> list[int]:
    """Every process of the cgroup and its child cgroups (a system service may move the game's
    processes into child cgroups: Observed 2026-12-09, falcond-dmem-* groups)."""
    return [
        int(pid)
        for procs in cgroup.rglob("cgroup.procs")
        for pid in procs.read_text().split()
    ]


def measure(unit: str, interval_s: float) -> Usage:
    cgroup = unit_cgroup(unit)

    def cpu_usec() -> int:
        return parse_flat_keyed((cgroup / "cpu.stat").read_text())["usage_usec"]

    before, start = cpu_usec(), time.monotonic()
    time.sleep(interval_s)
    after, end = cpu_usec(), time.monotonic()
    stat = parse_flat_keyed((cgroup / "memory.stat").read_text())
    dmem_file = cgroup / "dmem.current"
    peak_file = cgroup / "memory.peak"
    current = int((cgroup / "memory.current").read_text())
    return Usage(
        memory_current=current,
        memory_peak=int(peak_file.read_text()) if peak_file.exists() else current,
        anon=stat.get("anon", 0),
        file_cache=stat.get("file", 0),
        cpu_percent=PERCENT * (after - before) / MICROSECONDS_PER_SECOND / (end - start),
        vram=parse_dmem(dmem_file.read_text()) if dmem_file.exists() else 0,
        processes=len(cgroup_pids(cgroup)),
    )
