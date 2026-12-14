"""Commander Spellbook's bracket estimate, computed locally.

Spellbook's /estimate-bracket takes ~30 s per deck on their side and refuses
parallel callers, so a full harvest would mean ~10 hours of load on a free
community service. Instead this downloads their two public datasets once and
runs the same rules here in milliseconds:

- json.commanderspellbook.com/variants.json.gz: every combo (bulk export)
- backend.commanderspellbook.com/cards: per-card flags (Game Changer, extra
  turn, mass land denial, Commander legality, mana value)

The rules mirror estimate_bracket() in spellbook/models/variant.py of
SpaceCowMedia/commander-spellbook-backend (MIT). Two known gaps:
- Combos that need a *template* ("a card that gives indestructible") are
  skipped: resolving templates needs a Scryfall search per template.
- is_mana_needed_an_accurate_minimum isn't in the bulk export; we assume its
  default (True).
validate() compares against cached real API answers to measure the drift.
"""
from __future__ import annotations

import gzip
import json
import re
import time
from collections import defaultdict
from pathlib import Path

from net import USER_AGENT, request_json

ROOT = Path(__file__).resolve().parent.parent
BULK = ROOT / ".cache" / "bulk"
VARIANTS_URL = "https://json.commanderspellbook.com/variants.json.gz"
CARDS_URL = "https://backend.commanderspellbook.com/cards"
MAX_AGE = 30 * 86400

_INFINITE_TURNS = r"(?:near-)?infinite (?:extra )?turns?"
MASS_LAND_DENIAL = re.compile(r"mass land (?:destruction|denial|removal)", re.I)
EXTRA_TURN = re.compile(_INFINITE_TURNS, re.I)
EXTRA_TURN_FOR_OPPONENT = re.compile(_INFINITE_TURNS + r" for .* opponent", re.I)
SKIP_TURNS = re.compile(r"(?:infinite(?:ly)? )?skip (?:(?:all )?(?:your |their )|infinite )?(?:future )?turns?", re.I)
CONTROL_ALL = re.compile(r"you control (?:your|(up to )?three) opponents", re.I)
CONTROL_SOME = re.compile(r"you control (?:one|an|(?:up to )?two) opponents", re.I)
PUBLIC_STATUSES = {"OK", "E"}

NAMES = {"E": "Exhibition", "C": "Core", "O": "Oddball", "P": "Powerful",
         "S": "Spicy", "R": "Ruthless", "B": "Banned"}


def _fresh(path: Path) -> bool:
    return path.exists() and time.time() - path.stat().st_mtime < MAX_AGE


def _key(name: str) -> str:
    return name.strip().lower()


def load_cards() -> dict[str, dict]:
    """name (lowercase; also each face of 'A // B') -> flags. Cached 30 days."""
    path = BULK / "cards_index.json"
    if _fresh(path):
        return json.loads(path.read_text())
    index: dict[str, dict] = {}
    offset = 0
    while True:
        page = request_json(f"{CARDS_URL}?limit=100&offset={offset}", max_age_days=30)
        for c in page["results"]:
            entry = {
                "name": c["name"],
                "gc": bool(c.get("gameChanger")),
                "et": bool(c.get("extraTurn")),
                "mld": bool(c.get("massLandDenial")),
                "legal": bool((c.get("legalities") or {}).get("commander")),
                "mv": c.get("manaValue"),
                "land": "Land" in (c.get("typeLine") or ""),
            }
            index[_key(c["name"])] = entry
            for face in c["name"].split(" // ")[1:] if " // " in c["name"] else []:
                index.setdefault(_key(face), entry)
            if " // " in c["name"]:
                index.setdefault(_key(c["name"].split(" // ")[0]), entry)
        if not page.get("next"):
            break
        offset += 100
        if offset % 5000 == 0:
            print(f"  spellbook cards: {offset}", flush=True)
    BULK.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(index))
    return index


def _download_variants() -> Path:
    import urllib.request
    path = BULK / "variants.json.gz"
    if not _fresh(path):
        BULK.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(VARIANTS_URL, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=600) as resp, open(path, "wb") as out:
            while chunk := resp.read(1 << 20):
                out.write(chunk)
    return path


def load_variants() -> list[dict]:
    """Compact combo list (only what the bracket rules read). Cached 30 days."""
    path = BULK / "variants_compact.json"
    if _fresh(path):
        return json.loads(path.read_text())
    with gzip.open(_download_variants(), "rt") as f:
        raw = json.load(f)
    out = []
    for v in raw["variants"]:
        if v.get("status") not in PUBLIC_STATUSES:
            continue
        out.append({
            "id": v["id"],
            "cards": [[u["card"]["name"], u["quantity"], u["zoneLocations"], u["mustBeCommander"]] for u in v["uses"]],
            "templates": [[t["quantity"], t["zoneLocations"], t["mustBeCommander"]] for t in v.get("requires", [])],
            "features": [[p["feature"]["name"], p["feature"]["status"]] for p in v["produces"]],
            "mv": v.get("manaValueNeeded") or 0,
            "notable": bool(v.get("notablePrerequisites")),
        })
    path.write_text(json.dumps(out))
    return out


