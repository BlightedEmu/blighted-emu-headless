# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mob nameplates on the screen: the bot's eyes for a fight.

A mob that the game shows has a nameplate: its name in red caps over a solid red health bar
(the Wild Boar: a bar about 155 px wide and 6 rows high, red about (160, 26, 23); Observed live
2026-12-10). Red chat rows are text strokes, never a long red strip, so a strip of red rows
marks a bar. A real bar has a thin gray line right over or under it (Observed); a red-brown
patch in town had none. The line spans the whole bar and the red part shrinks with the mob's
health, so their widths give the health share. The name over the bar is read with OCR.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

import numpy
from PIL import Image

from .screen import Box, read_text

# The part of the screen where mobs show: below the compass, above the hot bar (Observed).
PLAY_REGION = Box(0, 40, 1280, 590)
SCREEN_CENTER_X = 640
# Screen pixels from the middle at which a point stands one radian of tangent off the camera
# heading (x = focal * tan(angle)). Observed live 2026-12-10: four camera turns of 0.05 to
# 0.08 rad (trace cam_yaw) moved the scene 28 to 47 px, a focal of 534 to 598 px; a turn to the
# right moves the scene left. Each hunt round aims again from a new look.
SCREEN_FOCAL_PX = 567.0
# A bar pixel: strong red, much more red than green or blue. A full bar is about 7 times as
# red as green; a plate still fading in is about (150, 80, 77), 1.9 times (Observed live
# 2026-12-10).
BAR_MIN_RED = 90
BAR_RED_RATIO = 1.6
# A bar row is a red run this long; a bar is this many rows high.
BAR_MIN_RUN_PX = 30
BAR_MIN_ROWS = 4
BAR_MAX_ROWS = 12
# The gray line by a bar: each part at least this bright, the parts this close, over at least
# this share of the bar's width (the Wild Boar's: about (96, 91, 77); Observed).
FRAME_MIN = 70
FRAME_SPREAD = 35
FRAME_SHARE = 0.5
# Gaps this wide or less do not end the gray line (OCR-free pixel noise).
FRAME_GAP_PX = 3
# The name stands in this strip over the bar.
NAME_HEIGHT_PX = 26
NAME_MARGIN_PX = 40
# Parts of a vitals id that name the mob: letters only, at least this long ("CK_Boar_10WS10"
# gives "boar").
TARGET_WORD_MIN = 3
TARGET_WORD = re.compile(r"[A-Za-z]+")


@dataclass(frozen=True)
class Nameplate:
    bar: Box
    name: str
    health: float  # the red share of the bar, 0 to 1


def _red_mask(image: Image.Image) -> numpy.ndarray:
    pixels = numpy.asarray(image.convert("RGB"), dtype=numpy.int32)
    red, green, blue = pixels[..., 0], pixels[..., 1], pixels[..., 2]
    return ((red >= BAR_MIN_RED) & (red >= BAR_RED_RATIO * green)
            & (red >= BAR_RED_RATIO * blue))


def _gray_mask(image: Image.Image) -> numpy.ndarray:
    pixels = numpy.asarray(image.convert("RGB"), dtype=numpy.int32)
    return ((pixels.min(axis=2) >= FRAME_MIN)
            & (pixels.max(axis=2) - pixels.min(axis=2) <= FRAME_SPREAD))


def _gray_line_width(gray: numpy.ndarray, bar: Box) -> int:
    """The width of the gray line right over or under `bar` from its left end; 0 with none."""
    widths = [0]
    for y in (bar.y - 1, bar.y + bar.height):
        if not 0 <= y < gray.shape[0] or gray[y, bar.x:bar.x + bar.width].mean() < FRAME_SHARE:
            continue
        # The line's corner pixels at the bar's left end need not be gray (Observed).
        x, gap = bar.x + int(numpy.argmax(gray[y, bar.x:bar.x + bar.width])), 0
        while x < gray.shape[1] and gap <= FRAME_GAP_PX:
            gap = 0 if gray[y, x] else gap + 1
            x += 1
        widths.append(x - gap - bar.x)
    return max(widths)


def _runs(row: numpy.ndarray) -> list[tuple[int, int]]:
    """The (first, last) x of each run of True at least `BAR_MIN_RUN_PX` long."""
    edges = numpy.diff(numpy.concatenate(([0], row.astype(numpy.int8), [0])))
    starts, ends = numpy.flatnonzero(edges == 1), numpy.flatnonzero(edges == -1)
    return [(int(start), int(end) - 1) for start, end in zip(starts, ends)
            if end - start >= BAR_MIN_RUN_PX]


def _bars(mask: numpy.ndarray, region: Box) -> list[Box]:
    open_bars: list[list[int]] = []  # [first x, last x, first y, last y]
    bars = []
    for y in range(region.y, region.y + region.height):
        row = mask[y, region.x:region.x + region.width]
        grown = []
        for first, last in _runs(row):
            first, last = first + region.x, last + region.x
            match = next((bar for bar in open_bars
                          if bar[3] == y - 1 and first <= bar[1] and last >= bar[0]), None)
            if match is None:
                grown.append([first, last, y, y])
            else:
                match[0], match[1], match[3] = min(match[0], first), max(match[1], last), y
                grown.append(match)
        for bar in open_bars:
            if bar[3] < y and bar not in grown:
                bars.append(bar)
        open_bars = grown
    bars.extend(open_bars)
    return [Box(first, top, last - first + 1, bottom - top + 1)
            for first, last, top, bottom in bars
            if BAR_MIN_ROWS <= bottom - top + 1 <= BAR_MAX_ROWS]


def find_nameplates(image: Image.Image, region: Box = PLAY_REGION) -> list[Nameplate]:
    """The nameplates in `region`, each with the name OCR read over its bar."""
    plates = []
    gray = _gray_mask(image)
    for bar in _bars(_red_mask(image), region):
        line_width = _gray_line_width(gray, bar)
        if not line_width:
            continue
        strip = Box(max(0, bar.x - NAME_MARGIN_PX), max(0, bar.y - NAME_HEIGHT_PX),
                    bar.width + 2 * NAME_MARGIN_PX, NAME_HEIGHT_PX)
        name = " ".join(line.text for line in read_text(image, strip))
        plates.append(Nameplate(bar, name, min(1.0, bar.width / line_width)))
    return plates


def target_words(vitals_id: str) -> list[str]:
    """The words of a vitals id that can stand in the mob's shown name, lower case."""
    return [word.lower() for word in TARGET_WORD.findall(vitals_id)
            if len(word) >= TARGET_WORD_MIN]


def pick_nameplate(plates: list[Nameplate], words: list[str]) -> Nameplate | None:
    """A plate whose name holds one of `words`, else any plate: the most hurt one, so a fight
    stays on one mob (in a camp of boars the bot spread its hits, Observed live 2026-12-10),
    then the one nearest the middle."""
    named = [plate for plate in plates if any(word in plate.name.lower() for word in words)]
    return min(named or plates,
               key=lambda plate: (plate.health, abs(plate.bar.center[0] - SCREEN_CENTER_X)),
               default=None)


def heading_offset(x: float) -> float:
    """The heading change that brings screen x to the middle. The mouse turn has a negative
    pixels per radian (Observed, calibration.json): the right side is a lower heading."""
    return -math.atan((x - SCREEN_CENTER_X) / SCREEN_FOCAL_PX)
