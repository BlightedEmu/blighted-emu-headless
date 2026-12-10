# SPDX-License-Identifier: AGPL-3.0-or-later
"""Walk mode: a path finder on a learned map of blocked ground.

The bot has no map of the ground: it does not read the client's level data, and the server's
walk map is server code. So the ground plane is a grid of `GRID_M` cells, all open at first. A
walk that gets stuck (hcbot.body: no progress after a jump and a side step) marks the cells in
front of the body as blocked, and the path is planned again with A*. The blocked cells are kept
in a file per world, so later walks know them. Water and cliff edges are learned the same way.
"""

from __future__ import annotations

import heapq
import json
import math
from pathlib import Path
from typing import Protocol

from .body import ARRIVED, NO_PLACE, STUCK, TOO_SLOW, NoPlace, Pose, Walked

GRID_M = 2.0
# A stuck body blocks the cell one cell ahead of it and the two cells beside that one.
BLOCK_SIDE_CELLS = 1
# The search covers the box round the start and the goal, this far out.
SEARCH_MARGIN_M = 100.0
# A straight leg is checked for blocked cells at points this far apart.
LINE_CHECK_STEP_M = GRID_M / 4
WAYPOINT_RADIUS_M = 1.5
REPLANS = 40
NO_PATH = "no path"
# A leg that ends with one of these learns the ground ahead as blocked. A body that slides along
# a wall ends "too slow", not "stuck" (Observed live 2026-12-10).
BLOCKED_REASONS = (STUCK, TOO_SLOW)
STRAIGHT_COST = 1.0
DIAGONAL_COST = math.sqrt(2)
NEIGHBOURS = [(dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy]

Cell = tuple[int, int]
Point = tuple[float, float]


class Walker(Protocol):
    def pose(self) -> Pose: ...

    def walk_to(self, x: float, y: float, radius_m: float) -> Walked: ...


class WalkMap:
    """The blocked cells of one world; `path` is the file it is saved in (None: not saved)."""

    def __init__(self, path: Path | None = None, blocked: set[Cell] | None = None):
        self.path = path
        self.blocked: set[Cell] = blocked or set()

    @classmethod
    def load(cls, path: Path) -> "WalkMap":
        if not path.exists():
            return cls(path)
        cells = json.loads(path.read_text())["blocked"]
        return cls(path, {(int(i), int(j)) for i, j in cells})

    def save(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"grid_m": GRID_M, "blocked": sorted(self.blocked)}) + "\n")

    @staticmethod
    def cell(x: float, y: float) -> Cell:
        return math.floor(x / GRID_M), math.floor(y / GRID_M)

    @staticmethod
    def center(cell: Cell) -> Point:
        return (cell[0] + 0.5) * GRID_M, (cell[1] + 0.5) * GRID_M

    def block(self, x: float, y: float) -> None:
        self.blocked.add(self.cell(x, y))

    def block_ahead(self, pose: Pose, heading: float) -> None:
        """Blocks the cell one cell ahead of `pose` along `heading`, and the cells beside it."""
        ahead_x = pose.x + GRID_M * math.cos(heading)
        ahead_y = pose.y + GRID_M * math.sin(heading)
        side_x, side_y = -math.sin(heading), math.cos(heading)
        own = self.cell(pose.x, pose.y)
        for side in range(-BLOCK_SIDE_CELLS, BLOCK_SIDE_CELLS + 1):
            cell = self.cell(ahead_x + side * GRID_M * side_x, ahead_y + side * GRID_M * side_y)
            if cell != own:
                self.blocked.add(cell)

    def line_is_open(self, start: Point, end: Point) -> bool:
        steps = max(1, math.ceil(math.dist(start, end) / LINE_CHECK_STEP_M))
        own = self.cell(*start)
        for index in range(steps + 1):
            share = index / steps
            cell = self.cell(start[0] + (end[0] - start[0]) * share,
                             start[1] + (end[1] - start[1]) * share)
            if cell != own and cell in self.blocked:
                return False
        return True


