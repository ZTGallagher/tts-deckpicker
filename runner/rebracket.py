"""Re-bracket the shipped decks under the current official rules (runner/brackets.py).

Each deck's bracket becomes the higher of its source's label and the lowest
bracket the rules allow for its list. A deck is never moved down: the rules
can say a deck is too strong for its label, not that it plays weaker.
`bracket_declared` keeps the source's label the first time a deck moves, and
`bracket_rules` says why it moved.

The source labels are from before the December 14, 2026 update, when old
Bracket 4 ("Optimized") had no restrictions. Old 4 decks that meet the new
Bracket 4 rules stay in 4 (a decision for this project; Wizards folds old 4
into the new 5); the rest move to 5.

    python3 runner/rebracket.py            # report what would move
    python3 runner/rebracket.py --write    # update data/decks.json
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import brackets  # noqa: E402
import discover as dv  # noqa: E402
from check import parse_list  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DECKS = ROOT / "data" / "decks.json"


def rebracket(deck: dict) -> tuple[int, list[str], dict]:
    """(new bracket, reasons, fresh Spellbook check) for one deck."""
    cmds, cards = parse_list(deck.get("list", ""))
    sb = dv.spellbook_check(cmds, cards)
    least, why = brackets.floor(cmds + cards, sb)
    declared = deck.get("bracket_declared", deck["bracket"])
    return max(declared, least), (why if least > declared else []), sb


def apply(deck: dict) -> dict:
    """The deck with its bracket, Spellbook check and flags redone."""
    new, why, sb = rebracket(deck)
    d = dict(deck)
    if new != d.get("bracket_declared", d["bracket"]):
        d.setdefault("bracket_declared", d["bracket"])
        d["bracket_rules"] = why
    else:
        d.pop("bracket_rules", None)
    d["bracket"], d["spellbook"] = new, sb
    cmds, cards = parse_list(d.get("list", ""))
    c = {**d, "size": sum(q for _, q in cmds) + sum(q for _, q in cards)}
    hard, review = dv.bracket_flags(c)
    if d.get("source_type") == "archidekt":
        hard += dv.archidekt.archidekt_flags(c)
    d["flags"], d["review"] = hard, review
    return d


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="update data/decks.json")
    args = ap.parse_args()
    decks = json.loads(DECKS.read_text())
    out = [apply(d) for d in decks]
    moves = Counter((d.get("bracket_declared", d["bracket"]), d["bracket"]) for d in out)
    print(f"rules of {brackets.RULES_DATE}: declared -> new bracket")
    for (a, b), n in sorted(moves.items()):
        print(f"  {a} -> {b}: {n}{'' if a == b else '  (moved)'}")
    flagged = [d for d in out if d["flags"]]
    print(f"{len(flagged)} deck(s) with hard flags after re-bracketing")
    for d in flagged[:15]:
        print(f"  {d['id']} [{d['bracket']}] " + "; ".join(d["flags"])[:200])
    cells = Counter((d["colors"], d["bracket"]) for d in out if not d["flags"])
    idents = sorted({d["colors"] for d in out}, key=lambda c: (len(c), c))
    thin = [(i, b, cells[(i, b)]) for i in idents for b in range(1, 6) if cells[(i, b)] < 6]
    print(f"{len(thin)} color/bracket cell(s) under 6 decks: "
          + ", ".join(f"{i or 'C'}/{b}={n}" for i, b, n in thin))
    if args.write:
        DECKS.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
        print(f"wrote {DECKS.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
