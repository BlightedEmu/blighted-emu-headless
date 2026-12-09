# SPDX-License-Identifier: AGPL-3.0-or-later
"""The client trace of one bot: a private Frida gadget folder.

trace-preload.so loads frida-gadget.so from its own folder, only in the Wine process that runs
the game. The gadget reads frida-gadget.config next to it. So each bot gets its own folder with
copies of the two libraries and its own config, and the user's own trace folder and its config
stay unchanged.

The gadget loads every script of the folder's scripts/ directory, each with its own .config:
the movement trace (the configured trace script) and this project's client script (the live
correction limits, each place pull and each take-over). Each writes its own log.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

GADGET_LIBRARY = "frida-gadget.so"
PRELOAD_LIBRARY = "trace-preload.so"
GADGET_CONFIG = "frida-gadget.config"
SCRIPTS_FOLDER = "scripts"
SCRIPT_SUFFIX = ".js"
SCRIPT_CONFIG_SUFFIX = ".config"
MOVEMENT_SCRIPT_NAME = "movement"
CLIENT_SCRIPT_NAME = "client"
CLIENT_SCRIPT = Path(__file__).resolve().parent / "frida" / f"{CLIENT_SCRIPT_NAME}{SCRIPT_SUFFIX}"
CLIENT_LOG_SUFFIX = ".client.log"


@dataclass(frozen=True)
class TraceSetup:
    preload: Path
    log: Path
    client_log: Path


def gadget_config(scripts: Path) -> dict:
    return {"interaction": {"type": "script-directory", "path": str(scripts), "on_change": "ignore"}}


def script_config(log: Path) -> dict:
    return {"parameters": {"log": str(log)}, "on_change": "ignore"}


def client_log_for(log: Path) -> Path:
    return log.with_suffix(CLIENT_LOG_SUFFIX)


def add_script(scripts: Path, name: str, script: Path, log: Path) -> None:
    if not script.is_file():
        raise FileNotFoundError(script)
    link = scripts / f"{name}{SCRIPT_SUFFIX}"
    link.unlink(missing_ok=True)
    link.symlink_to(script)
    (scripts / f"{name}{SCRIPT_CONFIG_SUFFIX}").write_text(json.dumps(script_config(log), indent=2))


def prepare_trace(source: Path, folder: Path, script: Path, log: Path) -> TraceSetup:
    if " " in str(folder):
        raise ValueError(f"{folder} has a space; LD_PRELOAD splits on spaces")
    scripts = folder / SCRIPTS_FOLDER
    scripts.mkdir(parents=True, exist_ok=True)
    log.parent.mkdir(parents=True, exist_ok=True)
    client_log = client_log_for(log)
    add_script(scripts, MOVEMENT_SCRIPT_NAME, script, log)
    add_script(scripts, CLIENT_SCRIPT_NAME, CLIENT_SCRIPT, client_log)
    for library in (GADGET_LIBRARY, PRELOAD_LIBRARY):
        shutil.copy2(source / library, folder / library)
    (folder / GADGET_CONFIG).write_text(json.dumps(gadget_config(scripts), indent=2))
    return TraceSetup(preload=folder / PRELOAD_LIBRARY, log=log, client_log=client_log)
