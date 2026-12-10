# SPDX-License-Identifier: AGPL-3.0-or-later
"""The report of one run: for a move-list run, each client correction in each step's window; for
a scenario run, the result of each step (hcbot.scenario).

It reads the run file (hcbot.movelist records) and the client log of the same game run
(hcbot/frida/client.js lines). A pull (PULL line) or a take-over (a TAKEOVER line with a higher
count: the client copied the server state and replayed its inputs) inside a step's window is a
difference to report. A bot report is a lead, never proof: the user's live play is the pass mark.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from .scenario import RESULTS, SCENARIO, SERVER_ONLY

MS_PER_S = 1000
PULL = "PULL"
TAKEOVER = "TAKEOVER"
LIMITS = "LIMITS"
# The retail client's own-movement correction limits (build 25810808; the field names of
# hcbot/frida/client.js). Observed: the retail NewWorld.exe defaults (notes/findings).
RETAIL_LIMITS = {
    "threshold": 0.01,
    "idle_vertical": 0.5,
    "idle_horizontal": 0.3,
    "per_missed_state": 0.4,
    "max_missed_states": 5,
    "full": 1.0,
    "failed_before_snap": 4,
    "physical_fraction": 0.5,
}
LIMIT_TOLERANCE = 1e-6
DISTANCE_DECIMALS = 3
UNKNOWN = "?"
LEAD = "A bot report is a lead, never proof. The user's live play is the pass mark."
SERVER_ONLY_MEANING = (
    f"`{SERVER_ONLY}`: the server answer is right; the client side is not checked yet."
)


@dataclass(frozen=True)
class ClientLine:
    kind: str
    utc_ms: int
    values: dict[str, str]


@dataclass(frozen=True)
class StepReport:
    name: str
    pulls: int
    largest_pull_m: float
    largest_gap_m: float
    takeovers: int
    snap_fails: int

    @property
    def has_difference(self) -> bool:
        return self.pulls > 0 or self.takeovers > 0


def parse_client_line(text: str) -> ClientLine | None:
    """A line of the client log: `<pid> <KIND> key=value ...`; None for any other line."""
    words = text.split()
    if len(words) < 3 or words[1] not in (PULL, TAKEOVER, LIMITS):
        return None
    values = dict(word.split("=", 1) for word in words[2:] if "=" in word)
    if "utc_ms" not in values:
        return None
    return ClientLine(kind=words[1], utc_ms=int(values["utc_ms"]), values=values)


def read_client_log(path: Path) -> list[ClientLine]:
    lines = (parse_client_line(text) for text in path.read_text().splitlines())
    return [line for line in lines if line is not None]


def vector_length(text: str) -> float:
    """The length of an `x,y,z` value; NaN when a part is not readable."""
    try:
        return math.hypot(*(float(part) for part in text.split(",")))
    except ValueError:
        return math.nan


def limits_are_retail(lines: list[ClientLine]) -> bool | None:
    """True when every LIMITS line has the retail values; None when the log has none."""
    limits = [line for line in lines if line.kind == LIMITS]
    if not limits:
        return None
    for line in limits:
        for name, retail in RETAIL_LIMITS.items():
            try:
                if abs(float(line.values.get(name, UNKNOWN)) - retail) > LIMIT_TOLERANCE:
                    return False
            except ValueError:
                return False
    return True


def _count(line: ClientLine, name: str) -> int:
    try:
        return int(line.values[name])
    except (KeyError, ValueError):
        return 0


def step_report(record: dict, lines: list[ClientLine]) -> StepReport:
    start_ms = record["start_unix"] * MS_PER_S
    end_ms = record["end_unix"] * MS_PER_S
    inside = [line for line in lines if start_ms <= line.utc_ms <= end_ms]
    pulls = [line for line in inside if line.kind == PULL]
    takeover_lines = [line for line in lines if line.kind == TAKEOVER]
    before = [line for line in takeover_lines if line.utc_ms < start_ms]
    base = _count(before[-1], "takeovers") if before else 0
    during = [line for line in inside if line.kind == TAKEOVER]
    return StepReport(
        name=record["name"],
        pulls=len(pulls),
        largest_pull_m=max((vector_length(line.values["offset"]) for line in pulls), default=0.0),
        largest_gap_m=max((vector_length(line.values["gap"]) for line in pulls), default=0.0),
        takeovers=max((_count(line, "takeovers") - base for line in during), default=0),
        snap_fails=max((_count(line, "snap_fails") for line in during), default=0),
    )


def read_run(path: Path) -> tuple[dict, list[dict]]:
    """The run's head record and its step records."""
    records = [json.loads(text) for text in path.read_text().splitlines() if text]
    head = next(record for record in records if record["kind"] == "run")
    return head, [record for record in records if record["kind"] == "step"]


def render(head: dict, steps: list[StepReport], retail: bool | None) -> str:
    limits_text = {True: "retail (Observed, LIMITS lines)", False: "NOT retail: not a retail run",
                   None: "Unknown (no LIMITS line)"}[retail]
    rows = [
        f"| {step.name} | {step.pulls} | {step.largest_pull_m:.{DISTANCE_DECIMALS}f} "
        f"| {step.largest_gap_m:.{DISTANCE_DECIMALS}f} | {step.takeovers} | {step.snap_fails} "
        f"| {'difference' if step.has_difference else 'none seen'} |"
        for step in steps
    ]
    differences = sum(step.has_difference for step in steps)
    return "\n".join([
        f"# Move-list run: {head['list']} ({head['started_utc']})",
        "",
        LEAD,
        "",
        f"- Bot: {head['bot']}",
        f"- Correction limits of the client: {limits_text}",
        f"- Steps with a difference: {differences} of {len(steps)}",
        "",
        "| Step | Pulls | Largest pull (m) | Largest gap (m) | Take-overs | Snap fails | Result |",
        "|---|---|---|---|---|---|---|",
        *rows,
        "",
    ])


def _cell(value) -> str:
    return str(value).replace("|", "/")


def render_scenario(head: dict, steps: list[dict]) -> str:
    rows = [
        f"| {_cell(step['name'])} | {step['bot']} | {step['kind']} | {step['result']} "
        f"| {_cell(step['reason'])} "
        f"| {_cell(' '.join(step['answer_lines']))} | {step['screenshot']} |"
        for step in steps
    ]
    counts = [
        f"- {result}: {sum(step['result'] == result for step in steps)}"
        for result in RESULTS
    ]
    return "\n".join([
        f"# Scenario run: {head['scenario']} ({head['started_utc']})",
        "",
        LEAD,
        SERVER_ONLY_MEANING,
        "",
        "- Bots: " + ", ".join(f"{role} = {bot}" for role, bot in head["bots"].items()),
        f"- Travel: {head['travel']}",
        *counts,
        "",
        "| Step | Bot | Kind | Result | Reason | Answer | Screenshot |",
        "|---|---|---|---|---|---|---|",
        *rows,
        "",
    ])


def report(run_path: Path) -> str:
    records = [json.loads(text) for text in run_path.read_text().splitlines() if text]
    if records and records[0]["kind"] == SCENARIO:
        return render_scenario(records[0], records[1:])
    head, records = read_run(run_path)
    lines = read_client_log(Path(head["client_log"]))
    return render(head, [step_report(record, lines) for record in records], limits_are_retail(lines))
