"""Gets a started client from its title screen into the world.

The title says "PRESS ANY BUTTON TO CONTINUE"; a key press there also accepts the Terms of Use
(the user gave a standing OK for the bot clients, 2026-12-10). Character select has its PLAY
button at the right (Observed: about 990..1230 x 590..655 at 1280x720). OCR misses its spaced
serif letters (Observed), so the button is found by its picture `play-button`. A notice with an
"Accept" button is accepted. The world is reached when the trace log has a place of the body
and the loading screen is gone: the body has a place while the loading screen still shows
(Observed live 2026-12-10). Every loading screen has a progress bar at rows 660..664, x 405..875:
blue where done, see-through where not, with no blue over, under or left of it (Observed
live 2026-12-12; the art behind it changes from screen to screen, so only the blue is checked). Over 1090 saved shots only
loading screens matched.
"""
import time
from pathlib import Path
from typing import Callable, Protocol

import numpy
from PIL import Image

from hcbot.body import NoPlace, Pose
from hcbot.display import DisplayError
from hcbot.screen import PICTURES_FOLDER, Box, capture, find_picture, find_text, load_picture

TITLE_WORDS = "PRESS ANY BUTTON"
TITLE_KEY = "Return"
PLAY_PICTURE = "play-button"
PLAY_REGION = Box(990, 590, 240, 70)
ACCEPT_WORD = "Accept"
LOADING_BAR_ROWS = (660, 662, 664)
LOADING_EDGE_ROWS = (657, 667)
LOADING_BAR_XS = range(410, 871, 20)
LOADING_LEFT_X = 398
BAR_BLUE_MIN = 140
BAR_BLUE_OVER_RED = 80
ENTER_TIMEOUT_S = 600.0
LOOK_EVERY_S = 4.0
NO_WAIT_S = 0.0
NOT_IN_WORLD = "the client reached no world in {seconds:.0f} s; last screen: {shot}"


class EnterError(Exception):
    pass


class Screen(Protocol):
    def screenshot(self, path: Path) -> Path: ...
    def tap(self, key: str) -> None: ...
    def click(self, x: int, y: int) -> None: ...


class Places(Protocol):
    def pose_after(self, utc_ms: int, timeout_s: float) -> Pose: ...


def _look(display: Screen, shot: Path) -> Image.Image | None:
    try:
        return capture(display, shot)
    except DisplayError:
        return None  # gamescope has no frame in the first seconds after the start (Observed)


def _step_on(display: Screen, image: Image.Image, play_button: Image.Image) -> None:
    """Does the one input the screen asks for: the title key, an accept or PLAY."""
    if find_text(image, TITLE_WORDS) is not None:
        display.tap(TITLE_KEY)
        return
    box = find_text(image, ACCEPT_WORD) or find_picture(image, play_button, PLAY_REGION)
    if box is not None:
        display.click(*box.center)


def _bar_blue(pixel: numpy.ndarray) -> bool:
    return pixel[2] >= BAR_BLUE_MIN and pixel[2] - pixel[0] >= BAR_BLUE_OVER_RED


def _bar_row(row: list[numpy.ndarray]) -> bool:
    """Blue from the bar's left end, and no blue again once it stops. The track after it is
    see-through, so its color is the art's (Observed); only "not blue" is checked."""
    blue = [_bar_blue(pixel) for pixel in row]
    if not blue[0]:
        return False
    if False not in blue:
        return True
    return True not in blue[blue.index(False):]


def loading_bar_shows(image: Image.Image) -> bool:
    pixels = numpy.asarray(image.convert("RGB"), dtype=numpy.int32)
    rows_ok = all(_bar_row([pixels[y, x] for x in LOADING_BAR_XS]) for y in LOADING_BAR_ROWS)
    left_clear = not any(_bar_blue(pixels[y, LOADING_LEFT_X]) for y in LOADING_BAR_ROWS)
    edges_clear = not any(_bar_blue(pixels[y, x]) for y in LOADING_EDGE_ROWS
                          for x in LOADING_BAR_XS)
    return rows_ok and left_clear and edges_clear


def _place(places: Places, after_ms: int) -> Pose | None:
    try:
        return places.pose_after(after_ms, NO_WAIT_S)
    except NoPlace:
        return None


def enter_world(display: Screen, places: Places, shot: Path, after_ms: int,
                sleep: Callable[[float], None] = time.sleep,
                clock: Callable[[], float] = time.monotonic,
                timeout_s: float = ENTER_TIMEOUT_S,
                pictures: Path = PICTURES_FOLDER) -> Pose:
    """Clicks through to the world and returns the body's place after `after_ms` once the
    loading screen is gone."""
    play_button = load_picture(PLAY_PICTURE, pictures)
    deadline = clock() + timeout_s
    while clock() < deadline:
        image = _look(display, shot)
        if image is not None:
            pose = _place(places, after_ms)
            if pose is not None and not loading_bar_shows(image):
                return pose
            _step_on(display, image, play_button)
        sleep(LOOK_EVERY_S)
    raise EnterError(NOT_IN_WORLD.format(seconds=timeout_s, shot=shot))
