# Move lists and the correction report (2026-12-09)

Client: `BlightedNewWorld.exe` of 06:38 (build 25810808), retail correction limits (live LIMITS
lines, see `2026-12-09-first-step.md`). Server: the local real-client stack, bot edge port 8444.

## What the client script logs (`hcbot/frida/client.js`)

- `FUN_142a230b0(client + 0xae0, offset, name)` is the call that moves the own body for a place
  correction. `FUN_144870090` passes the name `ApplyCorrection` (string at `0x14838bdb0`) or
  `ApplyCorrectionSlowDownEnd` (`0x14838bdc0`). Observed (sweep C text; string addresses read
  from the file, the same in `NewWorld.exe` and `BlightedNewWorld.exe`).
- `ApplyCorrection` is the name in both the blended pull and the pull past the full-correction
  distance. So a PULL line says that the client pulled, not which of the two it was. Observed.
- A PULL line per call: the pull of that call and the gap at client `+0x16a0`. Observed live: 60
  PULL lines in a 2 s run of the tutorial character.
- Client `+0x40c` is the take-over count (`FUN_14486e790` adds 1 before it replays the newer
  inputs). Observed (sweep C text, research findings 2026-12-06). Its width (32 bits): Inferred.
  Observed live: the count grew during the tutorial block, attack and heavy attack.
- Client `+0x16d8` is the failed physical correction count (`FUN_144859cf0`). Observed.

## First run: `movelists/movement.toml`

Place: the ship tutorial, an enemy (Corrupted Mariner) next to the character and attacking.
Set-up line `!god on`. Whether it took effect: Unknown (health 830 of 856 after the run).

| Step | Pulls | Largest gap (m) | Take-overs |
|---|---|---|---|
| run forward 0.6 s | 20 | 0.242 | 7 |
| sprint forward 3 s | 75 | 0.637 | 13 |
| strafe left 2 s | 67 | 0.411 | 6 |
| jump while sprinting | 91 | 0.622 | 19 |
| dodge standing | 15 | 0.581 | 28 |
| dodge forward while running | 29 | 0.927 | 7 |

(Full table: `local-data/bots/hcbot01/runs/20261209T122924Z-movement.report.md`.)

- Every step of 14 had pulls and take-overs. Observed.
- The enemy hit the character during the run. Hits can cause take-overs and moves of their own,
  so this run does not show which differences come from movement alone. Inferred.
- Lead, not proof: plain running and strafing gave pulls with gaps of 0.2 m to 0.6 m, far over
  the retail 0.01 m limit for a moving client.

## Cannot yet

- A clean run. Missing part: a quiet place. The bot is in the ship tutorial, next to an enemy
  that attacks. Two ways out exist (user, 2026-12-09): the game menu (Escape, then "Skip
  Tutorial"), and the game master command `!tp <x> <y> <z>`. The full command list is in the
  emulator README, section "GM chat commands" (`!tp`, `!god`, `!give`, `!wear`, `!gearup`,
  `!mastery`, `!quest`, `!questreset` and more). (Corrected: an earlier version of this note
  said the server had no teleport command. That was wrong: only part of the list was read.)
- Every weapon and each armor weight. Missing part: the item ids of one weapon of each type and
  one armor set of each weight, and the slot ids, for `!wear <item id> <slot id> <gear score>`.
- Every ability of every weapon. Missing part: a way to unlock and slot the abilities of a
  weapon for the bot. The abilities are chosen in the weapon mastery tree in the game UI; no UI
  recipe for the bot exists yet.
- The server's own answers. The bot records them as the client sees them (the gap in the OWN
  and PULL lines). The server's own logs are not read by this project.
