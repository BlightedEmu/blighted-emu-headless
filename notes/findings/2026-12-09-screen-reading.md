# Screen reading, chat and the tutorial skip (2026-12-09)

Feature bot phase 1, Task 3 (`notes/design/2026-12-09-feature-bot-phase1-plan.md`). Bot
`<bot>`, client build 25810808, screen 1280 x 720. Shots in `local-data/bots/<bot>/shots/`.

## Start

- At start the client showed a crash-report dialog for an old crash file (07:16 the same morning,
  `CrashDB/reports/858ed903-...dmp`). The game waits on it. The N key ("No") closes it and the
  load goes on; nothing is sent. Observed (shots `t3-load.png`, `t3-after-no.png`).
- The title screen ("Press any button to continue") takes Space; the character screen's Play
  button is at (1110, 624). Observed (`t3-menu2.png`, `t3-select.png`).

## Text reading (tesseract, `hcbot/screen.py`)

- Headings and menu buttons read right: "ANNOUNCEMENTS", "XP BOOST EVENT!", "PLAY", every button
  of the game menu ("Settings", "Unstuck", "Skip Tutorial", "Exit to Desktop") with confidence
  91 to 97. Observed (`t3-select.png`, `skip-4.png`).
- Small body text (about 9 px high) reads with errors at scale 2 ("Spec.al XP active in tris
  world!"). Observed (`t3-select.png`).
- A whole-screen read of a 3-D scene gives noise words. Reads must keep to a region. Observed
  (`skip-1.png`).

## The tutorial

- In the first part of the tutorial ship, chat is locked: a sent line gives "You cannot perform
  this action yet." and no `!` line runs (`!god on` did not stop the enemy's hits). Observed
  (`chat-10.png`, `chat-11.png`). So the move-list run of the morning ran its `!god on` set-up
  for nothing (Inferred: same tutorial part).
- Escape shows the top bar; the gear at (890, 25) opens the GAME MENU, with "Skip Tutorial" at
  (454, 252). It asks "Are you sure you want to skip the tutorial?" with No and Yes. Observed
  (`skip-3.png` to `skip-5.png`).
- The first click on the gear closed the top bar, and the first click on Yes only lit the
  button; a second click on each did the action. Observed (`skip-2.png`, `skip-6.png`,
  `skip-7.png`, `skip-8.png`). After the second Yes the client loads a new place (loading
  screen `skip-8.png`).
- After the skip the client loads the main world (`NewWorld_VitaeEterna` in `Game.log`) on the
  beach, at level 3 with the quest step "Talk to Aelstrom". A cut scene plays; holding Escape
  for 6 s skips it. Observed (`world-1.png` to `world-4.png`).
- After that cut scene the game took no keys (W did not move the body, chat did not open) until
  one mouse click in the world. Observed (trace place unchanged at 7280.5, 3141.5; after a click
  W moved it to 7285.5, 3132.7).

## Chat

- The chat panel shows only while the chat input is open (Enter). Escape closes it. Observed.
- Short, the panel (x 28 to 410, y 350 to 630) holds about 5 messages; the arrow button at
  (393, 367) makes it tall (y 0 to 630, about 13 messages) until chat closes; the first click on
  the arrow only hovered. Observed (`chat-h.png`, `chat-i.png`, `chat-j.png`).
- A System answer is a red row (about 228, 90, 90) after a line icon, then a dim "[System]" row
  (about 69, 64, 51). A long answer wraps over rows; a word longer than the row breaks inside the
  word ("SoldierArch" / "etypeHands"), a short one wraps at a space. Rows of one message are about
  17 px apart, messages about 41 px. Observed (`chat-i.png`).
- Read by tesseract: the whole panel as one block, 21 to 29 of 40 messages came out right over
  five shots (the scene behind the half-clear panel changes). Each red row found by its red
  pixels and read alone in single-line mode at scale 3: 59 of 60 rows right. Observed
  (`shots/ask/ask-where-1..5.png`).
- The panel header text over the sky read as "FERD" or nothing; the arrow button picture gives
  the panel state instead (score 1.0 for the right state, 0.88 or less for the other). Observed.
- Live `ask` with the row reader: `!where` gave 7292.9 3120.0 43.4; `!state` gave level 3, xp 550,
  coins 0, faction 0, pvp off, inn none, mount foot, quests 1, done 1; `!sheet` gave masteries
  (12:150, Mining:12991, Smelting:12681, Weaponsmithing:11995) and worn items 1 to 4
  (SoldierArchetypeChest, Hands, Legs, Feet). Observed 2026-12-09.
- The `!level 5` line typed while chat did not open changed nothing (level stayed 3). Observed.

## Body: turning and walking

- A relative mouse move (`xdotool mousemove_relative`) turns the camera in the world: +200 px
  changed `cam_yaw` by -0.174 rad, -400 px by +0.348 rad, and +200 px brought it back. Observed
  (trace OWN lines, 2026-12-09).
- W walks the body at about `cam_yaw` + pi/2: two 1 s walks at `cam_yaw` -2.619 and 2.118 moved
  the body at headings -1.047 and 3.664 (offsets 1.571 and 1.546). Observed. `hcbot calibrate`
  measured -1148 px per radian and an offset of 1.492. Observed.
- A banana tree right in front of the body stopped a calibration walk (0.13 m in 1 s); the
  calibration now tries each quarter turn. Observed (`cal-1.png`).
- `Body.walk_to` with that calibration walked to two points 4 m and 8 m away and stopped 1.13 m
  and 1.17 m from them (radius 1.5 m). Observed 2026-12-09.

## Phase 1 gate (scenario `foundation`)

- First run (`runs/20261209T133311Z-foundation.jsonl`): `not read` on the first `!where`. The
  answer row was read right, but old rows read again with small letter errors ("factlon",
  "leve!") and the exact old-row match refused the panel. Old rows now match when they are 85 %
  alike (difflib ratio). Observed.
- Second run (`20261209T133449Z`): the walk arrived at 7332.9 3120.3 but the ground there is at
  z 48.3, 4.9 m over the scenario's point (written from the beach start, z 43.4). Third run
  (`20261209T133554Z`): the travel failed as "bad landing at 7322.9 3120.0 46.9": the ground at
  the travel point is z 46.9. Both points now carry the measured ground height. Observed.
- Fourth and fifth runs (`20261209T133632Z`, `20261209T133737Z`): read the place `server only`,
  travel `done` (`!tp` landed at 7322.9 3120.0 46.9), walk 10 m `server only` (7332.7 3120.3
  48.3), on foot `server only`. No `failed`, `not read` or `cannot yet`. Observed (report
  `runs/20261209T133737Z-foundation.report.md`). A bot report is a lead, never proof; the
  client side is not checked yet.
- The `skip-tutorial` scenario was not run live: this character skipped the tutorial by hand
  before the scenario existed. Unknown until a new character runs it.
