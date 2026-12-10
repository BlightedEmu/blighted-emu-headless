# Feature bot: every player feature, end to end, with the real client (design, 2026-12-09)

## Intent

The bot proves that each player feature works end to end on the Blighted server with the real
game client: quests, PvP, dungeons, mounts, crafting, gathering, and in time everything a player
can do. It still runs the real client with no screen and plays only by keys and mouse, as the
movement runs do (`README.md`, `notes/findings/2026-12-09-move-lists.md`).

Why: the user wants to know that a feature works for a player, not only that the server state
changes. A bot report stays a lead; the user's live play is the pass mark.

## Goals

- One scenario file per feature run: steps that a player would do, each with a check.
- Every step is checked in layers (user decision):
  1. Server layer (from the first build): a game master read line (`!where`, `!state`,
     `!queststate`, `!questplan`, `!sheet`) typed in chat; the bot reads the System answer from
     the screen and compares it with the step's expected answer.
  2. Screenshot: each step saves one, so the user can see what the player saw.
  3. Client layer (added one feature at a time, later): a read of the client's own state, from
     the screen or from client memory through the trace tool.
  A step is "fully proven" only when the server layer and the client layer agree. A step with
  only the server layer passed is "server only", never "proven".
- Two travel modes, chosen per run in the scenario or on the command line (user decision):
  - `teleport`: `!tp` to a point near the target (about 20 m away), then walk the rest.
  - `walk`: walk the whole way, like a player. Needs the path finder (phase 6). Until then a
    walk-mode run stops at its first travel step with "cannot yet: path finder (phase 6)".
- The order of work (user decision, kept):
  1. Foundation (this design, in detail below)
  2. Gathering
  3. Mounts
  4. Crafting
  5. Quests
  6. Walk mode (path finder)
  7. PvP (two bots)
  8. Dungeons (a group of 3 to 5 bots; about 5 clients fit on the PC)
  Each later phase gets its own short design before it is built.

## Non-goals

- No code from the emulator repository and no copy of its rules. The emulator's protocol bot
  (`nw-testclient play`) is prior art only: its plan steps may be read as facts, never copied.
- No changes to the emulator repository or its tools repository. A missing server command is
  written down as a request to the user.
- No connection to the admin site or any other server path that a player does not have.
- No new decompile and no Ghidra or other tool for new C text (the sweep has the C text).

## Anti-goals (a failure even if it runs)

- A step marked passed with no server answer read.
- A feature called done, proven or working while its client layer is open.
- Game master help inside a step's window, other than the `!tp` of teleport mode and the read
  lines (they only ask). Set-up lines (`!god`, `!give`, `!wear`, `!level`, `!quest`) go only in a
  scenario's set-up, before its first step.
- A window on the user's desktop, sound from a bot, or a hold on the user's own game.

## Constraints

- Real client `BlightedNewWorld.exe` build 25810808, retail correction limits, checked live
  (`hcbot/frida/client.js` LIMITS lines).
- Input only through xdotool on the bot's own gamescope display. The game misses an instant
  click: clicks move, wait and hold (`hcbot/display.py`, Observed).
