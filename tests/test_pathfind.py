# SPDX-License-Identifier: AGPL-3.0-or-later
import math
import tempfile
import unittest
from pathlib import Path

from hcbot.body import ARRIVED, NO_PLACE, STUCK, TOO_SLOW, NoPlace, Pose, Walked
from hcbot.pathfind import NO_PATH, WalkMap, find_path, walk_path

WALL_X = 10.0


class WallWorld:
    """A body on flat ground with a wall at x = 10 from y = -20 to y = 20; walks are straight
    lines that stop at the wall."""

    def __init__(self, places=True, wall_reason=STUCK):
        self.x, self.y = 0.0, 0.0
        self.places = places
        self.wall_reason = wall_reason
        self.walks = []

    def pose(self):
        if not self.places:
            raise NoPlace("no OWN line")
        return Pose(1, self.x, self.y, 0.0, 0.0, 0.0)

    def walk_to(self, x, y, radius_m):
        self.walks.append((x, y))
        crosses = (self.x - WALL_X) * (x - WALL_X) < 0
        if crosses:
            share = (WALL_X - 0.5 - self.x) / (x - self.x) if x > self.x else 0.0
            wall_y = self.y + (y - self.y) * share
            if abs(wall_y) < 20.0:
                self.x, self.y = WALL_X - 0.5, wall_y
                return Walked(False, self.wall_reason, self.pose())
        self.x, self.y = x, y
        return Walked(True, ARRIVED, self.pose())


class FindPathTest(unittest.TestCase):
    def test_open_ground_is_one_straight_leg(self):
        path = find_path(WalkMap(), (0.0, 0.0), (20.0, 0.0))
        self.assertEqual(len(path), 2)
        self.assertEqual(path[-1], (20.0, 0.0))

    def test_the_path_goes_round_blocked_cells(self):
        walk_map = WalkMap()
        for y in range(-20, 21, 2):
            walk_map.block(WALL_X, float(y))
        path = find_path(walk_map, (0.0, 0.0), (20.0, 0.0))
        self.assertIsNotNone(path)
        self.assertTrue(any(abs(y) > 20.0 for _, y in path))
        for (x1, y1), (x2, y2) in zip(path, path[1:]):
            steps = int(math.dist((x1, y1), (x2, y2)) / 0.5) + 1
            for index in range(steps + 1):
                share = index / steps
                cell = walk_map.cell(x1 + (x2 - x1) * share, y1 + (y2 - y1) * share)
                self.assertNotIn(cell, walk_map.blocked)

    def test_a_walled_in_goal_has_no_path(self):
        walk_map = WalkMap()
        for dx in range(-3, 4):
            for dy in range(-3, 4):
                if max(abs(dx), abs(dy)) == 3:
                    walk_map.block(20.0 + 2 * dx, 2.0 * dy)
        self.assertIsNone(find_path(walk_map, (0.0, 0.0), (20.0, 0.0), margin_m=20.0))

    def test_the_map_is_saved_and_loaded(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "world.json"
            walk_map = WalkMap(path)
            walk_map.block(10.0, 4.0)
            walk_map.save()
            self.assertEqual(WalkMap.load(path).blocked, walk_map.blocked)
            self.assertEqual(WalkMap.load(Path(folder) / "none.json").blocked, set())


class WalkPathTest(unittest.TestCase):
    def test_a_stuck_walk_learns_the_wall_and_goes_round(self):
        world = WallWorld()
        walk_map = WalkMap()
        walked = walk_path(world, walk_map, 20.0, 0.0, 1.5)
        self.assertTrue(walked.arrived, walked)
        self.assertLess(math.hypot(world.x - 20.0, world.y), 1.5)
        self.assertTrue(walk_map.blocked)

    def test_a_too_slow_walk_also_learns_the_wall(self):
        # Observed live 2026-12-10: a body that slid along a tower wall ended "too slow".
        world = WallWorld(wall_reason=TOO_SLOW)
        walked = walk_path(world, WalkMap(), 20.0, 0.0, 1.5)
        self.assertTrue(walked.arrived, walked)

    def test_no_place_stops_the_walk(self):
        walked = walk_path(WallWorld(places=False), WalkMap(), 20.0, 0.0, 1.5)
        self.assertFalse(walked.arrived)
        self.assertEqual(walked.reason, NO_PLACE)

    def test_no_path_after_the_replans(self):
        world = WallWorld()
        world.walk_to = lambda x, y, radius_m: Walked(False, STUCK, world.pose())
        walked = walk_path(world, WalkMap(), 20.0, 0.0, 1.5)
        self.assertFalse(walked.arrived)
        self.assertEqual(walked.reason, NO_PATH)


if __name__ == "__main__":
    unittest.main()
