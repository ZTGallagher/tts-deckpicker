"""Follow an Archidekt author's new bracket label for a deck we copied.

A deck's bracket is the higher of its author's label and the lowest bracket
the official rules allow (discover.apply_bracket_rules). When an author
relabels a deck and our copy is exactly the list they relabelled (no cards
added or removed since), the new label replaces the old one, in either
direction, and the bracket is worked out again. Never below the rules'
minimum; never if the move would leave a color/bracket cell under the
minimum number of decks, or would give the deck a hard flag.

The weekly check (runner/check.py --apply-relabels) finds relabels and applies
them here; by hand:

    python3 runner/relabel.py reports/deck-check.json [--write]
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rebracket  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DECKS = ROOT / "data" / "decks.json"
HOW_TO_WIN = ROOT / "data" / "how_to_win.json"
MIN_PER_CELL = 6


def label(deck: dict) -> int:
    """The author's label as we have it."""
    return deck.get("bracket_declared", deck["bracket"])


def apply_relabels(decks: list[dict], relabels: list[dict], minimum: int = MIN_PER_CELL
                   ) -> tuple[list[dict], list[dict], list[dict]]:
    """(decks, applied, skipped). `relabels`: {"deck": id, "to": new label}.
    Applied and skipped entries say what happened, for the report."""
    by_id = {d["id"]: i for i, d in enumerate(decks)}
    htw = json.loads(HOW_TO_WIN.read_text(encoding="utf-8")) if HOW_TO_WIN.exists() else {}
    cells = Counter((d.get("colors", ""), d["bracket"]) for d in decks)
    decks, applied, skipped = list(decks), [], []
    for r in relabels:
        i = by_id.get(r["deck"])
        if i is None:
            skipped.append({**r, "why": "not in data/decks.json"})
            continue
        old = decks[i]
        if label(old) == r["to"]:
            continue   # already done (by hand, or an earlier run)
        fresh = {k: v for k, v in old.items() if k not in ("bracket_declared", "bracket_rules")}
        new = rebracket.apply({**fresh, "bracket": r["to"]})
        entry = {**r, "name": old.get("name"), "from": label(old), "bracket_from": old["bracket"],
                 "bracket_to": new["bracket"]}
        if new.get("flags"):
            skipped.append({**entry, "why": "would be flagged: " + "; ".join(new["flags"])})
            continue
        if new["bracket"] == 1 != old["bracket"] and not (isinstance(htw.get(old["id"]), dict) and htw[old["id"]].get("backup")):
            # Exhibition decks carry a joke backup plan (data/how_to_win.json).
            skipped.append({**entry, "why": "bracket 1 needs a joke backup line in how_to_win.json first"})
            continue
        src, dst = (old.get("colors", ""), old["bracket"]), (new.get("colors", ""), new["bracket"])
        if src != dst and cells[src] - 1 < minimum:
            skipped.append({**entry, "why": f"would leave {src[0] or 'C'}/{src[1]} with {cells[src] - 1} decks"})
            continue
        cells[src] -= 1
        cells[dst] += 1
        decks[i] = new
        applied.append(entry)
    return decks, applied, skipped


def describe(e: dict) -> str:
    held = " (the rules' minimum)" if e["to"] < e["bracket_to"] else ""
    moved = (f"bracket {e['bracket_from']} -> {e['bracket_to']}{held}" if e["bracket_from"] != e["bracket_to"]
             else f"stays bracket {e['bracket_to']}{held}")
    return f"author's label {e['from']} -> {e['to']}: {moved}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("report", type=Path, help="a weekly check report (deck-check.json)")
    ap.add_argument("--write", action="store_true", help="update data/decks.json")
    args = ap.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    relabels = report.get("relabels", {}).get("found", [])
    decks = json.loads(DECKS.read_text(encoding="utf-8"))
    decks, applied, skipped = apply_relabels(decks, relabels)
    for e in applied:
        print(f"apply {e['deck']} {e['name']}: {describe(e)}")
    for e in skipped:
        print(f"skip  {e['deck']} {e.get('name', '')}: {e['why']}")
    if args.write and applied:
        DECKS.write_text(json.dumps(decks, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print("wrote data/decks.json; rebuild with python3 tools/build_object.py")


if __name__ == "__main__":
    main()
