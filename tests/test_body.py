# SPDX-License-Identifier: AGPL-3.0-or-later
import math
import tempfile
import unittest
from pathlib import Path

from hcbot.body import (
    Body,
    Calibration,
    CannotYet,
    POSE_FRESH_MS,
    NoPlace,
    Pose,
    TraceLogPoses,
    calibrate,
    heading_error,
    load_calibration,
    parse_own_line,
    save_calibration,
)

# Observed 2026-12-09: W moves the body at camera yaw + pi/2, and a right mouse move of about
# 1160 px turns the camera yaw by -1 rad (notes/findings/2026-12-09-screen-reading.md).
FORWARD_OFFSET = math.pi / 2
PIXELS_PER_RADIAN = -1160.0
SPEED_M_S = 5.0
CALIBRATION = Calibration(pixels_per_radian=PIXELS_PER_RADIAN, forward_offset=FORWARD_OFFSET)
OWN_LINE = (
    "1263057 12:22:49.138 OWN utc_ms=1796818969137 client=0x2109a956000 counter=1 "
    "pos=478.492,849.692,89.376 yaw=1.5552 cam=0.000,0.000,0.000 cam_yaw=0.2500 cam_pitch=0.0000"
)


class FakeWorld:
    """A body on flat ground: the mouse turns the camera, W walks it along the camera."""

    def __init__(self, x=0.0, y=0.0, cam_yaw=0.0, moves=True, places=True, blocked=None):
        self.x, self.y, self.cam_yaw = x, y, cam_yaw
        self.moves, self.places = moves, places
        # blocked(heading) -> True: a wall in that way (the walk does not move the body).
        self.blocked = blocked or (lambda heading: False)
        self.seconds = 0.0
        self.held = set()
        self.inputs = []

    # display
    def press(self, name):
        self.held.add(name)
        self.inputs.append(("press", name))

    def release(self, name):
        self.held.discard(name)
        self.inputs.append(("release", name))

    def tap(self, key):
        self.inputs.append(("tap", key))

    def move_mouse_relative(self, dx, dy):
        self.cam_yaw = math.remainder(self.cam_yaw + dx / PIXELS_PER_RADIAN, math.tau)
        self.inputs.append(("mouse", dx))

    # time
    def sleep(self, seconds):
        self.seconds += seconds
        heading = self.cam_yaw + FORWARD_OFFSET
        if "w" in self.held and self.moves and not self.blocked(heading):
            self.x += SPEED_M_S * seconds * math.cos(heading)
            self.y += SPEED_M_S * seconds * math.sin(heading)

    def now(self):
        return self.seconds

    def wall_ms(self):
        return int(self.seconds * 1000)

    # poses
    def pose_after(self, utc_ms, timeout_s):
        if not self.places:
            raise NoPlace("no OWN line")
        self.seconds += 0.001
        return Pose(int(self.seconds * 1000), self.x, self.y, 0.0, self.cam_yaw, self.cam_yaw)


def body(world, calibration=CALIBRATION):
    return Body(world, world, calibration, sleep=world.sleep, now=world.now,
                wall_ms=world.wall_ms)


