#!/usr/bin/env python3
"""Prepare how-to-win drafting batches.

    python3 tools/htw_prep.py --decks data/decks.json --out DIR [--batch 300]

For every deck (and every precon) that has no line yet in data/how_to_win.json,
writes one compact JSON line to DIR/batch_NN.jsonl: commander(s) with their
Scryfall rules text, strategies, vibes, bracket, two-card combos, and a handful
of signature cards (cards in the list that few other decks run). Decks of the
same commander land in the same batch so the drafts stay consistent.

Drafted lines go into data/how_to_win.json as {deck_id: line}; build_object.py
fills each deck's how_to_win from there.
"""
import argparse
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "runner"))
import net  # noqa: E402
import archidekt  # noqa: E402

HTW = ROOT / "data" / "how_to_win.json"
# Cards that end games on their own. Low-bracket decks without one (and without a
# combo) get a cheeky "theme" line instead of a straight finisher.
FINISHERS = {
    "Craterhoof Behemoth", "Torment of Hailfire", "Exsanguinate", "Insurrection",
    "Triumph of the Hordes", "Overwhelming Stampede", "End-Raze Forerunners", "Moonshaker Cavalry",
    "Akroma's Will", "Finale of Devastation", "Approach of the Second Sun", "Thassa's Oracle",
    "Laboratory Maniac", "Jace, Wielder of Mysteries", "Revel in Riches", "Mechanized Production",
    "Biovisionary", "Hellkite Charger", "Aetherflux Reservoir", "Sanguine Bond", "Exquisite Blood",
    "Debt to the Deathless", "Kessig Wolf Run", "Coat of Arms", "Overrun", "Beastmaster Ascension",
    "Rite of Replication", "Clone Legion", "Insurrection", "Massacre Wurm", "Gray Merchant of Asphodel",
    "Bolas's Citadel", "Expropriate", "Storm Herd", "Tooth and Nail", "Blightsteel Colossus",
    "Purphoros, God of the Forge", "Impact Tremors", "Shared Animosity", "Embercleave",
    "Sword of Feast and Famine", "Helm of the Host", "Hellrider", "Twinflame", "Dualcaster Mage",
    "Kiki-Jiki, Mirror Breaker", "Splinter Twin", "Walking Ballista", "Blood Artist", "Zulaport Cutthroat",
    "Vito, Thorn of the Dusk Rose", "Felidar Sovereign", "Test of Endurance", "Mayael's Aria",
    "Simic Ascendancy", "Happily Ever After", "Battle of Wits", "Door to Nothingness", "Phage the Untouchable",
}
BASICS = {"plains", "island", "swamp", "mountain", "forest", "wastes"}


