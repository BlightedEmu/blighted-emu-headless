# Feature bot: phases 2 to 8 in one build (design, 2026-12-09)

User decision (2026-12-09): no more phases. Build gathering, mounts, crafting, quests, walk mode,
PvP and dungeons at once, then test everything live and fix what does not come back right. The
foundation design (`2026-12-09-feature-bot-design.md`) stays in force: its goals, non-goals,
anti-goals, constraints and step results.

## Shared parts

1. **Chat mark.** The server has `!echo <text>` (answers with the text, changes nothing; emulator
   README, GM chat commands). `ask` says `!echo <mark>` with a new random mark, then the read
   line, and takes only the rows after the mark row. This replaces the old-row match
   (`new_lines`), which could not tell repeated rows on a full panel apart.
2. **Check forms.** Besides `expect`, `near` and `away_from`:
   - `baseline = "<step name>"` with `grew = ["<key>", ...]`: each key's number must be higher
     than in the answer of that earlier step (a gather raises a trade skill, a kill raises xp).
   - `differs = { key = "value" }`: the key must not have that value (`mount` is not `foot`).
3. **More than one bot.** A scenario may name roles: `bots = ["main", "second"]`. A step's `bot`
   key says which role acts (default: the first). The command maps roles to bots:
   `hcbot scenario main=<bot> second=<second-bot> <file>`. Each role has its own display, body,
   chat reads and screenshot folder. New kinds `walk_to_bot` and `face_bot` go to, or turn to,
   another role's current place (from that bot's trace). A `say` line or check `args` may hold
   `{character:<role>}`: the character name of that role's bot, from
   `local-data/bots/<bot>/character.json`, written once with `hcbot character <bot> <name>`.
4. **`face` kind.** Turns the body to a point (`to`): for a node, an NPC or a fight.
5. **Walk mode (path finder).** Builder's call, named here so the user can change it: the bot has
   no map of the ground (the client's level data is not read, and the server's walk map is
   server code). The path finder is A* on a 2 m grid of the ground plane, with blocked cells
   learned from the walks: a stuck walk marks the cells ahead of the body as blocked, and the
   path is planned again. The blocked cells are kept per world in
   `local-data/walkmap/<world>.json`, so later walks know them. A walk that finds no path or
   uses up its replans fails as "no path". Cost: the first walk through new ground learns
   walls by bumping into them; water and cliff edges are learned the same way.
6. **Quest walker (`quest` kind).** `quest = "<objective id>"`. The bot asks `!questplan`, does
   the first plan line it can play the way a player does, asks again, until the quest is no
   longer running
   (then the step's check, usually `!queststate` done, decides). Plan words (server plan lines,
   read as facts):
   - `go x y z`: travel to the place.
   - `talk <npc> at x y z`: travel near it, face it, press the interact key, then click the
     dialog texts of `QUEST_DIALOG_TEXTS` that show, in order.
   - `kill <vitals> <count> at x y z ...`: travel there and fight: face each of eight ways and
     swing (light attack) twice, then ask the plan again (the bot sees no mob, so it swings
     round itself until the plan line goes).
   - `item ... at x y z`: travel there and gather (interact key, then the gather time). An
     item line with no place (the server gives the source as free text, such as "the drop of
     Boar") is not played.
   - `use <tag> <object> <count> at x y z`: travel, face, interact.
   - `wait`: wait and ask again.
   - Any other word (`craft`, `song`, `fish`, `pvp`, `equip`, `stop`, ...) is not played. When
     no line of the plan can be played, the step is `cannot yet` and names the lines.
   A quest that runs more than `QUEST_LIMIT_PLANS` plan lines fails as "too long".

## Features (one scenario each in `scenarios/`)

| Scenario | What the player does | Server check |
|---|---|---|
| `gathering` | Wears a logging axe (set-up), walks to the banana tree by the beach start, faces it, gathers | `!sheet` `masteries.Logging` grew |
| `mounts` | Summons the mount, rides 10 m, dismounts | `!state` `mount` differs from `foot`, then `foot` again |
| `crafting` | Gets the ingredients (set-up), walks to a station, opens it, clicks the recipe and Craft | `!sheet` the trade skill grew |
| `quests` | Takes a starter quest (set-up `!questreset` + `!quest`), walks it with the quest walker | `!queststate` `done` |
| `walk-mode` | Walks about 520 m from the beach start to the Monarch's Bluffs town with the path finder only | `!where` far from the start |
| `pvp` | Two bots: both flag PvP, one walks to the other and swings | `!state` `pvp` on for both; the hit itself needs a server read of health (see Requests) |
| `dungeons` | Three bots: group by chat invite, go to the Amrine Excavation entrance, open it, click Enter | `!where` of the first bot far from the entrance (inside the instance) |

The game facts in the scenarios (keys, item ids, places, dialog texts) carry their proof word in
a comment. Inferred values are proven or fixed in the live test round.

## Step options added in the build

- `press`: `after_s`, a wait after the actions (a gather, a mount summon, the PvP flag time).
- `travel`: `mode` (`walk` or `teleport`) over the run's mode; with `walk`, `to` may be a flat
  x, y (for a place whose z is Unknown, such as the town stations).
- `click_text`, `click_picture`: `button` (3 is a right click, as on a bag item).

## Requests to the server (to the user)

- A read of the bag: `!sheet` has no bag part, so a gather or a craft is checked by its trade
  skill only, not by the items it gave.
- A read of health and deaths (for example in `!state`): a PvP hit and a dungeon fight cannot be
  checked on the server without it. Until then those checks are `cannot yet`.
- A read of the group (members, instance): a dungeon group is checked by place only.
