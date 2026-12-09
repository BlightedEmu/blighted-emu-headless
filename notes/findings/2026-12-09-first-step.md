# First step: the patched client with no screen (2026-12-09)

Client: the patched copy (`BlightedNewWorld.exe`, build 25810808) as it was at 03:05 UTC. Its
correction limits at that time: Unknown (see "Correction limits"). Server: the local real-client stack with the bot edge on port 8444.

## Result

| Step of the order | State |
|---|---|
| Start the client with no screen | Done (Observed) |
| Log in with a bot account | Done (Observed) |
| Enter the world | Done (Observed): new character, tutorial ship |
| Press one move key, trace lines of the move | Done (Observed): W held 2 s |
| RAM and CPU of one client | Measured in menus and in the world |

## Facts

- gamescope 3.17 with `--backend headless` gives a virtual display with no window on the
  desktop. It runs its own Xwayland (here `:1`) and a control socket (`gamescope-0`).
  Observed.
- `xdotool` key and mouse events through XTEST reach the game in gamescope's Xwayland. A plain
  `xdotool click` did not press a game UI button; a move, a 0.3 s pause and a press held
  0.15 s did. Observed.
- `gamescopectl screenshot <path>` writes the composed frame. `xwd` of the Xwayland root fails
  (BadMatch, the root is rootless). Observed.