def _straighten(walk_map: WalkMap, points: list[Point]) -> list[Point]:
    """Drops each point that the leg before it can skip with an open straight line."""
    legs = [points[0]]
    index = 0
    while index < len(points) - 1:
        reach = len(points) - 1
        while reach > index + 1 and not walk_map.line_is_open(points[index], points[reach]):
            reach -= 1
        legs.append(points[reach])
        index = reach
    return legs


def find_path(walk_map: WalkMap, start: Point, goal: Point,
              margin_m: float = SEARCH_MARGIN_M) -> list[Point] | None:
    """The legs from `start` to `goal` round the blocked cells (A*, eight ways, no cut corners),
    or None when the box round both points holds no path."""
    first, last = walk_map.cell(*start), walk_map.cell(*goal)
    margin = math.ceil(margin_m / GRID_M)
    low_x, high_x = min(first[0], last[0]) - margin, max(first[0], last[0]) + margin
    low_y, high_y = min(first[1], last[1]) - margin, max(first[1], last[1]) + margin

    def open_cell(cell: Cell) -> bool:
        inside = low_x <= cell[0] <= high_x and low_y <= cell[1] <= high_y
        return inside and (cell == first or cell == last or cell not in walk_map.blocked)

    def guess(cell: Cell) -> float:
        return math.dist(cell, last)

    came_from: dict[Cell, Cell] = {}
    cost = {first: 0.0}
    queue = [(guess(first), first)]
    while queue:
        _, cell = heapq.heappop(queue)
        if cell == last:
            break
        for dx, dy in NEIGHBOURS:
            near = (cell[0] + dx, cell[1] + dy)
            if not open_cell(near):
                continue
            if dx and dy and not (open_cell((cell[0] + dx, cell[1])) and
                                  open_cell((cell[0], cell[1] + dy))):
                continue
            new_cost = cost[cell] + (DIAGONAL_COST if dx and dy else STRAIGHT_COST)
            if new_cost < cost.get(near, math.inf):
                cost[near] = new_cost
                came_from[near] = cell
                heapq.heappush(queue, (new_cost + guess(near), near))
    if last not in cost:
        return None
    cells = [last]
    while cells[-1] != first:
        cells.append(came_from[cells[-1]])
    cells.reverse()
    points = [start] + [walk_map.center(cell) for cell in cells[1:-1]] + [goal]
    return _straighten(walk_map, points)


def walk_path(walker: Walker, walk_map: WalkMap, x: float, y: float, radius_m: float) -> Walked:
    """Walks to within `radius_m` of (x, y) along found paths; a stuck or too slow leg blocks
    the ground in front of the body and the path is found again, at most `REPLANS` times."""
    try:
        for _ in range(REPLANS):
            pose = walker.pose()
            if math.dist((pose.x, pose.y), (x, y)) <= radius_m:
                return Walked(True, ARRIVED, pose)
            path = find_path(walk_map, (pose.x, pose.y), (x, y))
            if path is None:
                return Walked(False, NO_PATH, pose)
            for index, (leg_x, leg_y) in enumerate(path[1:], start=1):
                last_leg = index == len(path) - 1
                start = walker.pose()
                walked = walker.walk_to(leg_x, leg_y, radius_m if last_leg else WAYPOINT_RADIUS_M)
                if walked.arrived:
                    if last_leg:
                        return walked
                    continue
                if walked.reason not in BLOCKED_REASONS:
                    return walked
                stuck_at = walked.pose or start
                walk_map.block_ahead(stuck_at, math.atan2(leg_y - stuck_at.y, leg_x - stuck_at.x))
                walk_map.save()
                break
        return Walked(False, NO_PATH, walker.pose())
    except NoPlace:
        return Walked(False, NO_PLACE, None)
