# SPDX-License-Identifier: AGPL-3.0-or-later
import unittest

from hcbot.quest import PlanAction, parse_plan_action, plan_actions


class PlanActionTest(unittest.TestCase):
    def test_go_has_its_place_first(self):
        self.assertEqual(parse_plan_action("go 7300.5 3120.0 44.1 territory 2"),
                         PlanAction("go", (7300.5, 3120.0, 44.1), "go 7300.5 3120.0 44.1 territory 2"))

    def test_talk_kill_item_and_use_have_their_place_after_at(self):
        self.assertEqual(parse_plan_action("talk 12_Aelstrom at 1.0 2.0 3.0").place, (1.0, 2.0, 3.0))
        self.assertEqual(parse_plan_action("kill Boar 3 at 4.0 5.0 6.0 within 20").place,
                         (4.0, 5.0, 6.0))
        self.assertEqual(parse_plan_action("item Wood 2 node Tree from nodes at 7 8 9").place,
                         (7.0, 8.0, 9.0))
        self.assertEqual(parse_plan_action("use Lever 1a2b 1 at 1 1 1").word, "use")

    def test_a_line_with_no_place(self):
        self.assertIsNone(parse_plan_action("talk 12_Aelstrom").place)
        self.assertEqual(parse_plan_action("wait").word, "wait")

    def test_the_plan_lines_of_an_answer_in_order(self):
        answer = {"status": "running", "plan.t2": "wait", "plan.t1": "go 1 2 3"}
        self.assertEqual([action.word for action in plan_actions(answer)], ["wait", "go"])
        self.assertEqual(plan_actions({"status": "not running", "quest": "q"}), [])

    def test_an_item_line_has_no_place(self):
        # Server fact: the source of an item line is free text with no place.
        self.assertIsNone(parse_plan_action("item PorkT1 2 from the drop of Boar").place)


if __name__ == "__main__":
    unittest.main()
