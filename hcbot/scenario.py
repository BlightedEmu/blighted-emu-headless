# SPDX-License-Identifier: AGPL-3.0-or-later
"""Scenarios: steps that do a thing in the game the way a player does, then check it.

A scenario is a TOML file (see `scenarios/`):

    name = "foundation"
    travel = "teleport"          # or "walk"; the command line can override it
    setup = ["!god on"]          # game master lines, said before the first step
    world = "NewWorld_VitaeEterna"   # the world of the walk mode's map (the default)

    [[step]]
    name = "go to the gate"
    kind = "travel"
    to = [478.5, 849.7, 89.4]
    radius_m = 2.0
    check = { read = "where", near = [478.5, 849.7, 89.4], within_m = 2.0 }

Kinds and their keys:
  say            line (never a `!` line: those go in `setup`)
  travel         to, radius_m (teleport: `!tp` 20 m short, then a walk, or only a walk within
                 20 m; walk: the path finder, hcbot.pathfind); optional mode ("walk" or
                 "teleport", over the run's mode; with "walk", `to` may be a flat x, y)
  walk_to        to, radius_m
  press          actions (move-list form, hcbot.movelist); optional after_s (a wait after)
  click_text     text, timeout_s; optional button (1 left, 2 middle, 3 right; default 1) and
                 quick (true: one instant click, for a bag item; default: a held press) and
                 region ([x, y, width, height]: look only there)
  wait_text      text, timeout_s; optional region
  click_picture  picture (a name in local-data/pictures/), timeout_s; optional button, quick,
                 region
  face           to (turns the body to the point)
  cannot_yet     missing (the part that is not built or not on the server yet)
  walk_to_bot    target (a role), radius_m: walks to that bot's place now
  face_bot       target (a role): turns to that bot's place now
  interact       to (x, y), text (words of the object's prompt), ring_m: walks to points on a
                 ring of that size round the point, faces it, and holds the interact key where
                 the prompt shows
  quest          quest (an objective id): plays each `!questplan` line (hcbot.quest) until the
                 quest no longer runs: go, talk (interact, then the dialog texts), kill (hunts the
                 mob by its nameplate), item (gather), use, wait; any other plan word is
                 `cannot yet`
  check          only check

Any step may hold `check`: `read` (a read line of hcbot.chat.PARSERS), `args`, `expect` (answer
key to exact string), `near` + `within_m` (where only, 3-D), `away_from` + `beyond_m` (where only,
horizontal), `baseline` (an earlier step with a check of the same read) + `grew` (keys whose
number must be higher than in that step's answer; a key it lacks counts as 0), `differs`
(answer key to a string it must not be). A scenario needs one checked step or more.

More than one bot: `bots = ["main", "second"]` names the roles (default: one role, "main"),
`bot = "<role>"` on a step says which bot acts (default: the first role), and `setup` may be a
table of role to lines (a list: the first role's). A say line, a setup line or check `args` may
hold `{character:<role>}`: that bot's character name (`hcbot character <bot> <name>`).

Step results: `server only` (the check passed; the client side is not checked yet), `done` (the
step ran, no check), `failed`, `not read` (no readable answer), `cannot yet` (a missing part,
named in the reason). A step that is not `server only` or `done` stops the run.
"""

from __future__ import annotations

import json
import math
import re
import time
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from . import chat
from .body import FORWARD_KEY, NO_PLACE, Body, NoPlace, heading_to
from .chat import COMMAND_PREFIX, PARSERS, Answer, Asked, ChatError, say
from .display import DisplayError, VirtualDisplay
from .nameplate import find_nameplates, heading_offset, pick_nameplate, target_words
from .movelist import MoveListError, Step, parse_step, play_step
from .pathfind import WalkMap, walk_path
from .quest import PlanAction, plan_actions
from .screen import (
    PICTURES_FOLDER,
    Box,
    ScreenError,
    capture,
    find_picture,
    find_text,
    load_picture,
)

SERVER_ONLY = "server only"
DONE = "done"
FAILED = "failed"
NOT_READ = "not read"
CANNOT_YET = "cannot yet"
RESULTS = (SERVER_ONLY, DONE, FAILED, NOT_READ, CANNOT_YET)
PASSING = (SERVER_ONLY, DONE)

SCENARIO = "scenario"
TELEPORT = "teleport"
WALK = "walk"
TRAVEL_MODES = (TELEPORT, WALK)
DEFAULT_ROLE = "main"
DEFAULT_WORLD = "NewWorld_VitaeEterna"
CHARACTER = re.compile(r"\{character:([A-Za-z0-9_]+)\}")
ASK_FOLDER = "asks"
ROLE_PAIR = "="
CHARACTER_FILE = "character.json"
CHARACTER_KEY = "character"
TELEPORT_SHORT_M = 20.0
LANDING_LIMIT_M = 2.0
BAD_LANDING = "bad landing"
WHERE = "where"
WHERE_KEYS = ("x", "y", "z")
LOOK_POLL_S = 0.5
LOOK_FOLDER = "looks"
SHOT_SUFFIX = ".png"
# A hunt looks many times; each look is read from one full shot, and only a small JPEG record of
# it is kept (a full PNG of each look made one quest run 211 MB, Observed 2026-12-10).
RECORD_SHRINK = 4
RECORD_SUFFIX = ".jpg"
RECORD_QUALITY = 80
NOT_FILE_NAME = re.compile(r"[^A-Za-z0-9]+")

