"""Gets a started client from its title screen into the world.

The title says "PRESS ANY BUTTON TO CONTINUE"; a key press there also accepts the Terms of Use
(the user gave a standing OK for the bot clients, 2026-12-10). Character select has its PLAY
button at the right (Observed: about 990..1230 x 590..655 at 1280x720). OCR misses its spaced
serif letters (Observed), so the button is found by its picture `play-button`. A notice with an
"Accept" button is accepted. The world is reached when the trace log has a place of the body
and the loading screen is gone: the body has a place while the loading screen still shows, and
that screen has an emblem at its bottom left (`loading-emblem`, Observed live 2026-12-10).
"""
import time
from pathlib import Path
from typing import Callable, Protocol

from PIL import Image

from hcbot.body import NoPlace, Pose
from hcbot.display import DisplayError
from hcbot.screen import PICTURES_FOLDER, Box, capture, find_picture, find_text, load_picture

TITLE_WORDS = "PRESS ANY BUTTON"
TITLE_KEY = "Return"
PLAY_PICTURE = "play-button"
PLAY_REGION = Box(990, 590, 240, 70)
ACCEPT_WORD = "Accept"
LOADING_PICTURE = "loading-emblem"
LOADING_REGION = Box(0, 500, 300, 220)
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
    loading_emblem = load_picture(LOADING_PICTURE, pictures)
    deadline = clock() + timeout_s
    while clock() < deadline:
        image = _look(display, shot)
        if image is not None:
            pose = _place(places, after_ms)
            if pose is not None and find_picture(image, loading_emblem, LOADING_REGION) is None:
                return pose
            _step_on(display, image, play_button)
        sleep(LOOK_EVERY_S)
    raise EnterError(NOT_IN_WORLD.format(seconds=timeout_s, shot=shot))
