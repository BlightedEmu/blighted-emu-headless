# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tool settings: config/headless.toml, with local-data/headless.toml on top."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TRACKED_SETTINGS = PROJECT_ROOT / "config" / "headless.toml"
LOCAL_SETTINGS = PROJECT_ROOT / "local-data" / "headless.toml"
# Git-ignored state: accounts, run folders, screenshots, traces.
LOCAL_DATA = PROJECT_ROOT / "local-data"
# Steam's own prefix of New World ends in these parts. Retail play uses it: never touch it.
RETAIL_PREFIX_PARTS = ("steamapps", "compatdata", "1063730")


class SettingsError(Exception):
    """A setting is missing, unknown or not allowed."""


@dataclass(frozen=True)
class Settings:
    api_base: str
    game_exe: Path
    proton: Path
    steam_install: Path
    prefix_root: Path
    trace_root: Path
    trace_source: Path
    trace_script: Path
    width: int
    height: int
    refresh: int
    frame_rate_limit: int
    vulkan_device: str
    host_tcp_ports: tuple[int, ...]
    host_udp_ports: tuple[int, ...]

    def prefix_for(self, bot: str) -> Path:
        prefix = self.prefix_root / bot
        if prefix.parts[-len(RETAIL_PREFIX_PARTS) :] == RETAIL_PREFIX_PARTS:
            raise SettingsError(f"{prefix} is Steam's retail prefix; never use it")
        return prefix


_PORT_FIELDS = {"host_tcp_ports", "host_udp_ports"}
_PATH_FIELDS = {
    "game_exe",
    "proton",
    "steam_install",
    "prefix_root",
    "trace_root",
    "trace_source",
    "trace_script",
}


def _read(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open("rb") as file:
        return tomllib.load(file)


def settings_from(values: dict) -> Settings:
    names = {field.name for field in fields(Settings)}
    unknown = set(values) - names
    if unknown:
        raise SettingsError(f"unknown settings: {sorted(unknown)}")
    missing = names - set(values)
    if missing:
        raise SettingsError(f"missing settings: {sorted(missing)}")
    converted = {
        name: Path(value).expanduser() if name in _PATH_FIELDS
        else tuple(value) if name in _PORT_FIELDS
        else value
        for name, value in values.items()
    }
    if " " in str(converted["trace_root"]):
        raise SettingsError("trace_root must have no space: LD_PRELOAD splits on spaces")
    return Settings(**converted)


def load_settings(tracked: Path = TRACKED_SETTINGS, local: Path = LOCAL_SETTINGS) -> Settings:
    return settings_from(_read(tracked) | _read(local))