SAY, TRAVEL, WALK_TO, PRESS = "say", "travel", "walk_to", "press"
FACE, CANNOT_YET_KIND = "face", "cannot_yet"
WALK_TO_BOT, FACE_BOT, QUEST, INTERACT = "walk_to_bot", "face_bot", "quest", "interact"
# Points of the interact ring, how near each is walked, and the wait for the prompt after the
# turn. A station's middle point can stand behind it, where no prompt shows (Observed live
# 2026-12-10).
RING_POINTS = 8
RING_REACH_M = 1.0
PROMPT_SETTLE_S = 1.0
QUESTPLAN = "questplan"
# Quest plan words the bot plays (hcbot.quest); a talk is walked nearer than the other places.
PLAN_GO, PLAN_TALK, PLAN_KILL, PLAN_ITEM, PLAN_USE, PLAN_WAIT = (
    "go", "talk", "kill", "item", "use", "wait")
PLAYED_PLAN_WORDS = (PLAN_GO, PLAN_TALK, PLAN_KILL, PLAN_ITEM, PLAN_USE)
QUEST_REACH_M = 3.0
TALK_REACH_M = 2.5
QUEST_LIMIT_PLANS = 60
# Plays of one plan line with a place before the walk gives up on it. Unarmed swings at a boar
# camp never moved a kill line (Observed live 2026-12-10). A wait line may repeat.
QUEST_SAME_PLAN_TRIES = 3
PLAN_DID_NOT_CHANGE = "the plan line did not change after {tries} tries: {text}"
QUEST_WAIT_S = 5.0
TOO_LONG = "too long"
# Player keys (Inferred: the retail defaults; the live test round proves them).
INTERACT_KEY = "e"
# The game misses an instant tap of the interact key; a 0.5 s hold worked (Observed live
# 2026-12-09, notes/findings/2026-12-09-feature-facts.md).
INTERACT_HOLD_S = 0.5
CLOSE_KEY = "Escape"
# A screen left open takes the bot's keys or moves the chat panel (Observed live 2026-12-10),
# so a run closes them first: the game menu shows the gear of its top bar (it moves along the
# bar with its tabs), and the bag, the Mount screen and a box reveal show "ESC Back" at the
# bottom right (Observed).
GAME_MENU_PICTURE = "game-menu-gear"
GAME_MENU_REGION = Box(0, 0, 1280, 50)
BACK_HINT_TEXT = "Back"
BACK_HINT_REGION = Box(1100, 680, 180, 40)
MENU_CLOSE_S = 1.0
SCREENS_TO_CLOSE = 4
LIGHT_ATTACK = "mouse1"
GATHER_S = 8.0
USE_S = 3.0
# The dialog buttons of a quest talk, clicked in this order of preference (Inferred).
DIALOG_TEXTS = ("Accept", "Complete", "Turn In", "Continue")
DIALOG_CLICKS = 4
DIALOG_SETTLE_S = 1.0
# The hunt (Observed live 2026-12-10: blind swings at eight sides never killed a boar): each
# round finds the mob's nameplate on the screen, turns to it, steps toward it and swings. With
# no plate in view it turns an eighth and looks again. A hit mob can run out of view or under
# the camera (Observed live 2026-12-10), so only a full look round with no plate ends the hunt;
# the quest plan then says whether the kill counted.
LOOK_WAYS = 8
# A nameplate fades in after its mob comes into view: looks 0.2 s after a turn saw boar
# bodies with no plate, looks 1 s after a turn saw the plates (Observed live 2026-12-10).
PLATE_SETTLE_S = 1.0
HUNT_ROUNDS = 30
HUNT_STEP_S = 0.4
SWINGS_PER_ROUND = 2
NO_MOB_SEEN = "no {target} seen round {x:.1f} {y:.1f}"
SWING_HOLD_S = 0.1
SWING_GAP_S = 0.6
CLICK_TEXT, WAIT_TEXT, CLICK_PICTURE, CHECK = "click_text", "wait_text", "click_picture", "check"
SCENARIO_KEYS = {"name", "travel", "setup", "step", "bots", "world"}
STEP_REQUIRED = {"name", "kind"}
STEP_KEYS = STEP_REQUIRED | {"check", "bot"}
KIND_KEYS = {
    SAY: {"line"},
    TRAVEL: {"to", "radius_m"},
    WALK_TO: {"to", "radius_m"},
    PRESS: {"actions"},
    CLICK_TEXT: {"text", "timeout_s"},
    WAIT_TEXT: {"text", "timeout_s"},
    CLICK_PICTURE: {"picture", "timeout_s"},
    FACE: {"to"},
    CANNOT_YET_KIND: {"missing"},
    WALK_TO_BOT: {"target", "radius_m"},
    FACE_BOT: {"target"},
    QUEST: {"quest"},
    INTERACT: {"to", "text", "ring_m"},
    CHECK: set(),
}
# Keys a kind may hold but does not need.
KIND_OPTIONAL_KEYS = {
    PRESS: {"after_s"},
    TRAVEL: {"mode"},
    CLICK_TEXT: {"button", "quick", "region"},
    WAIT_TEXT: {"region"},
    CLICK_PICTURE: {"button", "quick", "region"},
}
# A screen region is x, y, width and height in pixels. A word can show twice on one screen
# ("Craft Mod" above the CRAFT button, Observed live 2026-12-10).
REGION_PARTS = 4
BUTTONS = (1, 2, 3)
LEFT_BUTTON = 1
FLAT_POINT = 2
CHECK_KEYS = {
    "read", "args", "expect", "near", "within_m", "away_from", "beyond_m", "baseline", "grew",
    "differs",
}
NOT_TURNED = "the body did not turn to the point"
PLACE_PAIRS = (("near", "within_m", 3), ("away_from", "beyond_m", 2))


