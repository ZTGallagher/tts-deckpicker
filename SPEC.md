# TTS Deck Picker: Design Spec

A tablet object for Tabletop Simulator. Players filter Commander decks by color, bracket, strategy and vibe, spawn a deck straight onto the table, and rate how well its tags matched what happened.

Status: **pre-discovery**. This doc captures decisions so far; open questions are at the bottom.

---

## 1. The tablet

### Tabs
| Tab | Purpose |
|---|---|
| **Picker** | Filter, then roll at random or browse the matches. The main screen. |
| **Precons** | Browse official precons by set or commander and pick one directly. Precons are never in the random pool. |
| **Recent** | Decks this player has spawned, newest first. Tap one to re-pick it. |

### Picker filters
- **Colors:** W U B R G toggles plus **Colorless**. Mode: *exactly these* (default) or *includes these*.
- **Bracket:** 1–5 (multi-select).
- **Strategy:** multi-select tags (aristocrats, tokens, voltron, spellslinger, landfall, reanimator, stax, combo, group hug, …). The final list comes out of discovery.
- **Vibe:** multi-select (chill, jank, spicy, political, big dumb creatures, flavorful/tribal, durdle, fast). The final list comes out of discovery.
- **☐ Exclude recently played** (checkbox).
- **Find commander** (button beside the result navigation): type part of a name (typos, accents and word order are forgiven) and pick from the commanders that have pool decks. The chosen commander replaces the Colors row (click it to change, **X** to go back to colors); bracket, strategy and vibe filters still apply, and if none of that commander's decks fit, they are relaxed, never the commander. Saved with the tablet.

### Result card
Commander, deck name, colors, bracket and tags. The how-to-win line is not on the card (everyone can see the card); it goes privately to the spawner.
Buttons **⟳ Reroll** and **◀ ▶** step through the matches.

### Average button
When the shown deck's commander has EDHREC average decks, an **Average** button sits beside ▶. It opens a chooser:
- **Bracket row:** All brackets, then each bracket with at least 30 decks behind it (the one matching a single selected bracket filter is highlighted).
- **Theme row:** the commander's top 3 EDHREC themes (all brackets), e.g. Aristocrats (2,996), Tokens (1,430).

Picking one fetches that commander's file (`dist/avg/<slug>.json`, written by `runner/averages.py`, about 13 KB), shows it on the card as "EDHREC average: <choice>", and Spawn works as usual. Files are fetched only on demand and cached for the session; the embedded index (which commanders have which lists) means drawing the chooser needs no fetch. Average decks spawned this way show up in Recent and reopen from there. The private message says it's an average list, not one tuned deck.

Average decks are **not** in the random pool, except to pad a color × bracket cell that has fewer than 15 real decks (`discover.py --pad-to`).

### Action bar (bottom)
```
[      Copy link      ]  [        SPAWN DECK        ]
       small gray                 big green
```
- **Spawn deck:** sends our snapshotted list to rikrassen's importer server (see §3). The deck appears in front of the player who pressed it, with commander(s) and tokens. Piles go to the first free spot in a 3x3 grid of rows in front of that player's hand, never nearer another seated player's hand than their own and never onto earlier piles (checked with Physics.cast, plus short-lived claims in a Global table so simultaneous spawns from several tablets don't pick the same spot). With no free spot the tablet asks the player to clear space and spawns nothing.
- **Copy link:** prints the source URL (Moxfield/Archidekt) to that player only.

### Private messages
On spawn, the player who pressed the button gets private on-screen messages (`broadcastToColor`, which also lands in their chat log; nothing is printed twice) that nobody else sees:
> **Teysa Karlov: Aristocrats.** Sacrifice tokens for value, double every death trigger, and drain the table out with Blood Artist effects.

### Memory
`onSave` keeps a recent-spawn list per Steam ID (capped at about 50 entries). It persists with the save and drives both the *Exclude recently played* checkbox and the Recent tab.

---

## 2. Data

