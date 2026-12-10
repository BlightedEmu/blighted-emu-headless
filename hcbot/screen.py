# SPDX-License-Identifier: AGPL-3.0-or-later
"""The bot's eyes: one screenshot of its display, its text (tesseract) and its small pictures.

Every box is in the full frame of the bot's display (1280 x 720, `config/headless.toml`).
"""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy
from PIL import Image, ImageChops

from .display import VirtualDisplay
from .settings import LOCAL_DATA

TESSERACT = "tesseract"
# Page mode 6: one block of text, for menus. Page mode 7: one line, for one row cut out of a busy
# background (the chat panel: 59 of 60 rows right against 29 of 40 in block mode, Observed
# 2026-12-09, notes/findings/2026-12-09-screen-reading.md).
BLOCK_PAGE_MODE = "6"
LINE_PAGE_MODE = "7"
# Scale 3 read the 9 px chat text best of 2, 3 and 4 (same note).
TEXT_SCALE = 3
TEXT_MIN_CONFIDENCE = 40.0
# Game text is bright on a darker scene: a pixel whose brightest color channel is at or above
# this level is text, drawn black on white for tesseract. The brightest channel, not the grey
# level, keeps red System chat text (about 228, 90, 90; grey level about 128) and drops the dim
# "[System]" labels (about 69, 64, 51). Observed 2026-12-09 (notes/findings/2026-12-09-screen-reading.md).
TEXT_MIN_LEVEL = 128
INK = 0
PAPER = 255
PICTURE_MIN_SCORE = 0.92
GREY = "L"
MAX_LEVEL = 255.0
TSV_HEADER_FIELDS = 12
# Small pictures cut from the game's own screen: game art, so never tracked.
PICTURES_FOLDER = LOCAL_DATA / "pictures"
PICTURE_SUFFIX = ".png"


class ScreenError(Exception):
    """The screen could not be read."""


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    width: int
    height: int

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.width // 2, self.y + self.height // 2




@dataclass(frozen=True)
class TextLine:
    text: str
    box: Box
    confidence: float


def normalize(text: str) -> str:
    """Text as it is compared: lower case, with no spaces."""
    return "".join(text.lower().split())


def capture(display: VirtualDisplay, path: Path) -> Image.Image:
    """One screenshot of the bot's display, saved at `path` and loaded in memory."""
    display.screenshot(path)
    with Image.open(path) as image:
        image.load()
        return image.copy()


def _crop(image: Image.Image, region: Box | None) -> tuple[Image.Image, int, int]:
    if region is None:
        return image, 0, 0
    box = (region.x, region.y, region.x + region.width, region.y + region.height)
    return image.crop(box), region.x, region.y


def brightest_channel(image: Image.Image) -> Image.Image:
    """A one-channel image: each pixel's brightest color channel."""
    if image.mode == GREY:
        return image
    red, green, blue = image.convert("RGB").split()
    return ImageChops.lighter(ImageChops.lighter(red, green), blue)


def _tesseract_rows(image: Image.Image, page_mode: str) -> list[dict[str, str]]:
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "text.png"
        image.save(path)
        result = subprocess.run(
            [TESSERACT, str(path), "stdout", "--psm", page_mode, "tsv"],
            capture_output=True,
            text=True,
            check=False,
        )
    if result.returncode != 0:
        raise ScreenError(f"tesseract failed: {result.stderr.strip()}")
    rows = result.stdout.splitlines()
    if not rows:
        return []
    names = rows[0].split("\t")
    return [
        dict(zip(names, row.split("\t")))
        for row in rows[1:]
        if len(row.split("\t")) == TSV_HEADER_FIELDS
    ]


