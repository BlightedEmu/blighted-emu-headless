# SPDX-License-Identifier: AGPL-3.0-or-later
"""Input and screenshots on one bot's virtual display.

The display is a gamescope compositor with the headless backend: no window on the user's
desktop. gamescope runs its own Xwayland server for the game. xdotool sends key and mouse
events there through XTEST, so the game gets them as from a real keyboard and mouse. Screenshots
come from gamescope itself (gamescopectl), because the Xwayland root has no image.
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

XDOTOOL = "xdotool"
GAMESCOPECTL = "gamescopectl"
SCREENSHOT_WAIT_S = 5.0
SCREENSHOT_POLL_S = 0.1
TYPE_DELAY_MS = 60
LEFT_BUTTON = 1
MOUSE_SETTLE_S = 0.3
CLICK_HOLD_S = 0.15
HOVER_NUDGE_PX = 1
MOUSE_INPUT_PREFIX = "mouse"


class DisplayError(Exception):
    """An input or screenshot command failed."""


def input_commands(name: str) -> tuple[list[str], list[str]]:
    """The xdotool words that press and release an input: `mouse<n>` is mouse button n (1 left,
    2 middle, 3 right); any other name is an xdotool key name (`w`, `Shift_L`, `space`)."""
    if name.startswith(MOUSE_INPUT_PREFIX):
        button = name.removeprefix(MOUSE_INPUT_PREFIX)
        if not button.isdigit():
            raise DisplayError(f"{name}: a mouse input is {MOUSE_INPUT_PREFIX}<button number>")
        return ["mousedown", button], ["mouseup", button]
    if not name or " " in name:
        raise DisplayError(f"{name!r} is no key name")
    return ["keydown", name], ["keyup", name]


@dataclass(frozen=True)
class VirtualDisplay:
    x_display: str
    wayland_display: str

    def _environment(self) -> dict:
        environment = {
            name: value
            for name, value in os.environ.items()
            if name not in ("DISPLAY", "WAYLAND_DISPLAY", "GAMESCOPE_WAYLAND_DISPLAY")
        }
        environment["DISPLAY"] = self.x_display
        environment["GAMESCOPE_WAYLAND_DISPLAY"] = self.wayland_display
        return environment

    def _run(self, *arguments: str) -> str:
        result = subprocess.run(
            arguments, env=self._environment(), capture_output=True, text=True, check=False
        )
        if result.returncode != 0:
            raise DisplayError(f"{' '.join(arguments)}: {result.stderr.strip()}")
        return result.stdout

    def press(self, name: str) -> float:
        """Presses an input (see `input_commands`). Returns the Unix time of the press."""
        down, _ = input_commands(name)
        self._run(XDOTOOL, *down)
        return time.time()

    def release(self, name: str) -> float:
        """Releases an input. Returns the Unix time of the release."""
        _, up = input_commands(name)
        self._run(XDOTOOL, *up)
        return time.time()

    def hold(self, name: str, seconds: float) -> tuple[float, float]:
        """Holds an input. Returns the wall-clock times (Unix s) of the press and the release."""
        pressed = self.press(name)
        try:
            time.sleep(seconds)
        finally:
            released = self.release(name)
        return pressed, released

    def tap(self, key: str) -> None:
        self._run(XDOTOOL, "key", key)

    def type_text(self, text: str) -> None:
        self._run(XDOTOOL, "type", "--delay", str(TYPE_DELAY_MS), text)

    def move_mouse(self, x: int, y: int) -> None:
        self._run(XDOTOOL, "mousemove", str(x), str(y))

    def move_mouse_relative(self, dx: int, dy: int) -> None:
        """Moves the pointer by (dx, dy); in the world this turns the camera (Observed)."""
        self._run(XDOTOOL, "mousemove_relative", "--", str(dx), str(dy))

    def click(self, x: int, y: int, button: int = LEFT_BUTTON) -> None:
        # The game UI misses an instant click (Observed 2026-12-09: a plain `xdotool click` did
        # not press a button; a move, a pause and a held press did). It also took the first
        # click on a new button as a hover only (Observed 2026-12-09, notes/findings/
        # 2026-12-09-screen-reading.md), so the pointer moves in, nudges and comes back first.
        self._run(
            XDOTOOL,
            "mousemove", str(x), str(y),
            "sleep", str(MOUSE_SETTLE_S),
            "mousemove", str(x + HOVER_NUDGE_PX), str(y),
            "sleep", str(MOUSE_SETTLE_S),
            "mousemove", str(x), str(y),
            "sleep", str(MOUSE_SETTLE_S),
            "mousedown", str(button),
            "sleep", str(CLICK_HOLD_S),
            "mouseup", str(button),
        )

    def quick_click(self, x: int, y: int, button: int = LEFT_BUTTON) -> None:
        """A move, a pause and one instant click. A bag item takes this click: the held press
        of `click` showed only the item's tooltip, a quick click opened its Actions menu
        (Observed live 2026-12-10)."""
        self._run(XDOTOOL, "mousemove", str(x), str(y), "sleep", str(MOUSE_SETTLE_S),
                  "click", str(button))

    def screenshot(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.unlink()
        self._run(GAMESCOPECTL, "screenshot", str(path))
        deadline = time.monotonic() + SCREENSHOT_WAIT_S
        while time.monotonic() < deadline:
            if path.exists() and path.stat().st_size > 0:
                return path
            time.sleep(SCREENSHOT_POLL_S)
        raise DisplayError(f"gamescope wrote no screenshot to {path}")
