# SPDX-License-Identifier: AGPL-3.0-or-later
import json
import math
import tempfile
import tomllib
import unittest
from dataclasses import asdict
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from hcbot import report
from hcbot.body import ARRIVED, NoPlace, Pose, Walked
from hcbot.chat import NO_ANSWER, Asked, ChatError
from hcbot.nameplate import heading_offset
from hcbot.pathfind import WalkMap
from hcbot.scenario import (
    CANNOT_YET,
    DONE,
    FAILED,
    NOT_READ,
    SERVER_ONLY,
    GAME_MENU_PICTURE,
    Actor,
    ScenarioError,
    load_character,
    load_scenario,
    parse_scenario,
    role_bots,
    save_character,
    run,
)
from test_nameplate import frame_with_plates

FRAME = (1280, 720)
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_SIZE = 22
WHITE = (255, 255, 255)
BLACK = (0, 0, 0)
CHECK_LEVEL = """
[[step]]
name = "level"
kind = "check"
check = { read = "state", expect = { level = "60" } }
"""


def scenario(text: str, name: str = "test"):
    return parse_scenario(tomllib.loads(f'name = "{name}"\n' + text), "test")


class FakeDisplay:
    def __init__(self, frame=None):
        self.frame = frame or Image.new("RGB", FRAME, BLACK)
        self.typed = []
        self.clicks = []
        self.buttons = []
        self.inputs = []

    def screenshot(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.frame.save(path)
        return path

    def tap(self, key):
        self.inputs.append(("tap", key))

    def type_text(self, text):
        self.typed.append(text)

    def click(self, x, y, button=1):
        self.clicks.append((x, y))
        self.buttons.append(button)

    def quick_click(self, x, y, button=1):
        self.inputs.append(("quick_click", x, y, button))

    def press(self, name):
        self.inputs.append(("press", name))
        return 0.0

    def hold(self, name, seconds):
        self.inputs.append(("hold", name, seconds))
        return 0.0, seconds

    def release(self, name):
        self.inputs.append(("release", name))
        return 0.0


class FakeBody:
    def __init__(self, at=(0.0, 0.0, 0.0), arrives=True, places=True, stuck_walks=0):
        self.at = at
        self.arrives = arrives
        self.stuck_walks = stuck_walks
        self.places = places
        self.walks = []
        self.turns = []

    def turn_to(self, heading):
        self.turns.append(heading)
        return True

    def facing(self, pose):
        return pose.cam_yaw

    def pose(self):
        if not self.places:
            raise NoPlace("no OWN line")
        x, y, z = self.at
        return Pose(1, x, y, z, 0.0, 0.0)

    def walk_to(self, x, y, radius_m):
        self.walks.append((x, y, radius_m))
        if self.arrives and len(self.walks) > self.stuck_walks:
            return Walked(True, ARRIVED, Pose(2, x, y, 0.0, 0.0, 0.0))
        return Walked(False, "stuck", Pose(2, 0.0, 0.0, 0.0, 0.0, 0.0))


class FakeAsker:
    """Answers each read with the next answer from its list; the last one repeats (None: no
    answer)."""

    def __init__(self, answers):
        self.answers = {read: list(values) for read, values in answers.items()}
        self.asked = []

    def __call__(self, display, read, shots, args=""):
        line = " ".join(part for part in ("!" + read, args) if part)
        display.typed.append(line)
        self.asked.append(line)
        answers = self.answers[read]
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        if answer is None:
            return Asked(line, [], None, NO_ANSWER)
        return Asked(line, [" ".join(answer.values())], answer, "")


GEAR_BOX = (900, 10, 924, 34)


def gear_picture():
    """A small made-up picture that stands for the game menu's gear."""
    picture = Image.new("RGB", (24, 24), BLACK)
    draw = ImageDraw.Draw(picture)
    draw.ellipse((3, 3, 20, 20), outline=WHITE, width=3)
    draw.rectangle((10, 0, 13, 23), fill=WHITE)
    return picture


def play(plan, display=None, body=None, answers=None, travel="teleport", actors=None,
         looks=None):
    """Runs `plan` with fakes. `looks`, when given, gets (name, size) of each saved look shot."""
    display = display or FakeDisplay()
    body = body or FakeBody()
    actors = actors or {"main": Actor(display, body)}
    asker = FakeAsker(answers or {})
    with tempfile.TemporaryDirectory() as folder:
        run_file = Path(folder) / "run.jsonl"
        pictures = Path(folder) / "pictures"
        pictures.mkdir()
        gear_picture().save(pictures / f"{GAME_MENU_PICTURE}.png")
        records = run(actors, plan, travel, run_file, Path(folder) / "shots", asker=asker,
                      walk_map=WalkMap(), sleep=lambda seconds: None, pictures=pictures)
        lines = [json.loads(line) for line in run_file.read_text().splitlines()]
        shots = sorted(path.name for path in (Path(folder) / "shots").iterdir() if path.is_file())
        if looks is not None:
            for path in sorted((Path(folder) / "shots" / "looks").iterdir()):
                with Image.open(path) as image:
                    looks.append((path.name, image.size))
    return records, lines, shots, display, body, asker


class LoadTest(unittest.TestCase):
    def test_load_refuses_unknown_keys_and_no_check(self):
        with self.assertRaisesRegex(ScenarioError, "colour"):
            scenario(CHECK_LEVEL.replace('kind = "check"', 'kind = "check"\ncolour = "red"'))
        with self.assertRaisesRegex(ScenarioError, "check"):
            scenario('[[step]]\nname = "hi"\nkind = "say"\nline = "hello"\n')
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "level.toml"
            path.write_text('name = "level"\n' + CHECK_LEVEL)
            self.assertEqual(load_scenario(path).name, "level")

    def test_say_step_refuses_a_gm_line(self):
        with self.assertRaisesRegex(ScenarioError, "setup"):
            scenario('[[step]]\nname = "gm"\nkind = "say"\nline = "!god on"\n' + CHECK_LEVEL)

    def test_the_scenario_files_load(self):
        folder = Path(__file__).resolve().parent.parent / "scenarios"
        for path in sorted(folder.glob("*.toml")):
            with self.subTest(path=path.name):
                load_scenario(path)


class CheckTest(unittest.TestCase):
    def test_check_passes_as_server_only(self):
        records, lines, shots, _, _, _ = play(scenario(CHECK_LEVEL), answers={"state": [{"level": "60"}]})
        self.assertEqual([record.result for record in records], [SERVER_ONLY])
        self.assertEqual(lines[0]["result"], SERVER_ONLY)
        self.assertEqual(lines[0]["asked_line"], "!state")
        self.assertEqual(shots, ["1-level.png"])

    def test_check_fails_with_the_difference(self):
        records, *_ = play(scenario(CHECK_LEVEL), answers={"state": [{"level": "1"}]})
        self.assertEqual(records[0].result, FAILED)
        self.assertIn("level", records[0].reason)
        self.assertIn("60", records[0].reason)
        self.assertIn("1", records[0].reason)

    def test_check_with_no_answer_is_not_read(self):
        records, *_ = play(scenario(CHECK_LEVEL), answers={"state": [None]})
        self.assertEqual(records[0].result, NOT_READ)
        self.assertEqual(records[0].reason, NO_ANSWER)

    def test_where_near_and_away_from(self):
        plan = scenario("""
[[step]]
name = "near"
kind = "check"
check = { read = "where", near = [10.0, 0.0, 0.0], within_m = 2.0 }
[[step]]
name = "away"
kind = "check"
check = { read = "where", away_from = [0.0, 0.0], beyond_m = 200.0 }
""")
        near = {"x": "11.0", "y": "0.0", "z": "1.0"}
        far = {"x": "300.0", "y": "0.0", "z": "0.0"}
        records, *_ = play(plan, answers={"where": [near, far]})
        self.assertEqual([record.result for record in records], [SERVER_ONLY, SERVER_ONLY])
        records, *_ = play(plan, answers={"where": [far]})
        self.assertEqual(records[0].result, FAILED)
        records, *_ = play(plan, answers={"where": [near, near]})
        self.assertEqual([record.result for record in records], [SERVER_ONLY, FAILED])


class CheckFormTest(unittest.TestCase):
    PLAN = """
[[step]]
name = "before"
kind = "check"
check = { read = "sheet" }
[[step]]
name = "after"
kind = "check"
check = { read = "sheet", baseline = "before", grew = ["masteries.Logging"] }
"""

    def test_grew_compares_with_the_baseline_step(self):
        records, *_ = play(scenario(self.PLAN), answers={"sheet": [
            {"masteries.Mining": "5"}, {"masteries.Logging": "40"}]})
        self.assertEqual([record.result for record in records], [SERVER_ONLY, SERVER_ONLY])
        records, *_ = play(scenario(self.PLAN), answers={"sheet": [
            {"masteries.Logging": "40"}, {"masteries.Logging": "40"}]})
        self.assertEqual(records[1].result, FAILED)
        self.assertIn("masteries.Logging", records[1].reason)

    def test_grew_needs_an_earlier_step_with_the_same_read(self):
        with self.assertRaisesRegex(ScenarioError, "baseline"):
            scenario(self.PLAN.replace('baseline = "before"', 'baseline = "nowhere"'))
        with self.assertRaisesRegex(ScenarioError, "baseline"):
            scenario(self.PLAN.replace('read = "sheet" }', 'read = "state" }', 1))

    def test_differs(self):
        plan = scenario('[[step]]\nname = "ride"\nkind = "check"\n'
                        'check = { read = "state", differs = { mount = "foot" } }\n')
        records, *_ = play(plan, answers={"state": [{"mount": "foot"}]})
        self.assertEqual(records[0].result, FAILED)
        records, *_ = play(plan, answers={"state": [{"mount": "riding"}]})
        self.assertEqual(records[0].result, SERVER_ONLY)


class KindTest(unittest.TestCase):
    def test_face_turns_to_the_point(self):
        plan = scenario('[[step]]\nname = "tree"\nkind = "face"\nto = [0.0, 10.0, 0.0]\n'
                        + CHECK_LEVEL)
        records, _, _, _, body, _ = play(plan, answers={"state": [{"level": "60"}]})
        self.assertEqual(records[0].result, DONE)
        self.assertAlmostEqual(body.turns[0], 1.5707963, places=5)

    def test_cannot_yet_names_the_missing_part(self):
        plan = scenario(CHECK_LEVEL + '[[step]]\nname = "hit"\nkind = "cannot_yet"\n'
                        'missing = "server read of health"\n')
        records, *_ = play(plan, answers={"state": [{"level": "60"}]})
        self.assertEqual(records[1].result, CANNOT_YET)
        self.assertEqual(records[1].reason, "server read of health")


TRAVEL = """
[[step]]
name = "go"
kind = "travel"
to = [100.0, 0.0, 30.0]
radius_m = 2.0
""" + CHECK_LEVEL


class TravelTest(unittest.TestCase):
    def test_teleport_short_point(self):
        records, _, _, display, body, _ = play(
            scenario(TRAVEL),
            answers={"where": [{"x": "80.0", "y": "0.0", "z": "30.5"}], "state": [{"level": "60"}]},
        )
        self.assertEqual(display.typed[0], "!tp 80.0 0.0 30.0")
        self.assertEqual(body.walks, [(100.0, 0.0, 2.0)])
        self.assertEqual(records[0].result, DONE)

    def test_a_short_point_on_higher_ground_is_good(self):
        # Observed live 2026-12-10: the short point had the target's z; the hill there stood
        # 5.1 m higher and the body landed on it, at the right x and y.
        records, *_ = play(scenario(TRAVEL), answers={
            "where": [{"x": "80.0", "y": "0.0", "z": "35.1"}], "state": [{"level": "60"}]})
        self.assertEqual(records[0].result, DONE)

    def test_a_landing_above_the_goal_is_bad(self):
        records, *_ = play(
            scenario(TRAVEL), body=FakeBody(arrives=False),
            answers={"where": [{"x": "80.0", "y": "0.0", "z": "30.0"},
                               {"x": "100.0", "y": "0.0", "z": "40.0"}]},
        )
        self.assertEqual(records[0].result, FAILED)
        self.assertTrue(records[0].reason.startswith("no path, then bad landing"))

    def test_a_landing_on_lower_ground_is_good(self):
        # Observed live 2026-12-09: the short point had the target's z; the body came down on the
        # ground 2.7 m lower.
        records, *_ = play(scenario(TRAVEL), answers={
            "where": [{"x": "80.0", "y": "0.0", "z": "27.3"}], "state": [{"level": "60"}]})
        self.assertEqual(records[0].result, DONE)

    def test_teleport_with_no_move_is_a_bad_landing(self):
        # `!tp` had no effect: `!where` gives the old place, at a z near the target's.
        records, _, _, _, body, _ = play(
            scenario(TRAVEL), answers={"where": [{"x": "0.0", "y": "0.0", "z": "30.0"}]}
        )
        self.assertEqual(records[0].result, FAILED)
        self.assertTrue(records[0].reason.startswith("bad landing"))
        self.assertEqual(body.walks, [])

    def test_travel_with_no_place_is_recorded_as_failed(self):
        records, lines, shots, *_ = play(scenario(TRAVEL), body=FakeBody(places=False))
        self.assertEqual(records[0].result, FAILED)
        self.assertTrue(records[0].reason.startswith("no place"))
        self.assertEqual(lines[0]["result"], FAILED)
        self.assertEqual(shots, ["1-go.png"])

    def test_a_chat_panel_error_is_recorded_as_not_read(self):
        records, lines, *_ = play(scenario(CHECK_LEVEL),
                                  answers={"state": [ChatError("no chat panel")]})
        self.assertEqual(records[0].result, NOT_READ)
        self.assertIn("no chat panel", records[0].reason)
        self.assertEqual(len(lines), 1)

    def test_walk_travel_walks_the_found_path(self):
        records, _, _, display, body, _ = play(
            scenario(TRAVEL), travel="walk", answers={"state": [{"level": "60"}]})
        self.assertEqual(records[0].result, DONE)
        self.assertEqual(body.walks, [(100.0, 0.0, 2.0)])
        self.assertNotIn("!tp", " ".join(display.typed))

    def test_the_walk_after_a_teleport_goes_round_what_blocks_it(self):
        # Observed live 2026-12-10: the straight walk after the teleport got stuck.
        records, _, _, _, body, _ = play(
            scenario(TRAVEL), body=FakeBody(stuck_walks=1),
            answers={"where": [{"x": "80.0", "y": "0.0", "z": "30.0"}], "state": [{"level": "60"}]},
        )
        self.assertEqual(records[0].result, DONE)
        self.assertGreater(len(body.walks), 1)

    def test_a_failed_walk_in_teleport_mode_teleports_onto_the_goal(self):
        # Observed live 2026-12-10: town walls blocked a 19 m walk (no teleport under 20 m).
        records, _, _, display, _, _ = play(
            scenario(TRAVEL), body=FakeBody(arrives=False),
            answers={"where": [{"x": "80.0", "y": "0.0", "z": "30.0"},
                               {"x": "100.0", "y": "0.0", "z": "30.0"}],
                     "state": [{"level": "60"}]},
        )
        self.assertEqual(records[0].result, DONE)
        self.assertEqual(display.typed[-3:], ["!tp 100.0 0.0 30.0", "!where", "!state"])

    def test_walk_mode_never_teleports_after_a_failed_walk(self):
        records, _, _, display, _, _ = play(scenario(TRAVEL), body=FakeBody(arrives=False),
                                            travel="walk")
        self.assertEqual(records[0].result, FAILED)
        self.assertNotIn("!tp", " ".join(display.typed))

    def test_run_stops_at_the_first_failed_step(self):
        records, lines, shots, _, _, asker = play(
            scenario(TRAVEL), body=FakeBody(arrives=False),
            answers={"where": [{"x": "80.0", "y": "0.0", "z": "30.0"}]},
        )
        self.assertEqual([record.result for record in records], [FAILED])
        self.assertTrue(records[0].reason.startswith("no path, then bad landing"))
        self.assertEqual(len(lines), 1)
        self.assertEqual(shots, ["1-go.png"])
        self.assertNotIn("!state", asker.asked)


class ScreenStepTest(unittest.TestCase):
    def test_click_text_clicks_the_box_center(self):
        frame = Image.new("RGB", FRAME, BLACK)
        ImageDraw.Draw(frame).text((600, 300), "Skip Tutorial", fill=WHITE,
                                   font=ImageFont.truetype(FONT, FONT_SIZE))
        plan = scenario('[[step]]\nname = "skip"\nkind = "click_text"\n'
                        'text = "skip tutorial"\ntimeout_s = 1.0\n' + CHECK_LEVEL)
        records, _, _, display, _, _ = play(plan, display=FakeDisplay(frame),
                                            answers={"state": [{"level": "60"}]})
        self.assertEqual(records[0].result, DONE)
        (x, y), = display.clicks
        self.assertTrue(600 <= x <= 760 and 300 <= y <= 330, (x, y))

    def test_wait_text_fails_when_the_text_never_shows(self):
        plan = scenario('[[step]]\nname = "wait"\nkind = "wait_text"\n'
                        'text = "yes"\ntimeout_s = 0.5\n' + CHECK_LEVEL)
        records, *_ = play(plan)
        self.assertEqual(records[0].result, FAILED)
        self.assertIn("yes", records[0].reason)

    def test_press_plays_move_list_actions(self):
        plan = scenario('[[step]]\nname = "menu"\nkind = "press"\n'
                        'actions = [{ input = "Escape", at_s = 0.0, hold_s = 0.0 }]\n' + CHECK_LEVEL)
        records, _, _, display, _, _ = play(plan, answers={"state": [{"level": "60"}]})
        self.assertEqual(records[0].result, DONE)
        self.assertEqual(display.inputs, [("press", "Escape"), ("release", "Escape")])


TWO_BOTS = """
bots = ["main", "second"]
setup = { main = ["!god on"], second = ["!god on"] }
[[step]]
name = "invite"
kind = "say"
line = "/invite {character:second}"
[[step]]
name = "go to second"
kind = "walk_to_bot"
target = "second"
radius_m = 2.0
[[step]]
name = "second level"
bot = "second"
kind = "check"
check = { read = "state", expect = { level = "60" } }
"""


class MultiBotTest(unittest.TestCase):
    def actors(self, character="Hcbottwo"):
        return {
            "main": Actor(FakeDisplay(), FakeBody(), "Testchar"),
            "second": Actor(FakeDisplay(), FakeBody(at=(30.0, 4.0, 0.0)), character),
        }

    def test_each_step_acts_on_its_own_bot(self):
        actors = self.actors()
        records, *_ = play(scenario(TWO_BOTS), actors=actors, answers={"state": [{"level": "60"}]})
        self.assertEqual([record.result for record in records], [DONE, DONE, SERVER_ONLY])
        main, second = actors["main"].display, actors["second"].display
        self.assertEqual(main.typed, ["!god on", "/invite Hcbottwo"])
        self.assertEqual(second.typed, ["!god on", "!state"])
        self.assertEqual(actors["main"].body.walks, [(30.0, 4.0, 2.0)])

    def test_a_missing_character_name_stops_before_the_first_step(self):
        with self.assertRaisesRegex(ScenarioError, "hcbot character"):
            play(scenario(TWO_BOTS), actors=self.actors(character=None))

    def test_unknown_roles_are_refused(self):
        with self.assertRaisesRegex(ScenarioError, "third"):
            scenario(TWO_BOTS.replace('target = "second"', 'target = "third"'))
        with self.assertRaisesRegex(ScenarioError, "third"):
            scenario(TWO_BOTS.replace('bot = "second"', 'bot = "third"'))
        with self.assertRaisesRegex(ScenarioError, "third"):
            scenario(TWO_BOTS.replace("{character:second}", "{character:third}"))

    def test_face_bot_turns_to_the_other_bot(self):
        plan = scenario(TWO_BOTS.replace('kind = "walk_to_bot"\ntarget = "second"\nradius_m = 2.0',
                                         'kind = "face_bot"\ntarget = "second"'))
        actors = self.actors()
        play(plan, actors=actors, answers={"state": [{"level": "60"}]})
        self.assertAlmostEqual(actors["main"].body.turns[0], 0.1325, places=3)


class OptionTest(unittest.TestCase):
    def test_press_waits_after_its_actions(self):
        plan = scenario('[[step]]\nname = "gather"\nkind = "press"\nafter_s = 0.2\n'
                        'actions = [{ input = "e", at_s = 0.0, hold_s = 0.0 }]\n' + CHECK_LEVEL)
        self.assertEqual(plan.steps[0].press.after_s, 0.2)

    def test_a_walk_travel_step_takes_a_flat_point_in_any_run(self):
        plan = scenario('[[step]]\nname = "town"\nkind = "travel"\nmode = "walk"\n'
                        'to = [100.0, 0.0]\nradius_m = 3.0\n' + CHECK_LEVEL)
        records, _, _, display, body, _ = play(plan, answers={"state": [{"level": "60"}]})
        self.assertEqual(records[0].result, DONE)
        self.assertEqual(body.walks, [(100.0, 0.0, 3.0)])
        self.assertNotIn("!tp", " ".join(display.typed))
        with self.assertRaisesRegex(ScenarioError, "3 numbers"):
            scenario('[[step]]\nname = "town"\nkind = "travel"\n'
                     'to = [100.0, 0.0]\nradius_m = 3.0\n' + CHECK_LEVEL)

    def test_a_click_can_use_another_button(self):
        frame = Image.new("RGB", FRAME, BLACK)
        ImageDraw.Draw(frame).text((600, 300), "Mount Box", fill=WHITE,
                                   font=ImageFont.truetype(FONT, FONT_SIZE))
        plan = scenario('[[step]]\nname = "box"\nkind = "click_text"\ntext = "mount box"\n'
                        'timeout_s = 1.0\nbutton = 3\n' + CHECK_LEVEL)
        _, _, _, display, _, _ = play(plan, display=FakeDisplay(frame),
                                      answers={"state": [{"level": "60"}]})
        self.assertEqual(display.buttons, [3])


class GameMenuTest(unittest.TestCase):
    def test_an_open_game_menu_is_closed_before_the_setup(self):
        # Observed live 2026-12-10: a game menu left open took the bot's keys.
        frame = Image.new("RGB", FRAME, BLACK)
        frame.paste(gear_picture(), GEAR_BOX[:2])
        display = FakeDisplay(frame)
        play(scenario('setup = ["!god on"]\n' + CHECK_LEVEL), display=display,
             answers={"state": [{"level": "60"}]})
        self.assertEqual(display.inputs[0], ("tap", "Escape"))
        self.assertEqual(display.typed[0], "!god on")

    def test_an_open_screen_with_the_back_hint_is_closed(self):
        # Observed live 2026-12-10: a bag left open moved the chat panel; open screens show
        # "ESC Back" at the bottom right.
        frame = Image.new("RGB", FRAME, BLACK)
        ImageDraw.Draw(frame).text((1210, 694), "Back", fill=WHITE,
                                   font=ImageFont.truetype(FONT, FONT_SIZE))
        display = FakeDisplay(frame)
        play(scenario(CHECK_LEVEL), display=display, answers={"state": [{"level": "60"}]})
        self.assertIn(("tap", "Escape"), display.inputs)

    def test_no_menu_no_escape(self):
        display = FakeDisplay()
        play(scenario(CHECK_LEVEL), display=display, answers={"state": [{"level": "60"}]})
        self.assertNotIn(("tap", "Escape"), display.inputs)


class QuickClickTest(unittest.TestCase):
    def test_a_quick_click_step_uses_the_quick_click(self):
        # Observed live 2026-12-10: a held press on a bag item showed only its tooltip; a quick
        # click opened its Actions menu.
        frame = Image.new("RGB", FRAME, BLACK)
        ImageDraw.Draw(frame).text((600, 300), "Mount Box", fill=WHITE,
                                   font=ImageFont.truetype(FONT, FONT_SIZE))
        plan = scenario('[[step]]\nname = "box"\nkind = "click_text"\ntext = "mount box"\n'
                        'timeout_s = 1.0\nquick = true\n' + CHECK_LEVEL)
        _, _, _, display, _, _ = play(plan, display=FakeDisplay(frame),
                                      answers={"state": [{"level": "60"}]})
        self.assertEqual(display.clicks, [])
        self.assertEqual([move[0] for move in display.inputs], ["quick_click"])

    def test_quick_is_true_or_false(self):
        with self.assertRaisesRegex(ScenarioError, "quick"):
            scenario('[[step]]\nname = "box"\nkind = "click_text"\ntext = "x"\n'
                     'timeout_s = 1.0\nquick = "yes"\n' + CHECK_LEVEL)


class RegionTest(unittest.TestCase):
    def test_a_region_skips_matches_outside_it(self):
        # Observed live 2026-12-10: "Craft" matched "Craft Mod" above the CRAFT button.
        frame = Image.new("RGB", FRAME, BLACK)
        font = ImageFont.truetype(FONT, FONT_SIZE)
        ImageDraw.Draw(frame).text((700, 320), "Craft Mod", fill=WHITE, font=font)
        ImageDraw.Draw(frame).text((1000, 590), "CRAFT", fill=WHITE, font=font)
        plan = scenario('[[step]]\nname = "craft"\nkind = "click_text"\ntext = "craft"\n'
                        'timeout_s = 1.0\nregion = [920, 570, 290, 60]\n' + CHECK_LEVEL)
        _, _, _, display, _, _ = play(plan, display=FakeDisplay(frame),
                                      answers={"state": [{"level": "60"}]})
        self.assertEqual(len(display.clicks), 1)
        x, y = display.clicks[0][:2]
        self.assertGreater(x, 920)
        self.assertGreater(y, 570)

    def test_a_region_is_four_whole_numbers(self):
        with self.assertRaisesRegex(ScenarioError, "region"):
            scenario('[[step]]\nname = "c"\nkind = "click_text"\ntext = "x"\n'
                     'timeout_s = 1.0\nregion = [1, 2, 3]\n' + CHECK_LEVEL)


INTERACT = """
[[step]]
name = "station"
kind = "interact"
to = [10.0, 0.0]
text = "Engineering"
ring_m = 3.0
""" + CHECK_LEVEL


class InteractTest(unittest.TestCase):
    def test_interact_holds_e_where_the_prompt_shows(self):
        # Observed live 2026-12-10: the station's middle point stood behind the tent, with no
        # prompt; the prompt shows only on the side where the station is used.
        frame = Image.new("RGB", FRAME, BLACK)
        ImageDraw.Draw(frame).text((420, 480), "ENGINEERING", fill=WHITE,
                                   font=ImageFont.truetype(FONT, FONT_SIZE))
        records, _, _, display, body, _ = play(scenario(INTERACT), display=FakeDisplay(frame),
                                               answers={"state": [{"level": "60"}]})
        self.assertEqual(records[0].result, DONE)
        self.assertEqual(len(body.walks), 1)
        self.assertAlmostEqual(math.dist(body.walks[0][:2], (10.0, 0.0)), 3.0)
        self.assertEqual(len(body.turns), 1)
        self.assertIn(("hold", "e", 0.5), display.inputs)

    def test_interact_with_no_prompt_tries_the_ring_and_fails(self):
        records, _, _, display, body, _ = play(scenario(INTERACT))
        self.assertEqual(records[0].result, FAILED)
        self.assertIn("Engineering", records[0].reason)
        self.assertEqual(len(body.walks), 8)
        self.assertNotIn(("hold", "e", 0.5), display.inputs)


class RoleTest(unittest.TestCase):
    def test_role_bots_maps_the_first_role_and_the_named_ones(self):
        roles = ("main", "second")
        self.assertEqual(role_bots("testbot1", ["second=testbot2"], roles),
                         {"main": "testbot1", "second": "testbot2"})
        with self.assertRaisesRegex(ScenarioError, "second"):
            role_bots("testbot1", [], roles)
        with self.assertRaisesRegex(ScenarioError, "third"):
            role_bots("testbot1", ["second=testbot2", "third=testbot3"], roles)
        with self.assertRaisesRegex(ScenarioError, "role=bot"):
            role_bots("testbot1", ["testbot2"], roles)
        with self.assertRaisesRegex(ScenarioError, "two roles"):
            role_bots("testbot1", ["second=testbot1"], roles)

    def test_the_character_name_is_saved_and_loaded(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(load_character(Path(folder)))
            save_character(Path(folder), "Hcbottwo")
            self.assertEqual(load_character(Path(folder)), "Hcbottwo")
            with self.assertRaisesRegex(ScenarioError, "name"):
                save_character(Path(folder), "two words")


QUEST = """
setup = ["!questreset q_a", "!quest q_a"]
[[step]]
name = "walk the quest"
kind = "quest"
quest = "q_a"
check = { read = "queststate", args = "q_a", expect = { status = "done" } }
"""
NOT_RUNNING = {"status": "not running", "quest": "q_a"}
DONE_STATE = {"status": "done", "quest": "q_a"}


class QuestTest(unittest.TestCase):
    def test_go_and_talk_steps_are_walked_and_played(self):
        plans = [{"status": "running", "plan.t1": "go 10.0 0.0 0.0"},
                 {"status": "running", "plan.t2": "talk npc_a at 20.0 0.0 0.0"},
                 NOT_RUNNING]
        records, _, _, display, body, asker = play(
            scenario(QUEST), answers={"questplan": plans, "queststate": [DONE_STATE]})
        self.assertEqual(records[0].result, SERVER_ONLY)
        self.assertEqual(body.walks[0][:2], (10.0, 0.0))
        self.assertEqual(body.walks[1][:2], (20.0, 0.0))
        # The game misses an instant tap of `e` (Observed live 2026-12-09); the bot holds it.
        self.assertIn(("hold", "e", 0.5), display.inputs)
        self.assertEqual(asker.asked.count("!questplan q_a"), 3)

    def test_kill_turns_to_the_mob_nameplate_steps_and_swings(self):
        plans = [{"status": "running", "plan.t1": "kill CK_Boar_10WS10 1 at 5.0 0.0 0.0"},
                 NOT_RUNNING]
        display = FakeDisplay(frame_with_plates(("WILD BOAR", 845, 300, 155)))
        records, _, _, display, body, _ = play(
            scenario(QUEST), display=display,
            answers={"questplan": plans, "queststate": [DONE_STATE]})
        self.assertEqual(records[0].result, SERVER_ONLY)
        self.assertAlmostEqual(body.turns[0], heading_offset(845 + 155 / 2), places=2)
        self.assertIn(("hold", "w", 0.4), display.inputs)
        self.assertIn(("press", "mouse1"), display.inputs)

    def test_a_hunt_keeps_one_full_shot_and_a_small_record_of_each_look(self):
        # Observed 2026-12-10: a full 1280x720 PNG of each look made one quest run 211 MB.
        plans = [{"status": "running", "plan.t1": "kill CK_Boar_10WS10 1 at 5.0 0.0 0.0"},
                 NOT_RUNNING]
        looks = []
        play(scenario(QUEST), display=FakeDisplay(frame_with_plates(("WILD BOAR", 600, 300, 155))),
             answers={"questplan": plans, "queststate": [DONE_STATE]}, looks=looks)
        hunt = [(name, size) for name, size in looks if name.startswith("hunt")]
        self.assertEqual([name for name, size in hunt if size == FRAME], ["hunt-main.png"])
        records = [size for name, size in hunt if name.endswith(".jpg")]
        self.assertEqual(len(records), 30)
        self.assertEqual(set(records), {(FRAME[0] // 4, FRAME[1] // 4)})

    def test_a_plate_that_goes_out_of_view_is_looked_for_again(self):
        # Observed live 2026-12-10: a hit boar ran under the camera and its plate went; the hunt
        # ended though the boar lived.
        class SeenOnceDisplay(FakeDisplay):
            """Shows the plate to the first hunt look only."""

            def __init__(self, plate_frame):
                super().__init__()
                self.plate_frame = plate_frame

            def screenshot(self, path):
                frame = self.frame
                if path.name.startswith("hunt") and self.plate_frame is not None:
                    self.frame, self.plate_frame = self.plate_frame, None
                saved = super().screenshot(path)
                self.frame = frame
                return saved

        plans = [{"status": "running", "plan.t1": "kill CK_Boar_10WS10 1 at 5.0 0.0 0.0"},
                 NOT_RUNNING]
        display = SeenOnceDisplay(frame_with_plates(("WILD BOAR", 600, 300, 155)))
        records, _, _, _, body, _ = play(
            scenario(QUEST), display=display,
            answers={"questplan": plans, "queststate": [DONE_STATE]})
        self.assertEqual(records[0].result, SERVER_ONLY)
        self.assertEqual(len(body.turns), 1 + 8)

    def test_kill_with_no_mob_in_view_looks_round_and_fails(self):
        plans = [{"status": "running", "plan.t1": "kill CK_Boar_10WS10 1 at 5.0 0.0 0.0"}]
        records, _, _, display, body, _ = play(scenario(QUEST), answers={"questplan": plans})
        self.assertEqual(records[0].result, FAILED)
        self.assertIn("no CK_Boar_10WS10 seen", records[0].reason)
        self.assertEqual(len(body.turns), 8)
        self.assertNotIn(("press", "mouse1"), display.inputs)

    def test_a_plan_word_with_no_player_action_is_cannot_yet(self):
        plans = [{"status": "running", "plan.t1": "craft r_a at 1 2 3 station 1a"}]
        records, *_ = play(scenario(QUEST), answers={"questplan": plans})
        self.assertEqual(records[0].result, CANNOT_YET)
        self.assertIn("craft", records[0].reason)

    def test_the_first_playable_line_is_played(self):
        plans = [{"status": "running", "plan.t1": "item PorkT1 2 from the drop of Boar",
                  "plan.t2": "go 10.0 0.0 0.0"}, NOT_RUNNING]
        records, _, _, _, body, _ = play(
            scenario(QUEST), answers={"questplan": plans, "queststate": [DONE_STATE]})
        self.assertEqual(records[0].result, SERVER_ONLY)
        self.assertEqual(body.walks[0][:2], (10.0, 0.0))

    def test_a_plan_with_only_unplayable_lines_names_them(self):
        plans = [{"status": "running", "plan.t1": "item PorkT1 2 from the drop of Boar",
                  "plan.t2": "equip 1hSkinningKnifeT1 bag 3"}]
        records, *_ = play(scenario(QUEST), answers={"questplan": plans})
        self.assertEqual(records[0].result, CANNOT_YET)
        self.assertIn("item PorkT1", records[0].reason)
        self.assertIn("equip", records[0].reason)

    def test_a_plan_line_that_does_not_change_stops_the_quest(self):
        # Observed live 2026-12-10: unarmed swings at a boar camp never moved the kill line, and
        # the walk played it until the run was stopped.
        plans = [{"status": "running", "plan.t1": "kill Boar 1 at 5.0 0.0 0.0"}]
        display = FakeDisplay(frame_with_plates(("WILD BOAR", 600, 300, 155)))
        records, *_ = play(scenario(QUEST), display=display, answers={"questplan": plans})
        self.assertEqual(records[0].result, FAILED)
        self.assertIn("did not change after 3 tries: kill Boar 1 at 5.0 0.0 0.0",
                      records[0].reason)

    def test_a_quest_that_never_ends_is_too_long(self):
        plans = [{"status": "running", "plan.t1": "wait"}]
        records, *_ = play(scenario(QUEST), answers={"questplan": plans})
        self.assertEqual(records[0].result, FAILED)
        self.assertIn("too long", records[0].reason)


class ReportTest(unittest.TestCase):
    def test_scenario_report_table(self):
        records, *_ = play(scenario(TRAVEL), body=FakeBody(arrives=False),
                           answers={"where": [{"x": "80.0", "y": "0.0", "z": "30.0"}]})
        with tempfile.TemporaryDirectory() as folder:
            run_file = Path(folder) / "run.jsonl"
            head = {"kind": "scenario", "scenario": "test", "travel": "teleport",
                    "bots": {"main": "hcbot99"},
                    "started_utc": "20261209T000000Z", "trace_log": "t.log", "client_log": "c.log"}
            lines = [json.dumps(head)] + [json.dumps(asdict(record)) for record in records]
            run_file.write_text("\n".join(lines) + "\n")
            text = report.report(run_file)
        self.assertIn("lead, never proof", text)
        self.assertIn("the client side is not checked yet", text)
        self.assertIn("| go | main | travel | failed | no path, then bad landing at 80.0 0.0 30.0 "
                      "| 80.0 0.0 30.0 |", text)
        self.assertIn("- failed: 1", text)


if __name__ == "__main__":
    unittest.main()
