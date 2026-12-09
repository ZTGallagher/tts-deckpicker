# TTS Deck Picker

A Tabletop Simulator tablet that picks Commander decks by color, bracket, strategy and vibe, and spawns them onto the table. See [SPEC.md](SPEC.md) for the full design.

## Usage

Build the object and copy it into TTS's Saved Objects folder:

```bash
python3 tools/build_object.py --install
```

In TTS, open **Objects → Saved Objects → DeckPicker**, take a seat, and use the tablet.

### Picker tab
- **Colors:** toggle W U B R G, or **C** for colorless. The mode button cycles between
  *Exactly these* (identity equals the selection), *Includes these* (has at least those colors) and
  *Within these* (uses only those colors; colorless decks fit too).
- **Bracket:** toggle 1-5 (any selected bracket matches).
- **Strategy / Vibe:** opens a chooser grid; a deck matches if it has any of the picked tags. The
  number next to each tag is how many decks carry it. Filter groups combine with AND.
- **Exclude recent:** skips the last 15 decks *you* spawned (whoever clicks Reroll or a filter).
- **Reset** clears every filter. **Reroll** picks a random match; **<** and **>** step through them.

### Precons tab
Official precons, newest first, 8 per page. Tap one to select it. Precons are never in the random pool.

### Recent tab
The decks the clicking player has spawned, newest first (up to 50 per Steam ID, saved with the
table). Tap one to select it again. **Show mine** switches the list to whoever clicks it.

### Action bar (every tab)
- **SPAWN DECK** spawns the selected deck in front of your seat through rikrassen's importer server,
  then privately tells you how it wins.
- **Copy link** prints the deck's source link to you only (TTS has no clipboard; copy it from chat).

To spawn a list of your own, paste it into the tablet's **Description** (right-click → Description)
in the importer's text format (`Commander` section, then `Deck`, lines like `1 Sol Ring`).
Spawning uses that list until you clear the description.

### Deck data
Every deck in `data/decks.json` is built into the tablet, so every color identity x bracket that has
decks works offline. Build output says how many decks and cells went in (`--per-cell N` caps each
identity x bracket cell at N decks, if the object ever needs to shrink). The strategy/vibe labels
from `data/taxonomy.json` and every precon in `data/precons.json` are built in too.

The data is a Lua table literal (TTS's `JSON.decode` takes ~14 s on 500 KB; a table literal compiles
almost instantly). Decklists are packed: each distinct list line goes once into a shared dictionary
and each deck keeps a short code string, decoded only when it is spawned or sent to the importer.
With 1,152 decks and 178 precons the object is about 925 KB and the tablet is ready about 0.3 s
after it spawns.

When nothing matches the filters exactly, the picker shows the nearest decks and says so on the
card, for example *No Colorless B1 decks; showing Colorless B2*. Tags are relaxed first, then
bracket, then colors. With **Exclude recent** on, decks you spawned recently stay hidden unless
nothing else is left.

