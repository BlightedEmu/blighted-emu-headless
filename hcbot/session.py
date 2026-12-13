# SPDX-License-Identifier: AGPL-3.0-or-later
"""One bot client: its run folder, its start under gamescope, its stop.

Each bot runs as its own systemd user unit (hcbot-<name>). The unit holds gamescope (headless
virtual display), and inside it bwrap, Proton, Wine and the game. The unit gives the bot its own
cgroup, so the RAM and CPU of exactly one client can be read (hcbot.usage), and it lives on after
the command that started it.
"""

from __future__ import annotations

import json
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .accounts import check_bot_name, load_account
from .display import VirtualDisplay
from .launcher_api import LauncherApi, game_arguments
from .network_files import NetworkFiles, bwrap_arguments, write_network_files
from .settings import LOCAL_DATA, PROJECT_ROOT, Settings
from .trace import prepare_trace

BOTS_FOLDER = LOCAL_DATA / "bots"
UNIT_PREFIX = "hcbot-"
START_SCRIPT = "start.sh"
DISPLAY_FILE = "display.txt"
RUN_FILE = "run.json"
GAMESCOPE_LOG = "gamescope.log"
DISPLAY_WAIT_S = 60.0
DISPLAY_POLL_S = 0.5
PROTON_VERB = "run"
STEAM_APP_ID = "1063730"
SCRIPT_MODE = 0o700
# vkd3d-proton (Direct3D 12 on Vulkan) caps the frame rate to this value; 0 = no cap.
FRAME_RATE_VARIABLE = "VKD3D_FRAME_RATE"


class SessionError(Exception):
    """A bot could not be started, found or stopped."""


@dataclass(frozen=True)
class RunInfo:
    bot: str
    unit: str
    started_utc: str
    trace_log: str
    client_log: str
    x_display: str
    wayland_display: str

    @property
    def display(self) -> VirtualDisplay:
        return VirtualDisplay(x_display=self.x_display, wayland_display=self.wayland_display)


def bot_folder(bot: str) -> Path:
    return BOTS_FOLDER / check_bot_name(bot)


def unit_name(bot: str) -> str:
    return UNIT_PREFIX + check_bot_name(bot)


def utc_stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def game_environment(settings: Settings, bot: str, preload: Path | None) -> dict[str, str]:
    environment = {
        "STEAM_COMPAT_DATA_PATH": str(settings.prefix_for(bot)),
        "STEAM_COMPAT_CLIENT_INSTALL_PATH": str(settings.steam_install),
        "SteamAppId": STEAM_APP_ID,
        "SteamGameId": STEAM_APP_ID,
        FRAME_RATE_VARIABLE: str(settings.frame_rate_limit),
    }
    if preload is not None:
        environment["LD_PRELOAD"] = str(preload)
    return environment


def hcbot_command(*arguments: str) -> list[str]:
    """This tool's command line, for a part that runs inside the bot's unit."""
    return ["env", f"PYTHONPATH={PROJECT_ROOT}", sys.executable, "-m", "hcbot", *arguments]


def sound_guard_command(bot: str) -> list[str]:
    """The guard that mutes the bot's sound streams (hcbot.sound)."""
    return hcbot_command("sound-guard", bot)


def game_command(settings: Settings, files: NetworkFiles, arguments: list[str]) -> list[str]:
    """bwrap with the private files, in the bot's own network (hcbot.private_net), then Proton
    with the game."""
    return [
        *hcbot_command("private-net", "--"), *bwrap_arguments(files),
        str(settings.proton), PROTON_VERB, str(settings.game_exe), *arguments,
    ]


