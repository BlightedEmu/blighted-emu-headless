# SPDX-License-Identifier: AGPL-3.0-or-later
"""hcbot: run the patched game client with no screen and drive it with keys and mouse.

  python3 -m hcbot account <bot>          make a bot account (made-up name, random password)
  python3 -m hcbot start <bot> [--no-trace]
  python3 -m hcbot hold <bot> <input> <seconds>   input: a key name or mouse<n> (mouse1 left)
  python3 -m hcbot tap <bot> <key>
  python3 -m hcbot type <bot> <text>
  python3 -m hcbot click <bot> <x> <y> [--button 3]
  python3 -m hcbot shot <bot> [<name>]    screenshot into local-data/bots/<bot>/shots/
  python3 -m hcbot usage <bot> [<seconds>]
  python3 -m hcbot play <bot> <move list file>   play a move list; writes local-data/bots/<bot>/runs/
  python3 -m hcbot report <run file>              the corrections of each step of a run
  python3 -m hcbot stop <bot>
  python3 -m hcbot sound-guard <bot>       (run by the bot's unit) keep the bot's sound muted
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import accounts, movelist, report, session, sound, usage
from .display import LEFT_BUTTON
from .launcher_api import LauncherApi
from .settings import load_settings

MEBIBYTE = 1024 * 1024
DEFAULT_USAGE_INTERVAL_S = 10.0
EVENTS_FILE = "events.jsonl"
RUNS_FOLDER = "runs"
RUN_SUFFIX = ".jsonl"
REPORT_SUFFIX = ".report.md"


def record_event(bot: str, event: dict) -> None:
    """Every input the tool sends, with its wall-clock time, so a trace line can be matched."""
    with (session.bot_folder(bot) / EVENTS_FILE).open("a") as file:
        file.write(json.dumps({"unix": time.time(), **event}) + "\n")


def command_account(arguments) -> None:
    settings = load_settings()
    account = accounts.new_account(arguments.bot)
    LauncherApi(settings.api_base).register(account.username, account.password)
    path = accounts.save_account(session.bot_folder(arguments.bot), account)
    print(f"account {account.username} made; password kept in {path}")


def command_start(arguments) -> None:
    run = session.start(load_settings(), arguments.bot, trace=not arguments.no_trace)
    print(json.dumps(run.__dict__, indent=2))


def command_hold(arguments) -> None:
    display = session.current_run(arguments.bot).display
    pressed, released = display.hold(arguments.input, arguments.seconds)
    event = {"kind": "hold", "input": arguments.input, "down_unix": pressed, "up_unix": released}
    record_event(arguments.bot, event)
    print(json.dumps(event))


def command_tap(arguments) -> None:
    session.current_run(arguments.bot).display.tap(arguments.key)
    record_event(arguments.bot, {"kind": "tap", "key": arguments.key})


def command_type(arguments) -> None:
    session.current_run(arguments.bot).display.type_text(arguments.text)
    record_event(arguments.bot, {"kind": "type", "length": len(arguments.text)})


def command_click(arguments) -> None:
    session.current_run(arguments.bot).display.click(arguments.x, arguments.y, arguments.button)
    record_event(
        arguments.bot,
        {"kind": "click", "x": arguments.x, "y": arguments.y, "button": arguments.button},
    )


def command_shot(arguments) -> None:
    run = session.current_run(arguments.bot)
    name = arguments.name or session.utc_stamp()
    path = session.bot_folder(arguments.bot) / "shots" / f"{name}.png"
    print(run.display.screenshot(path))


def command_usage(arguments) -> None:
    run = session.current_run(arguments.bot)
    measured = usage.measure(run.unit, arguments.seconds)
    print(
        f"processes {measured.processes}\n"
        f"memory now {measured.memory_current / MEBIBYTE:.0f} MiB "
        f"(anon {measured.anon / MEBIBYTE:.0f} MiB, file cache "
        f"{measured.file_cache / MEBIBYTE:.0f} MiB), peak {measured.memory_peak / MEBIBYTE:.0f} MiB\n"
        f"cpu {measured.cpu_percent:.0f} % of one core over {arguments.seconds:.0f} s\n"
        f"gpu memory (vram) {measured.vram / MEBIBYTE:.0f} MiB"
    )


def command_play(arguments) -> None:
    run = session.current_run(arguments.bot)
    move_list = movelist.load_move_list(arguments.move_list)
    folder = session.bot_folder(arguments.bot) / RUNS_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    started = session.utc_stamp()
    path = folder / f"{started}-{arguments.move_list.stem}{RUN_SUFFIX}"
    head = {"kind": "run", "bot": arguments.bot, "list": move_list.name, "started_utc": started,
            "list_file": str(arguments.move_list), "trace_log": run.trace_log,
            "client_log": run.client_log}
    with path.open("x") as file:
        def record(entry: dict) -> None:
            file.write(json.dumps(entry) + "\n")
            file.flush()
            if entry["kind"] != "run":
                print(entry.get("name") or entry.get("line"), flush=True)

        record(head)
        movelist.play(run.display, move_list, record)
    print(path)


def command_report(arguments) -> None:
    text = report.report(arguments.run)
    path = arguments.run.with_name(arguments.run.name.removesuffix(RUN_SUFFIX) + REPORT_SUFFIX)
    path.write_text(text)
    print(text)
    print(path)


def command_stop(arguments) -> None:
    session.stop(arguments.bot)


def command_sound_guard(arguments) -> None:
    sound.guard(session.unit_name(arguments.bot))


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hcbot", description=__doc__,
                                   formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = root.add_subparsers(required=True)

    def add(name, handler):
        command = commands.add_parser(name)
        command.add_argument("bot")
        command.set_defaults(handler=handler)
        return command

    add("account", command_account)
    add("start", command_start).add_argument("--no-trace", action="store_true")
    hold = add("hold", command_hold)
    hold.add_argument("input", help="a key name (w, Shift_L, space) or mouse<n> (mouse1 left)")
    hold.add_argument("seconds", type=float)
    add("tap", command_tap).add_argument("key")
    add("type", command_type).add_argument("text")
    click = add("click", command_click)
    click.add_argument("x", type=int)
    click.add_argument("y", type=int)
    click.add_argument("--button", type=int, default=LEFT_BUTTON, help="1 left, 2 middle, 3 right")
    add("shot", command_shot).add_argument("name", nargs="?")
    add("usage", command_usage).add_argument(
        "seconds", nargs="?", type=float, default=DEFAULT_USAGE_INTERVAL_S
    )
    add("play", command_play).add_argument("move_list", type=Path)
    report_command = commands.add_parser("report")
    report_command.add_argument("run", type=Path)
    report_command.set_defaults(handler=command_report)
    add("stop", command_stop)
    add("sound-guard", command_sound_guard)
    return root


def main() -> int:
    arguments = parser().parse_args()
    arguments.handler(arguments)
    return 0


if __name__ == "__main__":
    sys.exit(main())
