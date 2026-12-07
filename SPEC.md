# TTS Deck Picker: Design Spec

A tablet object for Tabletop Simulator. Players filter Commander decks by color, bracket, strategy and vibe, spawn a deck straight onto the table, and rate how well its tags matched what happened.

Status: **pre-discovery**. This doc captures decisions so far; open questions are at the bottom.

---

## 1. The tablet

### Tabs
| Tab | Purpose |
|---|---|
| **Picker** | Filter, then roll at random or browse the matches. The main screen. |
| **Precons** | Browse official precons by set or commander and pick one directly. Precons are **not** in the random pool by default (a toggle can add them). |
| **Recent** | Decks this player has spawned, newest first. Tap one to re-pick it. |

### Picker filters
- **Colors:** W U B R G toggles plus **Colorless**. Mode: *exactly these* (default) or *includes these*.
- **Bracket:** 1–5 (multi-select).
- **Strategy:** multi-select tags (aristocrats, tokens, voltron, spellslinger, landfall, reanimator, stax, combo, group hug, …). The final list comes out of discovery.
- **Vibe:** multi-select (chill, jank, spicy, political, big dumb creatures, flavorful/tribal, durdle, fast). The final list comes out of discovery.
- **☐ Exclude recently played** (checkbox).

### Result card
Commander art, deck name, colors, bracket, tags, and the one-line "how to win."
Buttons **⟳ Reroll** and **◀ ▶** step through the matches.

### Action bar (bottom)
```
[ Copy link ]  [ Send to importer ]  [        SPAWN DECK        ]
   small gray        small gray             big green
```
- **Spawn deck:** sends our snapshotted list to rikrassen's importer server (see §3). The deck appears in front of the player who pressed it, with commander(s) and tokens.
- **Copy link:** prints the source URL (Moxfield/Archidekt) to that player only.
- **Send to importer:** writes the decklist to the player's notebook tab, so any importer on the table can use it.

### Private messages
On spawn, the player who pressed the button gets a private message (`broadcastToColor` / `printToColor`) that nobody else sees:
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
1. Reads `decks.json`, re-fetches each source list, and snapshots it (so a deck that changes or is deleted upstream doesn't break anything).
2. Resolves every card through Scryfall bulk data (with a proper `User-Agent`), validates color identity and legality, and flags anything broken.
3. Records each card's Scryfall UUID (for the fallback spawner) and checks that images exist on the CDN (§3).
4. Publishes `dist/decks.min.json`, which the tablet fetches at runtime. The deck list can then update without re-saving the TTS object.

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
   - The **Send to importer** button is still useful: it puts the decklist in the player's notebook so they can import it with whichever importer they like.
2. **Fallback: spawn it ourselves.** If the server is down or the author asks us not to use it, the runner already resolves every card to a Scryfall UUID. The tablet then builds `spawnObjectData` decks (one `CustomDeck` per card, 1×1 sheets) with `img.klrmngr.com` URLs, adapting the MIT-licensed spawn, DFC and token code from the Vokerr fork, with attribution.
3. **Last resort: our own image mirror.** If Kai disappears or gets blocked, the runner downloads only the cards our decks use (an estimated 10–15k printings, about 1–1.5 GB as JPEG) from Scryfall with our own User-Agent and uploads them to **Cloudflare R2**. R2 is a storage bucket: the runner uploads with an API key kept in GitHub Secrets, and TTS loads the files over plain HTTPS from a public URL. The free tier is 10 GB with free egress. Vokerr's `R2/MIRROR.md` documents this setup.

- We follow Scryfall's image rules (no cropping or watermarks, and the artist/copyright line stays intact) and data rules (our app adds value and doesn't simply proxy the data).

---

## 4. Feedback loop

Players report how accurately a deck was tagged. The reports pile up somewhere central, and a scheduled agent proposes tag corrections **as PRs for a human to merge**. Nothing changes `decks.json` automatically.

### In-game
- Each entry on the **Recent** tab, and a "Rate this deck" button that appears about 20 minutes after a spawn, open a short form on the tablet:
  - **Power vs. bracket:** weaker · about right · stronger
  - **Salt:** 1–5 (how much the table hated it)
  - **Vibe tags:** a ✓ or ✗ on each tag the deck claims (e.g. "chill ✗")
  - **Strategy accurate?** yes · partly · no
  - **Context:** did you win? (yes / no / skip) · pod size · your own experience with the deck (first time / played before)
  - **Optional note:** a free-text field (TTS input), capped at about 280 characters
- The form submits with `WebRequest.post` and includes the deck ID, deck data version, Steam ID (hashed server-side) and the other players' bracket picks if known. The player gets a private "thanks" message.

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

Goal: fill `decks.json` with clean, well-tagged decks across the coverage grid.

1. **Taxonomy:** collect strategy and theme tags from EDHREC theme pages and Moxfield/Archidekt tags, then collapse them into about 20 strategies and about 8 vibes.
2. **Candidate harvest:**
   - EDHREC commander pages and average decks (by color identity and theme).
   - Archidekt API (public, includes bracket).
   - Moxfield (no public API and behind Cloudflare, so collect manually or semi-manually).
3. **Bracket assignment:** start from the self-reported bracket. Then sanity-check it against Game Changers count, fast mana, tutors and infinite combos, and flag mismatches for a human to review.
4. **How-to-win lines:** draft one per deck, then review.
5. **Precons:** take the full list from Scryfall (`set_type:commander`) and generate its decklists automatically.
6. Report gaps in the coverage grid, then fill them.

---

## 6. Repo layout (planned)
```
src/          Lua: tablet UI, filtering, spawner, memory  (bundled into the saved object)
ui/           TTS XML UI
data/         decks.json, taxonomy.json, precons.json
runner/       harvest + snapshot + image sync scripts
feedback/     Cloudflare Worker + D1 schema, weekly review job
dist/         built saved-object JSON + decks.min.json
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