class PoseTest(unittest.TestCase):
    def test_parse_own_line(self):
        self.assertEqual(
            parse_own_line(OWN_LINE),
            Pose(1796818969137, 478.492, 849.692, 89.376, 1.5552, 0.25),
        )
        self.assertIsNone(parse_own_line("1263057 PULL utc_ms=1 offset=0,0,0"))

    def test_heading_error_wraps_at_pi(self):
        self.assertAlmostEqual(heading_error(3.1, -3.1), 2 * math.pi - 6.2, places=6)
        self.assertAlmostEqual(heading_error(-3.1, 3.1), 6.2 - 2 * math.pi, places=6)

    def test_trace_log_gives_the_newest_newer_pose(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trace.log"
            older = OWN_LINE.replace("utc_ms=1796818969137", "utc_ms=100")
            newer = OWN_LINE.replace("utc_ms=1796818969137", "utc_ms=200")
            path.write_text(f"waiting\n{older}\n{newer}\n")
            poses = TraceLogPoses(path)
            self.assertEqual(poses.pose_after(150, 0.2).utc_ms, 200)
            with self.assertRaises(NoPlace):
                poses.pose_after(200, 0.2)

    def test_a_trace_log_not_made_yet_has_no_place_then_its_lines(self):
        # Observed live 2026-12-10: the trace log appears some seconds after the start.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trace.log"
            poses = TraceLogPoses(path)
            with self.assertRaises(NoPlace):
                poses.pose_after(0, 0.0)
            path.write_text(f"waiting\n{OWN_LINE}\n")
            self.assertEqual(poses.pose_after(0, 0.2).utc_ms, 1796818969137)

    def test_calibration_is_saved_and_loaded(self):
        with tempfile.TemporaryDirectory() as folder:
            save_calibration(Path(folder), CALIBRATION)
            self.assertEqual(load_calibration(Path(folder)), CALIBRATION)
            with self.assertRaises(CannotYet):
                load_calibration(Path(folder) / "none")


class BodyTest(unittest.TestCase):
    def test_a_later_pose_is_never_older_than_the_fresh_limit(self):
        world = FakeWorld()
        asked_after = []
        pose_after = world.pose_after

        def recording(utc_ms, timeout_s):
            asked_after.append(utc_ms)
            return pose_after(utc_ms, timeout_s)

        world.pose_after = recording
        walker = body(world)
        walker.pose()
        world.seconds += 30.0
        fresh_limit = world.wall_ms() - POSE_FRESH_MS
        walker.pose()
        self.assertGreaterEqual(asked_after[-1], fresh_limit)

    def test_turn_to_reaches_the_heading(self):
        world = FakeWorld()
        self.assertTrue(body(world).turn_to(0.5))
        self.assertLess(abs(heading_error(world.cam_yaw + FORWARD_OFFSET, 0.5)), 0.05)

    def test_walk_to_arrives_inside_the_radius(self):
        world = FakeWorld()
        walked = body(world).walk_to(10.0, 0.0, 1.0)
        self.assertTrue(walked.arrived)
        self.assertLess(math.hypot(world.x - 10.0, world.y), 1.0)
        self.assertNotIn("w", world.held)

    def test_walk_to_reports_stuck_after_jump_and_side_step(self):
        world = FakeWorld(moves=False)
        walked = body(world).walk_to(10.0, 0.0, 1.0)
        self.assertFalse(walked.arrived)
        self.assertEqual(walked.reason, "stuck")
        self.assertIn(("tap", "space"), world.inputs)
        self.assertIn(("press", "d"), world.inputs)
        self.assertNotIn("w", world.held)

    def test_walk_to_with_no_place(self):
        world = FakeWorld(places=False)
        walked = body(world).walk_to(10.0, 0.0, 1.0)
        self.assertEqual(walked.reason, "no place")
        self.assertIsNone(walked.pose)
        self.assertNotIn("w", world.held)

    def test_calibrate_measures_the_mouse_and_the_forward_way(self):
        world = FakeWorld(cam_yaw=-2.6)
        measured = calibrate(world, world, sleep=world.sleep, wall_ms=world.wall_ms)
        self.assertAlmostEqual(measured.pixels_per_radian, PIXELS_PER_RADIAN, delta=5.0)
        self.assertAlmostEqual(measured.forward_offset, FORWARD_OFFSET, places=3)
        self.assertAlmostEqual(world.cam_yaw, -2.6, places=6)

    def test_calibrate_walks_another_way_when_the_first_is_blocked(self):
        start_yaw = -2.6
        first_heading = start_yaw + FORWARD_OFFSET
        world = FakeWorld(
            cam_yaw=start_yaw,
            blocked=lambda heading: abs(heading_error(heading, first_heading)) < 0.1,
        )
        measured = calibrate(world, world, sleep=world.sleep, wall_ms=world.wall_ms)
        self.assertAlmostEqual(measured.forward_offset, FORWARD_OFFSET, places=3)
        self.assertAlmostEqual(world.cam_yaw, start_yaw, delta=0.01)

    def test_calibrate_with_every_way_blocked_is_cannot_yet(self):
        world = FakeWorld(moves=False)
        with self.assertRaisesRegex(CannotYet, "walking"):
            calibrate(world, world, sleep=world.sleep, wall_ms=world.wall_ms)

    def test_calibrate_without_turning_is_cannot_yet(self):
        world = FakeWorld()
        world.move_mouse_relative = lambda dx, dy: None
        with self.assertRaisesRegex(CannotYet, "turning"):
            calibrate(world, world, sleep=world.sleep, wall_ms=world.wall_ms)


if __name__ == "__main__":
    unittest.main()
