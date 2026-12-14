#!/usr/bin/env python3
"""Weekly deck check: are the decks we ship still legal, spawnable and true to
their bracket, and are the services a spawn depends on up?

    python3 runner/check.py                    # everything (network; ~20 min on a fresh machine)
    python3 runner/check.py --no-upstream      # skip re-fetching Archidekt decks
    python3 runner/check.py --upstream-groups 1   # re-fetch every Archidekt deck, not this week's quarter
    python3 runner/check.py --limit 50         # first 50 decks only (testing)

It changes no data. It writes reports/deck-check.md (for a person) and
reports/deck-check.json (for the scheduled workflow, which opens or updates a
GitHub issue when `problems` isn't empty and closes it when a run is clean).

Problems (need a person):
  - a card is now banned in Commander, or a deck now breaks its bracket's
    rules (the Game Changer list changed), per this week's Scryfall data laid
    over Commander Spellbook's card flags
  - a card name the backup spawner's table (dist/cards.txt) doesn't know
  - a service a spawn needs is down (importer, feedback service, GitHub data),
    or sampled card images are missing from the image mirror
Notes (worth a look, nothing broken):
  - new review notes (two-card combos below bracket 4, Spellbook disagrees)
  - precons that, as printed, contain cards banned since
  - Archidekt decks deleted, made private or edited since we took our copy
    (a quarter of them each week, so each deck about monthly).
    Our copy still spawns exactly as curated; only "Copy link" is affected.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import net  # noqa: E402
from net import USER_AGENT, HTTPError, request_json  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DECKS = ROOT / "data" / "decks.json"
PRECONS = ROOT / "data" / "precons.json"
CARDS_TXT = ROOT / "dist" / "cards.txt"
REPORTS = ROOT / "reports"
IMAGE_BASE = "https://img.klrmngr.com/display/"   # same URLs the tablet's backup spawner builds
IMAGE_SAMPLE = 60
BULK = ROOT / ".cache" / "bulk"
ORACLE_INDEX = "https://api.scryfall.com/bulk-data/oracle-cards"   # one entry per card
ORACLE_MAX_AGE = 6 * 86400
# Oracle entries that aren't cards in a deck; their legality would shadow a real card's.
NOT_DECK_LAYOUTS = {"token", "double_faced_token", "emblem", "art_series", "vanguard", "scheme", "planar"}
UPSTREAM_MAX_AGE = 6   # days: a weekly run always sees this week's Archidekt
# GitHub's runners share IP addresses, and Archidekt answers 429 to them far
# sooner than to a home connection (1 in 7 deck fetches at 0.6 s, after retries).
UPSTREAM_INTERVAL = 2.0     # seconds between deck fetches: ~570 decks in ~20 min
UPSTREAM_RETRIES = 3        # waits of 5 s and 10 s, then give up on that deck
UPSTREAM_GIVE_UP = 8        # this many failures in a row: Archidekt is refusing; stop
SECTIONS = {"commander": "commanders", "commanders": "commanders", "deck": "cards", "mainboard": "cards"}


# ------------------------------------------------------------------ lists

def parse_list(text: str) -> tuple[list[tuple[str, int]], list[tuple[str, int]]]:
    """Our list format: optional 'Commander' / 'Deck' headers, then 'N Name' lines."""
    out = {"commanders": [], "cards": []}
    part = "cards"
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        head = SECTIONS.get(line.lower().rstrip(":"))
        if head:
            part = head
            continue
        qty, _, name = line.partition(" ")
        if qty.rstrip("x").isdigit() and name:
            out[part].append((name.strip(), int(qty.rstrip("x"))))
        else:
            out[part].append((line, 1))
    return out["commanders"], out["cards"]


def known_card_names(path: Path = CARDS_TXT) -> set[str]:
    names = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith(("#", "*")):
            names.add(line.split("\t", 1)[0])
    return names


# ------------------------------------------------------------------ rules

def download_oracle() -> Path:
    """Scryfall's oracle-cards bulk file (one entry per card, ~25 MB), at most 6 days old."""
    import time
    path = BULK / "oracle-cards.jsonl.gz"
    if path.exists() and time.time() - path.stat().st_mtime < ORACLE_MAX_AGE:
        return path
    meta = request_json(ORACLE_INDEX, max_age_days=0.5)
    url = meta.get("jsonl_download_uri") or meta["download_uri"]
    BULK.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    tmp = path.with_suffix(".part")
    with urllib.request.urlopen(req, timeout=600) as resp, open(tmp, "wb") as out:
        while chunk := resp.read(1 << 20):
            out.write(chunk)
    tmp.replace(path)
    return path


