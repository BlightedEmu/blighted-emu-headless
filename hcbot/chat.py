# SPDX-License-Identifier: AGPL-3.0-or-later
"""Chat: say a line, and read the server's answers to the game master read lines.

The answer forms are the ones the server writes in the System channel (Observed in the server's
game master chat code and its tests, 2026-12-09):

    !where       0.0 10.0 50.0
    !state       state level 1 xp 0 coins 0 faction 0 pvp off inn none mount foot quests 0 done 0
    !queststate  running <id> | finished <id>: waits for its turn-in[ at <npc>] | done <id>
                 | not taken <id>[: <why>]; a running or finished quest adds
                 step <task> <progress> <kind> lines
    !questplan   plan <step> <rest> lines | not running <id>
    !sheet       sheet <part> <key>:<value>,<key>:<value> | sheet <part> none, one line per part

Each parser takes the new chat lines after a read line (other chat lines may be among them) and
gives a flat answer, or None while the answer is not (fully) there.
"""

from __future__ import annotations

import re
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy
from PIL import Image

from .display import VirtualDisplay
from .screen import Box, TextLine, capture, find_picture, load_picture, read_text

CHAT_KEY = "Return"
CLOSE_KEY = "Escape"
COMMAND_PREFIX = "!"
CHAT_OPEN_S = 0.5
CHAT_SENT_S = 1.0
ASK_TIMEOUT_S = 15.0
READ_AGAIN_S = 0.3

# The chat panel (Observed 2026-12-09, notes/findings/2026-12-09-screen-reading.md). It shows only
# while the chat input is open. Short, its arrow button is at (393, 367); a click on it makes the
# panel tall, with the arrow button at (393, 17), until chat closes. The panel state is read from
# the arrow button's picture (the header text over the sky read badly). The text column of the
# tall panel starts right of the line icons; System answers are red rows, each message followed
# by a dim "[System]" row that the text read drops.
SHORT_BUTTON_PICTURE = "chat-short-button"
SHORT_BUTTON_REGION = Box(370, 350, 50, 45)
TALL_BUTTON_PICTURE = "chat-tall-button"
TALL_BUTTON_REGION = Box(370, 0, 50, 45)
GROW_BUTTON = (393, 367)
CHAT_PANEL = Box(84, 28, 312, 540)
# A System row is found by its red pixels (text about (228, 90, 90)); the scene behind the panel
# changes, so the panel is read one red row at a time (Observed, same note).
RED_MIN_LEVEL = 150
RED_OVER_OTHERS = 60
ROW_MIN_RED_PIXELS = 3
ROW_MIN_HEIGHT_PX = 4
ROW_MARGIN_PX = 3
# Keep every word of a panel row: OCR gave the right end of a wrapped row confidence 0 and the
# row lost it (Observed live 2026-12-10). The solid panel (see README) keeps noise words out.
PANEL_MIN_CONFIDENCE = 0.0
RED, GREEN, BLUE = 0, 1, 2
# Each ask first says `!echo <mark>` (server: answers with the text, changes nothing) and takes
# only the rows after that mark row; old rows, read again with small letter errors (Observed:
# "factlon", "leve!") or repeated on a full panel, are never taken as new. A mark is a word and
# digits, which the row read gets right (Observed: the `!where` numbers).
ECHO = "echo"
MARK_WORD = "mark"
MARK_DIGITS = 8
# Rows of one message are about 17 px apart, messages about 41 px apart.
MESSAGE_GAP_PX = 27
# A row that ends this far right was wrapped inside a word ("SoldierArch" / "etypeHands").
WRAP_RIGHT_MIN_X = 380
NO_ANSWER = "no answer"
NOT_READ = "not read"
NO_MARK = "no mark"

Answer = dict[str, str]
Parser = Callable[[list[str]], "Answer | None"]

