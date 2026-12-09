#!/usr/bin/env python3
"""Weekly deck check: are the decks we ship still legal, spawnable and true to
their bracket, and are the services a spawn depends on up?

    python3 runner/check.py                    # everything (network; ~25 min, mostly Archidekt)
    python3 runner/check.py --no-upstream      # skip re-fetching every Archidekt deck
    python3 runner/check.py --limit 50         # first 50 decks only (testing)

It changes no data. It writes reports/deck-check.md (for a person) and
reports/deck-check.json (for the scheduled workflow, which opens or updates a
GitHub issue when `problems` isn't empty and closes it when a run is clean).

Problems (need a person):
  - a card is now banned in Commander, or a deck now breaks its bracket's
    rules (the Game Changer list changed), per Commander Spellbook's card data
  - a card name the backup spawner's table (dist/cards.txt) doesn't know
  - a service a spawn needs is down (importer, feedback service, GitHub data),
    or sampled card images are missing from the image mirror
Notes (worth a look, nothing broken):
  - new review notes (two-card combos below bracket 4, Spellbook disagrees)
  - precons that, as printed, contain cards banned since
  - Archidekt decks deleted, made private or edited since we took our copy.
    Our copy still spawns exactly as curated; only "Copy link" is affected.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import subprocess
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from urllib.error import HTTPError  # noqa: E402

from net import USER_AGENT, request_json  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DECKS = ROOT / "data" / "decks.json"
PRECONS = ROOT / "data" / "precons.json"
CARDS_TXT = ROOT / "dist" / "cards.txt"
REPORTS = ROOT / "reports"
IMAGE_BASE = "https://img.klrmngr.com/display/"   # same URLs the tablet's backup spawner builds
IMAGE_SAMPLE = 60
UPSTREAM_MAX_AGE = 6   # days: a weekly run always sees this week's Archidekt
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

def rule_findings(deck: dict, spellbook: dict) -> tuple[list[str], list[str]]:
    """Hard flags and review notes that are new since the deck was selected."""
    import discover as dv
    cmds, cards = parse_list(deck.get("list", ""))
    c = {**deck, "spellbook": spellbook,
         "size": sum(q for _, q in cmds) + sum(q for _, q in cards)}
    hard, review = dv.bracket_flags(c)
    old = set(deck.get("flags") or []) | set(deck.get("review") or [])
    return [h for h in hard if h not in old], [r for r in review if r not in old]


def check_rules(decks: list[dict], precons: list[dict]) -> tuple[list[dict], list[dict]]:
    import discover as dv
    problems, notes = [], []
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
    if not added and not removed:
        return None
    return f"edited on Archidekt since our copy: +{len(added)} / -{len(removed)} cards"


def check_upstream(decks: list[dict], workers: int = 2) -> list[dict]:
    import archidekt
    targets = [d for d in decks if d.get("source_type") == "archidekt"]

    def one(d):
        deck_id = int(d["id"].split("/", 1)[1])
        try:
            fetched = request_json(f"{archidekt.API}/{deck_id}/", max_age_days=UPSTREAM_MAX_AGE)
        except HTTPError as e:
            fetched = None if e.code in (403, 404) else e
        except Exception as e:
            fetched = e
        if isinstance(fetched, Exception):   # network trouble is a note, not a verdict on the deck
            return {"kind": "upstream", "deck": d["id"], "name": d.get("name"), "detail": f"fetch failed: {fetched}"}
        change = upstream_change(d, fetched)
        return change and {"kind": "upstream", "deck": d["id"], "name": d.get("name"), "detail": change}

    with ThreadPoolExecutor(workers) as pool:
        return [r for r in pool.map(one, targets) if r]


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
    ap.add_argument("--no-services", action="store_true", help="skip live service and image checks")
    ap.add_argument("--limit", type=int, default=0, help="only the first N decks (testing)")
    args = ap.parse_args()

    decks = json.loads(DECKS.read_text(encoding="utf-8"))
    raw = json.loads(PRECONS.read_text(encoding="utf-8")) if PRECONS.exists() else {}
    precons = raw.get("decks", raw) if isinstance(raw, dict) else raw
    if args.limit:
        decks, precons = decks[:args.limit], precons[:max(1, args.limit // 10)]

    problems, notes = check_rules(decks, precons)
    problems += check_card_table(decks, precons, known_card_names())
    if not args.no_services:
        problems += check_services()
        problems += check_images()
    if not args.no_upstream:
        notes += check_upstream(decks)

    result = {
        "date": dt.date.today().isoformat(), "decks": len(decks), "precons": len(precons),
        "ran": {"rules": True, "card table": True, "services": not args.no_services,
                "upstream": not args.no_upstream},
        "problems": problems, "notes": notes,
    }
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "deck-check.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (REPORTS / "deck-check.md").write_text(render(result), encoding="utf-8")
    print(f"{len(problems)} problem(s), {len(notes)} note(s): reports/deck-check.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
