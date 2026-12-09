"""Build data/precons.json: every official Commander preconstructed deck.

Source: MTGJSON (DeckList.json + per-deck files). Cross-checks:
  - Scryfall /sets (set_type "commander") to flag commander sets with no MTGJSON deck,
  - Scryfall /cards/collection to confirm every card name resolves (importer safety).

Precons go in the Precons tab only; they are never in the random pool.

Usage: python3 runner/precons.py [--no-scryfall]
"""
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import net  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "precons.json"
MTGJSON = "https://mtgjson.com/api/v5"
SCRYFALL = "https://api.scryfall.com"
WUBRG = "WUBRG"

# DeckList types we consider. "Commander Deck" is the real precon type; the rest are
# checked deck-by-deck and kept only if they look like a 100-card commander deck.
INCLUDE_TYPES = {"Commander Deck"}
MAYBE_TYPES = {"MTGO Commander Deck"}  # MTGO-only 2009 decks; recorded, kept out by default
# Never Commander decks even if typed so (non-deck products).
SKIP_FILES = set()


def deck_text(commanders, cards):
    # Same format as runner/discover.py deck_text().
    lines = ["Commander"] + [f"{q} {n}" for n, q in commanders] + ["", "Deck"]
    lines += [f"{q} {n}" for n, q in cards]
    return "\n".join(lines) + "\n"


def colors_of(cards):
    ci = set()
    for c in cards:
        ci.update(c.get("colorIdentity") or [])
    return "".join(x for x in WUBRG if x in ci)


def is_commander_capable(c):
    return bool((c.get("leadershipSkills") or {}).get("commander"))


def card_name(c):
    """Name as the importer/Scryfall expect it. MTGJSON names meld and reversible cards
    "A // B" (e.g. "Gisela, the Broken Blade // Brisela, ..." or "X // X"), but those are
    single cards named by their front face. Real two-faced cards keep "A // B"."""
    if c.get("layout") in ("meld", "reversible_card") and c.get("faceName"):
        return c["faceName"]
    return c["name"]


def board(entries):
    """[(name, count)] merged by name, keeping first-seen order; skips back faces."""
    out, idx = [], {}
    for c in entries or []:
        if c.get("side") not in (None, "a"):
            continue
        n = card_name(c)
        if n in idx:
            out[idx[n]][1] += c["count"]
        else:
            idx[n] = len(out)
            out.append([n, c["count"]])
    return [(n, q) for n, q in out]


def card_key(d):
    cmd = tuple(sorted(board(d.get("commander"))))
    main = tuple(sorted(board(d.get("mainBoard"))))
    return cmd, main


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower().replace("'", "")).strip("-")


