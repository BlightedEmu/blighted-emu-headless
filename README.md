# Blighted headless client

Runs the patched game client (`BlightedNewWorld.exe`, build 25810808) with no screen, under
Proton, and drives it with scripted keys and mouse. The client does all movement, animation and
corrections itself. The tool plays on the local Blighted server over the network, as a player.
It uses no code of the emulator repository.

State (2026-12-09): a bot logs in, enters the world, plays a move list and reports each client
correction of each step (see `notes/findings/2026-12-09-first-step.md` and
`notes/findings/2026-12-09-move-lists.md`).

## Correction limits: retail only

The bot uses the retail correction limits (user decision, 2026-12-09): 0.01 m while moving;
at rest on the ground 0.3 m flat and 0.5 m in height; the whole gap is pulled back past 1.0 m.
The client patch must not change these limits. A run with a client that has other limits is
never a retail run. See the findings note, section "Correction limits".

## What it needs

- The local real-client stack and the bot edge on port 8444 (emulator:
  `local-data/tools/live/README.md`, section "Bots next to the real-client stack").
- Steam running with a user logged in (the game starts the Steam API).
- `gamescope` (headless backend), `xdotool`, `bwrap`, `pasta` (from passt), Proton GE-Proton10-12.
- For scenarios: `tesseract` 5 (reads text on the screen) and the Python packages Pillow and
  NumPy.
- Paths in `config/headless.toml` are examples. Put your own PC's paths in
  `local-data/headless.toml` (git-ignored): each key there replaces the same key. Start from
  the example: `cp config/headless.local.example.toml local-data/headless.toml`.

## Commands

Run from this folder. `<bot>` is a made-up name of 3 to 24 lower-case letters and digits.

```bash
python3 -m hcbot account <bot>
```

Makes the bot account on the bot edge. The random password stays in
`local-data/bots/<bot>/account.json` (mode 600, git-ignored).

```bash
python3 -m hcbot start <bot>
```

Logs in (`/launcher/login`, `/launcher/play`), writes the private hosts and trust files, and
starts the systemd user unit `hcbot-<bot>`: gamescope (headless) with bwrap, Proton and the game
inside. `--no-trace` starts it without the Frida trace. Each bot has its own Proton prefix
(`prefix_root/<bot>`) and its own trace folder (`trace_root/<bot>`). The unit also runs
`hcbot sound-guard <bot>`: it mutes the bot's sound streams, so only the user's own game is heard.
The trace loads two scripts: the movement trace (`trace_script`) and `hcbot/frida/client.js`,
which logs the client's live correction limits, each place pull and each take-over.

The game runs in its own network (`hcbot private-net`, `hcbot/private_net.py`): bwrap makes a
private network with its own 127.0.0.1, and pasta connects it to the PC. So the bot's game and
the user's own game and launcher never fight over a port, such as the launcher's proxy port
47443, and several bots can run at once. Only the ports in `host_tcp_ports` and
`host_udp_ports` of `config/headless.toml` lead from the bot's 127.0.0.1 to the PC: the
server's ports and the Steam app's local port 57343 (the game checks there that Steam runs).
No port of the PC leads into the bot. If the server moves to a new port, add it there.

Then `start` clicks through to the world (`hcbot/enter.py`): the title key (it also accepts the
Terms of Use), any "Accept" notice, and PLAY on character select. It stops when the trace has a
place of the body and the loading screen's progress bar is gone, or fails after 600 s with the
last screen in `shots/enter.png`. With `--no-trace` the client stays at its title screen. When
another session restarts the local servers, the client loses its game connection and can crash:
run `stop`, then `start` again.

```bash
python3 -m hcbot shot <bot> name
```

```bash
python3 -m hcbot hold <bot> w 2
```

An input is an xdotool key name (`w`, `Shift_L`, `Escape`, `space`) or `mouse<n>` (`mouse1`
left, `mouse2` middle, `mouse3` right).

```bash
python3 -m hcbot click <bot> 640 614
```

```bash
python3 -m hcbot usage <bot> 20
```

```bash
python3 -m hcbot stop <bot>
```

Also `tap <bot> <key>`, `type <bot> <text>` and `click <bot> <x> <y> --button 3` (buttons: 1
left, 2 middle, 3 right).

### Move lists

```bash
python3 -m hcbot play <bot> movelists/movement.toml
```

Types the list's set-up chat lines (game master commands, only before the measured window),
waits `settle_s`, then plays each step: timed presses and releases of keys and mouse buttons.
Each step's window runs from its start to the end of its `after_s` wait. The run file
`local-data/bots/<bot>/runs/<UTC>-<list>.jsonl` holds each press and release with its Unix time.
The format is in `hcbot/movelist.py`. The lists are in `movelists/`.

```bash
python3 -m hcbot report local-data/bots/<bot>/runs/<UTC>-movement.jsonl
```

Reads the run file and the client log of the same game run. Per step: the client's pulls (PULL
lines), the largest pull and gap, the take-overs (the client copied the server state and
replayed its inputs) and the snap fails. It also says whether the client ran with the retail
limits. It writes `<UTC>-<list>.report.md` next to the run file. A bot report is a lead, never
proof.

