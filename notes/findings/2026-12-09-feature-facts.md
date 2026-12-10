# Game facts for the feature scenarios (2026-12-09)

Read from the client's own data files (its default key profiles and item, game mode and town
station tables) and from the server's GM answers and notes. Nothing was decompiled. The live test
round proves or corrects each Inferred line.

## Keys (the client's default profiles; a user rebind changes them)

- Observed: interact `e`; mount summon and dismount `x`; jump `space` (sprint is the same key,
  held); dodge `lshift`; walk `lctrl`; crouch `c`.
- Observed: light attack `mouse1`; block `mouse2`; abilities `q`, `r`, `f`; weapon slots `1`, `2`.
- Observed: map `m`; bag `Tab`; group window `l`; journal `j`; menu `Escape`; chat `Return`;
  PvP flag `u`.
- Inferred: a held `mouse1` is the heavy attack.

## Server answers

- Observed: `!state` is `level xp coins faction pvp inn mount quests done`. No health, no deaths.
- Observed: mount is `foot`, `summoning` or `riding`; pvp is `on`, `pending` or `off`.
- Observed: a PvP toggle outside a sanctuary is `pending` for 30 s, then `on`; in a sanctuary it
  waits.
- Unknown: whether a faction is needed for the PvP flag.
- Observed: `!sheet` has attributes, points, masteries (only those above 0 xp), worn, camp and
  storage. Storage is the storage chests only. No part lists the bag.
- Observed: `!sheet` names trade skills by name (Mining, Smelting, Weaponsmithing in a live
  read).

## Items

- Observed: no tier 1 logging axe exists; the lowest is `2hAxeT2` (needs level 5). Tool slots:
  33 logging, 34 harvesting, 35 skinning, 36 mining, 37 fishing.
- Observed: `2hPickT1`, `1hSickleT1` and `1hSkinningKnifeT1` exist.
- Observed: no mount item is given directly; the reward box `MountItem_MountReward_Box_1` gives
  the first horse when opened from the bag. Inferred: `!give` of the box works.

## Quests

- Observed: the beach quest chain is `12_GetOffBeach`, `12_skinningknife`, `12_boarfeast`,
  `12_crewmates`, `12_survivors`, `12_pillageship`, `12_recoveritems`, `12_demonstorm`,
  `12_demonstorm2`, `12_raisealarm`.
- Observed: `12_skinningknife` gathers FlintT1 and WoodT1 and crafts `1hSkinningKnifeT1`.
- Observed: `12_boarfeast` kills a boar, equips the knife, gets PorkT1 (the drop of a boar),
  cooks at a campfire and gets FoodHealthRecoveryT1.
- Observed: a character that skipped the tutorial gets no later beach quests by itself.
- Observed: an `item` plan line gives its source as free text, with no place; `talk` has its
  place only sometimes.

## Places

- Observed (x, y only; z Unknown): the Monarch's Bluffs crafting stations: Blacksmithing
  (7391.6, 3642.9), Engineering (7349.3, 3653.1), Cooking (7331.8, 3731.3), Smelting
  (7369.3, 3635.3).
- Inferred: tools are crafted at the Engineering station.
- Observed: the Amrine Excavation (`DungeonAmrine`) needs a group of 3 or more, recommends level
  25 and has no level need; its open-world entrance is at 9306.01 3214.86 90.00.
- Observed: `/invite <name>` is a client chat command. Inferred: the invitee accepts with a
  popup that says "Accept".

## First live round (2026-12-09, about 15 min, one bot)

- walk-mode: passed. The path finder walked from the beach start to the Monarch's Bluffs town
  (`!where` 7393.3 3642.8 104.3) and learned blocked cells on the way (Observed).