class ScenarioError(Exception):
    """A scenario file is not valid."""


@dataclass(frozen=True)
class Check:
    read: str
    args: str = ""
    expect: dict[str, str] = field(default_factory=dict)
    near: tuple[float, ...] | None = None
    within_m: float | None = None
    away_from: tuple[float, ...] | None = None
    beyond_m: float | None = None
    baseline: str | None = None
    grew: tuple[str, ...] = ()
    differs: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ScenarioStep:
    name: str
    kind: str
    values: dict
    check: Check | None
    press: Step | None
    bot: str


@dataclass(frozen=True)
class Scenario:
    name: str
    travel: str
    setup: dict[str, tuple[str, ...]]
    steps: tuple[ScenarioStep, ...]
    bots: tuple[str, ...] = (DEFAULT_ROLE,)
    world: str = DEFAULT_WORLD


@dataclass(frozen=True)
class Actor:
    """One bot of a run: its display, its body and its character name (None: not known)."""

    display: VirtualDisplay
    body: Body
    character: str | None = None


@dataclass(frozen=True)
class StepRecord:
    name: str
    bot: str
    kind: str
    start_utc_ms: int
    end_utc_ms: int
    result: str
    reason: str
    asked_line: str
    answer_lines: list[str]
    answer: Answer | None
    screenshot: str


Asker = Callable[..., Asked]


def _keys(table: dict, allowed: set[str], required: set[str], where: str) -> None:
    unknown = set(table) - allowed
    missing = required - set(table)
    if unknown or missing:
        raise ScenarioError(f"{where}: unknown keys {sorted(unknown)}, missing keys {sorted(missing)}")