def main():
    use_scryfall = "--no-scryfall" not in sys.argv
    deck_list = net.request_json(f"{MTGJSON}/DeckList.json", max_age_days=7)
    meta = deck_list["meta"]
    entries = [e for e in deck_list["data"] if e["type"] in INCLUDE_TYPES | MAYBE_TYPES]
    sets = {s["code"]: s for s in net.request_json(f"{MTGJSON}/SetList.json", max_age_days=7)["data"]}

    decks, anomalies, excluded = [], [], []
    by_content = {}
    for e in sorted(entries, key=lambda e: (e["releaseDate"] or "", e["code"], "CollectorSEdition" in e["fileName"], e["fileName"])):
        if e["fileName"] in SKIP_FILES:
            continue
        d = net.request_json(f"{MTGJSON}/decks/{e['fileName']}.json", max_age_days=30)["data"]
        cmd = board(d.get("commander"))
        main_ = board(d.get("mainBoard"))
        size = sum(q for _, q in cmd) + sum(q for _, q in main_)
        notes = []

        if e["type"] in MAYBE_TYPES:
            excluded.append({"file": e["fileName"], "type": e["type"], "size": size,
                             "reason": "MTGO-only product, not a paper precon"})
            continue
        if not cmd:
            excluded.append({"file": e["fileName"], "type": e["type"], "size": size,
                             "reason": "no commander in source"})
            continue

        # Collector's Edition etc.: same 100 cards in different finishes -> variant of the base deck.
        key = card_key(d)
        if key in by_content:
            base = by_content[key]
            base["variants"].append({"name": d["name"], "set_code": d.get("code") or e["code"],
                                     "release_date": d.get("releaseDate") or e.get("releaseDate"),
                                     "mtgjson_file": e["fileName"]})
            continue

        side = board(d.get("sideBoard"))
        if side:
            notes.append(f"sideboard of {sum(q for _, q in side)} card(s) omitted from list: "
                         + ", ".join(n for n, _ in side[:8]) + ("..." if len(side) > 8 else ""))
        if size != 100:
            notes.append(f"deck totals {size}, not 100")

        cmd_cards = [c for c in d["commander"] if c.get("side") in (None, "a")]
        cmd_names = {n for n, _ in cmd}
        # Alternate commanders: the source marks them only indirectly: commander-capable cards
        # in the main deck printed foil when the rest of the deck is non-foil (the "face" cards
        # of the box). Collector's Edition decks are all foil, so this is skipped when most are foil.
        main_cards = [c for c in d["mainBoard"] if c.get("side") in (None, "a")]
        foil_share = sum(1 for c in main_cards if c.get("isFoil")) / max(len(main_cards), 1)
        alts = []
        if foil_share < 0.5:
            alts = sorted({card_name(c) for c in main_cards
                           if c.get("isFoil") and is_commander_capable(c) and card_name(c) not in cmd_names})

        rel = d.get("releaseDate") or e.get("releaseDate") or ""
        set_code = d.get("code") or e["code"]
        rec = {
            "id": f"precon/{set_code.lower()}/{slug(d['name'])}",
            "name": d["name"],
            "set_code": set_code,
            "set_name": (sets.get(set_code) or {}).get("name", set_code),
            "release_date": rel,
            "year": int(rel[:4]) if rel[:4].isdigit() else None,
            "commanders": [n for n, _ in cmd],
            "alt_commanders": alts,  # heuristic, see above; [] means "none marked", not "none exist"
            "colors": colors_of(cmd_cards),
            "size": size,
            "precon": True,
            "source": e.get("source") or d.get("source") or "",
            "source_type": "mtgjson-precon",
            "mtgjson_file": e["fileName"],
            "variants": [],
            "notes": notes,
            "list": deck_text(cmd, main_),
        }
        if not rec["source"]:
            rec["source"] = f"{MTGJSON}/decks/{e['fileName']}.json"
        by_content[key] = rec
        decks.append(rec)
        if notes:
            anomalies.append({"id": rec["id"], "notes": notes})

    # ---- Scryfall cross-checks
    missing_sets, unresolved = [], {}
    if use_scryfall:
        sf_sets = net.request_json(f"{SCRYFALL}/sets", max_age_days=7)["data"]
        have = {d["set_code"].upper() for d in decks}
        for s in sf_sets:
            if s["set_type"] == "commander" and s["code"].upper() not in have and not s.get("digital"):
                missing_sets.append({"code": s["code"].upper(), "name": s["name"],
                                     "released_at": s.get("released_at"), "card_count": s.get("card_count")})
        names = sorted({line.split(" ", 1)[1] for d in decks for line in d["list"].splitlines()
                        if line and line[0].isdigit()})
        for i in range(0, len(names), 75):
            chunk = names[i:i + 75]
            # Scryfall's collection endpoint does not match "A // B" names, so look up the front
            # face and then require that the card's full Scryfall name equals ours exactly.
            idents = [{"name": n.split(" // ")[0]} for n in chunk]
            r = net.request_json(f"{SCRYFALL}/cards/collection", method="POST",
                                 payload={"identifiers": idents}, max_age_days=30)
            full = {c["name"].split(" // ")[0].lower(): c["name"] for c in r.get("data", [])}
            for n in chunk:
                got = full.get(n.split(" // ")[0].lower())
                if got != n:
                    unresolved[n] = {"scryfall": got, "decks": [d["id"] for d in decks
                                     if f" {n}\n" in d["list"]]}

    out = {
        "generated_from": {"mtgjson_version": meta.get("version"), "mtgjson_date": meta.get("date")},
        "count": len(decks),
        "decks": decks,
    }
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")

    # ---- report
    print(f"wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KiB), {len(decks)} precons "
          f"(+{sum(len(d['variants']) for d in decks)} identical-list variants folded)")
    print("by year:", dict(sorted(Counter(d["year"] for d in decks).items())))
    print("not 100:", [(d["id"], d["size"]) for d in decks if d["size"] != 100])
    print("anomalies:", json.dumps(anomalies, indent=1))
    print("excluded:", json.dumps(excluded, indent=1))
    if use_scryfall:
        print("scryfall commander sets with no deck:", json.dumps(missing_sets, indent=1))
        print("names Scryfall did not resolve:", json.dumps(unresolved, indent=1))
    print("with alt commanders:", sum(1 for d in decks if d["alt_commanders"]))


if __name__ == "__main__":
    main()
