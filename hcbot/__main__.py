# SPDX-License-Identifier: AGPL-3.0-or-later
"""hcbot: run the patched game client with no screen and drive it with keys and mouse.

  python3 -m hcbot account <bot>          make a bot account (made-up name, random password)
  python3 -m hcbot start <bot> [--no-trace]
  python3 -m hcbot hold <bot> <input> <seconds>   input: a key name or mouse<n> (mouse1 left)
  python3 -m hcbot tap <bot> <key>
  python3 -m hcbot type <bot> <text>
  python3 -m hcbot click <bot> <x> <y> [--button 3]
  python3 -m hcbot shot <bot> [<name>]    screenshot into local-data/bots/<bot>/shots/
  python3 -m hcbot picture <shot> <name> <x> <y> <width> <height>
                                          cut a small picture into local-data/pictures/
  python3 -m hcbot calibrate <bot>       measure the mouse turn and the walk heading (in the world)
  python3 -m hcbot usage <bot> [<seconds>]
  python3 -m hcbot play <bot> <move list file>   play a move list; writes local-data/bots/<bot>/runs/
  python3 -m hcbot character <bot> <name>  keep the bot's character name (for {character:<role>})
  python3 -m hcbot scenario <bot> <scenario file> [--travel teleport|walk] [--with role=bot ...]
                                          run a scenario; writes local-data/bots/<bot>/runs/
  python3 -m hcbot report <run file>      a run's report (move list or scenario)
  python3 -m hcbot stop <bot>
  python3 -m hcbot sound-guard <bot>       (run by the bot's unit) keep the bot's sound muted
  python3 -m hcbot private-net -- <bwrap arguments>
                                          (run by the bot's unit) bwrap in the bot's own network
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import (
    accounts, body, enter, movelist, private_net, report, scenario, screen, session, sound, usage,
)
from .display import LEFT_BUTTON
from .launcher_api import LauncherApi
from .pathfind import WalkMap
from .settings import LOCAL_DATA, load_settings

MEBIBYTE = 1024 * 1024
DEFAULT_USAGE_INTERVAL_S = 10.0
EVENTS_FILE = "events.jsonl"
ARGUMENTS_END = "--"
RUNS_FOLDER = "runs"
SHOTS_FOLDER = "shots"
WALK_MAPS_FOLDER = LOCAL_DATA / "walkmap"
WALK_MAP_SUFFIX = ".json"
RUN_SUFFIX = ".jsonl"
REPORT_SUFFIX = ".report.md"
ENTER_SHOT = "enter.png"
NO_TRACE_NO_ENTER = "no trace, so the client waits at its title screen (no place shows the world)"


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
    if not run.trace_log:
        print(NO_TRACE_NO_ENTER)
        return
    shot = session.bot_folder(arguments.bot) / SHOTS_FOLDER / ENTER_SHOT
    pose = enter.enter_world(run.display, body.TraceLogPoses(Path(run.trace_log)), shot,
                             after_ms=0)
    print(f"in the world at {pose.x:.1f} {pose.y:.1f} {pose.z:.1f}")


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
    path = session.bot_folder(arguments.bot) / SHOTS_FOLDER / f"{name}.png"
    print(run.display.screenshot(path))


def command_calibrate(arguments) -> None:
    run = session.current_run(arguments.bot)
    poses = body.TraceLogPoses(Path(run.trace_log))
    calibration = body.calibrate(run.display, poses)
    print(body.save_calibration(session.bot_folder(arguments.bot), calibration))
    print(json.dumps(calibration.__dict__))


def command_picture(arguments) -> None:
    box = screen.Box(arguments.x, arguments.y, arguments.width, arguments.height)
    print(screen.cut_picture(arguments.shot, box, arguments.name))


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


def command_character(arguments) -> None:
    print(scenario.save_character(session.bot_folder(arguments.bot), arguments.name))


def command_scenario(arguments) -> None:
    plan = scenario.load_scenario(arguments.scenario)
    bots = scenario.role_bots(arguments.bot, arguments.with_roles, plan.bots)
    actors = {}
    for role, bot in bots.items():
        run = session.current_run(bot)
        folder = session.bot_folder(bot)
        walker = body.Body(run.display, body.TraceLogPoses(Path(run.trace_log)),
                           body.load_calibration(folder))
        actors[role] = scenario.Actor(run.display, walker, scenario.load_character(folder))
    travel = arguments.travel or plan.travel
    started = session.utc_stamp()
    name = f"{started}-{arguments.scenario.stem}"
    first_folder = session.bot_folder(arguments.bot)
    path = first_folder / RUNS_FOLDER / f"{name}{RUN_SUFFIX}"
    path.parent.mkdir(parents=True, exist_ok=True)
    head = {"kind": scenario.SCENARIO, "scenario": plan.name, "travel": travel, "bots": bots,
            "started_utc": started, "scenario_file": str(arguments.scenario),
            "logs": {role: {"trace_log": session.current_run(bot).trace_log,
                            "client_log": session.current_run(bot).client_log}
                     for role, bot in bots.items()}}
    with path.open("x") as file:
        file.write(json.dumps(head) + "\n")
    walk_map = WalkMap.load(WALK_MAPS_FOLDER / f"{plan.world}{WALK_MAP_SUFFIX}")
    for record in scenario.run(actors, plan, travel, path, first_folder / SHOTS_FOLDER / name,
                               walk_map=walk_map):
        print(f"{record.name} ({record.bot}): {record.result} {record.reason}".rstrip(),
              flush=True)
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


def private_net_arguments(arguments) -> list[str]:
    """The bwrap arguments after the "--" that keeps argparse from reading them."""
    given = arguments.bwrap_arguments
    return given[1:] if given[:1] == [ARGUMENTS_END] else given


def command_private_net(arguments) -> None:
    settings = load_settings()
    sys.exit(private_net.run(
        private_net_arguments(arguments), settings.host_tcp_ports, settings.host_udp_ports
    ))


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
    add("calibrate", command_calibrate)
    add("usage", command_usage).add_argument(
        "seconds", nargs="?", type=float, default=DEFAULT_USAGE_INTERVAL_S
    )
    add("play", command_play).add_argument("move_list", type=Path)
    picture = commands.add_parser("picture")
    picture.add_argument("shot", type=Path)
    picture.add_argument("name")
    for name in ("x", "y", "width", "height"):
        picture.add_argument(name, type=int)
    picture.set_defaults(handler=command_picture)
    scenario_command = add("scenario", command_scenario)
    scenario_command.add_argument("scenario", type=Path)
    scenario_command.add_argument("--travel", choices=scenario.TRAVEL_MODES)
    scenario_command.add_argument("--with", dest="with_roles", action="append", default=[],
                                  metavar="ROLE=BOT", help="the bot of another role")
    character_command = add("character", command_character)
    character_command.add_argument("name")
    report_command = commands.add_parser("report")
    report_command.add_argument("run", type=Path)
    report_command.set_defaults(handler=command_report)
    add("stop", command_stop)
    add("sound-guard", command_sound_guard)
    private_net_command = commands.add_parser("private-net")
    private_net_command.add_argument("bwrap_arguments", nargs=argparse.REMAINDER)
    private_net_command.set_defaults(handler=command_private_net)
    return root


def main() -> int:
    arguments = parser().parse_args()
    arguments.handler(arguments)
    return 0


if __name__ == "__main__":
    sys.exit(main())
