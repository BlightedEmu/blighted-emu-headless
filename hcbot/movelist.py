# SPDX-License-Identifier: AGPL-3.0-or-later
"""Move lists: timed key and mouse inputs that one bot plays, step by step.

A move list is a TOML file (see `movelists/`):

    name = "movement"
    settle_s = 5.0                       # wait after the set-up, before the first step
    setup = ["!god on"]                  # chat lines typed before the measured window

    [[step]]
    name = "sprint forward"
    after_s = 3.0                        # wait after the last release (still in this step)
    actions = [
      { input = "w", at_s = 0.0, hold_s = 3.0 },
      { input = "space", at_s = 1.0, hold_s = 0.1 },
    ]

An input is an xdotool key name or `mouse<n>` (hcbot.display.input_commands). Each action presses
its input `at_s` seconds after the step starts and releases it `hold_s` seconds later.

Game master lines go only into `setup`, never between steps: they run before the measured window.
"""

from __future__ import annotations

import time
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .display import DisplayError, VirtualDisplay, input_commands

CHAT_KEY = "Return"
CHAT_OPEN_S = 0.5
CHAT_SENT_S = 1.0
PRESS = "press"
RELEASE = "release"
LIST_KEYS = {"name", "settle_s", "setup", "step"}
STEP_KEYS = {"name", "after_s", "actions"}
ACTION_KEYS = {"input", "at_s", "hold_s"}


class MoveListError(Exception):
    """A move list file is not valid."""


@dataclass(frozen=True)
class Action:
    input: str
    at_s: float
    hold_s: float


@dataclass(frozen=True)
class Step:
    name: str
    after_s: float
    actions: tuple[Action, ...]


@dataclass(frozen=True)
class MoveList:
    name: str
    settle_s: float
    setup: tuple[str, ...]
    steps: tuple[Step, ...]


def _checked_keys(table: dict, allowed: set[str], required: set[str], where: str) -> None:
    unknown = set(table) - allowed
    missing = required - set(table)
    if unknown or missing:
        raise MoveListError(f"{where}: unknown keys {sorted(unknown)}, missing keys {sorted(missing)}")


def _seconds(value, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise MoveListError(f"{where}: {value!r} is not a time of 0 s or more")
    return float(value)


def _action(table: dict, where: str) -> Action:
    _checked_keys(table, ACTION_KEYS, ACTION_KEYS, where)
    try:
        input_commands(table["input"])
    except DisplayError as error:
        raise MoveListError(f"{where}: {error}") from error
    return Action(
        input=table["input"],
        at_s=_seconds(table["at_s"], f"{where} at_s"),
        hold_s=_seconds(table["hold_s"], f"{where} hold_s"),
    )


def _step(table: dict, where: str) -> Step:
    _checked_keys(table, STEP_KEYS, STEP_KEYS, where)
    if not table["actions"]:
        raise MoveListError(f"{where}: a step needs one action or more")
    return Step(
        name=str(table["name"]),
        after_s=_seconds(table["after_s"], f"{where} after_s"),
        actions=tuple(
            _action(action, f"{where} action {index}") for index, action in enumerate(table["actions"])
        ),
    )


def parse_move_list(values: dict, where: str) -> MoveList:
    _checked_keys(values, LIST_KEYS, {"name", "settle_s", "step"}, where)
    setup = values.get("setup", [])
    if not all(isinstance(line, str) and line for line in setup):
        raise MoveListError(f"{where}: setup holds chat lines only")
    names = [step["name"] for step in values["step"]]
    if len(set(names)) != len(names):
        raise MoveListError(f"{where}: step names repeat")
    return MoveList(
        name=str(values["name"]),
        settle_s=_seconds(values["settle_s"], f"{where} settle_s"),
        setup=tuple(setup),
        steps=tuple(_step(step, f"{where} step {step.get('name')!r}") for step in values["step"]),
    )


def load_move_list(path: Path) -> MoveList:
    with path.open("rb") as file:
        return parse_move_list(tomllib.load(file), str(path))


# The order of events at the same time: the end of a hold that started earlier, then a press,
# then the release of a 0 s hold (pressed at that same time).
ENDING_HOLD_RANK = 0
PRESS_RANK = 1
INSTANT_RELEASE_RANK = 2


def timeline(step: Step) -> list[tuple[float, str, str]]:
    """The press and release times of a step, in order. At the same time an input pressed again
    is released first, and a 0 s hold is pressed before it is released."""
    events = []
    for action in step.actions:
        release_rank = INSTANT_RELEASE_RANK if action.hold_s == 0 else ENDING_HOLD_RANK
        events.append((action.at_s, PRESS_RANK, PRESS, action.input))
        events.append((action.at_s + action.hold_s, release_rank, RELEASE, action.input))
    return [(at_s, kind, name) for at_s, _, kind, name in sorted(events, key=lambda e: e[:2])]


def play_step(display: VirtualDisplay, step: Step) -> dict:
    """Plays one step. Returns its record: the Unix times of each press and release, and of the
    step window (start to the end of `after_s`)."""
    start = time.monotonic()
    start_unix = time.time()
    inputs = []
    held = set()
    try:
        for at_s, kind, name in timeline(step):
            time.sleep(max(0.0, start + at_s - time.monotonic()))
            if kind == PRESS:
                inputs.append({"input": name, "kind": PRESS, "unix": display.press(name)})
                held.add(name)
            else:
                inputs.append({"input": name, "kind": RELEASE, "unix": display.release(name)})
                held.discard(name)
    finally:
        for name in held:
            display.release(name)
    time.sleep(step.after_s)
    return {"kind": "step", "name": step.name, "start_unix": start_unix, "end_unix": time.time(),
            "inputs": inputs}


def send_chat(display: VirtualDisplay, line: str) -> None:
    display.tap(CHAT_KEY)
    time.sleep(CHAT_OPEN_S)
    display.type_text(line)
    display.tap(CHAT_KEY)
    time.sleep(CHAT_SENT_S)


def play(display: VirtualDisplay, move_list: MoveList, record: Callable[[dict], None]) -> None:
    """The set-up chat lines, the settle wait, then each step; `record` gets each record."""
    for line in move_list.setup:
        send_chat(display, line)
        record({"kind": "setup", "line": line, "unix": time.time()})
    time.sleep(move_list.settle_s)
    for step in move_list.steps:
        record(play_step(display, step))