NUMBER = r"-?\d+(?:\.\d+)?"
WHERE_LINE = re.compile(rf"^({NUMBER}) ({NUMBER}) ({NUMBER})$")
STATE_WORD = "state"
STATE_KEYS = ("level", "xp", "coins", "faction", "pvp", "inn", "mount", "quests", "done")
RUNNING = "running"
FINISHED = "finished"
DONE = "done"
NOT_TAKEN = "not taken"
NOT_RUNNING = "not running"
STEP_WORD = "step"
PLAN_WORD = "plan"
# OCR faults seen in one plan row over reads (Observed live 2026-12-10): "pian" for "plan" and
# "kili" for "kill" in a step id (the chat font draws l, i and 1 alike), and a false space after
# an underscore of a step id. A plan key keeps its step id with those letters folded; only the
# key's `plan.` prefix is read.
LOOK_ALIKE = str.maketrans("i1|I", "llll")
FALSE_SPACE_AFTER_UNDERSCORE = re.compile(r"_ +")
# Quote marks of a plan line read as `*`, `"` or `”` from read to read (Observed live
# 2026-12-10); a plan line keeps none of them, with the spaces OCR put after them.
PLAN_QUOTE_NOISE = re.compile(r"[\"“”'‘’`*] *")
# A tier id read with a false space before its digit ("KnifeT 1" for "KnifeT1", Observed live
# 2026-12-10). Plan words never put a capital letter right before a lone count.
FALSE_SPACE_IN_TIER = re.compile(r"(?<=[A-Z]) (?=\d)")
TURN_IN_WAIT = "waits for its turn-in"
TURN_IN_AT = " at "
REASON_MARK = ": "
SHEET_WORD = "sheet"
SHEET_PARTS = ("attributes", "points", "masteries", "worn", "camp", "storage")
SHEET_NONE = "none"
SHEET_ENTRIES = ","
SHEET_PAIR = ":"


def say(display: VirtualDisplay, line: str) -> None:
    """Opens chat, types `line` and sends it."""
    display.tap(CHAT_KEY)
    time.sleep(CHAT_OPEN_S)
    display.type_text(line)
    display.tap(CHAT_KEY)
    time.sleep(CHAT_SENT_S)


class ChatError(Exception):
    """The chat panel could not be read."""


@dataclass(frozen=True)
class Asked:
    line: str
    lines: list[str]
    answer: "Answer | None"
    reason: str


def panel_messages(rows: list[TextLine]) -> list[str]:
    """The messages of the panel's text rows, top to bottom. A message whose first row is at the
    panel top may be cut, so it is left out."""
    messages: list[list[TextLine]] = []
    for line in sorted(rows, key=lambda line: line.box.y):
        if messages and line.box.y - messages[-1][-1].box.y < MESSAGE_GAP_PX:
            messages[-1].append(line)
        else:
            messages.append([line])
    if messages and messages[0][0].box.y < CHAT_PANEL.y + MESSAGE_GAP_PX:
        messages = messages[1:]
    joined = []
    for message in messages:
        text = message[0].text
        for before, line in zip(message, message[1:]):
            wrapped = before.box.x + before.box.width >= WRAP_RIGHT_MIN_X
            text += ("" if wrapped else " ") + line.text
        joined.append(text)
    return joined


def red_bands(image: Image.Image, region: Box) -> list[tuple[int, int]]:
    """The top and bottom (full-image y) of each band of rows with red text in `region`."""
    box = (region.x, region.y, region.x + region.width, region.y + region.height)
    pixels = numpy.asarray(image.convert("RGB").crop(box)).astype(int)
    red = pixels[..., RED]
    others = numpy.maximum(pixels[..., GREEN], pixels[..., BLUE])
    counts = ((red >= RED_MIN_LEVEL) & (red - others >= RED_OVER_OTHERS)).sum(axis=1)
    bands, start = [], None
    for y, count in enumerate(list(counts) + [0]):
        if count >= ROW_MIN_RED_PIXELS and start is None:
            start = y
        elif count < ROW_MIN_RED_PIXELS and start is not None:
            if y - start >= ROW_MIN_HEIGHT_PX:
                bands.append((region.y + start, region.y + y))
            start = None
    return bands


