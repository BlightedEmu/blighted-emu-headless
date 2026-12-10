# SPDX-License-Identifier: AGPL-3.0-or-later
"""The plan lines of a running quest, as the server's `!questplan` answers them.

One answer line per waiting step: `plan <task> <what>` (hcbot.chat.parse_questplan keeps
`plan.<task>` = `<what>`). The first word of `<what>` says what the step needs, and its place
comes as `at x y z` (talk, kill, item, use, ...) or right after the word (go). Read from the
server's GM answers as facts (emulator README, `!questplan`); the bot plays each step with keys
and mouse (hcbot.scenario, the `quest` kind).
"""

from __future__ import annotations

from dataclasses import dataclass

from .chat import PLAN_WORD, Answer

AT = "at"
GO = "go"
PLACE_WORDS = 3
PLAN_KEY_PREFIX = PLAN_WORD + "."


@dataclass(frozen=True)
class PlanAction:
    word: str
    place: tuple[float, float, float] | None
    text: str


def _place(words: list[str]) -> tuple[float, float, float] | None:
    if len(words) < PLACE_WORDS:
        return None
    try:
        x, y, z = (float(word) for word in words[:PLACE_WORDS])
    except ValueError:
        return None
    return x, y, z


def parse_plan_action(text: str) -> PlanAction:
    words = text.split()
    word = words[0] if words else ""
    if word == GO:
        place = _place(words[1:])
    else:
        place = next(
            (found for index, part in enumerate(words)
             if part == AT and (found := _place(words[index + 1:])) is not None),
            None,
        )
    return PlanAction(word, place, text)


def plan_actions(answer: Answer) -> list[PlanAction]:
    """The plan lines of a `!questplan` answer in answer order; empty when the quest is not
    running."""
    return [parse_plan_action(value) for key, value in answer.items()
            if key.startswith(PLAN_KEY_PREFIX)]