def oracle_cards(path: Path):
    import gzip
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        for line in f:
            line = line.strip().rstrip(",")
            if line.startswith("{"):
                yield json.loads(line)


def apply_scryfall(cards: dict, oracle) -> int:
    """Overwrite each card's ban flag in the estimator's card index (Commander
    Spellbook's, cached up to 30 days) with this week's Scryfall data and its
    Game Changer flag with the official list (runner/brackets.py), and add
    cards Spellbook doesn't know yet. Bans and the Game Changer list are what
    change between runs; the other flags (extra turns, land
    denial) come from Spellbook and rarely do.

    Only Scryfall's "banned" makes a card illegal here: "not_legal" also covers
    unreleased cards and joke sets, which aren't bans. A card's full name wins
    over another card's face name ("Bind" vs the joke card "Bind // Liberate").
    Returns how many entries changed or were added."""
    import bracket_local
    import brackets
    key = bracket_local._key
    exact, faces = {}, {}
    for c in oracle:
        if c.get("layout") in NOT_DECK_LAYOUTS or c.get("set_type") in ("token", "memorabilia"):
            continue
        exact[key(c["name"])] = c
        if " // " in c["name"]:
            for f in c["name"].split(" // "):
                faces.setdefault(key(f), c)
    changed = 0
    for k, c in list(exact.items()) + [(k, c) for k, c in faces.items() if k not in exact]:
        status = (c.get("legalities") or {}).get("commander")
        gc = brackets.is_game_changer(c["name"])   # the official list, not Scryfall's (late) flag
        entry = cards.get(k)
        if entry is None:
            cards[k] = {"name": c["name"], "gc": gc, "et": False, "mld": False, "legal": status != "banned",
                        "mv": c.get("cmc"), "land": "Land" in (c.get("type_line") or "")}
            changed += 1
            continue
        legal = False if status == "banned" else True if status == "legal" else entry.get("legal", True)
        if entry.get("gc") != gc or entry.get("legal") != legal:
            entry["gc"], entry["legal"] = gc, legal
            changed += 1
    return changed


def rule_findings(deck: dict, spellbook: dict) -> tuple[list[str], list[str]]:
    """Hard flags and review notes that are new since the deck was selected."""
    import discover as dv
    cmds, cards = parse_list(deck.get("list", ""))
    c = {**deck, "spellbook": spellbook,
         "size": sum(q for _, q in cmds) + sum(q for _, q in cards)}
    hard, review = dv.bracket_flags(c)
    old = set(deck.get("flags") or []) | set(deck.get("review") or [])
    return [h for h in hard if h not in old], [r for r in review if r not in old]


def check_rules(decks: list[dict], precons: list[dict], oracle_path: Path | None = None) -> tuple[list[dict], list[dict]]:
    import discover as dv
    problems, notes = [], []
    if oracle_path:
        n = apply_scryfall(dv.local_estimator().cards, oracle_cards(oracle_path))
        print(f"scryfall: {n} card flags updated or added over Spellbook's", flush=True)
    for d in decks:
        cmds, cards = parse_list(d.get("list", ""))
        sb = dv.spellbook_check(cmds, cards)
        hard, review = rule_findings(d, sb)
        for h in hard:
            problems.append({"kind": "rules", "deck": d["id"], "name": d.get("name"), "detail": h})
        for r in review:
            notes.append({"kind": "review", "deck": d["id"], "name": d.get("name"), "detail": r})
    est = dv.local_estimator()
    for p in precons:
        cmds, cards = parse_list(p.get("list", ""))
        banned = sorted({n for n, _ in cmds + cards
                         if est.card(n) is not None and not est.card(n).get("legal", True)})
        if banned:   # as printed; the precon is a copy of the product, so a note, not a problem
            notes.append({"kind": "precon bans", "deck": p["id"], "name": p.get("name"),
                          "detail": "as printed, has cards since banned in Commander: " + ", ".join(banned)})
    return problems, notes