def _number(value, where: str, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or (positive and value <= 0):
        raise ScenarioError(f"{where}: {value!r} is not a {'positive ' if positive else ''}number")
    return float(value)


def _point(value, size: int, where: str) -> tuple[float, ...]:
    if not isinstance(value, list) or len(value) != size:
        raise ScenarioError(f"{where}: {value!r} is not a list of {size} numbers")
    return tuple(_number(part, where) for part in value)


def _check(table, where: str) -> Check:
    if not isinstance(table, dict):
        raise ScenarioError(f"{where}: check is a table")
    _keys(table, CHECK_KEYS, {"read"}, where)
    if table["read"] not in PARSERS:
        raise ScenarioError(f"{where}: read {table['read']!r} is not one of {sorted(PARSERS)}")
    expect = _strings(table.get("expect", {}), f"{where} expect")
    differs = _strings(table.get("differs", {}), f"{where} differs")
    grew = table.get("grew", [])
    if ("baseline" in table) != bool(grew):
        raise ScenarioError(f"{where}: baseline and grew go together")
    if not isinstance(grew, list) or not all(isinstance(key, str) for key in grew):
        raise ScenarioError(f"{where}: grew is a list of answer keys")
    places = {}
    for point_key, limit_key, size in PLACE_PAIRS:
        if (point_key in table) != (limit_key in table):
            raise ScenarioError(f"{where}: {point_key} and {limit_key} go together")
        if point_key in table:
            if table["read"] != WHERE:
                raise ScenarioError(f"{where}: {point_key} needs read = \"{WHERE}\"")
            places[point_key] = _point(table[point_key], size, f"{where} {point_key}")
            places[limit_key] = _number(table[limit_key], f"{where} {limit_key}", positive=True)
    return Check(
        read=table["read"],
        args=str(table.get("args", "")),
        expect=expect,
        baseline=table.get("baseline"),
        grew=tuple(grew),
        differs=differs,
        **places,
    )


def _strings(table, where: str) -> dict[str, str]:
    if not isinstance(table, dict) or not all(isinstance(v, str) for v in table.values()):
        raise ScenarioError(f"{where}: maps answer keys to strings")
    return dict(table)


def _scenario_step(table: dict, where: str, default_role: str) -> ScenarioStep:
    kind = table.get("kind")
    if kind not in KIND_KEYS:
        raise ScenarioError(f"{where}: kind {kind!r} is not one of {sorted(KIND_KEYS)}")
    required = STEP_REQUIRED | KIND_KEYS[kind] | ({"check"} if kind == CHECK else set())
    optional = KIND_OPTIONAL_KEYS.get(kind, set())
    _keys(table, STEP_KEYS | KIND_KEYS[kind] | optional, required, where)
    values = {key: table[key] for key in KIND_KEYS[kind] | optional if key in table}
    press = None
    if kind == SAY and str(values["line"]).startswith(COMMAND_PREFIX):
        raise ScenarioError(f"{where}: a game master line goes in setup, not in a say step")
    if "mode" in values and values["mode"] not in TRAVEL_MODES:
        raise ScenarioError(f"{where}: mode {values['mode']!r} is not one of {TRAVEL_MODES}")
    if "quick" in values and not isinstance(values["quick"], bool):
        raise ScenarioError(f"{where}: quick {values['quick']!r} is not true or false")
    if "button" in values and values["button"] not in BUTTONS:
        raise ScenarioError(f"{where}: button {values['button']!r} is not one of {BUTTONS}")
    if "region" in values:
        region = values["region"]
        if (not isinstance(region, list) or len(region) != REGION_PARTS
                or not all(isinstance(part, int) and part >= 0 for part in region)):
            raise ScenarioError(f"{where}: region {region!r} is not [x, y, width, height]")
        values["region"] = Box(*region)
    if "ring_m" in values:
        values["ring_m"] = _number(values["ring_m"], f"{where} ring_m", positive=True)
    if "to" in values:
        flat = ((values.get("mode") == WALK or kind == INTERACT)
                and isinstance(values["to"], list) and len(values["to"]) == FLAT_POINT)
        values["to"] = _point(values["to"], FLAT_POINT if flat else 3, f"{where} to")
    if "radius_m" in values:
        values["radius_m"] = _number(values["radius_m"], f"{where} radius_m", positive=True)
    if "timeout_s" in values:
        values["timeout_s"] = _number(values["timeout_s"], f"{where} timeout_s", positive=True)
    if kind == PRESS:
        try:
            press = parse_step({"name": table["name"], "after_s": values.get("after_s", 0.0),
                                "actions": values["actions"]}, where)
        except MoveListError as error:
            raise ScenarioError(str(error)) from error
    check = _check(table["check"], f"{where} check") if "check" in table else None
    return ScenarioStep(str(table["name"]), kind, values, check, press,
                        str(table.get("bot", default_role)))


def _roles_used(step: ScenarioStep) -> list[str]:
    texts = [str(step.values.get("line", "")), step.check.args if step.check else ""]
    return ([step.bot] + ([step.values["target"]] if "target" in step.values else [])
            + [match[1] for text in texts for match in CHARACTER.finditer(text)])


def _setup(values, bots: tuple[str, ...], where: str) -> dict[str, tuple[str, ...]]:
    setup = values.get("setup", [])
    table = setup if isinstance(setup, dict) else {bots[0]: setup}
    for role, lines in table.items():
        if role not in bots:
            raise ScenarioError(f"{where}: setup role {role!r} is not one of {list(bots)}")
        if not isinstance(lines, list) or not all(isinstance(line, str) and line for line in lines):
            raise ScenarioError(f"{where}: setup holds chat lines only")
        for match in CHARACTER.finditer(" ".join(lines)):
            if match[1] not in bots:
                raise ScenarioError(f"{where}: setup names role {match[1]!r}, not one of {list(bots)}")
    return {role: tuple(lines) for role, lines in table.items()}


def parse_scenario(values: dict, where: str) -> Scenario:
    _keys(values, SCENARIO_KEYS, {"name", "step"}, where)
    travel = values.get("travel", TELEPORT)
    if travel not in TRAVEL_MODES:
        raise ScenarioError(f"{where}: travel {travel!r} is not one of {TRAVEL_MODES}")
    bots = values.get("bots", [DEFAULT_ROLE])
    if (not isinstance(bots, list) or not bots or len(set(bots)) != len(bots)
            or not all(isinstance(role, str) and role for role in bots)):
        raise ScenarioError(f"{where}: bots is a list of different role names")
    bots = tuple(bots)
    setup = _setup(values, bots, where)
    steps = tuple(
        _scenario_step(step, f"{where} step {step.get('name')!r}", bots[0])
        for step in values["step"]
    )
    for step in steps:
        unknown = [role for role in _roles_used(step) if role not in bots]
        if unknown:
            raise ScenarioError(
                f"{where} step {step.name!r}: roles {unknown} are not one of {list(bots)}")
    names = [step.name for step in steps]
    if len(set(names)) != len(names):
        raise ScenarioError(f"{where}: step names repeat")
    reads = {}
    for step in steps:
        if step.check and step.check.baseline is not None:
            if reads.get(step.check.baseline) != step.check.read:
                raise ScenarioError(
                    f"{where} step {step.name!r}: baseline {step.check.baseline!r} is no earlier "
                    f"step with a {step.check.read!r} check"
                )
        if step.check:
            reads[step.name] = step.check.read
    if not any(step.check for step in steps):
        raise ScenarioError(f"{where}: a scenario needs one step with a check or more")
    return Scenario(str(values["name"]), travel, setup, steps, bots,
                    str(values.get("world", DEFAULT_WORLD)))



def load_scenario(path: Path) -> Scenario:
    with path.open("rb") as file:
        return parse_scenario(tomllib.load(file), str(path))


def _place(answer: Answer) -> tuple[float, float, float]:
    x, y, z = (float(answer[key]) for key in WHERE_KEYS)
    return x, y, z


def _number_of(answer: Answer, key: str) -> float:
    try:
        return float(answer.get(key, 0))
    except ValueError:
        return math.nan


def check_answer(check: Check, answer: Answer, baseline: Answer | None = None) -> str:
    """The differences between `answer` and `check` (`baseline`: the answer of the check's
    baseline step); empty when the check passes."""
    differences = [
        f"{key}: want {want}, got {answer.get(key)}"
        for key, want in check.expect.items()
        if answer.get(key) != want
    ]
    differences += [
        f"{key}: must not be {value}" for key, value in check.differs.items()
        if answer.get(key) == value
    ]
    for key in check.grew:
        before, after = _number_of(baseline or {}, key), _number_of(answer, key)
        if not after > before:
            differences.append(f"{key}: did not grow ({before:g} before, {after:g} now)")
    if check.near is not None:
        distance = math.dist(_place(answer), check.near)
        if distance > check.within_m:
            differences.append(f"{distance:.1f} m from {list(check.near)} (limit {check.within_m})")
    if check.away_from is not None:
        distance = math.dist(_place(answer)[:2], check.away_from)
        if distance <= check.beyond_m:
            differences.append(
                f"only {distance:.1f} m from {list(check.away_from)} (needs over {check.beyond_m})"
            )
    return "; ".join(differences)


def teleport_point(here: tuple[float, float], to: tuple[float, float, float]) -> tuple[float, ...]:
    """The point `TELEPORT_SHORT_M` short of `to` on the flat line from `here`, at `to`'s z."""
    distance = math.dist(here, to[:2])
    if distance <= TELEPORT_SHORT_M:
        return to
    share = (distance - TELEPORT_SHORT_M) / distance
    return (here[0] + (to[0] - here[0]) * share, here[1] + (to[1] - here[1]) * share, to[2])


def _file_name(index: int, name: str) -> str:
    return f"{index}-{NOT_FILE_NAME.sub('-', name).strip('-')}{SHOT_SUFFIX}"


def _utc_ms() -> int:
    return int(time.time() * 1000)


class _Runner:
    def __init__(self, actors: dict[str, "Actor"], travel: str, shots: Path, asker: Asker,
                 walk_map: WalkMap, sleep: Callable[[float], None], pictures: Path):
        self.actors = actors
        self.travel = travel
        self.shots = shots
        self.asker = asker
        self.walk_map = walk_map
        self.hunts = 0  # numbers each hunt's look shots
        self.sleep = sleep
        self.pictures = pictures
        self.asked: Asked | None = None
        self.answers: dict[str, Answer] = {}

    def fill(self, text: str) -> str:
        """`text` with each `{character:<role>}` replaced by that role's character name."""
        return CHARACTER.sub(lambda match: self.actors[match[1]].character, text)

    def _ask(self, role: str, read: str, args: str = "") -> Asked:
        display = self.actors[role].display
        self.asked = self.asker(display, read, self.shots / ASK_FOLDER / role, args=self.fill(args))
        return self.asked

    def _look(self, display, index: int, name: str, timeout_s: float,
              find: Callable) -> Box | None:
        path = self.shots / LOOK_FOLDER / _file_name(index, name)
        deadline = time.monotonic() + timeout_s
        while True:
            found = find(capture(display, path))
            if found or time.monotonic() >= deadline:
                return found
            time.sleep(LOOK_POLL_S)

    def _teleport(self, role: str, point: tuple[float, ...], floor_known: bool) -> str:
        """`!tp`s to `point`; empty when the body landed there, else why not. `floor_known`:
        the point's z is the ground of the place (the goal), not borrowed (a short point)."""
        say(self.actors[role].display, "!tp " + " ".join(f"{part:.1f}" for part in point))
        landed = self._ask(role, WHERE)
        if landed.answer is None:
            return f"{BAD_LANDING}: {landed.reason}"
        # A `!tp` that did not move the body (x, y), or a floor above a known point (z). A short
        # point borrows the target's z: the body came down on ground 2.7 m lower (Observed
        # 2026-12-09) and stood on a hill 5.1 m higher (Observed live 2026-12-10).
        x, y, z = _place(landed.answer)
        if (math.dist((x, y), point[:2]) > LANDING_LIMIT_M
                or (floor_known and z - point[2] > LANDING_LIMIT_M)):
            return f"{BAD_LANDING} at {' '.join(landed.lines)}"
        return ""

    def _go(self, role: str, to: tuple[float, ...], radius_m: float,
            travel: str | None = None) -> tuple[str, str]:
        """Goes to `to` by `travel` (default: the run's mode). Teleport mode `!tp`s to
        `TELEPORT_SHORT_M` short of a far place, walks the rest with the path finder, and
        `!tp`s onto the place when that walk fails (town walls blocked a short walk, Observed
        live 2026-12-10). Walk mode only walks."""
        actor = self.actors[role]
        here = actor.body.pose()
        teleport = (travel or self.travel) == TELEPORT
        if teleport and math.dist((here.x, here.y), to[:2]) > TELEPORT_SHORT_M:
            reason = self._teleport(role, teleport_point((here.x, here.y), to), False)
            if reason:
                return FAILED, reason
        walked = walk_path(actor.body, self.walk_map, to[0], to[1], radius_m)
        if walked.arrived:
            return DONE, ""
        if not teleport:
            return FAILED, walked.reason
        reason = self._teleport(role, to, True)
        return (FAILED, f"{walked.reason}, then {reason}") if reason else (DONE, "")

    def _face(self, role: str, x: float, y: float) -> tuple[str, str]:
        body = self.actors[role].body
        if not body.turn_to(heading_to(body.pose(), x, y)):
            return FAILED, NOT_TURNED
        return DONE, ""

    def act(self, index: int, step: ScenarioStep) -> tuple[str, str]:
        """Does the step's own action. Returns its result and reason."""
        values = step.values
        actor = self.actors[step.bot]
        if step.kind == SAY:
            say(actor.display, self.fill(values["line"]))
        elif step.kind == PRESS:
            play_step(actor.display, step.press)
        elif step.kind in (CLICK_TEXT, WAIT_TEXT, CLICK_PICTURE):
            if step.kind == CLICK_PICTURE:
                picture = load_picture(values["picture"], self.pictures)
                wanted = values["picture"]
                box = self._look(actor.display, index, step.name, values["timeout_s"],
                                 lambda image: find_picture(image, picture,
                                                            values.get("region")))
            else:
                wanted = values["text"]
                box = self._look(actor.display, index, step.name, values["timeout_s"],
                                 lambda image: find_text(image, wanted, values.get("region")))
            if box is None:
                return FAILED, f"{wanted!r} not on the screen in {values['timeout_s']} s"
            if step.kind != WAIT_TEXT:
                click = actor.display.quick_click if values.get("quick") else actor.display.click
                click(*box.center, button=values.get("button", LEFT_BUTTON))
        elif step.kind == CANNOT_YET_KIND:
            return CANNOT_YET, values["missing"]
        elif step.kind == FACE:
            return self._face(step.bot, values["to"][0], values["to"][1])
        elif step.kind == FACE_BOT:
            target = self.actors[values["target"]].body.pose()
            return self._face(step.bot, target.x, target.y)
        elif step.kind == WALK_TO_BOT:
            target = self.actors[values["target"]].body.pose()
            walked = actor.body.walk_to(target.x, target.y, values["radius_m"])
            if not walked.arrived:
                return FAILED, walked.reason
        elif step.kind == TRAVEL:
            return self._go(step.bot, values["to"], values["radius_m"], values.get("mode"))
        elif step.kind == WALK_TO:
            walked = actor.body.walk_to(values["to"][0], values["to"][1], values["radius_m"])
            if not walked.arrived:
                return FAILED, walked.reason
        elif step.kind == QUEST:
            return self._quest(step.bot, values["quest"])
        elif step.kind == INTERACT:
            return self._interact(step.bot, index, values["to"], values["text"],
                                  values["ring_m"])
        return DONE, ""

    def _interact(self, role: str, index: int, to: tuple[float, ...], text: str,
                  ring_m: float) -> tuple[str, str]:
        """Tries the points of a ring round `to`, nearest first: walks there, faces `to`, and
        holds the interact key when `text` shows."""
        actor = self.actors[role]
        here = actor.body.pose()
        first = math.atan2(here.y - to[1], here.x - to[0])
        for point in range(RING_POINTS):
            angle = first + point * math.tau / RING_POINTS
            x, y = to[0] + ring_m * math.cos(angle), to[1] + ring_m * math.sin(angle)
            if not walk_path(actor.body, self.walk_map, x, y, RING_REACH_M).arrived:
                continue
            result, _ = self._face(role, to[0], to[1])
            if result not in PASSING:
                continue
            self.sleep(PROMPT_SETTLE_S)
            path = self.shots / LOOK_FOLDER / _file_name(index, f"interact-{point}")
            if find_text(capture(actor.display, path), text):
                actor.display.hold(INTERACT_KEY, INTERACT_HOLD_S)
                return DONE, ""
        return FAILED, f"no {text!r} prompt round {to[0]:.1f} {to[1]:.1f}"

    def _quest(self, role: str, quest: str) -> tuple[str, str]:
        """Plays the plan lines of `quest` one at a time until it no longer runs, and gives up
        on a line with a place that `QUEST_SAME_PLAN_TRIES` plays did not change."""
        last, tries = None, 0
        for _ in range(QUEST_LIMIT_PLANS):
            planned = self._ask(role, QUESTPLAN, quest)
            if planned.answer is None:
                return NOT_READ, planned.reason
            actions = plan_actions(planned.answer)
            if not actions:
                return DONE, ""
            action = next((action for action in actions if _playable(action)), None)
            if action is None:
                return CANNOT_YET, ("no plan line the bot can play: "
                                    + "; ".join(action.text for action in actions))
            tries = tries + 1 if action == last else 1
            last = action
            if action.place is not None and tries > QUEST_SAME_PLAN_TRIES:
                return FAILED, PLAN_DID_NOT_CHANGE.format(tries=QUEST_SAME_PLAN_TRIES,
                                                          text=action.text)
            result, reason = self._play_plan(role, action)
            if result not in PASSING:
                return result, reason
        return FAILED, f"{TOO_LONG}: {QUEST_LIMIT_PLANS} plan lines"

    def _play_plan(self, role: str, action: PlanAction) -> tuple[str, str]:
        if action.word == PLAN_WAIT:
            self.sleep(QUEST_WAIT_S)
            return DONE, ""
        reach = TALK_REACH_M if action.word == PLAN_TALK else QUEST_REACH_M
        result, reason = self._go(role, action.place, reach)
        if result not in PASSING or action.word == PLAN_GO:
            return result, reason
        if action.word == PLAN_KILL:
            return self._hunt(role, action)
        result, reason = self._face(role, action.place[0], action.place[1])
        if result not in PASSING:
            return result, reason
        display = self.actors[role].display
        display.hold(INTERACT_KEY, INTERACT_HOLD_S)
        if action.word == PLAN_TALK:
            self._dialog(role)
        else:
            self.sleep(GATHER_S if action.word == PLAN_ITEM else USE_S)
        return DONE, ""

    def _hunt(self, role: str, action: PlanAction) -> tuple[str, str]:
        """Fights the mob of a kill line by its nameplate, for at most `HUNT_ROUNDS` rounds."""
        actor = self.actors[role]
        target = action.text.split()[1]
        words = target_words(target)
        self.hunts += 1
        self.sleep(PLATE_SETTLE_S)
        seen = False
        empty_looks = 0
        path = self.shots / LOOK_FOLDER / f"hunt-{role}{SHOT_SUFFIX}"
        for round_index in range(HUNT_ROUNDS):
            image = capture(actor.display, path)
            record = path.with_name(f"hunt-{role}-{self.hunts}-{round_index}{RECORD_SUFFIX}")
            image.convert("RGB").resize((image.width // RECORD_SHRINK,
                                         image.height // RECORD_SHRINK)).save(
                record, quality=RECORD_QUALITY)
            plate = pick_nameplate(find_nameplates(image), words)
            facing = actor.body.facing(actor.body.pose())
            if plate is None:
                if empty_looks == LOOK_WAYS:
                    if seen:
                        return DONE, ""
                    return FAILED, NO_MOB_SEEN.format(target=target, x=action.place[0],
                                                      y=action.place[1])
                empty_looks += 1
                actor.body.turn_to(facing + math.tau / LOOK_WAYS)
                self.sleep(PLATE_SETTLE_S)
                continue
            seen = True
            empty_looks = 0
            actor.body.turn_to(facing + heading_offset(plate.bar.center[0]))
            actor.display.hold(FORWARD_KEY, HUNT_STEP_S)
            self._swing(role, SWINGS_PER_ROUND)
        return DONE, ""

    def _swing(self, role: str, swings: int) -> None:
        display = self.actors[role].display
        for _ in range(swings):
            display.press(LIGHT_ATTACK)
            try:
                self.sleep(SWING_HOLD_S)
            finally:
                display.release(LIGHT_ATTACK)
            self.sleep(SWING_GAP_S)

    def _dialog(self, role: str) -> None:
        """Clicks the first of `DIALOG_TEXTS` that shows, up to `DIALOG_CLICKS` times; closes a
        dialog that is still open after that."""
        display = self.actors[role].display
        path = self.shots / LOOK_FOLDER / f"dialog-{role}{SHOT_SUFFIX}"
        for _ in range(DIALOG_CLICKS):
            self.sleep(DIALOG_SETTLE_S)
            image = capture(display, path)
            box = next(
                (found for text in DIALOG_TEXTS if (found := find_text(image, text)) is not None),
                None,
            )
            if box is None:
                return
            display.click(*box.center)
        display.tap(CLOSE_KEY)

    def close_open_screens(self, role: str) -> None:
        """Presses Escape while the game menu or a screen with the Back hint shows, at most
        `SCREENS_TO_CLOSE` times."""
        display = self.actors[role].display
        gear = load_picture(GAME_MENU_PICTURE, self.pictures)
        path = self.shots / LOOK_FOLDER / f"screens-{role}{SHOT_SUFFIX}"
        for _ in range(SCREENS_TO_CLOSE):
            image = capture(display, path)
            if not (find_picture(image, gear, GAME_MENU_REGION)
                    or find_text(image, BACK_HINT_TEXT, BACK_HINT_REGION)):
                return
            display.tap(CLOSE_KEY)
            self.sleep(MENU_CLOSE_S)

    def check(self, role: str, name: str, check: Check) -> tuple[str, str]:
        asked = self._ask(role, check.read, check.args)
        if asked.answer is None:
            return NOT_READ, asked.reason
        self.answers[name] = asked.answer
        baseline = self.answers.get(check.baseline) if check.baseline else None
        differences = check_answer(check, asked.answer, baseline)
        return (FAILED, differences) if differences else (SERVER_ONLY, "")


def role_bots(first_bot: str, pairs: list[str], roles: tuple[str, ...]) -> dict[str, str]:
    """The bot of each role: the first role is `first_bot`, the others come as `role=bot`."""
    bots = {roles[0]: first_bot}
    for pair in pairs:
        role, mark, bot = pair.partition(ROLE_PAIR)
        if not mark or not role or not bot:
            raise ScenarioError(f"{pair!r}: give a role as role=bot")
        if role not in roles or role in bots:
            raise ScenarioError(f"{pair!r}: role {role!r} is not a free role of {list(roles)}")
        bots[role] = bot
    missing = [role for role in roles if role not in bots]
    if missing:
        raise ScenarioError(f"no bot for the roles {missing}: add --with role=bot")
    if len(set(bots.values())) != len(bots):
        raise ScenarioError("one bot plays two roles")
    return bots


def save_character(folder: Path, name: str) -> Path:
    """Keeps the character name of the bot whose folder is `folder` (made-up bot names only)."""
    if not name or any(part.isspace() for part in name):
        raise ScenarioError(f"{name!r}: a character name is one word")
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / CHARACTER_FILE
    path.write_text(json.dumps({CHARACTER_KEY: name}) + "\n")
    return path


def load_character(folder: Path) -> str | None:
    path = folder / CHARACTER_FILE
    return json.loads(path.read_text())[CHARACTER_KEY] if path.exists() else None


def _playable(action: PlanAction) -> bool:
    """A wait, or a played plan word with a place to go to."""
    return action.word == PLAN_WAIT or (action.word in PLAYED_PLAN_WORDS
                                        and action.place is not None)


def _characters_needed(scenario: Scenario) -> set[str]:
    texts = [line for lines in scenario.setup.values() for line in lines]
    for step in scenario.steps:
        texts.append(step.values.get("line", ""))
        if step.check:
            texts.append(step.check.args)
    return {match[1] for text in texts for match in CHARACTER.finditer(text)}


def run(
    actors: dict[str, Actor],
    scenario: Scenario,
    travel: str,
    run_file: Path,
    shots: Path,
    asker: Asker = chat.ask,
    walk_map: WalkMap | None = None,
    sleep: Callable[[float], None] = time.sleep,
    pictures: Path = PICTURES_FOLDER,
) -> list[StepRecord]:
    """Says each role's setup lines, then runs the steps in order and appends one JSON line per
    step to `run_file`. The run stops after the first step that is not `server only` or `done`.
    `actors` maps each role of the scenario to its bot; `walk_map` is the walk mode's map."""
    missing = [role for role in scenario.bots if role not in actors]
    if missing:
        raise ScenarioError(f"no bot for the roles {missing}")
    unnamed = sorted(role for role in _characters_needed(scenario) if not actors[role].character)
    if unnamed:
        raise ScenarioError(f"no character name for the roles {unnamed}: run "
                            f"`python3 -m hcbot character <bot> <name>` once per bot")
    runner = _Runner(actors, travel, shots, asker, walk_map or WalkMap(), sleep, pictures)
    for role in scenario.bots:
        runner.close_open_screens(role)
    for role, lines in scenario.setup.items():
        for line in lines:
            say(actors[role].display, runner.fill(line))
    records = []
    for index, step in enumerate(scenario.steps, start=1):
        start = _utc_ms()
        runner.asked = None
        try:
            result, reason = runner.act(index, step)
            if result in PASSING and step.check:
                result, reason = runner.check(step.bot, step.name, step.check)
        except NoPlace as error:
            result, reason = FAILED, f"{NO_PLACE}: {error}"
        except (ChatError, ScreenError) as error:
            result, reason = NOT_READ, str(error)
        except DisplayError as error:
            result, reason = FAILED, str(error)
        shot = shots / _file_name(index, step.name)
        try:
            capture(actors[step.bot].display, shot)
        except DisplayError as error:
            reason = "; ".join(part for part in (reason, f"no screenshot: {error}") if part)
        asked = runner.asked
        record = StepRecord(
            name=step.name,
            bot=step.bot,
            kind=step.kind,
            start_utc_ms=start,
            end_utc_ms=_utc_ms(),
            result=result,
            reason=reason,
            asked_line=asked.line if asked else "",
            answer_lines=asked.lines if asked else [],
            answer=asked.answer if asked else None,
            screenshot=str(shot),
        )
        with run_file.open("a") as file:
            file.write(json.dumps(asdict(record)) + "\n")
        records.append(record)
        if result not in PASSING:
            break
    return records
