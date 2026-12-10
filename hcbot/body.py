# SPDX-License-Identifier: AGPL-3.0-or-later
"""The bot's body: its place and facing from the trace, and turning and walking by inputs only.

Place and facing come from the trace's OWN lines (delaytrace, about one line per 33 ms):

    <pid> <hh:mm:ss.mmm> OWN utc_ms=<n> ... pos=<x>,<y>,<z> yaw=<rad> cam=... cam_yaw=<rad> ...

A relative mouse move turns the camera (`cam_yaw`), and W walks the body along the camera; the
bot never writes client memory. Observed 2026-12-09 (notes/findings/2026-12-09-screen-reading.md):
W walks at heading cam_yaw + pi/2, and a right move of about 1160 px turns cam_yaw by -1 rad.
`calibrate` measures both on the bot.
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Protocol

OWN = "OWN"
KIND_WORD = 2
FORWARD_KEY = "w"
JUMP_KEY = "space"
SIDE_STEP_KEY = "d"
SIDE_STEP_S = 0.5
POSE_TIMEOUT_S = 2.0
POSE_POLL_S = 0.05
# A first place must be newer than this before the request, so a stopped trace is never used.
POSE_FRESH_MS = 500
TRACE_TAIL_BYTES = 65536
TURN_TOLERANCE_RAD = 0.05
TURN_TRIES = 5
TURN_SETTLE_S = 0.2
REAIM_RAD = 0.2
REAIM_EVERY_S = 0.5
WALK_POLL_S = 0.1
STUCK_PROGRESS_M = 0.5
STUCK_WINDOW_S = 2.0
# A walk may take this long per metre of the straight line, and never less than the minimum.
WALK_LIMIT_S_PER_M = 1.0
WALK_LIMIT_MIN_S = 10.0
CALIBRATE_PIXELS = 400
CALIBRATE_MIN_TURN_RAD = 0.2
CALIBRATE_WALK_S = 1.0
CALIBRATE_MIN_WALK_M = 1.0
# A wall or a tree can block the first walk (Observed 2026-12-09): it tries each quarter turn.
CALIBRATE_WALK_WAYS = 4
QUARTER_TURN_RAD = math.pi / 2
CALIBRATE_SETTLE_S = 0.5
CALIBRATION_FILE = "calibration.json"
ARRIVED = ""
STUCK = "stuck"
NO_PLACE = "no place"
TOO_SLOW = "too slow"


class NoPlace(Exception):
    """No new place came from the trace in time."""


class CannotYet(Exception):
    """A part the bot needs does not work yet; the message names it."""


@dataclass(frozen=True)
class Pose:
    utc_ms: int
    x: float
    y: float
    z: float
    yaw: float
    cam_yaw: float


@dataclass(frozen=True)
class Calibration:
    pixels_per_radian: float
    forward_offset: float


@dataclass(frozen=True)
class Walked:
    arrived: bool
    reason: str
    pose: Pose | None


class PoseSource(Protocol):
    def pose_after(self, utc_ms: int, timeout_s: float) -> Pose: ...


class Inputs(Protocol):
    def press(self, name: str): ...

    def release(self, name: str): ...

    def tap(self, key: str) -> None: ...

    def move_mouse_relative(self, dx: int, dy: int) -> None: ...


def parse_own_line(text: str) -> Pose | None:
    words = text.split()
    if len(words) <= KIND_WORD or words[KIND_WORD] != OWN:
        return None
    values = dict(word.split("=", 1) for word in words[KIND_WORD + 1:] if "=" in word)
    try:
        x, y, z = (float(part) for part in values["pos"].split(","))
        return Pose(int(values["utc_ms"]), x, y, z, float(values["yaw"]), float(values["cam_yaw"]))
    except (KeyError, ValueError):
        return None


def heading_error(current: float, target: float) -> float:
    """The turn from `current` to `target`, in (-pi, pi]."""
    turn = math.remainder(target - current, math.tau)
    return math.pi if turn == -math.pi else turn


def heading_to(pose: Pose, x: float, y: float) -> float:
    return math.atan2(y - pose.y, x - pose.x)


def flat_distance(pose: Pose, x: float, y: float) -> float:
    return math.hypot(x - pose.x, y - pose.y)


class TraceLogPoses:
    """Places from the end of a growing trace log."""

    def __init__(self, path: Path):
        self.path = path
        self.offset: int | None = None
        self.rest = ""
        self.newest: Pose | None = None

    def _read_new(self) -> None:
        if not self.path.exists():
            return  # the trace writes its log some seconds after the start (Observed)
        with self.path.open("r", errors="replace") as log:
            if self.offset is None:
                log.seek(0, 2)
                self.offset = max(0, log.tell() - TRACE_TAIL_BYTES)
            log.seek(self.offset)
            text = self.rest + log.read()
            self.offset = log.tell()
        lines = text.split("\n")
        self.rest = lines.pop()
        for line in lines:
            pose = parse_own_line(line)
            if pose is not None:
                self.newest = pose

    def pose_after(self, utc_ms: int, timeout_s: float) -> Pose:
        deadline = time.monotonic() + timeout_s
        while True:
            self._read_new()
            if self.newest is not None and self.newest.utc_ms > utc_ms:
                return self.newest
            if time.monotonic() >= deadline:
                raise NoPlace(f"no OWN line after utc_ms {utc_ms} in {self.path}")
            time.sleep(POSE_POLL_S)


def save_calibration(folder: Path, calibration: Calibration) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / CALIBRATION_FILE
    path.write_text(json.dumps(asdict(calibration), indent=2) + "\n")
    return path


def load_calibration(folder: Path) -> Calibration:
    path = folder / CALIBRATION_FILE
    if not path.exists():
        raise CannotYet(f"no calibration at {path}: run `python3 -m hcbot calibrate <bot>` first")
    return Calibration(**json.loads(path.read_text()))


def _fresh_pose(poses: PoseSource, wall_ms: Callable[[], int]) -> Pose:
    return poses.pose_after(wall_ms() - POSE_FRESH_MS, POSE_TIMEOUT_S)


def calibrate(
    inputs: Inputs,
    poses: PoseSource,
    sleep: Callable[[float], None] = time.sleep,
    wall_ms: Callable[[], int] = lambda: int(time.time() * 1000),
) -> Calibration:
    """Measures the mouse turn and the walk heading on the live body; puts the camera back.
    When a walk does not move the body, it turns a quarter and walks again."""
    before = _fresh_pose(poses, wall_ms)
    inputs.move_mouse_relative(CALIBRATE_PIXELS, 0)
    sleep(CALIBRATE_SETTLE_S)
    turned = _fresh_pose(poses, wall_ms)
    turn = heading_error(before.cam_yaw, turned.cam_yaw)
    if abs(turn) < CALIBRATE_MIN_TURN_RAD:
        raise CannotYet(f"turning: a relative mouse move of {CALIBRATE_PIXELS} px turned the "
                        f"camera by {turn:.3f} rad")
    pixels_per_radian = CALIBRATE_PIXELS / turn
    quarter_pixels = round(QUARTER_TURN_RAD * pixels_per_radian)
    inputs.move_mouse_relative(-CALIBRATE_PIXELS, 0)
    quarter_turns = 0
    walked_m = []
    try:
        for way in range(CALIBRATE_WALK_WAYS):
            if way:
                inputs.move_mouse_relative(quarter_pixels, 0)
                quarter_turns += 1
            sleep(CALIBRATE_SETTLE_S)
            start = _fresh_pose(poses, wall_ms)
            inputs.press(FORWARD_KEY)
            try:
                sleep(CALIBRATE_WALK_S)
            finally:
                inputs.release(FORWARD_KEY)
            sleep(CALIBRATE_SETTLE_S)
            end = _fresh_pose(poses, wall_ms)
            walked_m.append(flat_distance(start, end.x, end.y))
            if walked_m[-1] >= CALIBRATE_MIN_WALK_M:
                return Calibration(
                    pixels_per_radian=pixels_per_radian,
                    forward_offset=heading_error(start.cam_yaw, heading_to(start, end.x, end.y)),
                )
    finally:
        if quarter_turns:
            inputs.move_mouse_relative(-quarter_pixels * quarter_turns, 0)
    walks = ", ".join(f"{metres:.2f}" for metres in walked_m)
    raise CannotYet(f"walking: W moved the body {walks} m in {CALIBRATE_WALK_WAYS} ways")


class Body:
    def __init__(
        self,
        inputs: Inputs,
        poses: PoseSource,
        calibration: Calibration,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], float] = time.monotonic,
        wall_ms: Callable[[], int] = lambda: int(time.time() * 1000),
    ):
        self.inputs = inputs
        self.poses = poses
        self.calibration = calibration
        self.sleep = sleep
        self.now = now
        self.wall_ms = wall_ms
        self.last: Pose | None = None

    def pose(self) -> Pose:
        """A place newer than the last one used and never older than the fresh limit, so a
        stopped trace gives `NoPlace`, never an old place."""
        after = self.wall_ms() - POSE_FRESH_MS
        if self.last is not None:
            after = max(after, self.last.utc_ms)
        self.last = self.poses.pose_after(after, POSE_TIMEOUT_S)
        return self.last

    def facing(self, pose: Pose) -> float:
        """The heading that W walks at."""
        return pose.cam_yaw + self.calibration.forward_offset

    def _aim(self, pose: Pose, heading: float) -> float:
        error = heading_error(self.facing(pose), heading)
        self.inputs.move_mouse_relative(round(error * self.calibration.pixels_per_radian), 0)
        return error

    def turn_to(self, heading: float) -> bool:
        """Turns the camera until W walks at `heading`."""
        for _ in range(TURN_TRIES):
            pose = self.pose()
            if abs(heading_error(self.facing(pose), heading)) < TURN_TOLERANCE_RAD:
                return True
            self._aim(pose, heading)
            self.sleep(TURN_SETTLE_S)
        return abs(heading_error(self.facing(self.pose()), heading)) < TURN_TOLERANCE_RAD

    def walk_to(self, x: float, y: float, radius_m: float) -> Walked:
        """Walks to within `radius_m` of (x, y), on the ground plane. Stuck (no `STUCK_PROGRESS_M`
        closer in `STUCK_WINDOW_S`): one jump, then one side step, then it gives up."""
        walking = False
        try:
            pose = self.pose()
            if flat_distance(pose, x, y) <= radius_m:
                return Walked(True, ARRIVED, pose)
            limit = self.now() + max(WALK_LIMIT_MIN_S,
                                     WALK_LIMIT_S_PER_M * flat_distance(pose, x, y))
            self.turn_to(heading_to(pose, x, y))
            self.inputs.press(FORWARD_KEY)
            walking = True
            best = flat_distance(pose, x, y)
            progress_at = aimed_at = self.now()
            unsticks = 0
            while True:
                self.sleep(WALK_POLL_S)
                pose = self.pose()
                distance = flat_distance(pose, x, y)
                if distance <= radius_m:
                    return Walked(True, ARRIVED, pose)
                if self.now() >= limit:
                    return Walked(False, TOO_SLOW, pose)
                if self.now() - aimed_at >= REAIM_EVERY_S:
                    if abs(heading_error(self.facing(pose), heading_to(pose, x, y))) > REAIM_RAD:
                        self._aim(pose, heading_to(pose, x, y))
                    aimed_at = self.now()
                if best - distance >= STUCK_PROGRESS_M:
                    best, progress_at = distance, self.now()
                elif self.now() - progress_at >= STUCK_WINDOW_S:
                    if unsticks == 0:
                        self.inputs.tap(JUMP_KEY)
                    elif unsticks == 1:
                        self.inputs.press(SIDE_STEP_KEY)
                        try:
                            self.sleep(SIDE_STEP_S)
                        finally:
                            self.inputs.release(SIDE_STEP_KEY)
                    else:
                        return Walked(False, STUCK, pose)
                    unsticks += 1
                    progress_at = self.now()
        except NoPlace:
            return Walked(False, NO_PLACE, self.last)
        finally:
            if walking:
                self.inputs.release(FORWARD_KEY)