- The bot account needs the `game_master` rank for any `!` line (emulator README, "GM chat
  commands": the answer comes in the System chat channel, seen by the sender only).
- About 6.5 GB of RAM and 2.4 GB of GPU memory per client at 30 fps; about 5 clients at once
  (`notes/findings/2026-12-09-first-step.md`).
- Bot names are made up; no player, character or account name in a tracked file.
- Screenshots and traces stay in `local-data/` and are never committed or uploaded.
- One display resolution for all screen reads: 1280 x 720 (`config/headless.toml`). Every
  screen region in this design is in that frame.

## Approaches

How the bot reads what it needs (chat answers, buttons, text on screen):

1. Read the screen (picked by the user). Screenshot, then read text with `tesseract` (installed)
   and find icons by matching saved small pictures. Sees what a player sees; no new client
   facts. Costs about half a second per read, and text on busy backgrounds can come out wrong,
   so each read is checked again.
2. Read client memory through the trace tool (hooks on the client's chat and window code).
   Exact and fast, but each feature needs new client facts first, a wrong hook can crash the
   bot's client, and drawn menus stay hard. Kept for the client layer, one feature at a time.
3. Read the server through another path (admin site). Dropped: the project talks to the server
   only as a player does.

How the bot travels: teleport near, then walk (user: both modes, configurable). Alternatives
were teleport only (no travel tested) and walk only (path finder first, blocks every feature).

## The character

One character per bot, kept between runs (user decision). The tutorial is left once, through
the game menu (Escape, then "Skip Tutorial"); phase 1 does this step in the UI and checks it with
`!where`. Each scenario's set-up brings the character to the state that the scenario needs
(for example `!questreset`, `!take`, `!god on`), and its expected values never depend on an
earlier run.

## Foundation (phase 1)

### 1. Screen reader (`hcbot/screen.py`)

- `capture(display) -> image`: one screenshot (the existing `gamescopectl` path) loaded in memory.
- `read_text(image, region) -> list[TextLine]`: crop, scale up, convert to grey, run tesseract
  with word boxes (TSV output); return lines with their words, boxes and confidence.
- `find_text(image, words, region=None) -> Box | None`: the box of a line that holds the words
  (case and spaces ignored).
- `find_picture(image, template, region=None) -> Box | None`: the best match of a saved small
  picture above a set score.
- Each read that decides a step is done twice on two screenshots taken at least 0.3 s apart;
  both must agree, else the step's read is "unsure" and the step fails as "not read".
- Saved pictures for icons live in `local-data/pictures/` (game art is never committed). The
  scenario names a picture by file name.

### 2. Chat (`hcbot/chat.py`)

- `say(line)`: the existing open, type and send (`hcbot/movelist.send_chat`), moved here.
- `ask(line, answer_words, timeout) -> list[str]`: says a read line, then reads the chat panel
  until System lines that begin with the expected words appear after the line was sent. Lines
  seen before the send are kept and left out, so an old answer is never taken as new.
- The chat panel region and the System line color: measured from screenshots in the first build
  and kept as named constants.
- Parsers, one per read line, for the answer formats as the server writes them (taken from what
  the bot reads, and from the emulator README's command table; `!sheet [player]` is in the
  server's command table but not in the README table, Observed): `!where` gives x, y, z;
  `!state` gives level, coins, faction and quest counts; `!queststate` gives running, waiting for
  turn-in, done or not taken; `!questplan` gives each waiting step with its place; `!sheet`
  gives worn items, bag and storage lines.

### 3. Body (`hcbot/body.py`)

- Place and facing come from the trace's OWN lines (pos, yaw), the newest line after a given
  time (Observed: the trace writes about 100 lines a second).
- `turn_to(yaw)`: relative mouse moves (`xdotool mousemove_relative`). The pixels per radian are
  measured once per resolution and mouse setting with a calibration step, and kept in the local
  settings. Whether the game takes relative moves on gamescope's Xwayland: Unknown; the first
  build proves it. Allowed fallbacks, in this order, are inputs only: absolute pointer warps
  around the screen center, then steering with A and D while W is held. The bot never writes
  client memory to turn. If no fallback turns the character, the body part is "cannot yet" and
  phase 1 stops there. (Builder's call.)
- `walk_to(point, radius)`: turn to the point, hold W, turn again while walking, stop inside the
  radius. Stuck: no 0.5 m of progress in 2 s. On stuck it jumps once, then steps aside once, then
  the step fails as "stuck" with the place.
- Travel:
  - teleport mode: `!tp` to a point 20 m short of the target on the line from the bot, with
    the target's z. The server puts the body on the floor found near the given z, within a set
    distance above and below it (Observed, the emulator's teleport handler); so z must be close,
    not exact. The bot then checks with `!where`: a z more than 2 m from the target's z, or no
    answer, fails the step as "bad landing" with the place. (Builder's call: the 2 m limit.)
    Then `walk_to`.
  - walk mode: "cannot yet: path finder (phase 6)" until phase 6.

### 4. Scenarios (`hcbot/scenario.py`, files in `scenarios/`)

A scenario is a TOML file like a move list, with step kinds:

| Kind | What it does |
|---|---|
| `say` | Types a chat line (set-up only for `!` lines that change state) |
| `travel` | Goes to a point by the run's travel mode |
| `walk_to` | Walks to a point within a radius |
| `press` | Timed key and mouse actions (the move-list action form) |
| `click_text` | Finds a line of text on screen and clicks it |
| `click_picture` | Finds a saved picture on screen and clicks it |
| `wait_text` | Waits until a line of text shows, with a timeout |
| `check` | Asks a read line and compares the parsed answer with the expected values |

Each step can carry a `check` and a `client_check` (empty until that feature's client layer
exists). A step without a check is an action step: its result is `done` (it ran) or `failed`
(it could not run, for example the text to click was not found). A scenario's result counts
only its checked steps, and the loader refuses a scenario with no checked step. (Builder's call:
the `done` result and the refusal.) Values such as quest ids, item ids and places are written in the scenario. Where a
scenario needs a place, it may take it from `!questplan` at run time.

### 5. Run and report

- `hcbot scenario <bot> <file> [--travel teleport|walk]`: runs a scenario; the run file holds
  each step with its times, its server answer, its screenshot path and its result.
- Step results: `proven` (server and client layers pass), `server only` (server passes, no
  client layer yet), `done` (an action step that ran, with no check), `failed` (a layer failed
  or an action could not run, with the reason), `not read` (the screen read was unsure),
  `cannot yet` (a missing part, named).
- `hcbot report` gets a scenario form: the step table with both layers and the screenshot of
  each step. The existing move-list report stays as it is.

### 6. Tests

- Unit tests build their own test images with PIL (text drawn in a known font on plain and busy
  backgrounds), so no game art is needed in the repository.
- Parsers are tested against answer lines written in the tests.
- `walk_to` and `turn_to` are tested with a fake display and a fake place source.
- A live check per part on the bot (screenshots in `local-data/`), written into a findings note
  with proof words.
- Phase 1 gate: `scenarios/foundation.toml` runs live in teleport mode and passes its checked
  steps: `!where` read and parsed, `!tp` to a point, a `!where` check of the landing, a
  `walk_to` of 10 m with a `!where` check at the end, and a `!state` check. Its run file, report
  and screenshots go into a findings note. Phase 2 starts only after this gate. (Builder's
  call: the gate scenario.)

## Left to the builder

- The tesseract settings (page mode, scale, threshold) and the picture-match method and score.
- Whether to add an image library (OpenCV) or match with PIL and NumPy only; a new dependency is
  named in the README.
- The exact names of functions and files, inside the parts above.
- The measured constants: chat panel region, System line color, mouse pixels per radian.