### Scenarios

A scenario does things in the game the way a player does (keys, mouse, chat), then checks the
result with a game master read line in chat (`!where`, `!state`, `!queststate`, `!questplan`,
`!sheet`). The bot reads the answer from the screen: the red System rows of the chat panel. It
says `!echo mark <8 digits>` first and reads only the rows after that mark, so old rows never
count. The format is in `hcbot/scenario.py`. The scenarios are in `scenarios/`: `foundation`,
`skip-tutorial`, `gathering`, `mounts`, `crafting`, `quests`, `walk-mode`, `pvp` (two bots) and
`dungeons` (three bots). Each file names its facts and their proof (Observed, Inferred,
Unknown); the Inferred ones are proven or fixed in a live round.

Set the chat panel solid once per bot: chat gear, Display Settings, Background Opacity 100.
With a see-through panel the moving scene behind it changed the OCR from read to read
(Observed 2026-12-10). At its start a run presses Escape while the game menu or a screen with
"ESC Back" at the bottom right is open, because an open bag or menu takes the keys and moves
the chat panel (Observed).

Once per bot, in the world (not in a menu), measure the mouse turn and the walk heading:

```bash
python3 -m hcbot calibrate <bot>
```

It turns the camera, walks 1 s (it tries each quarter turn when something blocks the way) and
writes `local-data/bots/<bot>/calibration.json`. A scenario does not start without it.

The bot finds buttons by small pictures cut from its own screenshots. They are game art, so they
stay in `local-data/pictures/` (git-ignored). Cut each once from a screenshot that shows it:

```bash
python3 -m hcbot picture local-data/bots/<bot>/shots/<shot>.png chat-short-button 382 356 23 23
```

The arguments after the name are x, y, width and height. The pictures in use:
`chat-short-button` (the arrow of the short chat panel, at 382 356, chat open),
`chat-tall-button` (the same arrow of the tall panel, at 382 6), `game-menu-gear` (the gear
of the top bar after Escape, at 878 13, 24 by 24), `mount-box` (the reward box in the bag, at
662 196, 30 by 30), `craft-button` (the lit CRAFT button of a station, at 1000 585, 130 by
32; OCR cannot read its spaced letters) and `play-button` (PLAY on character select, at
1040 605, 140 by 38; OCR misses it too).

Click steps hold the press by default. A bag item, a recipe and a craft result button need a
quick click instead (`quick = true`; Observed 2026-12-10). A `region = [x, y, width, height]`
makes a text or picture step look only there, for a word that shows twice on one screen. The
`interact` kind walks a ring round a point and holds `e` where the prompt shows (a station's
middle point can stand behind it).

```bash
python3 -m hcbot scenario <bot> scenarios/foundation.toml
```

Says the set-up lines, then runs each step and writes one line per step to
`local-data/bots/<bot>/runs/<UTC>-<scenario>.jsonl`, with a screenshot of each step's end.
`--travel teleport|walk` replaces the file's travel mode. Walk mode uses the path finder
(`hcbot/pathfind.py`): a grid of 2 m cells, all open at first. A stuck walk marks the cells in
front of the body as blocked and the path is found again. The blocked cells are kept in
`local-data/walkmap/<world>.json`, so later walks know them.

A scenario with more than one bot names its roles (`bots = ["main", "second"]`). Each bot runs
its own client. Give the other roles with `--with`, and keep each bot's character name once (a
say line can hold `{character:<role>}`, as in `/invite {character:second}`):

```bash
python3 -m hcbot character <second-bot> <character name>
```

```bash
python3 -m hcbot scenario <bot> scenarios/pvp.toml --with second=<second-bot>
```

The `quest` kind plays a quest from its `!questplan` lines: it walks to each place, talks (`e`
and the dialog buttons), fights or gathers. A fight finds the mob's nameplate on the screen
(`hcbot/nameplate.py`: a red health bar with a thin gray line, and the name over it), turns
to it, steps toward it and swings the light attack. It hits the most hurt mob in view first,
waits 1 s after each turn (a plate fades in), and stops only after a full look round with no
plate. It keeps one full shot of its last look and a small JPEG of every look
(`looks/hunt-<role>-<hunt>-<look>.jpg`, about 17 KB each). A plan line it
cannot play (craft, equip, an item with no place) stops the step as `cannot yet`. A line with a
place that three plays did not change stops the step as `failed`. In teleport mode a walk that
fails `!tp`s onto the goal.

Each step has one result:

- `server only`: the check's server answer is right; the client side is not checked yet.
- `done`: the step ran; it has no check.
- `failed`: the step or its check went wrong (the reason says how).
- `not read`: no readable answer came in time.
- `cannot yet`: a part is missing (the reason names it).

The run stops at the first step that is not `server only` or `done`. `hcbot report <run file>`
gives a table of the steps. A bot report is a lead, never proof.

## Tests

```bash
python3 -m pytest -q tests
```

## License

GNU Affero General Public License, version 3 or later (`AGPL-3.0-or-later`). See `LICENSE`.