def panel_rows(image: Image.Image) -> list[TextLine]:
    """The red text rows of the tall chat panel, each read on its own."""
    rows = []
    for top, bottom in red_bands(image, CHAT_PANEL):
        band = Box(
            CHAT_PANEL.x,
            top - ROW_MARGIN_PX,
            CHAT_PANEL.width,
            bottom - top + 2 * ROW_MARGIN_PX,
        )
        lines = read_text(image, band, single_line=True, min_confidence=PANEL_MIN_CONFIDENCE)
        if lines:
            rows.append(
                TextLine(
                    text=" ".join(line.text for line in lines),
                    box=Box(
                        min(line.box.x for line in lines),
                        top,
                        max(line.box.x + line.box.width for line in lines)
                        - min(line.box.x for line in lines),
                        bottom - top,
                    ),
                    confidence=min(line.confidence for line in lines),
                )
            )
    return rows


def read_panel(display: VirtualDisplay, path: Path) -> list[str]:
    """Opens chat, makes the panel tall, reads its messages and closes chat."""
    display.tap(CHAT_KEY)
    time.sleep(CHAT_OPEN_S)
    try:
        image = capture(display, path)
        if find_picture(image, load_picture(SHORT_BUTTON_PICTURE), SHORT_BUTTON_REGION):
            display.click(*GROW_BUTTON)
            time.sleep(CHAT_OPEN_S)
            image = capture(display, path)
        if not find_picture(image, load_picture(TALL_BUTTON_PICTURE), TALL_BUTTON_REGION):
            raise ChatError(f"the tall chat panel did not show ({path})")
    finally:
        display.tap(CLOSE_KEY)
    return panel_messages(panel_rows(image))


def new_mark() -> str:
    return f"{MARK_WORD} {secrets.randbelow(10 ** MARK_DIGITS):0{MARK_DIGITS}d}"


def rows_after_mark(rows: list[str], mark: str) -> list[str] | None:
    """The rows after the last row that is `mark`, or None when no row is `mark`."""
    for index in range(len(rows) - 1, -1, -1):
        if rows[index].strip() == mark:
            return rows[index + 1:]
    return None


def ask(
    display: VirtualDisplay,
    read: str,
    shots: Path,
    args: str = "",
    timeout_s: float = ASK_TIMEOUT_S,
    panel: Callable[[VirtualDisplay, Path], list[str]] = read_panel,
    mark: str | None = None,
) -> Asked:
    """Says `!echo <mark>`, then the read line `!<read> [args]`, and waits for its parsed answer
    in the rows after the mark. Two panel reads in a row must give the same parsed answer: each
    read is compared with the one before it."""
    parse = PARSERS[read]
    mark = mark or new_mark()
    line = " ".join(part for part in (COMMAND_PREFIX + read, args) if part)
    reads = 0

    def next_read() -> list[str] | None:
        nonlocal reads
        reads += 1
        return rows_after_mark(panel(display, shots / f"ask-{read}-{reads}.png"), mark)

    say(display, f"{COMMAND_PREFIX}{ECHO} {mark}")
    say(display, line)
    deadline = time.monotonic() + timeout_s
    marked = unsure = False
    seen: list[str] = []
    before = next_read()
    before_answer = parse(before) if before is not None else None
    while True:
        time.sleep(READ_AGAIN_S)
        rows = next_read()
        answer = parse(rows) if rows is not None else None
        marked = marked or before is not None or rows is not None
        if answer is not None and answer == before_answer:
            return Asked(line=line, lines=rows, answer=answer, reason="")
        if rows is not None and rows == before:
            seen = rows
        elif before is not None or rows is not None:
            unsure = True
        if time.monotonic() >= deadline:
            break
        before, before_answer = rows, answer
    reason = NOT_READ if unsure else (NO_ANSWER if marked else NO_MARK)
    return Asked(line=line, lines=seen, answer=None, reason=reason)