def read_text(
    image: Image.Image,
    region: Box | None = None,
    single_line: bool = False,
    min_confidence: float = TEXT_MIN_CONFIDENCE,
) -> list[TextLine]:
    """The lines of text in `region` (the whole image when None), top to bottom. With
    `single_line`, the region holds one line. Words below `min_confidence` are left out."""
    part, left, top = _crop(image, region)
    grey = brightest_channel(part)
    scaled = grey.resize((grey.width * TEXT_SCALE, grey.height * TEXT_SCALE), Image.LANCZOS)
    scaled = scaled.point(lambda level: INK if level >= TEXT_MIN_LEVEL else PAPER)
    lines: dict[tuple[str, str, str], list[dict[str, str]]] = {}
    page_mode = LINE_PAGE_MODE if single_line else BLOCK_PAGE_MODE
    for row in _tesseract_rows(scaled, page_mode):
        if not row["text"].strip() or float(row["conf"]) < min_confidence:
            continue
        lines.setdefault((row["block_num"], row["par_num"], row["line_num"]), []).append(row)
    found = []
    for words in lines.values():
        x0 = min(int(word["left"]) for word in words)
        y0 = min(int(word["top"]) for word in words)
        x1 = max(int(word["left"]) + int(word["width"]) for word in words)
        y1 = max(int(word["top"]) + int(word["height"]) for word in words)
        box = Box(
            left + x0 // TEXT_SCALE,
            top + y0 // TEXT_SCALE,
            (x1 - x0) // TEXT_SCALE,
            (y1 - y0) // TEXT_SCALE,
        )
        text = " ".join(word["text"] for word in words)
        confidence = min(float(word["conf"]) for word in words)
        found.append(TextLine(text=text, box=box, confidence=confidence))
    return sorted(found, key=lambda line: (line.box.y, line.box.x))


def find_text(image: Image.Image, words: str, region: Box | None = None) -> Box | None:
    """The box of the first line that holds `words` (case and spaces ignored)."""
    wanted = normalize(words)
    for line in read_text(image, region):
        if wanted in normalize(line.text):
            return line.box
    return None


def cut_picture(shot: Path, box: Box, name: str, folder: Path = PICTURES_FOLDER) -> Path:
    """Saves the part `box` of the screenshot `shot` as the picture `name`."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}{PICTURE_SUFFIX}"
    with Image.open(shot) as image:
        image.crop((box.x, box.y, box.x + box.width, box.y + box.height)).save(path)
    return path


def load_picture(name: str, folder: Path = PICTURES_FOLDER) -> Image.Image:
    path = folder / f"{name}{PICTURE_SUFFIX}"
    if not path.exists():
        raise ScreenError(
            f"no picture {path}: cut it from a screenshot with "
            f"`python3 -m hcbot picture <shot> {name} <x> <y> <width> <height>`"
        )
    with Image.open(path) as image:
        image.load()
        return image.copy()


def _window_sums(values: numpy.ndarray, height: int, width: int) -> numpy.ndarray:
    total = numpy.pad(values, ((1, 0), (1, 0))).cumsum(axis=0).cumsum(axis=1)
    return (
        total[height:, width:]
        - total[:-height, width:]
        - total[height:, :-width]
        + total[:-height, :-width]
    )


def _correlation(image: numpy.ndarray, template: numpy.ndarray) -> numpy.ndarray:
    rows = image.shape[0] + template.shape[0] - 1
    columns = image.shape[1] + template.shape[1] - 1
    product = numpy.fft.rfft2(image, (rows, columns)) * numpy.fft.rfft2(
        template[::-1, ::-1], (rows, columns)
    )
    full = numpy.fft.irfft2(product, (rows, columns))
    height, width = template.shape
    return full[height - 1 : image.shape[0], width - 1 : image.shape[1]]


def find_picture(
    image: Image.Image, template: Image.Image, region: Box | None = None
) -> Box | None:
    """The box of the best match of `template`, scored 1 - RMS difference / 255; None below
    `PICTURE_MIN_SCORE`."""
    part, left, top = _crop(image, region)
    pixels = numpy.asarray(part.convert(GREY), dtype=numpy.float64)
    small = numpy.asarray(template.convert(GREY), dtype=numpy.float64)
    height, width = small.shape
    if pixels.shape[0] < height or pixels.shape[1] < width:
        return None
    squared = (
        _window_sums(pixels * pixels, height, width)
        - 2.0 * _correlation(pixels, small)
        + float((small * small).sum())
    )
    scores = 1.0 - numpy.sqrt(numpy.clip(squared, 0.0, None) / small.size) / MAX_LEVEL
    row, column = numpy.unravel_index(int(numpy.argmax(scores)), scores.shape)
    if scores[row, column] < PICTURE_MIN_SCORE:
        return None
    return Box(left + int(column), top + int(row), width, height)