def check_card_table(decks: list[dict], precons: list[dict], known: set[str]) -> list[dict]:
    missing: dict[str, list[str]] = {}
    for d in decks + precons:
        cmds, cards = parse_list(d.get("list", ""))
        for n, _ in cmds + cards:
            if n not in known:
                missing.setdefault(n, []).append(d["id"])
    return [{"kind": "card table", "deck": ids[0], "name": n,
             "detail": f"'{n}' isn't in dist/cards.txt ({len(ids)} deck(s)); run `task data:cards`"}
            for n, ids in sorted(missing.items())]


# ------------------------------------------------------------------ upstream

def upstream_change(deck: dict, fetched: dict | None) -> str | None:
    """How an Archidekt deck differs from our copy, or None if it doesn't."""
    import archidekt
    if fetched is None:
        return "gone from Archidekt (deleted or private); our copy still spawns, Copy link is dead"
    parsed = archidekt.parse(fetched)
    if not parsed:
        return "no commander on Archidekt any more; our copy still spawns"
    ours_c, ours = parse_list(deck.get("list", ""))
    mine = {n for n, _ in ours_c + ours}
    theirs = {n for n, _ in parsed["commanders"] + parsed["cards"]}
    added, removed = theirs - mine, mine - theirs
    changes = []
    if added or removed:
        changes.append(f"edited on Archidekt since our copy: +{len(added)} / -{len(removed)} cards")
    # The owner's label when we copied the deck (before the rules moved it).
    label, now = deck.get("bracket_declared", deck.get("bracket")), fetched.get("edhBracket")
    if label and now and now != label:
        changes.append(f"owner relabelled it bracket {label} -> {now} (ours: {deck.get('bracket')})"
                       + ("; worth a look, the owner now rates it above ours" if now > deck.get("bracket", 0) else ""))
    return "; ".join(changes) or None


def relabel_of(deck: dict, fetched: dict | None) -> int | None:
    """The author's new bracket label, when they changed it and our copy is
    still exactly their list (so the label describes the deck we ship)."""
    import archidekt
    now = (fetched or {}).get("edhBracket")
    if not now or now == deck.get("bracket_declared", deck.get("bracket")):
        return None
    parsed = archidekt.parse(fetched)
    if not parsed:
        return None
    ours_c, ours = parse_list(deck.get("list", ""))
    theirs = {n for n, _ in parsed["commanders"] + parsed["cards"]}
    return now if theirs == {n for n, _ in ours_c + ours} else None


def upstream_group(deck_id: str, groups: int) -> int:
    """Which of `groups` weekly groups a deck's Archidekt re-check falls in (stable)."""
    import zlib
    return zlib.crc32(deck_id.encode()) % groups


def check_upstream(decks: list[dict], groups: int = 1, group: int = 0) -> list[dict]:
    """Re-fetch Archidekt decks, one at a time. With groups=4, only the quarter
    in `group`: a weekly run with group = ISO week % 4 sees every deck about
    once a month. Decks that couldn't be fetched (rate limits, network) are
    one summary note, not one note each; after UPSTREAM_GIVE_UP failures in a
    row the rest are left for a later run."""
    import archidekt
    targets = [d for d in decks if d.get("source_type") == "archidekt"
               and upstream_group(d["id"], groups) == group % groups]
    started = time.monotonic()
    print(f"archidekt: re-checking {len(targets)} decks", flush=True)
    key = net._pace_key(f"{archidekt.API}/1/")
    old = net.HOST_INTERVAL.get(key)
    net.HOST_INTERVAL[key] = max(old or 0, UPSTREAM_INTERVAL)
    out, failed, streak, skipped = [], [], 0, 0
    try:
        for i, d in enumerate(targets):
            deck_id = int(d["id"].split("/", 1)[1])
            try:
                fetched = request_json(f"{archidekt.API}/{deck_id}/", max_age_days=UPSTREAM_MAX_AGE,
                                       retries=UPSTREAM_RETRIES)
            except HTTPError as e:
                fetched = None if e.status in (403, 404) else e
            except Exception as e:   # network trouble is a note, not a verdict on the deck
                fetched = e
            if isinstance(fetched, Exception):
                failed.append((d, fetched))
                streak += 1
                if streak >= UPSTREAM_GIVE_UP:
                    skipped = len(targets) - i - 1
                    break
                continue
            streak = 0
            change = upstream_change(d, fetched)
            if change:
                note = {"kind": "upstream", "deck": d["id"], "name": d.get("name"), "detail": change}
                to = relabel_of(d, fetched)
                if to:
                    note["relabel"] = to
                out.append(note)
    finally:
        if old is None:
            net.HOST_INTERVAL.pop(key, None)
        else:
            net.HOST_INTERVAL[key] = old
    if failed or skipped:
        reasons = sorted({str(e).split(" for ")[0] for _, e in failed})
        ids = ", ".join(d["id"].split("/", 1)[1] for d, _ in failed[:20]) + (" ..." if len(failed) > 20 else "")
        detail = (f"{len(failed)} of {len(targets)} decks couldn't be fetched ({'; '.join(reasons)})"
                  + (f"; gave up after {UPSTREAM_GIVE_UP} failures in a row, {skipped} not tried" if skipped else "")
                  + f". They come round again in {groups} week(s). Failed: {ids}")
        out.append({"kind": "upstream", "deck": "archidekt", "name": "Archidekt re-check", "detail": detail})
    print(f"archidekt: done in {(time.monotonic() - started) / 60:.1f} min, "
          f"{len(failed)} couldn't be fetched", flush=True)
    return out


