"""Tests of the walk from the title screen into the world (hcbot/enter.py)."""
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from hcbot.body import NoPlace, Pose
from hcbot.display import DisplayError
from hcbot.enter import (
    PLAY_PICTURE,
    PLAY_REGION,
    TITLE_KEY,
    EnterError,
    enter_world,
    loading_bar_shows,
)
from hcbot.screen import PICTURE_SUFFIX

FRAME = (1280, 720)
GRAY = (60, 60, 60)
WHITE = (255, 255, 255)
FONT = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 28)
WORLD_POSE = Pose(utc_ms=5, x=1.0, y=2.0, z=3.0, yaw=0.0, cam_yaw=0.0)


def frame_with(text: str, at: tuple[int, int]) -> Image.Image:
    image = Image.new("RGB", FRAME, GRAY)
    ImageDraw.Draw(image).text(at, text, fill=WHITE, font=FONT)
    return image


TITLE = frame_with("PRESS ANY BUTTON TO CONTINUE", (420, 575))
# The real PLAY button has spaced serif letters that OCR misses (Observed live 2026-12-10), so
# the button is found by its picture: here a striped patch in the PLAY region.
PLAY_BUTTON = (PLAY_REGION.x + 50, PLAY_REGION.y + 15, PLAY_REGION.x + 190, PLAY_REGION.y + 53)
SELECT = Image.new("RGB", FRAME, GRAY)
for stripe in range(PLAY_BUTTON[0], PLAY_BUTTON[2], 10):
    ImageDraw.Draw(SELECT).rectangle((stripe, PLAY_BUTTON[1], stripe + 4, PLAY_BUTTON[3]),
                                     fill=WHITE)
NOTICE = frame_with("Accept", (600, 400))
# Every loading screen has a progress bar at rows 660..664, x 405..875: blue where done, dark
# gray where not (Observed live 2026-12-12). The body has a place while it still shows.
BAR_BLUE = (59, 143, 185)
BAR_TRACK = (37, 37, 38)
# The track is see-through, so the art tints it, and on snow art it is as bright as the art
# around it (Observed live 2026-12-12).
TINTED_TRACK = (17, 26, 29)
SNOW_TRACK = (68, 68, 69)
SNOW = (200, 200, 205)
SKY_BLUE = (90, 150, 230)


def frame_with_bar(done_x: int, fill=GRAY, track=BAR_TRACK) -> Image.Image:
    image = Image.new("RGB", FRAME, fill)
    draw = ImageDraw.Draw(image)
    draw.rectangle((405, 659, 875, 665), fill=track)
    draw.rectangle((405, 659, done_x, 665), fill=BAR_BLUE)
    return image


LOADING = frame_with_bar(600)
WORLD = Image.new("RGB", FRAME, GRAY)
LOADING_LOOKS = 3
SHORT_TIMEOUT_S = 12.0


class ScreensDisplay:
    """Shows the title, then character select after a key, then loading after a click, then
    the world after some looks at the loading screen."""

    def __init__(self, first=TITLE):
        self.frame = first
        self.taps = []
        self.clicks = []
        self.loading_looks = 0

    def screenshot(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.frame.save(path)
        if self.frame is LOADING:
            self.loading_looks += 1
            if self.loading_looks == LOADING_LOOKS:
                self.frame = WORLD
        return path

    def tap(self, key):
        self.taps.append(key)
        self.frame = SELECT

    def click(self, x, y, button=1):
        self.clicks.append((x, y))
        self.frame = SELECT if self.frame is NOTICE else LOADING


class WorldPoses:
    """Has a place once the display shows loading (the world is on its way)."""

    def __init__(self, display, ever=True):
        self.display = display
        self.ever = ever

    def pose_after(self, utc_ms, timeout_s):
        if self.ever and self.display.frame in (LOADING, WORLD):
            return WORLD_POSE
        raise NoPlace("no OWN line")


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def sleep(self, seconds):
        self.now += seconds

    def __call__(self):
        return self.now


def enter(display, poses, **options):
    clock = FakeClock()
    with tempfile.TemporaryDirectory() as folder:
        pictures = Path(folder)
        SELECT.crop(PLAY_BUTTON).save(pictures / f"{PLAY_PICTURE}{PICTURE_SUFFIX}")
        return enter_world(display, poses, pictures / "enter.png", after_ms=0,
                           sleep=clock.sleep, clock=clock, pictures=pictures, **options)


class LoadingBarTest(unittest.TestCase):
    def test_a_bar_at_any_progress_shows(self):
        for done_x in (420, 600, 875):
            self.assertTrue(loading_bar_shows(frame_with_bar(done_x)), done_x)
        self.assertTrue(loading_bar_shows(frame_with_bar(440, track=TINTED_TRACK)))
        self.assertTrue(loading_bar_shows(frame_with_bar(770, fill=SNOW, track=SNOW_TRACK)))

    def test_no_bar_or_a_blue_sky_does_not_show(self):
        self.assertFalse(loading_bar_shows(WORLD))
        self.assertFalse(loading_bar_shows(Image.new("RGB", FRAME, SKY_BLUE)))
        sky_band = Image.new("RGB", FRAME, GRAY)
        ImageDraw.Draw(sky_band).rectangle((0, 659, 1279, 665), fill=SKY_BLUE)
        self.assertFalse(loading_bar_shows(sky_band))


class EnterTest(unittest.TestCase):
    def test_the_title_key_then_play_reach_the_world(self):
        display = ScreensDisplay()
        self.assertEqual(enter(display, WorldPoses(display)), WORLD_POSE)
        self.assertEqual(display.taps, [TITLE_KEY])
        self.assertIs(display.frame, WORLD)
        self.assertEqual(len(display.clicks), 1)
        x, y = display.clicks[0]
        self.assertTrue(PLAY_REGION.x <= x < PLAY_REGION.x + PLAY_REGION.width)
        self.assertTrue(PLAY_REGION.y <= y < PLAY_REGION.y + PLAY_REGION.height)

    def test_no_picture_yet_is_looked_at_again(self):
        # Observed live 2026-12-10: gamescope has no frame in the first seconds after start.
        class LateDisplay(ScreensDisplay):
            def __init__(self):
                super().__init__()
                self.blank_looks = 1

            def screenshot(self, path):
                if self.blank_looks:
                    self.blank_looks -= 1
                    raise DisplayError(f"gamescope wrote no screenshot to {path}")
                return super().screenshot(path)

        display = LateDisplay()
        self.assertEqual(enter(display, WorldPoses(display)), WORLD_POSE)

    def test_a_notice_button_is_accepted(self):
        display = ScreensDisplay(first=NOTICE)
        self.assertEqual(enter(display, WorldPoses(display)), WORLD_POSE)
        self.assertEqual(display.clicks[0][1] // 100, 4)

    def test_no_world_in_time_fails_with_the_last_shot(self):
        display = ScreensDisplay()
        with self.assertRaisesRegex(EnterError, "enter.png"):
            enter(display, WorldPoses(display, ever=False), timeout_s=SHORT_TIMEOUT_S)


if __name__ == "__main__":
    unittest.main()
