# SPDX-License-Identifier: AGPL-3.0-or-later
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from hcbot.chat import (
    CHAT_PANEL,
    PARSERS,
    ask,
    panel_messages,
    panel_rows,
    new_mark,
    parse_questplan,
    parse_queststate,
    parse_sheet,
    parse_state,
    parse_where,
    rows_after_mark,
)
from hcbot.screen import Box, TextLine

STATE_LINE = "state level 1 xp 0 coins 0 faction 0 pvp off inn none mount foot quests 0 done 0"
SHEET_LINES = [
    "sheet attributes none",
    "sheet points none",
    "sheet masteries sword:20",
    "sheet worn chest:item_1",
    "sheet camp none",
    "sheet storage none",
]


class MarkTest(unittest.TestCase):
    MARK = "mark 48291374"

    def test_rows_after_the_mark(self):
        rows = ["1.0 2.0 3.0", self.MARK, "1.0 2.0 3.0"]
        self.assertEqual(rows_after_mark(rows, self.MARK), ["1.0 2.0 3.0"])

    def test_the_last_mark_counts_and_an_old_mark_does_not(self):
        old_mark = "mark 48291375"
        rows = [self.MARK, "a", old_mark, "b"]
        self.assertEqual(rows_after_mark(rows, self.MARK), ["a", old_mark, "b"])
        self.assertIsNone(rows_after_mark(["a", old_mark, "b"], self.MARK))

    def test_repeated_answers_on_a_full_panel_are_told_apart(self):
        where = "1.0 2.0 3.0"
        rows = [where] * 11 + [self.MARK, where]
        self.assertEqual(rows_after_mark(rows, self.MARK), [where])

    def test_a_new_mark_is_unique_and_reads_as_words_and_digits(self):
        marks = {new_mark() for _ in range(50)}
        self.assertEqual(len(marks), 50)
        for mark in marks:
            word, number = mark.split()
            self.assertEqual(word, "mark")
            self.assertTrue(number.isdigit())


