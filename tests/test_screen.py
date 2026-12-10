# SPDX-License-Identifier: AGPL-3.0-or-later
import random
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from hcbot.screen import (
    Box,
    ScreenError,
    cut_picture,
    find_picture,
    find_text,
    load_picture,
    normalize,
    read_text,
)

FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_SIZE = 18
FRAME = (1280, 720)
WHITE = 255
BLACK = 0
NOISE_TOP = 90
NOISE_SEED = 7
CENTER_TOLERANCE_PX = 60
TEMPLATE_SIZE = 24


def font() -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_PATH, FONT_SIZE)


def plain_frame() -> Image.Image:
    return Image.new("L", FRAME, BLACK)


def noise_frame() -> Image.Image:
    rng = random.Random(NOISE_SEED)
    image = Image.new("L", FRAME)
    image.putdata([rng.randint(0, NOISE_TOP) for _ in range(FRAME[0] * FRAME[1])])
    return image


def draw_text(image: Image.Image, at: tuple[int, int], text: str) -> Image.Image:
    ImageDraw.Draw(image).text(at, text, fill=WHITE, font=font())
    return image


def shape(kind: str) -> Image.Image:
    template = Image.new("L", (TEMPLATE_SIZE, TEMPLATE_SIZE), BLACK)
    draw = ImageDraw.Draw(template)
    if kind == "cross":
        draw.line((0, 0, TEMPLATE_SIZE, TEMPLATE_SIZE), fill=WHITE, width=4)
        draw.line((0, TEMPLATE_SIZE, TEMPLATE_SIZE, 0), fill=WHITE, width=4)
    else:
        draw.ellipse((3, 3, TEMPLATE_SIZE - 3, TEMPLATE_SIZE - 3), outline=WHITE, width=4)
    return template


def inside(box: Box, point: tuple[int, int]) -> bool:
    return box.x <= point[0] <= box.x + box.width and box.y <= point[1] <= box.y + box.height


class ScreenTest(unittest.TestCase):
    LINE = "state level 1 xp 0"

    def test_read_text_reads_a_line_on_plain_background(self):
        lines = read_text(draw_text(plain_frame(), (40, 40), self.LINE))
        self.assertEqual(len(lines), 1)
        self.assertEqual(normalize(lines[0].text), normalize(self.LINE))
        self.assertTrue(inside(lines[0].box, (45, 50)))

    def test_read_text_reads_a_line_on_a_busy_background(self):
        lines = read_text(draw_text(noise_frame(), (40, 40), self.LINE))
        self.assertIn(normalize(self.LINE), [normalize(line.text) for line in lines])

    def test_read_text_keeps_to_the_region(self):
        image = draw_text(plain_frame(), (40, 40), "first line here")
        draw_text(image, (40, 400), self.LINE)
        lines = read_text(image, Box(0, 300, 1280, 200))
        self.assertEqual([normalize(line.text) for line in lines], [normalize(self.LINE)])
        self.assertTrue(inside(lines[0].box, (45, 410)))

    def test_read_text_reads_red_text_on_a_dark_background(self):
        # System chat answers are red on a dark panel (Observed, shot chat-g.png: about
        # (228, 90, 90)); their grey level is under the text level, their red level is not.
        image = Image.new("RGB", FRAME, (40, 30, 30))
        ImageDraw.Draw(image).text((40, 40), self.LINE, fill=(228, 90, 90), font=font())
        lines = read_text(image)
        self.assertEqual([normalize(line.text) for line in lines], [normalize(self.LINE)])

    def test_read_text_reads_one_line_in_single_line_mode(self):
        image = draw_text(noise_frame(), (40, 40), self.LINE)
        lines = read_text(image, Box(30, 36, 400, 28), single_line=True)
        self.assertEqual([normalize(line.text) for line in lines], [normalize(self.LINE)])

    def test_find_text_ignores_case_and_spaces(self):
        image = draw_text(plain_frame(), (600, 300), "Skip Tutorial")
        box = find_text(image, "skip tutorial")
        self.assertIsNotNone(box)
        center_x, center_y = box.center
        self.assertLess(abs(center_x - 650), CENTER_TOLERANCE_PX)
        self.assertLess(abs(center_y - 310), CENTER_TOLERANCE_PX)
        self.assertIsNone(find_text(image, "quit game"))

    def test_a_cut_picture_is_found_where_it_was_cut(self):
        image = noise_frame()
        image.paste(shape("cross"), (900, 500))
        with tempfile.TemporaryDirectory() as folder:
            shot = Path(folder) / "shot.png"
            image.save(shot)
            box = Box(900, 500, TEMPLATE_SIZE, TEMPLATE_SIZE)
            cut_picture(shot, box, "cross", Path(folder))
            self.assertEqual(find_picture(image, load_picture("cross", Path(folder))), box)

    def test_a_missing_picture_names_the_cut_command(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ScreenError, "hcbot picture"):
                load_picture("none", Path(folder))

    def test_find_picture_finds_the_template(self):
        image = noise_frame()
        image.paste(shape("cross"), (900, 500))
        self.assertEqual(
            find_picture(image, shape("cross")), Box(900, 500, TEMPLATE_SIZE, TEMPLATE_SIZE)
        )
        self.assertIsNone(find_picture(image, shape("ring")))


if __name__ == "__main__":
    unittest.main()