def parse_where(lines: list[str]) -> Answer | None:
    for line in lines:
        match = WHERE_LINE.match(line.strip())
        if match:
            return {"x": match[1], "y": match[2], "z": match[3]}
    return None


def parse_state(lines: list[str]) -> Answer | None:
    for line in lines:
        words = line.split()
        if not words or words[0] != STATE_WORD:
            continue
        pairs = dict(zip(words[1::2], words[2::2]))
        if all(key in pairs for key in STATE_KEYS):
            return {key: pairs[key] for key in STATE_KEYS}
    return None


def _quest_head(line: str) -> Answer | None:
    for status in (NOT_TAKEN, FINISHED, RUNNING, DONE):
        if not line.startswith(status + " "):
            continue
        rest = line[len(status) + 1:]
        quest, _, reason = rest.partition(REASON_MARK)
        answer = {"status": status, "quest": quest.strip()}
        if status == NOT_TAKEN and reason:
            answer["why"] = reason
        if status == FINISHED and TURN_IN_AT in reason:
            answer["turn_in"] = reason.split(TURN_IN_AT, 1)[1].strip()
        if status == FINISHED and TURN_IN_WAIT not in reason:
            return None
        return answer
    return None


def parse_queststate(lines: list[str]) -> Answer | None:
    answer = None
    for line in lines:
        line = line.strip()
        if answer is None:
            answer = _quest_head(line)
            continue
        words = line.split(maxsplit=2)
        if len(words) == 3 and words[0] == STEP_WORD:
            answer[f"{STEP_WORD}.{words[1]}"] = words[2]
    return answer


def _same_word(seen: str, word: str) -> bool:
    """`seen` is `word`, with the letters OCR mixes up taken as one."""
    return seen.translate(LOOK_ALIKE) == word.translate(LOOK_ALIKE)


def parse_questplan(lines: list[str]) -> Answer | None:
    answer: Answer = {}
    for line in lines:
        line = line.strip()
        if line.startswith(NOT_RUNNING + " "):
            return {"status": NOT_RUNNING, "quest": line[len(NOT_RUNNING) + 1:].strip()}
        line = PLAN_QUOTE_NOISE.sub("", FALSE_SPACE_AFTER_UNDERSCORE.sub("_", line))
        line = FALSE_SPACE_IN_TIER.sub("", line)
        words = line.split(maxsplit=2)
        if len(words) == 3 and _same_word(words[0], PLAN_WORD):
            answer["status"] = RUNNING
            answer[f"{PLAN_WORD}.{words[1].translate(LOOK_ALIKE)}"] = words[2]
    return answer or None


def parse_sheet(lines: list[str]) -> Answer | None:
    answer: Answer = {}
    seen = set()
    for line in lines:
        words = line.split(maxsplit=2)
        if len(words) != 3 or words[0] != SHEET_WORD or words[1] not in SHEET_PARTS:
            continue
        # Sheet entries hold no spaces; OCR puts false ones into wrapped rows (Observed live
        # 2026-12-10).
        part, entries = words[1], "".join(words[2].split())
        seen.add(part)
        if entries == SHEET_NONE:
            continue
        for entry in entries.split(SHEET_ENTRIES):
            key, _, value = entry.partition(SHEET_PAIR)
            answer[f"{part}.{key}"] = value
    return answer if seen == set(SHEET_PARTS) else None


PARSERS: dict[str, Parser] = {
    "where": parse_where,
    "state": parse_state,
    "queststate": parse_queststate,
    "questplan": parse_questplan,
    "sheet": parse_sheet,
}
