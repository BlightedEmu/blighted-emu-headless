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
- `gamescope` (headless backend), `xdotool`, `bwrap`, Proton GE-Proton10-12.
- Paths in `config/headless.toml` are examples. Put your own PC's paths in
  `local-data/headless.toml` (git-ignored): each key there replaces the same key. Start from
  the example: `cp config/headless.local.example.toml local-data/headless.toml`.

## Commands

Run from this folder. `<bot>` is a made-up name of 3 to 24 lower-case letters and digits.

```bash
python3 -m hcbot account hcbot01
```

Makes the bot account on the bot edge. The random password stays in
`local-data/bots/<bot>/account.json` (mode 600, git-ignored).

```bash
python3 -m hcbot start hcbot01
```

Logs in (`/launcher/login`, `/launcher/play`), writes the private hosts and trust files, and
starts the systemd user unit `hcbot-<bot>`: gamescope (headless) with bwrap, Proton and the game
inside. `--no-trace` starts it without the Frida trace. Each bot has its own Proton prefix
(`prefix_root/<bot>`) and its own trace folder (`trace_root/<bot>`). The unit also runs
`hcbot sound-guard <bot>`: it mutes the bot's sound streams, so only the user's own game is heard.
The trace loads two scripts: the movement trace (`trace_script`) and `hcbot/frida/client.js`,
which logs the client's live correction limits, each place pull and each take-over.

```bash
python3 -m hcbot shot hcbot01 name
```

```bash
python3 -m hcbot hold hcbot01 w 2
```

An input is an xdotool key name (`w`, `Shift_L`, `Escape`, `space`) or `mouse<n>` (`mouse1`
left, `mouse2` middle, `mouse3` right).

```bash
python3 -m hcbot click hcbot01 640 614
```

```bash
python3 -m hcbot usage hcbot01 20
```

```bash
python3 -m hcbot stop hcbot01
```

Also `tap <bot> <key>`, `type <bot> <text>` and `click <bot> <x> <y> --button 3` (buttons: 1
left, 2 middle, 3 right).

### Move lists

```bash
python3 -m hcbot play hcbot01 movelists/movement.toml
```

Types the list's set-up chat lines (game master commands, only before the measured window),
waits `settle_s`, then plays each step: timed presses and releases of keys and mouse buttons.
Each step's window runs from its start to the end of its `after_s` wait. The run file
`local-data/bots/<bot>/runs/<UTC>-<list>.jsonl` holds each press and release with its Unix time.
The format is in `hcbot/movelist.py`. The lists are in `movelists/`.

```bash
python3 -m hcbot report local-data/bots/hcbot01/runs/<UTC>-movement.jsonl
```

Reads the run file and the client log of the same game run. Per step: the client's pulls (PULL
lines), the largest pull and gap, the take-overs (the client copied the server state and
replayed its inputs) and the snap fails. It also says whether the client ran with the retail
limits. It writes `<UTC>-<list>.report.md` next to the run file. A bot report is a lead, never
proof.

## Where things go (all git-ignored)

| Path | What |
|---|---|
| `local-data/bots/<bot>/shots/` | Screenshots |
| `local-data/bots/<bot>/trace/<UTC>.log` | Client trace (delaytrace.js lines) |
| `local-data/bots/<bot>/trace/<UTC>.client.log` | LIMITS, PULL and TAKEOVER lines (`hcbot/frida/client.js`) |
| `local-data/bots/<bot>/events.jsonl` | Each single input command, with Unix times |
| `local-data/bots/<bot>/runs/` | Move-list run files and their reports |
| `local-data/bots/<bot>/gamescope.log` | gamescope, Proton and Wine output |
| `prefix_root/<bot>/pfx/.../AGS/New World/Game.log` | The game's own log |

Captures and traces are never uploaded or committed.

## Tests

```bash
python3 -m pytest -q tests
```

## License

GNU Affero General Public License, version 3 or later (`AGPL-3.0-or-later`). See `LICENSE`.
