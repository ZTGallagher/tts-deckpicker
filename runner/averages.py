#!/usr/bin/env python3
"""EDHREC average decks for every commander in the pool, for the tablet's
Average button.

    python3 runner/averages.py [--min-decks 30] [--themes 3] [--limit N]

Writes one file per commander, dist/avg/<edhrec slug>.json:

    {"name": "Teysa Karlov", "commanders": ["Teysa Karlov"], "slug": "teysa-karlov",
     "lists": {"all": {"label": "All brackets", "decks": 5418, "list": "Commander\\n1 Teysa Karlov\\n..."},
               "b2":  {"label": "Core", ...},
               "t:aristocrats": {"label": "Aristocrats", ...}}}

and dist/avg/index.json, {commander key: [slug, [[key, label, decks], ...]]},
which build_object.py embeds so the tablet knows what exists without a fetch.
The commander key is the commander names sorted and joined with " + ".

Lists come from EDHREC's average-deck pages: "all" (every bracket), one per
bracket with at least --min-decks decks behind it, and the commander's top
--themes theme tags (all brackets) with at least --min-decks decks. Lists
1-3 cards short are topped up with a basic land; others are skipped.
"""
import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from net import HTTPError  # noqa: E402
import discover as dv  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dist" / "avg"


def cmd_key(names) -> str:
    return " + ".join(sorted(names))


def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9\s-]", "", s)
    return re.sub(r"[\s-]+", "-", s).strip("-")


def known_slugs() -> dict:
    """Commander key -> EDHREC slug, from EDHREC's per-identity commander lists."""
    out = {}
    for ident in dv.all_identities():
        try:
            for c in dv.top_commanders(ident, 10_000):
                out[cmd_key(c["name"].split(" // "))] = c["slug"]
        except (HTTPError, KeyError, IndexError):
            continue
    return out


def deck_list(page, ident: str):
    deck = page.get("deck") or {}
    commanders = [(n, q) for n, q in deck.get("commander_v2", [])]
    cards = [(n, q) for group in (deck.get("cards") or {}).values() for n, q in group]
    if not commanders or not cards:
        return None
    size = sum(q for _, q in commanders) + sum(q for _, q in cards)
    if 97 <= size < 100:
        cards, _ = dv.pad_with_basics(cards, ident, 100 - size)
    elif size != 100:
        return None
    return dv.deck_text(commanders, cards)


def averages_for(names, slug, ident, min_decks, themes):
    try:
        base = dv.edhrec(f"average-decks/{slug}")
    except HTTPError:
        return None
    lists = {}
    counts = {int(k): v for k, v in (base.get("bracket_counts") or {}).items()}
    text = deck_list(base, ident)
    if text and sum(counts.values()) >= min_decks:
        lists["all"] = {"label": "All brackets", "decks": sum(counts.values()), "list": text}
    for b, bslug in dv.BRACKET_SLUG.items():
        if counts.get(b, 0) < min_decks:
            continue
        try:
            text = deck_list(dv.edhrec(f"average-decks/{slug}/{bslug}"), ident)
        except HTTPError:
            continue
        if text:
            name = dv.TAXONOMY["brackets"][str(b)]["name"]
            lists[f"b{b}"] = {"label": name, "decks": counts[b], "list": text}
    taken = 0
    for tag in base.get("tag_counts") or []:
        if taken >= themes or tag.get("count", 0) < min_decks:
            break
        try:
            text = deck_list(dv.edhrec(f"average-decks/{slug}/{tag['slug']}"), ident)
        except HTTPError:
            continue
        if text:
            lists[f"t:{tag['slug']}"] = {"label": tag["value"], "decks": tag["count"], "list": text}
            taken += 1
    if not lists:
        return None
    return {"name": " + ".join(names), "commanders": list(names), "slug": slug, "lists": lists}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-decks", type=int, default=30)
    ap.add_argument("--themes", type=int, default=3)
    ap.add_argument("--limit", type=int, default=0, help="only the first N commanders (testing)")
    args = ap.parse_args()

    decks = json.loads((ROOT / "data" / "decks.json").read_text())
    precons = json.loads((ROOT / "data" / "precons.json").read_text())["decks"]
    pool = {}
    for d in decks + precons:
        if d.get("commanders"):
            pool.setdefault(cmd_key(d["commanders"]), (d["commanders"], d.get("colors") or ""))
    keys = sorted(pool)[: args.limit or None]
    slugs = known_slugs()

    OUT.mkdir(parents=True, exist_ok=True)
    index, missing = {}, []
    for i, key in enumerate(keys, 1):
        names, ident = pool[key]
        tries = [slugs[key]] if key in slugs else []
        tries += [slugify(" ".join(names)), slugify(" ".join(reversed(names)))]
        result = None
        for slug in dict.fromkeys(tries):
            result = averages_for(names, slug, ident, args.min_decks, args.themes)
            if result:
                break
        if not result:
            missing.append(key)
            continue
        (OUT / f"{result['slug']}.json").write_text(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
        index[key] = [result["slug"], [[k, v["label"], v["decks"]] for k, v in result["lists"].items()]]
        if i % 50 == 0:
            print(f"{i}/{len(keys)} commanders, {len(index)} with averages", file=sys.stderr, flush=True)
    (OUT / "index.json").write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    print(f"done: {len(index)}/{len(keys)} commanders with averages -> {OUT.relative_to(ROOT)}; "
          f"{len(missing)} without", file=sys.stderr)
    for m in missing[:15]:
        print("  none:", m, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