class ParserTest(unittest.TestCase):
    def test_parse_where(self):
        self.assertEqual(parse_where(["0.0 10.0 50.0"]), {"x": "0.0", "y": "10.0", "z": "50.0"})
        self.assertIsNone(parse_where(["Done."]))

    def test_parse_state(self):
        answer = parse_state([STATE_LINE])
        self.assertEqual(answer["level"], "1")
        self.assertEqual(answer["mount"], "foot")
        self.assertEqual(answer["pvp"], "off")

    def test_parse_queststate_running_with_steps(self):
        lines = ["running q_state", 'step s_emote 0 NotRun("TaskPerformEmote")']
        self.assertEqual(
            parse_queststate(lines),
            {"status": "running", "quest": "q_state",
             "step.s_emote": '0 NotRun("TaskPerformEmote")'},
        )

    def test_parse_queststate_finished_and_not_taken(self):
        finished = parse_queststate(["finished q_a: waits for its turn-in at npc_b"])
        self.assertEqual(finished["status"], "finished")
        self.assertEqual(finished["quest"], "q_a")
        self.assertEqual(finished["turn_in"], "npc_b")
        not_taken = parse_queststate(["not taken q_a: level too low"])
        self.assertEqual(not_taken["status"], "not taken")
        self.assertEqual(not_taken["why"], "level too low")
        self.assertEqual(parse_queststate(["done q_a"]), {"status": "done", "quest": "q_a"})

    def test_parse_questplan(self):
        self.assertEqual(
            parse_questplan(["plan s_emote stop Broken: x"]),
            {"status": "running", "plan.s_emote": "stop Broken: x"},
        )
        self.assertEqual(
            parse_questplan(["not running q_other"]),
            {"status": "not running", "quest": "q_other"},
        )

    def test_parse_questplan_reads_ocr_faults_the_same(self):
        # Observed live 2026-12-10: reads of one row gave "pian" for "plan", "kili" and "kiil"
        # for "kill" in the step id, and a false space after an underscore of the step id.
        line = "plan 12_boarfeast_01_kill_1_Boar kill CK_Boar_10WS10 1 at 6088.6 834.6 129.3"
        want = parse_questplan([line])
        self.assertEqual(list(want.values())[-1], "kill CK_Boar_10WS10 1 at 6088.6 834.6 129.3")
        self.assertEqual(parse_questplan([line.replace("plan", "pian", 1)]), want)
        self.assertEqual(parse_questplan([line.replace("1_Boar", "1_ Boar", 1)]), want)
        self.assertEqual(parse_questplan([line.replace("01_kill", "01_kiil", 1)]), want)

    def test_parse_questplan_drops_quote_marks_ocr_changes(self):
        # Observed live 2026-12-10: the quotes of one row read as `*` and `”` over reads.
        star = parse_questplan(['plan s_2 event 1 Equipped(*1hSkinningKnifeT1")'])
        curly = parse_questplan(['plan s_2 event 1 Equipped(” 1hSkinningKnifeT1")'])
        self.assertEqual(star, curly)
        self.assertEqual(list(star.values())[-1], "event 1 Equipped(1hSkinningKnifeT1)")
        # Observed live 2026-12-10: "KnifeT1" read as "KnifeT 1" every other read.
        self.assertEqual(parse_questplan(['plan s_2 event 1 Equipped(*1hSkinningKnifeT 1")']),
                         star)
        self.assertEqual(list(parse_questplan(["plan s_1 kill CK_Boar_10WS10 1 at 1 2 3"])
                              .values())[-1], "kill CK_Boar_10WS10 1 at 1 2 3")

    def test_parse_sheet_waits_for_every_part(self):
        self.assertIsNone(parse_sheet(SHEET_LINES[:5]))
        answer = parse_sheet(SHEET_LINES)
        self.assertEqual(answer["worn.chest"], "item_1")
        self.assertEqual(answer["masteries.sword"], "20")
        self.assertFalse(any(key.startswith("camp.") for key in answer))

    def test_parse_sheet_drops_false_spaces_in_entries(self):
        # Observed live 2026-12-10: OCR put spaces into a wrapped row ("etypeF eet, 33:2hAxeT2");
        # sheet entries hold no spaces.
        lines = [line for line in SHEET_LINES if not line.startswith("sheet worn")]
        answer = parse_sheet(lines + ["sheet worn 4:SoldierArchetypeF eet, 33:2hAxeT2"])
        self.assertEqual(answer["worn.4"], "SoldierArchetypeFeet")
        self.assertEqual(answer["worn.33"], "2hAxeT2")

    def test_parsers_skip_other_chat_lines(self):
        self.assertEqual(parse_where(["hello there", "1.5 2.5 3.5"])["z"], "3.5")

    def test_parsers_refuse_not_here(self):
        for name, parse in PARSERS.items():
            with self.subTest(name):
                self.assertIsNone(parse(["That player is not on this server."]))


def row(x: int, y: int, right: int, text: str) -> TextLine:
    return TextLine(text=text, box=Box(x, y, right - x, 8), confidence=90.0)


class PanelTest(unittest.TestCase):
    # Rows as read from the tall panel (Observed, shot chat-i.png): rows of one message are
    # about 17 px apart, messages about 41 px apart; a row that reaches the right edge wraps
    # inside a word.
    ROWS = [
        row(88, 180, 193, "7292.9 3120.0 43.4"),
        row(88, 221, 371, "state level 3 xp 550 coins 0 faction 0 pvp off inn"),
        row(88, 239, 285, "none mount foot quests 1 done 1"),
        row(87, 362, 384, "sheet masteries 12:150,Mining:12991,Smelting:126"),
        row(88, 379, 243, "81,Weaponsmithing:11995"),
    ]

    def test_rows_group_into_messages(self):
        self.assertEqual(
            panel_messages(self.ROWS),
            [
                "7292.9 3120.0 43.4",
                "state level 3 xp 550 coins 0 faction 0 pvp off inn none mount foot quests 1 done 1",
                "sheet masteries 12:150,Mining:12991,Smelting:12681,Weaponsmithing:11995",
            ],
        )

    def test_a_message_cut_at_the_panel_top_is_left_out(self):
        cut = [row(88, CHAT_PANEL.y + 2, 200, "etypeFeet")] + self.ROWS
        self.assertEqual(panel_messages(cut)[0], "7292.9 3120.0 43.4")


CHAT_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
CHAT_FONT_SIZE = 11
SYSTEM_RED = (228, 90, 90)
SYSTEM_LABEL = (69, 64, 51)
PANEL_DARK = (40, 34, 30)


