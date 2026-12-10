# SPDX-License-Identifier: AGPL-3.0-or-later
import math
import unittest

from PIL import Image, ImageDraw, ImageFont

from hcbot.nameplate import (
    SCREEN_CENTER_X,
    SCREEN_FOCAL_PX,
    Nameplate,
    find_nameplates,
    heading_offset,
    pick_nameplate,
    target_words,
)
from hcbot.screen import Box

FRAME = (1280, 720)
BLACK = (0, 0, 0)
# The Wild Boar's bar and name (Observed live 2026-12-10, local-data shot boar.png).
BAR_RED = (160, 26, 23)
NAME_RED = (214, 51, 51)
FRAME_GRAY = (100, 96, 80)
# A plate still fading in: a pale red bar (Observed live 2026-12-10).
FADED_BAR_RED = (150, 80, 77)
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_SIZE = 16


def frame_with_plates(*plates, gray_line=True, bar_red=BAR_RED):
    """A black frame with a nameplate (name, bar x, bar y, bar width[, health]) for each item;
    the bar has the gray line over it that real bars have (Observed), and its red part is the
    health share of its width."""
    image = Image.new("RGB", FRAME, BLACK)
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(FONT, FONT_SIZE)
    for name, x, y, width, *health in plates:
        red_width = round(width * (health[0] if health else 1.0))
        draw.text((x + 30, y - 22), name, fill=NAME_RED, font=font)
        draw.rectangle((x, y, x + red_width - 1, y + 5), fill=bar_red)
        if gray_line:
            draw.line((x, y - 1, x + width - 1, y - 1), fill=FRAME_GRAY)
    return image


class FindTest(unittest.TestCase):
    def test_a_bar_and_its_name_are_found(self):
        plates = find_nameplates(frame_with_plates(("WILD BOAR", 367, 295, 155)))
        self.assertEqual(len(plates), 1)
        self.assertEqual(plates[0].bar, Box(367, 295, 155, 6))
        self.assertIn("BOAR", plates[0].name.upper())
        self.assertAlmostEqual(plates[0].health, 1.0)

    def test_a_gray_line_with_dark_corner_pixels_counts(self):
        # Observed live 2026-12-10: a Black Boar's line had no gray at the bar's left end.
        image = frame_with_plates(("BLACK BOAR", 400, 300, 115))
        ImageDraw.Draw(image).line((400, 299, 405, 299), fill=BLACK)
        self.assertEqual(len(find_nameplates(image)), 1)

    def test_a_hurt_bar_has_its_health_share(self):
        plates = find_nameplates(frame_with_plates(("WILD BOAR", 367, 295, 155, 0.4)))
        self.assertAlmostEqual(plates[0].health, 0.4, places=1)

    def test_red_chat_text_is_no_bar(self):
        # The System rows of the chat are red text: short strokes, never a long red strip.
        image = Image.new("RGB", FRAME, BLACK)
        ImageDraw.Draw(image).text((60, 500), "plan 12_boarfeast_01_kill_1_Boar kill",
                                   fill=NAME_RED, font=ImageFont.truetype(FONT, FONT_SIZE))
        self.assertEqual(find_nameplates(image), [])

    def test_a_red_patch_with_no_gray_line_is_no_bar(self):
        # Observed live 2026-12-10: a brown-red patch in town made a false bar with no name.
        self.assertEqual(find_nameplates(frame_with_plates(("", 811, 568, 59),
                                                           gray_line=False)), [])

    def test_a_faded_plate_is_found(self):
        plates = find_nameplates(frame_with_plates(("STRIPED BOAR", 900, 395, 90),
                                                   bar_red=FADED_BAR_RED))
        self.assertEqual(len(plates), 1)

    def test_a_short_bar_of_a_hurt_mob_is_found(self):
        plates = find_nameplates(frame_with_plates(("BOAR", 600, 300, 40)))
        self.assertEqual(len(plates), 1)

    def test_two_plates_are_two(self):
        plates = find_nameplates(frame_with_plates(("WILD BOAR", 200, 300, 155),
                                                   ("WOLF", 800, 250, 155)))
        self.assertEqual(len(plates), 2)


class PickTest(unittest.TestCase):
    def test_target_words_come_from_the_vitals_id(self):
        self.assertEqual(target_words("CK_Boar_10WS10"), ["boar"])

    def test_a_name_match_wins_over_a_nearer_plate(self):
        wolf = Nameplate(Box(600, 300, 80, 6), "WOLF", 1.0)
        boar = Nameplate(Box(1000, 300, 80, 6), "WILD BOAR", 1.0)
        self.assertEqual(pick_nameplate([wolf, boar], ["boar"]), boar)

    def test_the_most_hurt_mob_wins_over_a_nearer_one(self):
        # Observed live 2026-12-10: in a camp of boars the bot spread its hits over them.
        near = Nameplate(Box(600, 300, 80, 6), "BOAR", 1.0)
        hurt = Nameplate(Box(1000, 300, 32, 6), "BOAR", 0.4)
        self.assertEqual(pick_nameplate([near, hurt], ["boar"]), hurt)

    def test_with_no_match_the_plate_nearest_the_middle_is_picked(self):
        left = Nameplate(Box(100, 300, 80, 6), "WOLF", 1.0)
        middle = Nameplate(Box(600, 300, 80, 6), "DEER", 1.0)
        self.assertEqual(pick_nameplate([left, middle], ["boar"]), middle)
        self.assertIsNone(pick_nameplate([], ["boar"]))

    def test_a_plate_on_the_right_turns_the_heading_down(self):
        # The mouse turn has a negative pixels per radian: a move to the right lowers the
        # heading (Observed, calibration.json).
        self.assertEqual(heading_offset(SCREEN_CENTER_X), 0.0)
        right = heading_offset(SCREEN_CENTER_X + SCREEN_FOCAL_PX)
        self.assertAlmostEqual(right, -math.pi / 4)


if __name__ == "__main__":
    unittest.main()