def start_script(
    settings: Settings,
    folder: Path,
    game_command: list[str],
    environment: dict[str, str],
    guard_command: list[str],
) -> str:
    """The unit's shell script. It starts the sound guard in the background. gamescope gets no
    desktop display; its child writes the display names it got, drops any Wayland name (so Wine
    uses gamescope's Xwayland only), sets the game variables and runs the game."""
    inner = (
        f'printf "%s\\n%s\\n" "$DISPLAY" "$GAMESCOPE_WAYLAND_DISPLAY" > '
        f"{shlex.quote(str(folder / DISPLAY_FILE))}; "
        'exec env -u WAYLAND_DISPLAY "$@"'
    )
    gamescope = [
        "gamescope",
        "--backend", "headless",
        "--prefer-vk-device", settings.vulkan_device,
        "-W", str(settings.width), "-H", str(settings.height),
        "-w", str(settings.width), "-h", str(settings.height),
        "-r", str(settings.refresh),
        "--",
        "/bin/sh", "-c", inner, "sh",
        *[f"{name}={value}" for name, value in environment.items()],
        *game_command,
    ]
    log = shlex.quote(str(folder / GAMESCOPE_LOG))
    return (
        "#!/bin/sh\n"
        "unset DISPLAY WAYLAND_DISPLAY GAMESCOPE_WAYLAND_DISPLAY\n"
        f"{shlex.join(guard_command)} >> {log} 2>&1 &\n"
        f"exec {shlex.join(gamescope)} > {log} 2>&1\n"
    )


def unit_is_active(unit: str) -> bool:
    result = subprocess.run(
        ["systemctl", "--user", "is-active", "--quiet", unit], check=False
    )
    return result.returncode == 0


def wait_for_display(path: Path) -> tuple[str, str]:
    deadline = time.monotonic() + DISPLAY_WAIT_S
    while time.monotonic() < deadline:
        if path.exists():
            lines = path.read_text().splitlines()
            if len(lines) == 2 and all(lines):
                return lines[0], lines[1]
        time.sleep(DISPLAY_POLL_S)
    raise SessionError(f"gamescope wrote no display names to {path}")


def start(settings: Settings, bot: str, trace: bool = True) -> RunInfo:
    folder = bot_folder(bot)
    unit = unit_name(bot)
    if unit_is_active(unit):
        raise SessionError(f"{unit} already runs; stop it first")
    account = load_account(folder)
    api = LauncherApi(settings.api_base)
    info = api.info()
    session_key = api.play(api.login(account.username, account.password))
    arguments = game_arguments(info.launch_arguments, session_key)
    files = write_network_files(folder / "network", info.aws_mirror, api.server_host)
    stamp = utc_stamp()
    preload = None
    trace_log = ""
    client_log = ""
    if trace:
        setup = prepare_trace(
            settings.trace_source,
            settings.trace_root / bot,
            settings.trace_script,
            folder / "trace" / f"{stamp}.log",
        )
        preload, trace_log, client_log = setup.preload, str(setup.log), str(setup.client_log)
    settings.prefix_for(bot).mkdir(parents=True, exist_ok=True)
    script = folder / START_SCRIPT
    script.write_text(
        start_script(
            settings,
            folder,
            game_command(settings, files, arguments),
            game_environment(settings, bot, preload),
            sound_guard_command(bot),
        )
    )
    script.chmod(SCRIPT_MODE)
    (folder / DISPLAY_FILE).unlink(missing_ok=True)
    subprocess.run(
        [
            "systemd-run", "--user", "--collect", f"--unit={unit}",
            f"--working-directory={folder}", "/bin/sh", str(script),
        ],
        check=True,
        capture_output=True,
    )
    x_display, wayland_display = wait_for_display(folder / DISPLAY_FILE)
    run = RunInfo(
        bot=bot,
        unit=unit,
        started_utc=stamp,
        trace_log=trace_log,
        client_log=client_log,
        x_display=x_display,
        wayland_display=wayland_display,
    )
    (folder / RUN_FILE).write_text(json.dumps(run.__dict__, indent=2))
    return run


def current_run(bot: str) -> RunInfo:
    path = bot_folder(bot) / RUN_FILE
    if not path.exists() or not unit_is_active(unit_name(bot)):
        raise SessionError(f"bot {bot} does not run")
    return RunInfo(**json.loads(path.read_text()))


def stop(bot: str) -> None:
    subprocess.run(["systemctl", "--user", "stop", unit_name(bot)], check=False)