class PanelImageTest(unittest.TestCase):
    def test_panel_rows_read_red_messages_and_skip_the_labels(self):
        font = ImageFont.truetype(CHAT_FONT, CHAT_FONT_SIZE)
        image = Image.new("RGB", (1280, 720), PANEL_DARK)
        draw = ImageDraw.Draw(image)
        draw.text((88, 180), "7292.9 3120.0 43.4", fill=SYSTEM_RED, font=font)
        draw.text((88, 197), "[System]", fill=SYSTEM_LABEL, font=font)
        draw.text((88, 221), "sheet camp none", fill=SYSTEM_RED, font=font)
        draw.text((88, 238), "[System]", fill=SYSTEM_LABEL, font=font)
        self.assertEqual(
            panel_messages(panel_rows(image)), ["7292.9 3120.0 43.4", "sheet camp none"]
        )


class FakePanel:
    """Panel reads in order; the last one repeats."""

    def __init__(self, reads):
        self.reads = list(reads)

    def __call__(self, display, path):
        return self.reads.pop(0) if len(self.reads) > 1 else self.reads[0]


class FakeChatDisplay:
    def __init__(self):
        self.typed = []

    def tap(self, key):
        pass

    def type_text(self, text):
        self.typed.append(text)


class AskTest(unittest.TestCase):
    MARK = "mark 11112222"

    def ask(self, reads, timeout_s=1.0, read="where", args=""):
        display = FakeChatDisplay()
        with tempfile.TemporaryDirectory() as folder:
            asked = ask(display, read, Path(folder), args=args, timeout_s=timeout_s,
                        panel=FakePanel(reads), mark=self.MARK)
        return display, asked

    def test_ask_says_the_mark_then_the_line_and_reads_after_the_mark(self):
        answer = ["1.0 2.0 3.0", self.MARK, "1.0 2.0 3.0"]
        display, asked = self.ask([answer, answer])
        self.assertEqual(display.typed, ["!echo " + self.MARK, "!where"])
        self.assertEqual(asked.answer, {"x": "1.0", "y": "2.0", "z": "3.0"})
        self.assertEqual(asked.lines, ["1.0 2.0 3.0"])

    def test_ask_with_no_mark_on_the_panel_is_no_mark(self):
        _, asked = self.ask([["1.0 2.0 3.0"]])
        self.assertIsNone(asked.answer)
        self.assertEqual(asked.reason, "no mark")

    def test_ask_times_out_with_no_answer(self):
        _, asked = self.ask([["x", self.MARK]])
        self.assertIsNone(asked.answer)
        self.assertEqual(asked.reason, "no answer")

    def test_ask_needs_two_reads_to_agree(self):
        reads = [[self.MARK, "4.0 5.0 6.0"], [self.MARK, "4.0 5.0 7.0"]] * 20
        _, asked = self.ask(reads)
        self.assertIsNone(asked.answer)
        self.assertEqual(asked.reason, "not read")

    def test_two_reads_in_a_row_agree_across_the_poll(self):
        # Observed live 2026-12-09: reads 2 and 3 agreed, 1 and 4 did not (an OCR change in one
        # row); fixed pairs (1, 2), (3, 4) never matched.
        good = [self.MARK, "4.0 5.0 6.0"]
        reads = [[self.MARK, "4.0 5.0 7.0"], good, good, [self.MARK, "4.0 5.0 8.0"]]
        _, asked = self.ask(reads, timeout_s=5.0)
        self.assertEqual(asked.answer, {"x": "4.0", "y": "5.0", "z": "6.0"})

    def test_two_reads_with_the_same_answer_agree(self):
        lines = [line for line in SHEET_LINES if not line.startswith("sheet worn")]
        first = [self.MARK] + lines + ["sheet worn 4:SoldierArchetypeF eet,33:2hAxeT2"]
        second = [self.MARK] + lines + ["sheet worn 4:SoldierArchetypeFeet,33:2hAxeT2"]
        _, asked = self.ask([first, second] * 20, read="sheet")
        self.assertEqual(asked.answer["worn.4"], "SoldierArchetypeFeet")

    def test_ask_passes_words_after_the_command(self):
        display, _ = self.ask([["x"]], timeout_s=0.0, read="queststate", args="q_a")
        self.assertEqual(display.typed, ["!echo " + self.MARK, "!queststate q_a"])


if __name__ == "__main__":
    unittest.main()