def cards_of(list_text: str):
    out, section = [], None
    for line in (list_text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if not line[0].isdigit():
            section = line.lower()
            continue
        name = re.sub(r"^\d+x?\s+", "", line)
        name = re.sub(r"\s+\([A-Z0-9]+\).*$", "", name).strip()
        out.append((section, name))
    return out


def primer_text(deck_id: str, limit: int = 900) -> str:
    """The owner's deck description from the cached Archidekt deck (Quill delta -> text)."""
    if not deck_id.startswith("archidekt/"):
        return ""
    path = net._cache_path("GET", f"{archidekt.API}/{deck_id.split('/', 1)[1]}/", None)
    if not path.exists():
        return ""
    desc = (json.loads(path.read_text()).get("data") or {}).get("description") or ""
    try:
        ops = json.loads(desc).get("ops", [])
        desc = "".join(o["insert"] for o in ops if isinstance(o.get("insert"), str))
    except (json.JSONDecodeError, AttributeError):
        pass
    desc = re.sub(r"\s+", " ", desc).strip()
    return desc[:limit] + ("..." if len(desc) > limit else "")


def oracle_texts(names):
    """name -> 'type line. rules text' via Scryfall /cards/collection (cached)."""
    names = sorted(set(names))
    found = {}
    for i in range(0, len(names), 75):
        chunk = names[i:i + 75]
        data = net.request_json("https://api.scryfall.com/cards/collection", method="POST",
                                payload={"identifiers": [{"name": n} for n in chunk]}, max_age_days=60)
        for c in data.get("data", []):
            faces = c.get("card_faces") or [c]
            text = " // ".join(f"{f.get('type_line', '')}. {f.get('oracle_text', '')}".strip() for f in faces)
            for key in {c["name"], c["name"].split(" // ")[0]}:
                found[key] = re.sub(r"\s+", " ", text)
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--decks", default=str(ROOT / "data" / "decks.json"))
    ap.add_argument("--precons", default=str(ROOT / "data" / "precons.json"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--batch", type=int, default=300)
    ap.add_argument("--brackets", default="", help="only these brackets, e.g. 1 or 2,3 (precons have none)")
    ap.add_argument("--with-primer", action="store_true", help="only decks whose owner wrote a description")
    ap.add_argument("--redo", action="store_true", help="include decks that already have a line")
    args = ap.parse_args()

    decks = json.loads(Path(args.decks).read_text())
    decks = decks.get("decks", decks) if isinstance(decks, dict) else decks
    precons = json.loads(Path(args.precons).read_text())["decks"]
    done = json.loads(HTW.read_text()) if HTW.exists() else {}
    everything = decks + precons

    lists = {d["id"]: cards_of(d.get("list")) for d in everything}
    df = Counter()
    for cards in lists.values():
        df.update({n for s, n in cards if s != "commander"})
    n_decks = len(everything)

    brackets = {int(b) for b in args.brackets.split(",") if b.strip()}
    todo = [d for d in everything if (args.redo or d["id"] not in done)
            and (not brackets or d.get("bracket") in brackets)]
    primers = {d["id"]: primer_text(d["id"]) for d in todo}
    if args.with_primer:
        todo = [d for d in todo if len(primers[d["id"]]) > 80]
    oracle = oracle_texts(c for d in todo for c in d["commanders"])

    rows = []
    for d in todo:
        cmd = set(d["commanders"])
        main_cards = {n for s, n in lists[d["id"]] if s != "commander" and n not in cmd and n.lower() not in BASICS}
        sig = sorted((n for n in main_cards if df[n] >= 2), key=lambda n: (df[n], n))[:8]
        sb = d.get("spellbook") or {}
        rows.append({
            "id": d["id"],
            "name": d["name"],
            "commanders": [{"name": c, "text": oracle.get(c, "?")} for c in d["commanders"]],
            "colors": d.get("colors"),
            "bracket": d.get("bracket"),
            "precon": bool(d.get("precon")),
            "strategies": d.get("strategies") or [],
            "vibes": d.get("vibes") or [],
            "combos": sb.get("two_card_examples") or [],
            "game_changers": sb.get("game_changers") or [],
            "signature_cards": sig,
            "finishers": sorted(main_cards & FINISHERS),
            "owner_description": primers[d["id"]],
            "current_line": done.get(d["id"]) if isinstance(done.get(d["id"]), str) else (done.get(d["id"]) or {}).get("win"),
        })

    # Keep a commander's decks together, then cut into batches.
    groups = defaultdict(list)
    for r in rows:
        groups[tuple(c["name"] for c in r["commanders"])].append(r)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    batch, n = [], 0
    for key in sorted(groups):
        batch += groups[key]
        if len(batch) >= args.batch:
            (out / f"batch_{n:02d}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in batch))
            batch, n = [], n + 1
    if batch:
        (out / f"batch_{n:02d}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in batch))
        n += 1
    missing = sorted({c["name"] for r in rows for c in r["commanders"] if c["text"] == "?"})
    print(f"{len(rows)} decks to draft in {n} batches -> {out}; {len(missing)} commanders without rules text")
    for m in missing[:20]:
        print("  no text:", m)


if __name__ == "__main__":
    main()