# ------------------------------------------------------------------ live services

def check_services() -> list[dict]:
    """tools/health.py without Cloudflare; skipped checks (no token in CI) are dropped."""
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "health.py"), "--json"],
                         capture_output=True, text=True, timeout=300)
    try:
        rows = json.loads(out.stdout)
    except json.JSONDecodeError:
        return [{"kind": "service", "deck": "", "name": "health check",
                 "detail": "tools/health.py crashed: " + (out.stderr.strip()[-300:] or "no output")}]
    return [{"kind": "service", "deck": "", "name": r["check"],
             "detail": r["detail"] + (f" -> {r['hint']}" if r.get("hint") else "")}
            for r in rows if r["status"] in ("FAIL", "WARN")]


def image_urls(sample: int, seed: int | None = None, path: Path = CARDS_TXT) -> list[str]:
    rows = [line.split("\t") for line in path.read_text(encoding="utf-8").splitlines()
            if line and not line.startswith(("#", "*"))]
    rng = random.Random(seed)
    urls = []
    for row in rng.sample(rows, min(sample, len(rows))):
        h = row[1]   # stored without dashes; the mirror wants the dashed UUID, as the tablet builds it
        cid = f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"
        urls.append(f"{IMAGE_BASE}front/{cid[0]}/{cid[1]}/{cid}.webp")
        if len(row) > 2 and "d" in row[2]:
            urls.append(f"{IMAGE_BASE}back/{cid[0]}/{cid[1]}/{cid}.webp")
    return urls


def check_images(sample: int = IMAGE_SAMPLE) -> list[dict]:
    def status(url):
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return url, r.status
        except Exception as e:
            return url, getattr(e, "code", None) or str(e)

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(status, image_urls(sample)))
    bad = [(u, s) for u, s in results if s != 200]
    if not bad:
        return []
    return [{"kind": "images", "deck": "", "name": "image mirror",
             "detail": f"{len(bad)} of {len(results)} sampled backup-spawner images failed, e.g. {bad[0][0]} -> {bad[0][1]}"}]


# ------------------------------------------------------------------ report

