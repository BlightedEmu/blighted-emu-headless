# Feature bot phase 1 (foundation) Implementation Plan

**Goal:** The bot reads server answers from the screen, travels by teleport and walking, runs
scenario files with checked steps, and reports each step; proven live by `scenarios/foundation.toml`.

**Architecture:** Four new modules beside the existing ones: `screen.py` (screenshot, tesseract
text, picture match), `chat.py` (say, ask, answer parsers), `body.py` (place and facing from the
trace's OWN lines, turning, walking, travel), `scenario.py` (file format, runner, run file). The
existing `report.py` gets a scenario form; `__main__.py` gets `scenario` and `calibrate`.

**Tech Stack:** Python 3 standard library, Pillow 12.3 and NumPy 2.4 (both installed), tesseract
5.5 (installed), xdotool, gamescope. No OpenCV (builder's call in the design, settled here: picture
match with NumPy).

**Spec:** `notes/design/2026-12-09-feature-bot-design.md`

## Global Constraints

- No code from the emulator repository and no copy of its rules; no change to it or its tools repo.
- Input only through xdotool on the bot's own gamescope display; the bot never writes client memory.
- One screen frame for every region: 1280 x 720.
- Retail correction limits only (`report.RETAIL_LIMITS`), unchanged.
- Game master lines that change state go only in a scenario's `setup`. Inside steps: only `!tp`
  (teleport travel) and the read lines `!where`, `!state`, `!queststate`, `!questplan`, `!sheet`.
- A step is never `passed` without a server answer read. Phase 1 has no client layer, so a passing
  checked step is `server only`; the result `proven` comes with the first client layer (phase 2).
- Screenshots, run files and calibration files stay in `local-data/` (git-ignored); no game art
  in the repository.
- Made-up bot names only; no player, character or account name in a tracked file.
- Every `.py` file starts with `# SPDX-License-Identifier: AGPL-3.0-or-later`.
- Named constants for every literal (user rule).
- No commit and no push: the user commits when they say so. Each task ends with the full test run.
- Tests: `python3 -m unittest discover -s tests -v` (unittest, as `tests/test_hcbot.py` is).

## Review Focus

1. The same answer twice (two `!where` reads with no move between them): the second read must
   still be found as new, never mixed up with the old line. Test in Task 2 (`new_lines`).
2. A multi-line answer that is only part drawn (`!sheet` has six lines): the parser waits for
   every line, never passes on a part. Test in Task 2.
3. Yaw across the plus or minus pi seam: a turn from 3.1 to -3.1 rad is a small turn, not a full
   circle. Test in Task 4.
4. A trace with no OWN line newer than the request (trace stopped or lags): the step fails as
   "no place", never uses an old place. Test in Task 4.
5. A teleport that lands far from the target height: "bad landing", never a walk from the wrong
   floor. Test in Task 5.

---

### Task 1: Screen reader

**Files:**
- Create: `hcbot/screen.py`
- Test: `tests/test_screen.py`

**Interfaces:**
- Consumes: `VirtualDisplay.screenshot(path: Path) -> Path` (`hcbot/display.py`).
- Produces:
  - `Box(x: int, y: int, width: int, height: int)` frozen dataclass, `.center -> tuple[int, int]`.
  - `Region = Box` (a region is a box in the 1280 x 720 frame).
  - `TextLine(text: str, box: Box, confidence: float)` frozen dataclass.
  - `capture(display: VirtualDisplay, path: Path) -> Image.Image`
  - `read_text(image: Image.Image, region: Region | None = None) -> list[TextLine]`
  - `find_text(image, words: str, region: Region | None = None) -> Box | None`
  - `find_picture(image, template: Image.Image, region: Region | None = None) -> Box | None`
  - `normalize(text: str) -> str` (lower case, spaces removed): used by every text compare.

- [ ] **Step 1: Write the failing tests** in `tests/test_screen.py`. Test images are drawn with
  PIL and `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf` at size 18:
  - `test_read_text_reads_a_line_on_plain_background`: white text "state level 1 xp 0" on black
    at (40, 40); `read_text` gives one line whose `normalize(text) == normalize("state level 1 xp 0")`
    and whose box holds (40, 40).
  - `test_read_text_reads_a_line_on_a_busy_background`: the same text on random noise of values
    0..90 (seeded `random.Random(7)`); same assertion.
  - `test_read_text_keeps_to_the_region`: two lines, one at y 40 and one at y 400; with region
    `Box(0, 300, 1280, 200)` only the second line comes back, with its box in full-image numbers.
  - `test_find_text_ignores_case_and_spaces`: "Skip Tutorial" drawn at (600, 300);
    `find_text(image, "skip tutorial")` gives a box whose center is within 60 px of (650, 310);
    `find_text(image, "quit game")` is `None`.
  - `test_find_picture_finds_the_template`: a 24 x 24 template of a drawn shape pasted at
    (900, 500) into noise; the found box is `Box(900, 500, 24, 24)`; a different shape gives `None`.

- [ ] **Step 2: Run the tests and see them fail**
  Run: `python3 -m unittest tests.test_screen -v`. Expected: `ModuleNotFoundError: hcbot.screen`.

- [ ] **Step 3: Implement `hcbot/screen.py`**
  - `read_text`: crop to the region, grey, scale up by `TEXT_SCALE = 2`, write a PNG to a
    `tempfile` and run `tesseract <png> stdout --psm 6 tsv`; group words by
    (`block_num`, `par_num`, `line_num`); drop words with `conf < TEXT_MIN_CONFIDENCE = 40`;
    map boxes back to full-image numbers. A tesseract exit that is not 0 raises `ScreenError`.
  - `find_picture`: grey NumPy arrays; slide with `numpy.lib.stride_tricks.sliding_window_view`;
    score = 1 - mean absolute difference / 255; best score at or above `PICTURE_MIN_SCORE = 0.92`.
  - `capture`: calls `display.screenshot(path)` and opens the file with PIL (loaded, then closed).

- [ ] **Step 4: Run the tests and see them pass**
  Run: `python3 -m unittest tests.test_screen -v`. Expected: 5 tests OK.

- [ ] **Step 5: Run the full suite**
  Run: `python3 -m unittest discover -s tests -v`. Expected: all OK.

### Task 2: Chat answers (parsers and new lines)

**Files:**
- Create: `hcbot/chat.py`
- Modify: `hcbot/movelist.py` (remove `send_chat`, `CHAT_KEY`, `CHAT_OPEN_S`, `CHAT_SENT_S`;
  import `say` from `hcbot.chat`), `tests/test_hcbot.py` (the test that reads `movelist.CHAT_KEY`
  reads `chat.CHAT_KEY`)
- Test: `tests/test_chat.py`

**Interfaces:**
- Produces:
  - `say(display: VirtualDisplay, line: str) -> None` (moved unchanged from `movelist.send_chat`).
  - `Answer = dict[str, str]`: a flat parsed answer.
  - `new_lines(before: list[str], after: list[str]) -> list[str] | None`
  - `parse_where(lines) -> Answer | None` gives `x`, `y`, `z`.
  - `parse_state(lines) -> Answer | None` gives `level`, `xp`, `coins`, `faction`, `pvp`,
    `inn`, `mount`, `quests`, `done`.
  - `parse_queststate(lines) -> Answer | None` gives `status` (`running`, `finished`, `done`,
    `not taken`), `quest`, `turn_in` (when given), `why` (when given), and `step.<task>` =
    `"<progress> <kind>"` for each step line.
  - `parse_questplan(lines) -> Answer | None` gives `status` (`running` or `not running`) and
    `plan.<step>` = the rest of each `plan` line.
  - `parse_sheet(lines) -> Answer | None` gives `<part>.<key>` = value for the parts
    `attributes`, `points`, `masteries`, `worn`, `camp`, `storage`; `none` gives no keys.
  - `PARSERS: dict[str, Callable[[list[str]], Answer | None]]` keyed by `where`, `state`,
    `queststate`, `questplan`, `sheet`.
  - `NOT_HERE = "That player is not on this server."`: every parser gives `None` for it.

  The answer forms, as the server writes them (Observed in the server's GM code and its tests):
  `"0.0 10.0 50.0"`; `"state level 1 xp 0 coins 0 faction 0 pvp off inn none mount foot quests 0 done 0"`;
  `"running q_state"` then `"step s_emote 0 NotRun(\"TaskPerformEmote\")"`;
  `"finished <id>: waits for its turn-in at <npc>"`; `"done <id>"`; `"not taken <id>: <why>"`;
  `"plan s_emote stop Broken: ..."`; `"not running q_other"`; `"sheet <part> <k>:<v>,<k>:<v>"` or
  `"sheet <part> none"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_chat.py`:
  - `test_new_lines_after_a_scroll`: before `["a", "b", "c"]`, after `["b", "c", "d"]` gives `["d"]`.
  - `test_new_lines_finds_a_repeated_answer` (Review Focus 1): before
    `["!where", "1.0 2.0 3.0"]`, after `["!where", "1.0 2.0 3.0", "!where", "1.0 2.0 3.0"]`
    gives `["!where", "1.0 2.0 3.0"]`.
  - `test_new_lines_with_no_overlap_is_none`: before `["a"]`, after `["x", "y"]` with the panel
    full is not a scroll: gives `None`. (Rule: `after` must start with a suffix of `before`, or
    `before` must be empty; else `None`.)
  - `test_parse_where`: `["0.0 10.0 50.0"]` gives `{"x": "0.0", "y": "10.0", "z": "50.0"}`;
    `["Done."]` gives `None`.
  - `test_parse_state`: the state line above gives `level == "1"`, `mount == "foot"`, `pvp == "off"`.
  - `test_parse_queststate_running_with_steps`: the two lines above give
    `{"status": "running", "quest": "q_state", "step.s_emote": "0 NotRun(\"TaskPerformEmote\")"}`.
  - `test_parse_queststate_finished_and_not_taken`: `"finished q_a: waits for its turn-in at npc_b"`
    gives `status == "finished"`, `turn_in == "npc_b"`; `"not taken q_a: level too low"` gives
    `status == "not taken"`, `why == "level too low"`.
  - `test_parse_questplan`: `"plan s_emote stop Broken: x"` gives `plan.s_emote == "stop Broken: x"`;
    `"not running q_other"` gives `status == "not running"`, `quest == "q_other"`.
  - `test_parse_sheet_waits_for_every_part` (Review Focus 2): five sheet lines give `None`; all
    six give `worn.chest == "item_1"` for `"sheet worn chest:item_1"` and no `camp.` key for
    `"sheet camp none"`.
  - `test_parsers_refuse_not_here`: each parser in `PARSERS` gives `None` for `[NOT_HERE]`.

- [ ] **Step 2: Run the tests and see them fail**
  Run: `python3 -m unittest tests.test_chat -v`. Expected: `ModuleNotFoundError: hcbot.chat`.

- [ ] **Step 3: Implement `hcbot/chat.py`** and move `say` out of `movelist.py`. Parsers skip
  lines that do not belong to their answer (other chat lines in between).

- [ ] **Step 4: Run the tests and see them pass**
  Run: `python3 -m unittest tests.test_chat -v`. Expected: 10 tests OK.

- [ ] **Step 5: Run the full suite**
  Run: `python3 -m unittest discover -s tests -v`. Expected: all OK (36 old tests included).

### Task 3: Live chat measure and `ask`

**Files:**
- Modify: `hcbot/chat.py` (add `ask` and the measured constants)
- Create: `notes/findings/2026-12-09-screen-reading.md`
- Test: `tests/test_chat.py`

**Interfaces:**
- Consumes: `capture`, `read_text`, `Box` (Task 1); `say`, `new_lines`, `PARSERS` (Task 2).
- Produces:
  - `CHAT_PANEL: Box` (measured).
  - `read_panel(display, shot_path: Path) -> list[str]`: the panel's lines, top to bottom.
  - `ask(display, read: str, shots: Path, timeout_s: float = ASK_TIMEOUT_S) -> Asked`
  - `Asked(line: str, lines: list[str], answer: Answer | None, reason: str)` frozen dataclass;
    `answer is None` with `reason` `"no answer"` or `"not read"`.
  - `ASK_TIMEOUT_S = 8.0`, `ASK_POLL_S = 0.5`, `READ_AGAIN_S = 0.3`.

- [ ] **Step 1: Measure live.** Start `<bot>` (`python3 -m hcbot start <bot>`, sound guard on;
  never touch the user's own game). Type `!where`, `!state`, `!sheet` with `python3 -m hcbot type`.
  Take shots with `python3 -m hcbot shot <bot> chat-<n>`. From the shots, write down:
  the chat panel box in the 1280 x 720 frame; whether the sent `!` line shows in the panel;
  how a System line looks (prefix text or color); whether `!sheet`'s six lines all fit.
  Write each fact with its proof word in `notes/findings/2026-12-09-screen-reading.md`.
- [ ] **Step 2: Write the failing tests** with a fake display whose `screenshot` writes PIL
  images of a drawn chat panel at `CHAT_PANEL` (the System line form from Step 1):
  - `test_ask_returns_the_new_answer`: panel before `["1.0 2.0 3.0"]`, after the say
    `["1.0 2.0 3.0", "4.0 5.0 6.0"]`: `ask(..., "where", ...)` gives `answer == {"x": "4.0", ...}`.
  - `test_ask_times_out_with_no_answer`: the panel never changes; `reason == "no answer"`,
    with `timeout_s=1.0`.
  - `test_ask_needs_two_reads_to_agree`: the fake gives a different new line on each of two
    reads; `reason == "not read"`.
- [ ] **Step 3: Run the tests and see them fail.** Run: `python3 -m unittest tests.test_chat -v`.
  Expected: `AttributeError: module 'hcbot.chat' has no attribute 'ask'`.
- [ ] **Step 4: Implement `ask`:** read the panel, `say("!" + read)`, then poll each
  `ASK_POLL_S`: read the panel, wait `READ_AGAIN_S`, read it again; both reads must give the same
  `new_lines` and the parser must give an answer. Each shot goes to `shots/`.
- [ ] **Step 5: Run the tests and see them pass**, then the full suite. Then one live
  `ask` of `where` and `state` on `<bot>`; the parsed answers go into the findings note.

### Task 4: Body (place, facing, turning, walking)

**Files:**
- Create: `hcbot/body.py`
- Modify: `hcbot/display.py` (add `move_mouse_relative(dx: int, dy: int) -> None`:
  `xdotool mousemove_relative -- dx dy`)
- Modify: `hcbot/__main__.py` (add `calibrate <bot>`)
- Test: `tests/test_body.py`

**Interfaces:**
- Produces:
  - `Pose(utc_ms: int, x: float, y: float, z: float, yaw: float)` frozen dataclass.
  - `parse_own_line(text: str) -> Pose | None`: the trace line
    `<pid> <hh:mm:ss.mmm> OWN utc_ms=<n> ... pos=<x>,<y>,<z> yaw=<rad> ...` (Observed, delaytrace).
  - `PoseSource` protocol: `pose_after(utc_ms: int, timeout_s: float) -> Pose`; raises
    `NoPlace` when no OWN line newer than `utc_ms` comes in time.
  - `TraceLogPoses(path: Path)`: reads new lines from the end of the trace log.
  - `heading_error(yaw: float, target: float) -> float`: wrapped to (-pi, pi].
  - `Calibration(method: str, pixels_per_radian: float, yaw_of_forward: float)`;
    `method` is `relative`, `warp` or `keys`; saved to `local-data/bots/<bot>/calibration.json`.
  - `Body(display, poses: PoseSource, calibration: Calibration)` with
    `turn_to(heading: float) -> None` and `walk_to(x: float, y: float, radius_m: float) -> Walked`.
  - `Walked(arrived: bool, reason: str, pose: Pose)`: `reason` is `""`, `"stuck"` or `"no place"`.
  - `calibrate(display, poses) -> Calibration`: tries `relative`, then `warp` (absolute moves
    around the screen center), then `keys` (A and D with W held); the first that changes yaw by
    at least `CALIBRATE_MIN_TURN_RAD = 0.2` wins; holds W for `CALIBRATE_WALK_S = 1.0` to measure
    the move heading against yaw. None works: raises `CannotYet("turning")`.
  - Constants: `TURN_TOLERANCE_RAD = 0.05`, `TURN_TRIES = 5`, `REAIM_RAD = 0.2`,
    `REAIM_EVERY_S = 0.5`, `STUCK_PROGRESS_M = 0.5`, `STUCK_WINDOW_S = 2.0`,
    `POSE_TIMEOUT_S = 2.0`.
  - The stuck rule: no `STUCK_PROGRESS_M` of progress in `STUCK_WINDOW_S`: jump once (`space`),
    then step aside once (`d` held 0.5 s), then `Walked(False, "stuck", pose)`.

- [ ] **Step 1: Write the failing tests** with a fake display that records inputs and a fake
  `PoseSource` that moves a simulated body (turn by recorded mouse pixels / `pixels_per_radian`,
  walk 5 m/s while W is down):
  - `test_parse_own_line`: the Observed line
    `1263057 12:22:49.138 OWN utc_ms=1796818969137 client=0x2109a956000 counter=1 pos=478.492,849.692,89.376 yaw=1.5552 cam=0.000,0.000,0.000`
    gives `Pose(1796818969137, 478.492, 849.692, 89.376, 1.5552)`; a PULL line gives `None`.
  - `test_heading_error_wraps_at_pi` (Review Focus 3): `heading_error(3.1, -3.1)` is about
    `0.083`, not `-6.2`.
  - `test_turn_to_reaches_the_heading`: after `turn_to(0.5)` the fake yaw is within
    `TURN_TOLERANCE_RAD` of 0.5.
  - `test_walk_to_arrives_inside_the_radius`: from (0, 0) to (10, 0), radius 1: `arrived` and the
    last pose within 1 m.
  - `test_walk_to_reports_stuck_after_jump_and_side_step`: a fake that never moves; `reason ==
    "stuck"` and the recorded inputs hold one `space` and one `d`.
  - `test_walk_to_with_no_place` (Review Focus 4): the source raises `NoPlace`; `reason ==
    "no place"` and W is released.
- [ ] **Step 2: Run the tests and see them fail.** Run: `python3 -m unittest tests.test_body -v`.
  Expected: `ModuleNotFoundError: hcbot.body`.
- [ ] **Step 3: Implement `hcbot/body.py`, `move_mouse_relative` and the `calibrate` command.**
  W is always released on the way out of `walk_to` (`try`/`finally`).
- [ ] **Step 4: Run the tests and see them pass**, then the full suite.
- [ ] **Step 5: Calibrate live** on `<bot>`; write the method, pixels per radian and forward
  yaw into `notes/findings/2026-12-09-screen-reading.md` with proof words. If no method turns,
  the note says "cannot yet: turning" and phase 1 stops here (design rule).

### Task 5: Scenarios (format, steps, travel, runner)

**Files:**
- Create: `hcbot/scenario.py`, `scenarios/foundation.toml`, `scenarios/skip-tutorial.toml`
- Test: `tests/test_scenario.py`

**Interfaces:**
- Consumes: `say`, `ask`, `Asked` (Tasks 2, 3); `find_text`, `find_picture`, `capture` (Task 1);
  `Body`, `Walked`, `NoPlace` (Task 4); `Action`, `Step`, `play_step` from `hcbot/movelist.py`
  (the `press` kind reuses the move-list action form and its player).
- Produces:
  - File format (strict keys, `ScenarioError` on any other key):
    ```toml
    name = "foundation"
    travel = "teleport"          # or "walk"; the command line can override it
    setup = ["!god on"]
    [[step]]
    name = "go to the gate"
    kind = "travel"              # say | travel | walk_to | press | click_text | click_picture | wait_text | check
    to = [478.5, 849.7, 89.4]    # travel, walk_to
    radius_m = 2.0               # travel, walk_to
    check = { read = "where", near = [478.5, 849.7, 89.4], within_m = 2.0 }
    ```
    Kind keys: `say` `line`; `press` `actions` (move-list form); `click_text` and `wait_text`
    `text`, `timeout_s`; `click_picture` `picture` (file name in `local-data/pictures/`),
    `timeout_s`; `check` only `check`. A `say` step refuses a line that starts with `!`.
    `check` keys: `read` (a `PARSERS` key), `args` (words after the command, optional),
    `expect` (table of answer key to string, exact), `near` and `within_m` (where only,
    3-D distance), `away_from` and `beyond_m` (where only, horizontal distance).
    A scenario with no checked step is refused.
  - `StepResult` values: `server only`, `done`, `failed`, `not read`, `cannot yet`.
  - `StepRecord(name, kind, start_utc_ms, end_utc_ms, result, reason, asked_line, answer_lines,
    answer, screenshot)` written as one JSON line.
  - `load_scenario(path: Path) -> Scenario`, `run(display, body, scenario, travel: str,
    run_file: Path, shots: Path) -> list[StepRecord]`.
  - Teleport travel: the point `TELEPORT_SHORT_M = 20.0` short of the target on the line from the
    bot (the target itself when nearer), with the target's z; `!tp x y z`; `ask("where")`; a z
    more than `LANDING_LIMIT_M = 2.0` from the target's z, or no answer, is `failed` with reason
    `"bad landing"` and the place; then `walk_to`. Walk travel: `cannot yet` with reason
    `"path finder (phase 6)"`.
  - Each step ends with one screenshot in `shots/` named `<step index>-<step name>.png`.
  - A failed, not read or cannot yet step stops the run; later steps are not run.

- [ ] **Step 1: Write the failing tests** (fake display, fake `ask`, fake `Body`):
  - `test_load_refuses_unknown_keys_and_no_check`
  - `test_say_step_refuses_a_gm_line`
  - `test_check_passes_as_server_only`: fake `ask` gives `{"level": "60"}`, `expect = {level = "60"}`.
  - `test_check_fails_with_the_difference`: `{"level": "1"}`; result `failed`, reason names
    `level` with both values.
  - `test_where_near_and_away_from`
  - `test_teleport_short_point`: bot at (0, 0, 0), target (100, 0, 30): `!tp 80.0 0.0 30.0`.
  - `test_teleport_bad_landing` (Review Focus 5): fake `where` gives z 40 for target z 30;
    result `failed`, reason starts `"bad landing"`, `walk_to` not called.
  - `test_walk_travel_is_cannot_yet`
  - `test_run_stops_at_the_first_failed_step`
  - `test_click_text_clicks_the_box_center`
- [ ] **Step 2: Run the tests and see them fail.** Run:
  `python3 -m unittest tests.test_scenario -v`. Expected: `ModuleNotFoundError: hcbot.scenario`.
- [ ] **Step 3: Implement `hcbot/scenario.py`** and the two scenario files:
  - `scenarios/skip-tutorial.toml`: `press` Escape; `click_text` "Skip Tutorial"; `wait_text`
    and `click_text` for the confirm button (its text from the live shots of Task 3); `check`
    `where` `away_from = [478.5, 849.7]` `beyond_m = 200.0` (the tutorial start place, Observed
    in the trace on 2026-12-09).
  - `scenarios/foundation.toml`: setup `!god on`; check `where` (any answer: `expect = {}`);
    `travel` to a point read from the live `!where` after the tutorial skip plus 30 m in x
    (written in the file after Task 7 Step 1); `walk_to` 10 m with a `where` check
    `within_m = 2.0`; check `state` `expect = { mount = "foot" }`.
- [ ] **Step 4: Run the tests and see them pass**, then the full suite.

### Task 6: Run command and scenario report

**Files:**
- Modify: `hcbot/__main__.py` (add `scenario <bot> <file> [--travel teleport|walk]`)
- Modify: `hcbot/report.py` (scenario form)
- Modify: `README.md` (scenarios, `calibrate`, tesseract as a dependency, the step results)
- Test: `tests/test_scenario.py`, `tests/test_hcbot.py`

**Interfaces:**
- Consumes: `load_scenario`, `run`, `StepRecord` (Task 5); `Body`, `TraceLogPoses`,
  `Calibration` load (Task 4).
- Produces:
  - Run file `local-data/bots/<bot>/runs/<UTC>-<stem>.jsonl`; head record
    `{"kind": "scenario", "scenario": <name>, "travel": <mode>, "bot": <bot>,
    "trace_log": ..., "client_log": ...}`, then one `StepRecord` per line.
  - `report(run_path)` reads the head: `kind == "scenario"` renders a table
    (step, kind, result, reason, answer, screenshot path) and a count of results; any other head
    renders the existing move-list report unchanged. The text keeps "A bot report is a lead,
    never proof." and names `server only` as "the client side is not checked yet".
  - No calibration file for the bot: the `scenario` command stops with "run calibrate first".
- [ ] **Step 1: Write the failing tests:** `test_scenario_report_table` (a run file written in
  the test gives a table row per step and the lead line); `test_move_list_report_unchanged`
  (an existing move-list run file renders as before).
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement** the command, the report form and the README text.
- [ ] **Step 4: Run the tests and see them pass**, then the full suite.

### Task 7: Live gate

**Files:**
- Modify: `scenarios/foundation.toml` (the live points)
- Modify: `notes/findings/2026-12-09-screen-reading.md`

- [ ] **Step 1: Skip the tutorial live:** `python3 -m hcbot scenario <bot> scenarios/skip-tutorial.toml`.
  Expected: every step `done` or `server only`. Write the `!where` answer after the skip into
  `scenarios/foundation.toml` (the travel target = that place plus 30 m in x, z unchanged).
- [ ] **Step 2: Run the gate:** `python3 -m hcbot scenario <bot> scenarios/foundation.toml`,
  then `python3 -m hcbot report <run file>`. Expected: every checked step `server only`, no
  `failed`, `not read` or `cannot yet`.
- [ ] **Step 3: Write the findings:** the run file path, the report and the screenshots, each
  fact with its proof word. A failure is written as it is, with the cause when known; phase 2
  starts only after this gate passes.
- [ ] **Step 4: Stop the bot:** `python3 -m hcbot stop <bot>`.