- The bot edge's `/launcher/info` gives the launch template `-ChannelService
  https://login.local.blightedemu.com -LoginChannelOverride {session} -AuthBackend nw
  -CognitoPool <id>` and six Amazon mirror names. Observed.
- A game session key from the bot edge (8444) is taken by the live edge (443): Game.log shows
  `CGame::OnCampfireLoginComplete, login successful` and `ConfigureLogin MODE_GATEWAY`.
  Observed.
- The game renders with Direct3D 12 (`Initializing Render Module RenderD3D12`), so it runs on
  vkd3d-proton and `VKD3D_FRAME_RATE` caps its frame rate. Observed.
- The Frida gadget with `delaytrace.js` loads in the headless client: `delaytrace v3 ready,
  base 0x140000000`. Observed. No OWN lines yet, because the client did not enter the world.
- A new Proton prefix shows first-start screens: narration, a seizure warning, basic settings,
  brightness, then the Terms of Use and Code of Conduct with "I Accept". Observed.
- The client keeps these choices in `AppData/Roaming/AGS/New World/savedata/usersettings_*.javsave`
  of the prefix: the user's own launcher prefix has such a file and does not show the screens.
  Inferred (file names and dates, not the file contents).
- The title screen text says that a key press there agrees to the Terms of Use. The tool pressed
  space there once in the first run. Observed.
- A service of the PC (falcond) moves the game's processes into child cgroups
  (`falcond-dmem-*`) of the bot's unit and sets the game to nice 10. Memory and CPU totals of the
  unit still count them. Observed.

## The move (Observed, second run, 2026-12-09)

The user said yes to "I Accept" in chat. The tool clicked it, made a Soldier character with a
made-up name and entered the tutorial ship. It holds Esc to skip a cut scene, right button to
block, left button to attack, held left button for a heavy attack, left shift to dodge: the
client took each one (screenshots `r2-*.png`).

`hold hcbot01 w 2`: key down at Unix 1796786129.978, up at 1796786131.992. The trace's OWN lines
(one per 200 ms shown, trace log `20261209T030528Z.log`):

| utc_ms | counter | pos x,y,z | corr |
|---|---|---|---|
| 1796786129881 | 5264 | 478.492,849.692,89.386 | 0.000,0.000,-0.009 |
| 1796786130082 | 5270 | 478.270,849.696,89.389 | 0.071,-0.002,-0.011 |
| 1796786130281 | 5276 | 477.738,850.047,89.402 | -0.163,-0.250,-0.007 |
| 1796786130682 | 5288 | 475.567,850.158,89.421 | -0.251,-0.414,-0.010 |
| 1796786131081 | 5300 | 473.368,850.192,89.444 | -0.256,-0.417,-0.015 |
| 1796786131482 | 5312 | 471.170,850.226,89.525 | -0.263,-0.420,-0.009 |
| 1796786131682 | 5318 | 470.121,850.146,89.817 | -0.316,-0.409,0.007 (corr_blend 0.200) |
| 1796786131882 | 5324 | 469.901,850.163,89.799 | 0.030,-0.325,-0.110 |
| 1796786132082 | 5330 | 469.915,849.835,89.735 | -0.000,0.000,-0.001 |

- The client moved about 8.6 m in about 2 s, 1.1 m per 200 ms while it ran. Observed.
- The movement starts in the first step after the key down (counter 5270). Observed.
- While it ran, the `corr` offset stayed near 0.25 m, 0.41 m in x, y (about 0.48 m). Observed.
  Its meaning (the offset of the last reconcile toward the server's place) is Inferred, from the
  trace script's own header. If it is that, the gap is far over the retail 0.01 m limit for a
  moving client. Inferred.
- After the stop, y went from 850.163 to 849.835 in one 200 ms step: a 0.33 m change with no key
  held. Observed. That it is a pull-back to the server's place is Inferred.

## Measures of one client (cgroup of `hcbot-<bot>`)

| Screen | Frame cap | CPU | RAM (anon) | RAM peak | GPU memory |
|---|---|---|---|---|---|
| Terms screen | none | 7.4 cores | 4.1 GiB | 5.6 GiB | 2.2 GiB |
| Title screen | none | 8.5 cores | 4.0 GiB | 4.3 GiB | 2.2 GiB |
| Title screen | 30 fps | 4.4 cores | 4.0 GiB | 4.3 GiB | 2.2 GiB |
| World, tutorial ship, standing | 30 fps | 2.2 cores | 5.1 GiB (6.2 GiB with file cache) | 6.3 GiB | 2.4 GiB |

All Observed (20 s or 30 s windows, 1280 x 720, game graphics quality 3).
Almost all CPU is the game process itself, not gamescope or Wine (Observed, `top`).

How many at once: about 5 clients next to the running stack, at a 30 fps cap. Inferred from the
world values. RAM is the limit: about 6.5 GB each, and about 38 GB was free with one client
running. GPU memory (16 GB card, Observed: mem_info_vram_total 16304 MiB; about 2.5 GB each) also
allows about 5. CPU (28 cores, about 2.2 each) allows more. The menus need more CPU (up to 4.4
cores at the cap), so start the clients one after another. A busy place in the open world may
need more of each: Unknown.

## Open

1. Each new bot prefix shows the first-start screens and the Terms of Use again. The user said
   yes in chat to clicking every accept window of the game client for the bot accounts.

## Correction limits

- Decision (user, 2026-12-09): the bot uses the retail limits. The user had the 0.5 m change
  taken out of the client patch.
- Retail limits: 0.01 m while moving; at rest on the ground 0.3 m flat and 0.5 m in height;
  past 1.0 m the whole gap is pulled back at once. Source: the emulator's
  `nw_messages::correction::CorrectionLimits::RETAIL`, which names `FUN_144870090`. Observed
  (read in that file; the function facts are the emulator's own).
- The 0.5 m height limit at rest is a retail value, not a patch. The user also holds this.
- The removed patch raised the 0.01 m and 0.3 m values to 0.5 m. Reported by another work
  session (not checked here).
- Byte check by another work session, reported, not checked here: retail `NewWorld.exe` (build
  25810808) writes the defaults with 8 `MOV dword [RDI+field], imm32` at VA `0x140FEC21A`:
  `+0x2f0` CorrectionThreshold 0.01, `+0x2f4` IdleVertical 0.5, `+0x2f8` IdleHorizontal 0.3,
  `+0x2fc` AddedErrorDistancePerMissedServerState 0.4, `+0x300` max missed states 5, `+0x304`
  ErrorDistanceForFullCorrection 1.0, `+0x308` FailedCorrectionsBeforeSnap 4, `+0x30c`
  RequiredPhysicalCorrectionFraction 0.5. The current `BlightedNewWorld.exe` (06:38) has the same
  values. The retail remote config and the retail capture index change none of them. Whether a
  message type of the client can change them: Unknown. Source line: research repo
  `notes/findings/2026-12-06-client-take-over-check.md`, section 5.
- The emulator's `scripts/patch-client.py` names none of the limits. Observed (text search).
- At 06:55 local time, `BlightedNewWorld.exe` and `NewWorld.exe` differ in 119 bytes. No
  changed byte group is the float 0.5 (`00 00 00 3f`). Observed (`cmp -l`).
- No `.cfg`, `.ini`, `.txt`, `.json` or `.xml` file in the game folder names the limits.
  Observed.
- Live read, 2026-12-09 12:14 UTC, bot client on the 06:38 `BlightedNewWorld.exe`: threshold
  0.0100, idle_vertical 0.5000, idle_horizontal 0.3000, per_missed_state 0.4000,
  max_missed_states 5, full 1.0000, failed_before_snap 4, physical_fraction 0.5000. These are the
  retail values. Observed (`hcbot/frida/client.js`: it keeps the object that the settings getter
  `FUN_141026150` returns and reads the fields that `FUN_144870090` and `FUN_144859cf0` read; the
  field offsets are from the sweep C text).
- Each traced bot run now writes these values to `trace/<stamp>.client.log`, again at each
  change. A run whose client log does not show the retail values is not a retail-limit run.
- `BlightedNewWorld.exe` changed at 06:38 local time, after the first-step run. The limits of the
  copy that ran in the first step: Unknown.

## Bot sound

- With Wine's sound drivers off (`WINEDLLOVERRIDES=winepulse.drv=d;winealsa.drv=d`), the client
  crashed at start (crash dialog). Observed, 2026-12-09.
- So each bot unit runs `hcbot sound-guard`: it mutes each sound stream of a process in the bot's
  unit as soon as the stream appears. Observed: the bot's 2 streams were muted, the streams of
  other programs were not changed.

## Server set-up (reported, not checked here)

- The bot account `hcbot01` has the rank `game_master` on the local stack (table `admin_rank`
  of the local `nw_global` database, given 2026-12-09 03:08 UTC). Reported by another work
  session; this project did not check it. The rank is likely read at login (Inferred), so a
  client that was logged in before then must log in again.
- Rule: use game master commands only to set up the character before a measured window, never
  inside one.