def render(result: dict) -> str:
    lines = [f"# Weekly deck check, {result['date']}", "",
             f"{result['decks']} decks and {result['precons']} precons checked. "
             f"**{len(result['problems'])} problem(s)**, {len(result['notes'])} note(s).", ""]
    skipped = [k for k, v in result["ran"].items() if not v]
    if skipped:
        lines += [f"Skipped this run: {', '.join(skipped)}.", ""]
    share = result.get("upstream_share")
    if result["ran"].get("upstream") and share and share != "all":
        lines += [f"Archidekt re-check: a quarter of the decks this week ({share}); each deck is seen about monthly.", ""]
    rl = result.get("relabels") or {}
    if rl.get("applied") or rl.get("skipped"):
        import relabel
        lines += ["## Relabels", "",
                  "Archidekt authors changed these decks' bracket labels, and our copy is still their exact "
                  "list, so the bracket follows the new label (never below the rules' minimum).", ""]
        lines += [f"- `{e['deck']}` {e['name']}: {relabel.describe(e)}" for e in rl.get("applied", [])]
        lines += [f"- `{e['deck']}` {e.get('name', '')}: not applied, {e['why']}" for e in rl.get("skipped", [])]
        lines.append("")
    for title, items in (("Problems", result["problems"]), ("Notes", result["notes"])):
        lines += [f"## {title}", ""]
        if not items:
            lines += ["None.", ""]
            continue
        by_kind: dict[str, list[dict]] = {}
        for it in items:
            by_kind.setdefault(it["kind"], []).append(it)
        for kind, group in by_kind.items():
            lines += [f"### {kind} ({len(group)})", ""]
            for it in group[:200]:
                who = f"`{it['deck']}` {it['name']}" if it["deck"] else it["name"]
                lines.append(f"- {who}: {it['detail']}")
            if len(group) > 200:
                lines.append(f"- ...and {len(group) - 200} more (see reports/deck-check.json)")
            lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--no-upstream", action="store_true", help="don't re-fetch Archidekt decks")
    ap.add_argument("--upstream-groups", type=int, default=4,
                    help="re-fetch 1/N of the Archidekt decks, picked by ISO week (default 4: each deck "
                         "about monthly); 1 = all")
    ap.add_argument("--no-services", action="store_true", help="skip live service and image checks")
    ap.add_argument("--apply-relabels", action="store_true",
                    help="follow Archidekt authors' new bracket labels in data/decks.json (runner/relabel.py)")
    ap.add_argument("--limit", type=int, default=0, help="only the first N decks (testing)")
    ap.add_argument("--no-scryfall", action="store_true",
                    help="use Spellbook's (cached) ban and Game Changer flags instead of this week's Scryfall data")
    args = ap.parse_args()

    decks = json.loads(DECKS.read_text(encoding="utf-8"))
    raw = json.loads(PRECONS.read_text(encoding="utf-8")) if PRECONS.exists() else {}
    precons = raw.get("decks", raw) if isinstance(raw, dict) else raw
    if args.limit:
        decks, precons = decks[:args.limit], precons[:max(1, args.limit // 10)]

    groups = max(1, args.upstream_groups)
    group = dt.date.today().isocalendar().week % groups
    # The Archidekt re-check is the longest step and talks to a site nothing
    # else here uses, so it runs on its own thread while the rest (Scryfall,
    # Commander Spellbook, the importer, card images) goes on. Each site keeps
    # its own pace (net.HOST_INTERVAL): this only overlaps the waiting.
    with ThreadPoolExecutor(1) as pool:
        upstream = None if args.no_upstream else pool.submit(check_upstream, decks, groups, group)
        problems, notes = check_rules(decks, precons, None if args.no_scryfall else download_oracle())
        problems += check_card_table(decks, precons, known_card_names())
        if not args.no_services:
            problems += check_services()
            problems += check_images()
        if upstream:
            print("waiting for the Archidekt re-check", flush=True)
            notes += upstream.result()

    found = [{"deck": n["deck"], "to": n["relabel"]} for n in notes if n.get("relabel")]
    relabels = {"found": found, "applied": [], "skipped": []}
    if args.apply_relabels and found and not args.limit:
        import relabel
        new, relabels["applied"], relabels["skipped"] = relabel.apply_relabels(decks, found)
        if relabels["applied"]:
            DECKS.write_text(json.dumps(new, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"relabels: {len(relabels['applied'])} applied, {len(relabels['skipped'])} skipped", flush=True)

    result = {
        "date": dt.date.today().isoformat(), "decks": len(decks), "precons": len(precons),
        "relabels": relabels,
        "ran": {"rules": True, "card table": True, "services": not args.no_services,
                "upstream": not args.no_upstream},
        "upstream_share": f"group {group + 1} of {groups}" if groups > 1 else "all",
        "problems": problems, "notes": notes,
    }
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "deck-check.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (REPORTS / "deck-check.md").write_text(render(result), encoding="utf-8")
    print(f"{len(problems)} problem(s), {len(notes)} note(s): reports/deck-check.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