class Estimator:
    def __init__(self):
        self.cards = load_cards()
        # Game Changers from the official list (runner/brackets.py); Spellbook's
        # flags follow official updates late.
        import brackets
        for k, c in self.cards.items():
            c["gc"] = brackets.is_game_changer(c.get("name") or k)
        self.variants = load_variants()
        # Only card-only combos can be matched locally (see module docstring).
        self.by_card: dict[str, list[int]] = defaultdict(list)
        for i, v in enumerate(self.variants):
            if v["templates"] or not v["cards"]:
                continue
            self.by_card[_key(v["cards"][0][0])].append(i)  # any member works as the key

    def card(self, name: str) -> dict | None:
        return self.cards.get(_key(name)) or self.cards.get(_key(name.split(" // ")[0]))

    def _classify(self, v: dict, commander_names: set[str]) -> dict:
        statuses = {s for _, s in v["features"]}
        names = [n for n, _ in v["features"]]
        relevant = "S" in statuses
        borderline = bool(statuses & {"S", "C"})
        sure = 0
        arguable = int(v["notable"]) + int(not borderline)
        for name, qty, zones, _must in v["cards"]:
            if "L" in zones:
                continue
            if _key(name) in commander_names:
                continue
            sure += qty
        definitely_two = sure + arguable <= 2
        arguably_two = sure <= 2 and sure + arguable <= 3
        mv = v["mv"]
        speed = 5 if mv == 0 else 4 if mv <= 4 else 3 if mv <= 6 else 2 if mv <= 8 else 1
        return {
            "id": v["id"],
            "cards": [c[0] for c in v["cards"]],
            "total": sum(q for _, q, _, _ in v["cards"]),
            "relevant": relevant, "borderline": borderline,
            "definitely_two": definitely_two, "arguably_two": arguably_two, "speed": speed,
            "mld": any(MASS_LAND_DENIAL.search(n) for n in names),
            "extra_turn": any(EXTRA_TURN.search(n) and not EXTRA_TURN_FOR_OPPONENT.search(n) for n in names),
            "lock": any("lock" in n.lower() for n in names),
            "skip_turns": any(SKIP_TURNS.search(n) for n in names),
            "control_all": any(CONTROL_ALL.search(n) for n in names),
            "control_some": any(CONTROL_SOME.search(n) for n in names),
        }

    def estimate(self, commanders: list[tuple[str, int]], main: list[tuple[str, int]]) -> dict:
        counts: dict[str, int] = defaultdict(int)
        for n, q in list(commanders) + list(main):
            counts[_key(n)] += q
            if " // " in n:
                counts[_key(n.split(" // ")[0])] += q
        commander_names = {_key(n) for n, _ in commanders} | {_key(n.split(" // ")[0]) for n, _ in commanders}

        combos = []
        for name in list(counts):
            for i in self.by_card.get(name, ()):
                v = self.variants[i]
                if all(counts.get(_key(c), 0) >= q for c, q, _, _ in v["cards"]) and \
                        all(_key(c) in commander_names for c, _, _, must in v["cards"] if must):
                    combos.append(self._classify(v, commander_names))

        flagged = []
        unknown = []
        for n, q in list(commanders) + list(main):
            c = self.card(n)
            if c is None:
                unknown.append(n)
                continue
            flagged.append((n, q, c))
        gc = sum(q for _, q, c in flagged if c["gc"])
        et_cards = sum(q for _, q, c in flagged if c["et"])

        if any(not c["legal"] for _, _, c in flagged):
            tag = "B"
        elif gc > 3 or et_cards >= 2 or any(x["extra_turn"] for x in combos) \
                or any(c["mld"] for _, _, c in flagged) or any(x["mld"] for x in combos) \
                or any(x["control_all"] for x in combos) \
                or any(x["speed"] >= 4 and x["relevant"] and x["definitely_two"] for x in combos):
            tag = "R"
        elif any(x["speed"] >= 4 and (x["relevant"] and x["arguably_two"] or x["borderline"] and x["definitely_two"]) for x in combos) \
                or any(x["lock"] or x["skip_turns"] or x["control_some"] for x in combos):
            tag = "S"
        elif any(x["speed"] >= 3 and x["relevant"] and x["definitely_two"] for x in combos) or gc:
            tag = "P"
        elif any(x["speed"] >= 3 and x["borderline"] and x["arguably_two"] for x in combos):
            tag = "O"
        elif et_cards or any(x["speed"] >= 2 and x["relevant"] and x["definitely_two"] for x in combos):
            tag = "C"
        else:
            tag = "E"

        relevant = [x for x in combos if x["relevant"]]
        # Spellbook's own "two-card" (commanders don't count; a needed starting
        # event can make it "arguably" more) feeds its tag above. The official
        # bracket rule is simpler: two cards in all, commander included, that
        # make a loop, lock or win, which is what two_card_combos counts.
        two_spellbook = [x for x in relevant if x["definitely_two"]]
        two = [x for x in relevant if x["total"] == 2]
        spells = [(c["mv"], q) for _, q, c in flagged if c["mv"] is not None and not c.get("land")]
        avg_mv = round(sum(m * q for m, q in spells) / max(1, sum(q for _, q in spells)), 2)
        return {
            "source": "local",
            "tag": tag,
            "tag_name": NAMES[tag],
            "game_changers": sorted({n for n, _, c in flagged if c["gc"]}),
            "banned": sorted({n for n, _, c in flagged if not c["legal"]}),
            "mass_land_denial": sorted({n for n, _, c in flagged if c["mld"]}),
            "extra_turns": sorted({n for n, _, c in flagged if c["et"]}),
            "combos": len(relevant),
            "two_card_combos": len(two),
            "two_card_examples": [" + ".join(x["cards"]) for x in two[:3]],
            "spellbook_two_card": len(two_spellbook),
            "fastest_combo": max([x["speed"] for x in relevant], default=0),
            "unknown_cards": unknown,
            "avg_mv": avg_mv,
        }