### Source of truth: `data/decks.json`
A curated list kept in the repo and edited through PRs. Schema sketch:
```jsonc
{
  "id": "teysa-aristocrats-b3",
  "name": "Teysa Death Triggers",
  "commanders": ["Teysa Karlov"],
  "colors": "WB",              // WUBRG order; "" = colorless
  "bracket": 3,
  "strategies": ["aristocrats", "tokens"],
  "vibes": ["political"],
  "salt": 2,                   // 1-5, seeded from EDHREC salt, refined by feedback
  "how_to_win": "Sacrifice tokens for value, double every death trigger, and drain the table out with Blood Artist effects.",
  "source": "https://moxfield.com/decks/...",
  "precon": false,
  "list": [ { "qty": 1, "name": "Blood Artist", "set": "...", "cn": "..." } ]  // snapshot, filled in by the runner
}
```

### Coverage target
Each **color identity × bracket** cell gets 5–10 decks: 32 identities × 5 brackets ≈ 160 cells, so roughly **800–1,600 decks**.
Strategy and vibe are **tags that filter inside a cell**, not cells of their own. Treating them as full permutations would mean tens of thousands of decks. Rare combinations, like a bracket-1 five-color deck, will be thin, and that's acceptable.

### Automated runner (GitHub Actions, scheduled)
**Built (Dec 2026): the weekly deck check** (`runner/check.py`, `.github/workflows/deck-check.yml`, Mondays). It reports and never edits data: our snapshots stay exactly as curated, and changes go through a person.
- Re-runs the bracket rules on every deck (bans from this week's Scryfall data, Game Changers from the official list in `runner/brackets.py`) and reports what's new since selection; precons that, as printed, hold cards banned since are a note.
- Every card name must be in `dist/cards.txt`, or the backup spawner couldn't build it.
- Live services: `tools/health.py` (feedback service, published data, importer) and a sample of image-mirror URLs.
- Re-fetches every Archidekt deck and notes ones deleted, made private or edited upstream (our copy still spawns; only "Copy link" is affected), and ones whose owner changed the bracket label. When our copy is still the owner's exact list, the new label is followed, up or down but never below the rules' minimum (`runner/relabel.py`); the changes go on the branch `deck-check/relabels` for the owner to merge, never straight to `main`.
- Recomputes every deck's bracket floor from current card and combo data: a deck newly below it (a combo Spellbook only just catalogued, a card added to the Game Changers) is a problem. `tests/python/test_data_integrity.py` checks the same floor offline, from each deck's stored Spellbook check, so a deck below the rules can't ship.
- Problems open or update one `deck-check` issue (GitHub emails the owner); a clean run closes it. The workflow re-enables itself each run so GitHub's 60-day inactivity rule never switches it off.

Originally planned here, still manual: re-harvesting (`task data:discover`, `data:averages`, `data:cards`, then `task build`). Its steps:
1. Reads `decks.json`, re-fetches each source list, and snapshots it (so a deck that changes or is deleted upstream doesn't break anything).
2. Resolves every card through Scryfall bulk data (with a proper `User-Agent`), validates color identity and legality, and flags anything broken.
3. Records each card's Scryfall UUID (for the fallback spawner) and checks that images exist on the CDN (§3).
4. Publishes `dist/version.json` plus `decks.min.json`, `precons.min.json` and `avg.min.json` (every build writes them). On load the tablet fetches only `version.json`; when it differs from the built-in data version, it downloads the three files and, if all arrive complete, they replace the built-in data. So an old saved tablet picks up new decks without being re-saved, and an up-to-date one downloads nothing.

---

## 3. Card images (the hard constraint)

What Scryfall changed (from the [Scryfall blog](https://scryfall.com/blog), **Oct 14, 2026**):
- Generic user agents, **`UnityPlayer` included**, are not allowed for scripted image requests. TTS can't change its user agent, so the tablet must **never load images from Scryfall directly**.
- After **Jan 1, 2027** most JPEG sizes go away, leaving one JPEG (`jpeg`, 488×680) plus WebP. PNG can't be hotlinked. (The importer server already serves Kai `display/*.webp` URLs, so current TTS appears to load WebP fine. To be confirmed in the PoC.)
- Scryfall *asks* popular apps to download and re-serve their own image copy, and added `/cards/manifest` with `image_updated_at` for daily syncs. This is the "batch pull on a cadence" you'd heard about.
- Bulk data is now `.jsonl.gz` (since Jul 2026).

### What the community importers do today (checked Dec 2026)
**rikrassen's "MTG Deck/Draft/Cube Importer"** ([Workshop 2265064081](https://steamcommunity.com/sharedfiles/filedetails/?id=2265064081)) is the one our table uses. It's bundled into Pie's MTG table (Workshop 2296042369). The author is GitHub user `nikklassen`, and the repo [nikklassen/tts-mtg-deck-importer](https://github.com/nikklassen/tts-mtg-deck-importer) only tracks issues. These details come from the copy of its Lua in your local TTS saves:
- **It's a thin client over a closed-source server.** The Lua calls `WebRequest.custom('POST', 'https://importer.rikrassen.com/build', ...)`. The body is `{ url | data, hand, backURL, ... }`, where `data` is raw decklist text and `hand` is the player's hand transform. The server replies with **NDJSON**, one ready-made TTS object per line, and the client just calls `spawnObjectJSON` on each. Card lookup, image choice, DFCs and tokens are all handled server-side.
- **Images** in the objects it spawns point at **`img.klrmngr.com`**, a UUID-keyed mirror of Scryfall images: `https://img.klrmngr.com/large/{front|back}/{u[0]}/{u[1]}/{uuid}.jpg`. Some users also report `wsrv.nl`.
- **What the author allows:** in issue #12 (Nov 2026) the author says: *"You're free to make your own client/build off of mine, other people already do that."* Issue #4 (Jan 2026) shows it became "the only working importer" after Scryfall's crackdown, and the author is scaling it up. Its server runs on GCP and identifies itself as `mtg-tts-import` to deck sites.
- Known risks: it's a single person's closed server (issue #3 asks for the source; the author declined). Some ISPs block `img.klrmngr.com`, for example in Spain during LaLiga matches.

The other importer on your table is **Card Importer 6.6**, the maintained fork of Amuzet's: [MrVokerr/tts-card-importer](https://github.com/MrVokerr/tts-card-importer), MIT. Amuzet disabled the original on Jan 20, 2026. The fork takes its images from the same `img.klrmngr.com` CDN and card metadata from JSON shards on Cloudflare R2, which a GitHub Action rebuilds from Scryfall bulk data.

### Our approach: spawn through rikrassen's server, keep a self-built fallback
1. **v1 spawning: call `importer.rikrassen.com/build` directly** with `data` set to our **snapshotted decklist** (not the source URL), so a deck that gets edited or deleted upstream still spawns exactly as curated. We send an extra header (`X-Client: tts-deckpicker/x.y`) so the author can identify our traffic. **We host nothing and write no image or DFC code.**
   - Before the Workshop release: open an issue on `nikklassen/tts-mtg-deck-importer` saying what we're building and asking whether the traffic is OK. The same courtesy goes to `klrmngr` for the image CDN.
2. **Fallback: spawn it ourselves (built, Dec 2026).** When the importer request errors, sends no cards, or hasn't answered after 40 s, the tablet builds the deck itself and tells the spawner privately ("the deck importer is unavailable (...), so the backup spawner is building this deck"). A late importer answer after the timeout is dropped. Everything after the spawn (recent memory, service log, ready message, plan line) is the same as the importer path.
   - **Objects:** `spawnObjectData`, one `CustomDeck` per distinct card on a 1×1 sheet, following the MIT-licensed card code of the Vokerr fork (attributed in `src/deckpicker.lua`). Piles go in the importer's row (`freePileSlots`): main deck face down, commander(s) face up (one card, or a two-card pile for partners), tokens face up (up to 40 distinct tokens the deck's cards make, from Scryfall's `all_parts`). Double-faced cards (transform, MDFC, …) get their back face as TTS state 2, with its own name. Split, adventure and flip cards are one image.
   - **Images:** `https://img.klrmngr.com/display/{front|back}/{u[0]}/{u[1]}/{uuid}.webp`, the same WebP copies rikrassen's server uses. Kai's `large/*.jpg` copies miss recent sets (~4% of a sample 404'd); the WebP ones had every card and token we sampled, and they load in TTS. The card back is Card Importer's generic MTG back. Nothing is loaded from Scryfall at runtime.
   - **Card identity: a hosted card table, `dist/cards.txt`** (`runner/cards.py`, `task data:cards`). At build time every card name in `data/decks.json`, `data/precons.json` and `dist/avg/*.json` (~22k names) is resolved against Scryfall's `default-cards` bulk file (cached 7 days under `.cache/bulk/`). The printing chosen is the newest *plain* one (paper, regular frame, not a promo, not The List or Secret Lair) released at least 30 days ago, so a brand-new set never outruns the mirror. One line per name, `name<TAB>scryfall id<TAB>flags<TAB>token ids[<TAB>back face]`, plus a line per token: about 1.3 MB. The tablet fetches it from GitHub (like the average decks) the first time it needs it in a session and looks names up with plain `string.find`, so nothing has to be decoded (~0.6 s to build a 100-card deck in TTS).
   - **Why hosted, not embedded:** embedding even a compact id per list line would add ~0.4–0.5 MB (+20%) to the 2.2 MB object for a path that's normally never used, and decks loaded online after release (`decks.min.json`) would have cards an older object doesn't know. The hosted table changes with the data and costs the object nothing (it grew by ~13 KB of script). Resolving at spawn time through Scryfall's `/cards/collection` was ruled out: TTS can't send its own User-Agent, and Scryfall bars generic ones. The cost: the fallback needs GitHub reachable, as average decks already do. `tests/python/test_cards.py` fails when a list has a card the committed table doesn't (fix: `task data:cards`).
   - Lists pasted into the tablet's description may carry names outside the table; those cards are skipped and the spawner is told which.
   - Test hooks: `dpForceFallback {on=true}` (skip the importer), `{on=false, timeout=0.5}` (ask it, give up fast), `dpSetCardsUrl {url=...}` (e.g. a local `python3 -m http.server` over `dist/`), `dpLastBackupSpawn`, `dpBackupBuild {list=...}`.
3. **Last resort: our own image mirror.** If Kai disappears or gets blocked, the runner downloads only the cards our decks use (an estimated 10–15k printings, about 1–1.5 GB as JPEG) from Scryfall with our own User-Agent and uploads them to **Cloudflare R2**. R2 is a storage bucket: the runner uploads with an API key kept in GitHub Secrets, and TTS loads the files over plain HTTPS from a public URL. The free tier is 10 GB with free egress. Vokerr's `R2/MIRROR.md` documents this setup.

- We follow Scryfall's image rules (no cropping or watermarks, and the artist/copyright line stays intact) and data rules (our app adds value and doesn't simply proxy the data).

---

## 4. Feedback loop

Players report how accurately a deck was tagged. The reports pile up somewhere central, and a scheduled agent proposes tag corrections **as PRs for a human to merge**. Nothing changes `decks.json` automatically.

### In-game
- A fourth tab, **Feedback**, opens on the decks the player recently spawned: this tablet's memory merged with the service's (`POST /recent`), so the list survives the tablet being deleted and re-spawned. Each spawn is logged with `POST /spawn` (Steam players only).
- **Other deck...** searches commanders in the deck data (typo-tolerant: prefix, word starts, substring, letters in order; accents fold). The player then picks one of that commander's decks, or "not sure / not listed", which rates the commander itself (deckless feedback, with the bracket it played at).
- The form, on the tablet:
  - **Power vs. bracket:** weaker · about right · stronger
  - **Salt:** 1–5
  - **Strategy tags right?** yes · partly · no (or, deckless, **Bracket it played at** 1–5)
  - **Vibes:** each claimed vibe cycles ? / yes / no
  - **Optional note:** a TTS input, capped at 280 characters
- Clicking a chosen option again clears it. Send needs at least one rating. It sends the deck ID (or commanders), the data version (a hash of the build's input files, e.g. `d0123456789`, so it changes only when the data does), the Steam ID (hashed by the service) and what the deck claimed (bracket, salt, strategies, vibes). Replies: thanks; 429 "already rated today"; 426 "tablet out of date".
- About 30 minutes after a spawn, the spawner gets one private line pointing at the Feedback tab.
- Until the service is deployed (`feedbackBase` empty) the tab still lists this tablet's memory and says ratings can't be sent.

### Backend
- A **Cloudflare Worker + D1 (SQLite)** stores the feedback, on the same free Cloudflare account as R2. No secrets ship in the Lua, because the Worker is just a public endpoint.
- The Worker validates the schema, rate-limits per Steam ID (one rating per deck per user per day), and rejects garbage.
- A **"Feedback" link** in the README also points to a GitHub issue template for longer write-ups.

### Weekly review agent (GitHub Action, scheduled)
1. Exports the week's feedback from D1.
2. Per deck, a deterministic pass aggregates the signals before any LLM sees them:
   - **One vote per user per deck.** Repeat ratings from the same user collapse to their latest.
   - **Rater bias normalization.** If someone rates *every* deck as salty, or every blue deck as salty, their scores get scaled against their own average.
   - **Outcome debiasing.** Ratings get split by "won vs. lost" and "first time piloting vs. experienced." A deck that's only called "weak" by first-time pilots who lost is weak evidence.
   - **Minimum-evidence thresholds.** Nothing is proposed until at least N independent raters (start at 5) agree, and the median clearly disagrees with the current tag.
   - **Anomaly flags.** Bursts from new IDs, raters who always pick the extreme options, and notes that disagree with the user's own ratings.
3. A Claude agent reads the aggregates plus a sample of the notes, with an explicit instruction that some feedback is wrong, biased or malicious. It then opens one PR per run with proposed `decks.json` changes, each with a short justification ("bracket 3 → 4: 9 of 11 raters say stronger, incl. 6 experienced pilots who lost") and a list of things it chose *not* to change and why.
4. A human merges, edits or closes the PR. Raw feedback is never deleted, so later runs can reconsider it.

---

## 5. Discovery phase

Goal: fill `decks.json` with clean, well-tagged decks across the coverage grid, **mostly real player decks that are recently updated and popular**. Run with `python3 runner/discover.py`, which writes `data/candidates.json`, `data/decks.json` and `reports/coverage.md`. Every HTTP answer is cached under `.cache/` (Archidekt searches 7 days, deck lists 30 days, EDHREC 7 days), so a re-run inside that window takes seconds; a cold run takes a few hours because Archidekt's search is slow to rate.

### What the sources offer (probed Dec 2026)
| Source | What we get | Notes |
|---|---|---|
| Archidekt `archidekt.com/api/decks/v3/` | **The main source.** Public decks searchable by exact color identity (`colors=U,G`, letter codes; `C` = colorless) and the owner's declared bracket (`edhBracket`), ordered by `-viewCount` (or `-updatedAt`, `-createdAt`). 60 per page (`pageSize` is ignored), `count` capped at 1000. Results carry views and `updatedAt`; full lists (`/api/decks/<id>/`) add `points` (likes), owner tags and categories. | Undocumented but public; no key. **Color names are broken**: `colors=Blue` returns U+B decks, `Green` R+G, `Colorless` red decks; only letter codes are exact. No date filter. The search answers 429 (`Retry-After: 60`) after about ten requests a minute, so `net.py` paces it at one per 7 s; deck lists are fine at 0.6 s. |
| EDHREC `json.edhrec.com/pages/...` | Commanders per color identity ranked by deck count; **an average deck per commander *per bracket*** with theme tag counts; 426 theme tags; top-100 salt cards | No API key needed. Average decks are now **last-resort filler**. Individual user-deck pages return 403. |
| Commander Spellbook `backend.commanderspellbook.com/estimate-bracket` | A bracket tag (Exhibition/Core/Oddball/Powerful/Spicy/Ruthless), flags per card, relevant combos | ~30 s per deck and refuses parallel callers, so it is **not called** (`--spellbook-budget 0`). `runner/bracket_local.py` runs the same rules (ported from their MIT backend) over their public combo export; on 549 decks the API did answer, the local tag matched 98%. |
| Moxfield | — | **Not used.** No documented public API and no API-key program. `api2.moxfield.com/robots.txt` is `Disallow: /` for every agent, `moxfield.com/robots.txt` disallows `/search/*`, and the API answers an honestly identified client with a Cloudflare 403 challenge (so does the terms page). Getting in would take browser automation or spoofing, which we don't do. Revisit only if Moxfield offers sanctioned access. |

### Pipeline
1. **Taxonomy** (`data/taxonomy.json`): 26 strategies mapped from EDHREC theme tags (creature-type tags become "tribal"); 9 vibes with explicit rules; salt levels 1–5.
2. **Real decks (Archidekt), per cell** (color identity × declared bracket, 160 cells): read the cell's most viewed decks, 60 per page, until views drop under 100 (cells of up to 300 decks are read to the end), 120 recent solid decks are in hand, or 8 pages. Give each search result a **tier** from its views and last update:

   | Tier | Updated within | Views at least |
   |---|---|---|
   | T1 | 6 months | the cell's *recent floor* |
   | T2 | 12 months | the cell's *recent floor* |
   | T3 | 24 months | the cell's *T3 floor* |
   | T4 | 24 months | 60; only to reach a cell's minimum of 6 |

   *Recent floor* = views of the deck at the top 10% of that cell (at least its top 25 decks qualify), clamped to 60–300. *T3 floor* = views at the top 3% (at least the top 8), clamped to 300–2000. Big cells hit the absolute caps; niche cells (four-color bracket 1) get a lower floor but must still be near the top of their own cell. Values come from the observed distributions; the report prints them. Then fetch full lists best tier first, most viewed first, until the cell has 20 distinct commanders that pass every check (at most 60 lists per cell; a likely third deck of the same commander, judged by its featured art, is skipped). T4 lists are read only for cells that T1–T3 leave under 9 commanders. A deck whose real identity differs from the search cell goes to its own cell.
3. **Filler (EDHREC average decks):** for the top 15 commanders per identity (then up to 40 for cells still short), each bracket with at least 30 sample decks. `source_type` stays `edhrec-average`, `tier` is `filler`.
4. **Check:** every candidate goes through Spellbook's bracket rules, computed locally.
   - **Hard flags** block selection: not 100 cards, banned cards, a deck below the lowest bracket the official rules allow (`runner/brackets.py`, December 14, 2026 beta: brackets 1–2 no Game Changers; bracket 3 up to 3, none of the 12 Permanent Fast Mana; bracket 4 up to 6, at most 3 fast mana; no two-card combos and at most one extra-turn card in 1–3; no mass land denial in 1–4). The Game Changer list is kept there from the announcement, not taken from Spellbook or Scryfall, which update late. A two-card combo is counted the official way: Commander Spellbook combos of two cards in all, commander included, that make a loop, lock or win (Spellbook's own "two-card" leaves the commander out and skips combos that need a small starting event). New decks are filed by these rules on the way in (`discover.apply_bracket_rules`): a deck whose source label is too low moves up, keeping the label as `bracket_declared`.
   - **Real decks also get** (runner/archidekt.py): only mainboard + commander categories count; singleton; legal in Commander; inside the commanders' color identity; 24–50 lands; bracket two or more below Spellbook's tag; a "bracket 4–5" owner label on a deck Spellbook rates Exhibition/Core.
   - **Review notes** are for a human: a Spellbook tag that disagrees with the bracket.
   - **Re-bracketing** (`runner/rebracket.py`): when the official rules change, each shipped deck's bracket becomes the higher of its source's label (kept as `bracket_declared`) and the rules' floor (why in `bracket_rules`); a deck never moves down. Under the December 2026 rules 402 of 2,297 decks moved up (old 3 → 4: 143; old 4 → 5: 212; old 3 → 5: 2; old 1–2 → 3–4: 45), 52 of them for two-card combos once those were counted the official way; old Bracket 4 decks that meet the new Bracket 4 rules stay in 4, a project decision (Wizards folds old 4 into the new 5).
   - **Titles:** crude words (swear filter), copies ("Copy of …", "(copy)") and titles that say nothing ("red", "Good", "test", "deck 2", a lone number or emoji) become "<Commander> (<Bracket name>)"; the original is kept in `original_name`.
5. **Tag:** EDHREC tag counts (any tag on at least 12% of decks, up to 3) plus the owner's Archidekt tags for real decks. Vibes from taxonomy rules. Salt from EDHREC's top-100 salt list.
6. **Select**, per cell, up to **15** decks: T1 one per commander → T2 one per commander → a second T1/T2 deck for a commander only with a different primary strategy → T3 (same order). Inside a pass: no review notes first, then the least used primary strategy, then most viewed. **Only to reach 6:** T4 real decks. **Up to 15 (`--pad-to`):** EDHREC average-deck filler. Then (last resort, a handful of four-color cells where Archidekt has only two or three commanders) up to three decks of one commander.
7. **Provenance** on every deck: `source_type`, `source` URL, `tier`; real decks also `author`, `views`, `likes`, `updated`, `age_days`, `theorycrafted`.
8. **Report** (`reports/coverage.md`): thresholds and view distributions, grid with T1/T2/T3/filler per cell, floors per cell, filler cells, rejections, renamed titles, strategy and vibe spread, gaps.

### Still to do
- **Human review** of selected real decks (owner tags drive part of their strategies, so these are noisier than EDHREC's) and of everything with review notes.
- **How-to-win lines:** drafted for every deck and precon (`data/how_to_win.json`; Bracket 1 decks get a playful line plus a goofy "Backup plan"); a human review pass is still to do.
- **Average files hosting:** `dist/avg/` is served from the repo's raw URL once pushed. Refresh it with `runner/averages.py` (about 10k EDHREC requests, a few hours). If repo growth becomes a problem, publish it to a separate force-pushed branch instead.
- **Precons:** in `data/precons.json` (Precons tab), not in the random pool.
- **Average mana value** from Scryfall bulk data for the "fast" and "slow & grindy" vibes (currently from Spellbook's card data).

## 6. Repo layout (planned)
```
src/          Lua: tablet UI, filtering, spawner, memory  (bundled into the saved object)
ui/           TTS XML UI
data/         taxonomy.json, candidates.json, decks.json (precons.json later)
reports/      coverage.md from each discovery run
runner/       discover.py (harvest + checks + selection), net.py (cached, rate-limited HTTP), cards.py (backup spawner's card table)
worker/       Cloudflare Worker + D1 schema for feedback (review job: runner/)
dist/         built saved-object JSON + decks.min.json, avg/, cards.txt
.github/      scheduled workflow
```

## 7. Milestones
1. Spawner proof of concept: one hard-coded decklist posted to `importer.rikrassen.com/build` and spawned in TTS.
2. Tablet UI and filtering against a small hand-made `decks.json`.
3. Runner: snapshot, resolve, image sync, publish.
4. Discovery, then the full dataset.
5. Precons tab, Recent tab, private messages, polish.
6. Feedback form, Worker, and weekly review agent.
7. **Steam Workshop release (last).** Check with `nikklassen` (importer server) and `klrmngr` (image CDN) about traffic first.

## Open questions
- Do we have a domain for the R2 fallback and the feedback Worker, or do we use the free `r2.dev` / `workers.dev` subdomains?
- Does the runner's language matter? (Proposal: Python or TypeScript for the runner, Lua for in-game code.)
- Does the vibe list need a "proxy-friendly / budget" axis, or is that a separate filter?
- Confirm in-game that the WebP images the importer serves render correctly.