On load the tablet also fetches `DATA_URL` and `PRECONS_URL` (see the top of `src/deckpicker.lua`).
Whatever they return is merged over the built-in set: a deck with the same `id` replaces the
built-in one, new ids are added. If they fail (e.g. the repo isn't public yet) the built-in set is
used and the log says the URL was unavailable. (They aren't published yet, so today every load
logs two "404" lines; `task health` and the tests don't depend on them.)

The URLs must serve a JSON array with **one deck object per line**:

```bash
python3 tools/build_object.py --write-min   # writes dist/decks.min.json and dist/precons.min.json
```

TTS's `JSON.decode` takes minutes on a multi-megabyte string, so the tablet splits the download
into lines and decodes a few decks per frame (the full 1,140-deck set loads in about 6 seconds
without stalling the game).

## Development

Everyday commands live in `Taskfile.yml` ([Task](https://taskfile.dev), `brew install go-task`).
`task` lists them all; the main ones:

| Task | What it does |
|---|---|
| `task setup` | install the worker's npm packages, check python3 / luajit / node |
| `task build` / `task install` | build the tablet / build and copy it into TTS's Saved Objects |
| `task test` | every offline test: tablet (LuaJIT), Python + data, service |
| `task test:tts` | in-game checks with TTS running: spawn, all 160 cells, accent search |
| `task health` / `task health:all` | live checks, each problem with its likely cause and next step; `:all` adds Cloudflare's view |
| `task dev` | the feedback service locally on :8787 |
| `task cf:deploy` | test, migrate and deploy the service, then health-check it |
| `task cf:logs` / `cf:stats` / `cf:sql -- "..."` | live logs, daily counts, ad-hoc SQL |
| `task cf:backup` / `cf:export` | database as SQL / ratings as JSON, into `backups/` (git-ignored) |
| `task cf:pause` / `cf:resume` | switch ratings and spawn logging off and on; nothing is deleted |
| `task cf:rollback` | go back to the previous deploy |
| `task cf:down` / `cf:up` / `cf:destroy` | delete the Worker / bring it back / delete Worker and database (all ask first and back up) |

**Tests.**
- `tests/lua/`: loads the built tablet (`dist/DeckPicker.json`) headless under LuaJIT with a fake TTS
  (`tts_stub.lua`) and drives it through its buttons: every filter cell, every deck list,
  spawning, averages, the Feedback tab against a fake service. A full passing run rewrites
  `worker/test/fixtures/tablet-requests.json`, the exact request bodies the tablet sends; the
  service's `contract.test.ts` checks them against its validator, so the two can't drift apart.
- `tests/python/`: unit tests for the build and data pipeline, plus integrity checks on the
  committed data (every cell filled, every list 100 cards, tags in the taxonomy, averages complete).
  Offline: the network is blocked inside the tests.
- `worker/test/`: the service in the real Workers runtime.

TTS runs MoonSharp, not LuaJIT, so string handling can differ (accents did); `task test:tts`
covers what the headless tests can't.

**Cost.** On Cloudflare's free plan nothing can be billed: past the daily limits (100,000 Worker
requests; D1 5M rows read, 100k written) requests just fail until the next day, and the tablet
carries on without the service. `task health:all` shows the last 24 hours against those limits.
`task cf:pause` is the off switch if something goes wrong.

### Testing against a running TTS

```bash
python3 tools/tts.py test-spawn --no-deck            # spawn a test copy of the tablet near your seat
python3 tools/tts.py call dpState                    # filters, match count, selection, fallback note
python3 tools/tts.py call dpClick '{"fn":"onColor_W"}'   # press any button as the seated player
python3 tools/tts.py call dpLabels                   # every button label on the tablet
python3 tools/tts.py sweep                           # all 32 identities x 5 brackets via the buttons
python3 tools/tts.py cleanup                         # remove the test copy
python3 tools/tts.py call dpForceFallback '{"on":true}'  # next spawns use the backup spawner (no importer)
python3 tools/tts.py call dpSetCardsUrl '{"url":"http://127.0.0.1:8765/cards.txt"}'  # unpushed card table
                                                     #   (serve it: cd dist && python3 -m http.server 8765)
python3 tools/tts.py exec "return #getAllObjects()"  # run Lua in Global
```

`test-spawn` uses its own copy (GUID `dptest`, named "Deck Picker (test)") and only ever replaces
that one, so a tablet you placed from Saved Objects is never touched. `call` and `sweep` use the
test copy when it exists, otherwise your tablet (`--guid` to pick).

## Credits

Deck spawning is done by rikrassen's MTG Deck Importer server. When it is unavailable the tablet's backup spawner builds the deck itself, adapting the card-object code of [Card Importer](https://github.com/MrVokerr/tts-card-importer) (MIT, © 2026 Vokerr); its card table (`dist/cards.txt`) is built from [Scryfall](https://scryfall.com) bulk data. Card images are served by the `img.klrmngr.com` mirror of [Scryfall](https://scryfall.com) images. Card images © Wizards of the Coast. This is unofficial Fan Content, permitted under the Wizards of the Coast Fan Content Policy.