- gathering: failed. The bot stood at the banana tree with the axe worn (`!sheet` worn
  33:2hAxeT2) and saw the "E Banana Tree" prompt, but a 0.1 s tap of `e` did nothing. A 0.5 s
  hold made the prompt go. Logging stayed at 0. A banana tree is a logging tree (Observed: the
  server's gather bot logs list `BananaTreeSmall (Logging)`), so the fault is in the bot's
  gather action.
- Teleport landing: the short point has the target's z; on a slope the body came down 2.7 m
  lower (Observed). The landing check now refuses only a wrong x, y or a floor above the point.
- mounts: the box shows in the bag under Rewards as a horse picture with no text (Observed).
  A right click on it showed only its tooltip. The tooltip says the box unlocks the mount, and
  the mount is then equipped on the Mount Collection screen (Observed). Not yet built: the box
  open action and the Mount Collection steps.
- Not run (no time): crafting, quests.

## Second live round (2026-12-10, one bot, bot-side fixes)

- Chat reads: a see-through chat panel made the OCR change from read to read; Background
  Opacity 100 made it stable (Observed). Wrapped rows lose words with a low OCR confidence, so
  the panel keeps all words; OCR puts false spaces into sheet entries and after an underscore of
  a plan step id, and reads "plan" as "pian" and "kill" as "kili" or "kiil" (Observed). The
  parsers fold these, and an ask compares parsed answers.
- gathering: passed with a 0.5 s hold of `e` (+88 Logging, Observed).
- mounts: in the bag a quick click on the box opens an Actions menu with "Open"; "Open" shows
  the reveal screen; a click on its "Close" did nothing, Escape closed it (Observed). The Mount
  screen then lists Moonshadow as owned and says: reach level 20 and complete "My Kingdom for
  a Horse" to unlock mounts (Observed). `x` summons nothing before that (Observed). No GM line
  finishes a quest, so the scenario stops there as `cannot yet`.
- crafting: passed. Engineering 2080 to 2600 (+520, the same as the game's result screen;
  Observed). Facts on the way (Observed): the town walls block a walk from the beach; the
  Engineering tent's prompt is "WORKSHOP TIER 2 / E Craft" and shows only under the tent, about
  2 m from its middle point; the Learned list holds "Iron Skinning Knife" (7 Iron Ingot, 2
  Timber, 1 Coarse Leather) and no flint knife; `!give` takes IngotT2, TimberT2 and LeatherT2
  and refuses LeatherT1; the town fee (0.12) needs coins (`!coins 10000` gives 100.00); a held
  click does not pick a recipe, a quick click does; OCR reads the CRAFT button's spaced letters
  as other words; after the craft a result screen shows "Exit Station", whose click goes back to
  the recipe list, and Escape there closes the station.
- Teleport landing: a short point borrows the target's z; on a hill the body landed 5.1 m
  higher at the right x and y (Observed). The z check now holds only for a teleport onto the
  goal itself.
- quests (12_boarfeast): the kill line sends the bot to a boar camp at 6088.6 834.6 129.3
  (Observed). The bot fought unarmed at level 10 and a Wild Boar there showed a skull
  (Observed). Weapon slot 1 is paperdoll slot 24 (`!sheet` worn 24:SoldierArchetype_1hLongsword
  after "Equip to Slot 1", Observed). Armed at level 20, eight-way blind swings still did not
  move the kill line in three plays (Observed). Cannot yet: the bot does not see mobs; it needs
  a mob finder (the nameplate on the screen, or a server read of the mobs near the bot).

## Mob finder round (2026-12-10, 11:20 to 12:13 UTC)

- Nameplate finder (`hcbot/nameplate.py`): over 367 saved shots it found only boar plates, no
  false plate (Observed). A Black Boar plate's gray line had no gray pixels at the bar's left
  end (Observed); the line walk starts at its first gray pixel.
- Screen focal length: four measured turns gave 534 to 598 px; the code uses 567 (Observed).
- A plate fades in after its mob comes into view. Looks 0.2 s after a turn saw boar bodies with
  no plate; looks 1 s after a turn saw the plates (Observed). A plate still fading in has a pale
  red bar, about (150, 80, 77) (Observed), so the red rule is red at least 1.6 times green and
  blue.
- The gray line spans the whole bar and the red part shrinks with health: hurt boars measured
  0.3 to 0.5 (Observed). The hunt hits the most hurt plate first.
- A hit boar runs out of view or under the camera (Observed); the hunt ends only after a full
  look round with no plate.
- `!spawn CK_Boar_10WS10 10 1` at the camp: the kill of a GM boar counts for 12_boarfeast
  (Observed: the plan moved on to `12_boarfeast_02_equip_skinning`). With three spawned boars
  the bot spread its hits and no boar died in three plays (Observed).
- quests: the kill line passed in some runs and failed in others (Observed). Cannot yet: the
  next plan line is an equip line (`event 1 Equipped(1hSkinningKnifeT1)`), which the walker
  does not play.
- OCR of plan lines: quote marks read as `*`, `"` or `”`, and "KnifeT1" read as "KnifeT 1",
  from read to read (Observed). The parser drops both.
- Crash at 12:13 UTC: `edge-http` started again at 12:13:17 UTC; the client logged
  "Disconnected from REP" at 12:13:20, then crashed during the retry (dump in CrashDB/reports,
  Observed). Inferred: the server restart caused the drop, not the bot. An earlier crash came
  about 2 h after login, at "[SteamAuth] Attempting to refresh AWS credentials" (Observed).

