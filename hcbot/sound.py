# SPDX-License-Identifier: AGPL-3.0-or-later
"""Keeps a bot client silent on the user's desktop.

The game crashes when Wine has no sound driver (Observed 2026-12-09), so the bot keeps its sound
streams and this guard mutes each of them in the sound server as soon as it appears. A stream
belongs to the bot when its process is in the bot's systemd unit (its cgroup path). Streams of
other programs, such as the user's own game, are never touched.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

PACTL = "pactl"
PROCESS_ID_PROPERTY = "application.process.id"
NEW_STREAM_EVENT = "'new' on sink-input"
CGROUP_FILE = "cgroup"
PROC = Path("/proc")
UNIT_SUFFIX = ".service"


def unit_marker(unit: str) -> str:
    return f"/{unit}{UNIT_SUFFIX}"


def belongs_to_unit(pid: str, unit: str, proc: Path = PROC) -> bool:
    try:
        return unit_marker(unit) in (proc / pid / CGROUP_FILE).read_text()
    except OSError:
        return False


def streams_to_mute(sink_inputs: list[dict], unit: str, proc: Path = PROC) -> list[int]:
    """The indices of the unit's streams that still play sound."""
    return [
        stream["index"]
        for stream in sink_inputs
        if not stream["mute"]
        and belongs_to_unit(str(stream["properties"].get(PROCESS_ID_PROPERTY, "")), unit, proc)
    ]


def mute_unit_streams(unit: str) -> list[int]:
    listing = subprocess.run(
        [PACTL, "-f", "json", "list", "sink-inputs"], capture_output=True, text=True, check=True
    ).stdout
    muted = streams_to_mute(json.loads(listing), unit)
    for index in muted:
        subprocess.run([PACTL, "set-sink-input-mute", str(index), "1"], check=False)
    return muted


def guard(unit: str) -> None:
    """Mutes the unit's streams now and after each new stream, until the sound server's event
    stream ends (the unit stops and takes this process with it)."""
    with subprocess.Popen([PACTL, "subscribe"], stdout=subprocess.PIPE, text=True) as events:
        mute_unit_streams(unit)
        for line in events.stdout:
            if NEW_STREAM_EVENT in line:
                mute_unit_streams(unit)
