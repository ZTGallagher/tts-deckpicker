#!/usr/bin/env python3
"""Discovery pass: build candidate decks for every color identity x bracket.

Source of decks (v1): EDHREC "average decks", which EDHREC publishes per
commander *per bracket* (exhibition/core/upgraded/optimized/cedh). Each one is
a complete 100-card list built from hundreds or thousands of real decks.

Cells still short of --target after that are filled with real decks from
Archidekt at the owner's declared bracket (runner/archidekt.py), then, if still
short, with EDHREC average decks for commanders ranked past --top (--deep-top).

Each candidate is then checked against Commander Spellbook's bracket estimator
(Game Changers, two-card combos, mass land denial, extra turns) and tagged with
strategies (from EDHREC theme tags), vibes (rules in data/taxonomy.json) and a
salt score.

    python3 runner/discover.py                 # full grid, top 15 commanders per identity
    python3 runner/discover.py --top 3 --identities WB,G   # quick test

Outputs:
    data/candidates.json   every candidate with its checks (no card lists)
    data/decks.json        the selected 5-10 decks per cell, with lists, status "needs_review"
    reports/coverage.md    grid coverage, flags, strategy/vibe spread, gaps
"""
import argparse
import itertools
import json
import re
import sys
import threading
import unicodedata
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import brackets  # noqa: E402
from net import HTTPError, is_cached, request_json  # noqa: E402
import archidekt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EDHREC = "https://json.edhrec.com/pages"
SPELLBOOK_ESTIMATE = "https://backend.commanderspellbook.com/estimate-bracket"
WUBRG = "WUBRG"

TAXONOMY = json.loads((ROOT / "data" / "taxonomy.json").read_text())
BRACKET_SLUG = {int(k): v["edhrec_slug"] for k, v in TAXONOMY["brackets"].items()}
TAG_TO_STRATEGY = {t: s for s, v in TAXONOMY["strategies"].items() for t in v["edhrec_tags"]}
TRIBAL = set(TAXONOMY["tribal_types"])
SALT_THRESHOLDS = TAXONOMY["salt"]["thresholds"]

# Commander Spellbook bracket tags -> the lowest bracket that deck can honestly claim.
SPELLBOOK_MIN_BRACKET = {"E": 1, "C": 2, "O": 2, "P": 3, "S": 3, "R": 4}
SPELLBOOK_NAMES = {"E": "Exhibition", "C": "Core", "O": "Oddball", "P": "Powerful",
                   "S": "Spicy", "R": "Ruthless", "B": "Banned"}


def all_identities():
    out = [""]
    for n in range(1, 6):
        out += ["".join(c) for c in itertools.combinations(WUBRG, n)]
    return out


# EDHREC's page names for each color identity (letter codes only redirect for some orders).
EDHREC_IDENTITY = {
    "": "colorless", "W": "mono-white", "U": "mono-blue", "B": "mono-black", "R": "mono-red", "G": "mono-green",
    "WU": "azorius", "WB": "orzhov", "WR": "boros", "WG": "selesnya", "UB": "dimir", "UR": "izzet",
    "UG": "simic", "BR": "rakdos", "BG": "golgari", "RG": "gruul",
    "WUB": "esper", "WUR": "jeskai", "WUG": "bant", "WBR": "mardu", "WBG": "abzan", "WRG": "naya",
    "UBR": "grixis", "UBG": "sultai", "URG": "temur", "BRG": "jund",
    "WUBR": "yore-tiller", "WUBG": "witch-maw", "WURG": "ink-treader", "WBRG": "dune-brood",
    "UBRG": "glint-eye", "WUBRG": "five-color",
}


def identity_slug(ident: str) -> str:
    return EDHREC_IDENTITY[ident]


# ------------------------------------------------------------------ EDHREC

def edhrec(path: str):
    data = request_json(f"{EDHREC}/{path}.json")
    if isinstance(data, dict) and "redirect" in data:
        data = request_json(f"{EDHREC}{data['redirect']}.json")
    return data


def top_commanders(ident: str, n: int):
    page = edhrec(f"commanders/{identity_slug(ident)}")
    views = page["container"]["json_dict"]["cardlists"][0]["cardviews"]
    return [{"name": v["name"], "slug": v["sanitized"], "num_decks": v.get("num_decks", 0), "rank": i + 1}
            for i, v in enumerate(views[:n])]


def salt_table():
    page = edhrec("top/salt")
    return {v["name"]: v["salt"] for v in page["container"]["json_dict"]["cardlists"][0]["cardviews"]}


def deck_text(commanders, cards):
    lines = ["Commander"] + [f"{q} {n}" for n, q in commanders] + ["", "Deck"]
    lines += [f"{q} {n}" for n, q in cards]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ tagging

def strategies_from_tags(tag_counts, total):
    picked = []
    for t in sorted(tag_counts, key=lambda t: -t["count"]):
        share = t["count"] / max(total, 1)
        slug = t["slug"]
        strat = "tribal" if slug in TRIBAL else TAG_TO_STRATEGY.get(slug)
        if strat and strat not in picked and (share >= 0.12 or not picked):
            picked.append(strat)
        if len(picked) == 3:
            break
    return picked, [t["slug"] for t in sorted(tag_counts, key=lambda t: -t["count"])[:6]]


def salt_level(score: float) -> int:
    return max(i + 1 for i, th in enumerate(SALT_THRESHOLDS) if score >= th)


def derive_vibes(c):
    s, b, sb = set(c["strategies"]), c["bracket"], c.get("spellbook") or {}
    tags = set(c["edhrec_top_tags"])
    v = []
    two_card = sb.get("two_card_combos", 0)
    if b <= 2 and c["salt"] <= 2 and not (s & {"stax", "extra_turns"}) and not sb.get("mass_land_denial") and not two_card:
        v.append("chill")
    if b >= 3 and (two_card or len(sb.get("game_changers", [])) >= 3 or c["salt"] >= 4):
        v.append("spicy")
    if "chaos" in s or sb.get("tag") == "O" or c.get("niche") or set(c["commanders"]) & ALWAYS_JANK:
        v.append("jank")
    if "group_hug" in s:
        v.append("political")
    if tags & {"stompy", "dinosaurs", "eldrazi", "hydras"}:
        v.append("big_dumb")
    if "tribal" in s:
        v.append("flavorful")
    avg_mv = sb.get("avg_mv")  # average mana value of nonland cards
    fast = bool(s & {"aggro", "infect"} or tags & {"extra-combats"} or (b >= 4 and two_card)
                or (avg_mv is not None and avg_mv <= 2.4))
    if fast:
        v.append("fast")
    if not fast and ((s & {"control"} and tags & {"pillow-fort", "big-mana", "control"} and b <= 3)
                     or (avg_mv is not None and avg_mv >= 3.6)):
        v.append("durdly")
    if s & {"stax", "theft", "mill", "extra_turns"} or sb.get("mass_land_denial"):
        v.append("mean")
    return v


# ------------------------------------------------------------------ Spellbook

# Uncached Spellbook calls allowed this run (None = no limit). Each takes ~30 s on
# their side, so a full pass is spread over several runs; the cache keeps progress.
SPELLBOOK_BUDGET = {"left": 0}
_budget_lock = threading.Lock()


def _take_spellbook_budget() -> bool:
    with _budget_lock:
        if SPELLBOOK_BUDGET["left"] is None:
            return True
        if SPELLBOOK_BUDGET["left"] <= 0:
            return False
        SPELLBOOK_BUDGET["left"] -= 1
        return True


_ESTIMATOR = None


def local_estimator():
    global _ESTIMATOR
    if _ESTIMATOR is None:
        from bracket_local import Estimator
        _ESTIMATOR = Estimator()
    return _ESTIMATOR


def _remote_spellbook(d):
    gcs = sorted({x["card"]["name"] for x in d["cards"] if x.get("gameChanger")})
    relevant = [x for x in d["combos"] if x.get("relevant")]
    two = [x for x in relevant if x.get("definitelyTwoCard")]
    return {
        "source": "spellbook-api",
        "tag": d["bracketTag"],
        "tag_name": SPELLBOOK_NAMES.get(d["bracketTag"], d["bracketTag"]),
        "game_changers": gcs,
        "banned": sorted({x["card"]["name"] for x in d["cards"] if x.get("banned")}),
        "mass_land_denial": sorted({x["card"]["name"] for x in d["cards"] if x.get("massLandDenial")}),
        "extra_turns": sorted({x["card"]["name"] for x in d["cards"] if x.get("extraTurn")}),
        "combos": len(relevant),
        "two_card_combos": len(two),
        "two_card_examples": [" + ".join(u["card"]["name"] for u in x["combo"]["uses"]) for x in two[:3]],
        "fastest_combo": max([x.get("speed") or 0 for x in relevant], default=0),
    }


def spellbook_check(commanders, cards):
    """Spellbook's bracket rules, computed locally (runner/bracket_local.py).
    If the real API already answered for this exact list (cached), that answer
    wins and the local tag is kept beside it to measure drift. New API calls
    only happen within --spellbook-budget (default 0)."""
    local = local_estimator().estimate(commanders, cards)
    payload = {"commanders": [{"card": n, "quantity": q} for n, q in commanders],
               "main": [{"card": n, "quantity": q} for n, q in cards]}
    remote = None
    if is_cached(SPELLBOOK_ESTIMATE, "POST", payload, max_age_days=30) or _take_spellbook_budget():
        try:
            remote = _remote_spellbook(request_json(SPELLBOOK_ESTIMATE, method="POST", payload=payload, max_age_days=30))
        except HTTPError:
            remote = None
    out = dict(remote or local)
    out["local_tag"] = local["tag"]
    # Two-card combos by the official rule (bracket_local.estimate), whichever
    # source gave the tag.
    out["two_card_combos"] = local["two_card_combos"]
    out["two_card_examples"] = local["two_card_examples"]
    out["avg_mv"] = local["avg_mv"]
    out["unknown_cards"] = local["unknown_cards"]
    out["min_bracket"] = SPELLBOOK_MIN_BRACKET.get(out["tag"])
    # Game Changers from the official list (runner/brackets.py): Spellbook's and
    # Scryfall's flags follow official updates late, and only the official list
    # has the Permanent Fast Mana category.
    every = list(commanders) + list(cards)
    out["game_changers"] = brackets.game_changers(every)
    out["fast_mana"] = [n for n in out["game_changers"] if brackets.is_fast_mana(n)]
    out["rules"] = brackets.RULES_DATE
    return out


# Commanders whose text changes the deck size. Whtz decks run 200+ cards
# and win with Battle of Wits.
DECK_SIZE_EXCEPTIONS = {("Whtz, the Bibliophile",): 200}
ALWAYS_JANK = {"Whtz, the Bibliophile"}

# Decks kept out of the pool by hand (title or content unsuitable for a public table).
EXCLUDED_DECKS = {
    "archidekt/14702627": "title unsuitable for a public table",
    "archidekt/11526356": "owner description is an abuse joke",
}


def bracket_flags(c):
    """Returns (hard, review). Hard = breaks the official bracket rules or the deck
    is broken; such decks are not selected. Review = worth a human look."""
    b, sb, hard, review = c["bracket"], c.get("spellbook") or {}, [], []
    if c.get("id") in EXCLUDED_DECKS:
        hard.append("excluded by hand: " + EXCLUDED_DECKS[c["id"]])
    exception = DECK_SIZE_EXCEPTIONS.get(tuple(c["commanders"]))
    if exception:
        if c["size"] < exception:
            hard.append(f"size {c['size']} (commander needs at least {exception})")
    elif c["size"] != 100:
        hard.append(f"size {c['size']} (not 100)")
    if "error" in sb:
        review.append("spellbook check failed")
        return hard, review
    if sb.get("banned"):
        hard.append("banned: " + ", ".join(sb["banned"]))
    # The official rules (runner/brackets.py), given the deck's cards: anything
    # here means the deck's bracket is below the rules' floor.
    cards = [(n, 1) for n in sb.get("game_changers", [])]
    least, why = brackets.floor(cards, sb)
    if least > b:
        hard += [f"bracket {b} breaks the {brackets.RULES_DATE} rules: {w}" for w in why]
    mb = sb.get("min_bracket")
    if mb and mb > b:
        review.append(f"Spellbook tag {sb['tag_name']} (suggests bracket {mb}+)")
    if b >= 4 and sb.get("tag") in ("E", "C"):
        review.append(f"may be weaker than bracket {b} (Spellbook: {sb['tag_name']})")
    return hard, review


# ------------------------------------------------------------------ harvest

BASICS = {"W": "Plains", "U": "Island", "B": "Swamp", "R": "Mountain", "G": "Forest"}


def pad_with_basics(cards, ident, missing):
    """EDHREC averages drop rare picks, so some lists come out 1-3 cards short.
    Top up with the basic the list already runs most (Wastes if colorless)."""
    counts = {n: q for n, q in cards if n in BASICS.values() or n == "Wastes"}
    allowed = [BASICS[c] for c in ident] or ["Wastes"]
    basic = max(allowed, key=lambda n: counts.get(n, 0))
    out = [(n, q + missing if n == basic else q) for n, q in cards]
    if basic not in counts:
        out.append((basic, missing))
    return out, missing


def harvest_commander(ident, cmd, min_decks, salt, use_spellbook):
    out = []
    try:
        base = edhrec(f"average-decks/{cmd['slug']}")
    except HTTPError:
        return out
    counts = {int(k): v for k, v in (base.get("bracket_counts") or {}).items()}
    for b, bslug in BRACKET_SLUG.items():
        if counts.get(b, 0) < min_decks:
            continue
        try:
            page = edhrec(f"average-decks/{cmd['slug']}/{bslug}")
        except HTTPError:
            continue
        deck = page.get("deck") or {}
        commanders = [(n, q) for n, q in deck.get("commander_v2", [])]
        cards = [(n, q) for group in (deck.get("cards") or {}).values() for n, q in group]
        if not commanders or not cards:
            continue
        size = sum(q for _, q in commanders) + sum(q for _, q in cards)
        padded = 0
        if 97 <= size < 100:
            cards, padded = pad_with_basics(cards, ident, 100 - size)
            size = 100
        strategies, top_tags = strategies_from_tags(page.get("tag_counts") or base.get("tag_counts") or [], counts[b])
        salt_score = sum(salt.get(n, 0) for n, _ in cards + commanders)
        c = {
            "id": f"edhrec-avg/{cmd['slug']}/{bslug}",
            "name": f"{' + '.join(n for n, _ in commanders)} ({TAXONOMY['brackets'][str(b)]['name']})",
            "commanders": [n for n, _ in commanders],
            "colors": ident,
            "bracket": b,
            "source": f"https://edhrec.com/average-decks/{cmd['slug']}/{bslug}",
            "source_type": "edhrec-average",
            "sample_decks": counts[b],
            "commander_rank": cmd["rank"],
            "commander_decks": cmd["num_decks"],
            "strategies": strategies,
            "edhrec_top_tags": top_tags,
            "salt_score": round(salt_score, 2),
            "salt": salt_level(salt_score),
            "size": size,
            "padded_basics": padded,
            "precon": False,
            "how_to_win": None,
            "list": deck_text(commanders, cards),
        }
        if use_spellbook:
            c["spellbook"] = spellbook_check(commanders, cards)
        out.append(c)
    return out


# ------------------------------------------------------------------ Archidekt

def identity_commanders(ident: str, depth: int):
    """EDHREC's commander list for an identity (rank order), with lookups by
    commander set so Archidekt decks (any partner pairing) get a rank."""
    cmds = top_commanders(ident, depth)
    by_key = {tuple(sorted(c["name"].split(" // "))): c for c in cmds}
    singles = {}
    for c in cmds:
        for n in c["name"].split(" // "):
            singles.setdefault(n, c)
    return cmds, by_key, singles


_TAGS_CACHE: dict[str, tuple] = {}


def edhrec_commander_tags(slug: str):
    """(tag_counts, total decks) for a commander across all brackets."""
    if slug not in _TAGS_CACHE:
        try:
            base = edhrec(f"average-decks/{slug}")
            total = sum((base.get("bracket_counts") or {}).values())
            _TAGS_CACHE[slug] = (base.get("tag_counts") or [], total)
        except HTTPError:
            _TAGS_CACHE[slug] = ([], 0)
    return _TAGS_CACHE[slug]


def owner_tag_strategies(tags):
    out = []
    for t in tags:
        s = archidekt.tag_slug(t)
        for x in (s, s.rstrip("s"), s + "s"):
            strat = "tribal" if x in TRIBAL else TAG_TO_STRATEGY.get(x) or (x if x in TAXONOMY["strategies"] else None)
            if strat:
                if strat not in out:
                    out.append(strat)
                break
    return out


def ascii_fold(s: str) -> str:
    """'Clavileño' -> 'Clavileno', as EDHREC's slugs spell it."""
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def archidekt_candidate(ident, b, result, deck, parsed, cmd, salt, use_spellbook, tier, now):
    commanders, cards = parsed["commanders"], parsed["cards"]
    names = [n for n, _ in commanders]
    owner = owner_tag_strategies(parsed["owner_tags"])
    exact = cmd and tuple(sorted(cmd["name"].split(" // "))) == tuple(sorted(names))
    # EDHREC slugs: lowercase, apostrophes dropped, partners sorted and joined.
    slug = cmd["slug"] if exact else "-".join(
        re.sub(r"[^a-z0-9]+", "-", ascii_fold(n).lower().replace("'", "")).strip("-") for n in sorted(names))
    tag_counts, total = edhrec_commander_tags(slug)
    edh, top_tags = strategies_from_tags(tag_counts, total)
    strategies = list(dict.fromkeys(owner + edh))[:3]
    top_tags = list(dict.fromkeys([archidekt.tag_slug(t) for t in parsed["owner_tags"]] + top_tags))[:6]
    salt_score = sum(salt.get(n, 0) for n, _ in cards + commanders)
    rank = (cmd["rank"] if exact else cmd["rank"] + 50) if cmd else 999
    original = " ".join((deck.get("name") or "").split())
    title, renamed = archidekt.clean_title(original, names, TAXONOMY["brackets"][str(b)]["name"])
    updated = deck.get("updatedAt") or result.get("updatedAt") or ""
    c = {
        "id": f"archidekt/{deck['id']}",
        "name": title,
        "commanders": names,
        "colors": ident,
        "bracket": b,
        "source": f"https://archidekt.com/decks/{deck['id']}",
        "source_type": "archidekt",
        "tier": f"T{tier}",
        "author": (deck.get("owner") or {}).get("username"),
        "views": deck.get("viewCount") or result.get("viewCount") or 0,
        "likes": deck.get("points") or 0,
        "updated": updated[:10],
        "age_days": archidekt.age_days(updated, now),
        "theorycrafted": bool(deck.get("theorycrafted")),
        "sample_decks": None,
        "commander_rank": rank,
        "commander_decks": cmd["num_decks"] if exact else 0,
        "strategies": strategies,
        "edhrec_top_tags": top_tags,
        "salt_score": round(salt_score, 2),
        "salt": salt_level(salt_score),
        "size": sum(q for _, q in commanders) + sum(q for _, q in cards),
        "padded_basics": 0,
        "precon": False,
        "how_to_win": None,
        "niche": rank > 40,
        "list": deck_text(commanders, cards),
        "pre_flags": parsed["problems"],
    }
    if renamed:
        c["original_name"] = original
        c["renamed"] = renamed
    if use_spellbook:
        c["spellbook"] = spellbook_check(commanders, cards)
    return c


def apply_bracket_rules(c):
    """Move a deck up to the lowest bracket the official rules allow for its
    cards (runner/brackets.py), never down. The source's label stays in
    `bracket_declared` once a deck has moved; `bracket_rules` says why.
    Sources lag rule changes (Archidekt owners rarely relabel, EDHREC's
    buckets are its own), so the rules, not the label, have the last word."""
    sb = c.get("spellbook") or {}
    if not sb or "error" in sb:
        return c
    declared = c.get("bracket_declared", c["bracket"])
    least, why = brackets.floor([(n, 1) for n in sb.get("game_changers", [])], sb)
    if least > declared:
        c["bracket_declared"], c["bracket"], c["bracket_rules"] = declared, least, why
    else:
        c["bracket"] = declared
        c.pop("bracket_rules", None)
    return c


def check_candidate(c):
    apply_bracket_rules(c)
    c["flags"], c["review"] = bracket_flags(c)
    c["flags"] += c.pop("pre_flags", [])
    if c["source_type"] != "edhrec-average":
        c["flags"] += archidekt.archidekt_flags(c)
    c["vibes"] = derive_vibes(c)
    return c


class Commanders:
    """EDHREC commander ranks per identity, to rank real decks' commanders."""

    def __init__(self, depth):
        self.depth, self._by = depth, {}

    def lookup(self, ident, names):
        if ident not in self._by:
            self._by[ident] = identity_commanders(ident, self.depth)[1:]
        by_key, singles = self._by[ident]
        key = tuple(sorted(names))
        return by_key.get(key) or next((singles[n] for n in key if n in singles), None)


def harvest_archidekt(cells, by_cell, salt, args, log, now):
    """Real decks for every cell, from Archidekt's search by exact color identity
    and declared bracket (most viewed first, see archidekt.search_cell_all).

    Each search result gets a tier from its views and last update (cell floors
    in archidekt.FLOOR). Full lists are fetched best tier first, then most
    viewed, until the cell holds `--fetch-until` distinct commanders that pass
    every check (or --archidekt-fetch lists were read). A deck whose real
    identity differs from the cell it was found in goes to its own cell.
    Sequential on purpose: archidekt.com is rate limited in net.py."""
    out, seen, floors_used, ranks = [], set(), {}, Commanders(args.archidekt_depth)
    stats, wanted = {}, set(cells)
    # Searches (about ten a minute) run one at a time in a background thread,
    # ahead of the list fetches, which have their own pace (net.HOST_INTERVAL).
    searcher = ThreadPoolExecutor(1)
    searches = [searcher.submit(archidekt.search_cell_all, ident, b, now) for ident, b in cells]
    for n, ((ident, b), fut) in enumerate(zip(cells, searches), 1):
        results, count, pages = fut.result()
        floors = archidekt.cell_floors(results, count)
        floors_used[(ident, b)] = {**floors, "count": count, "pages": pages, "results": len(results),
                                   "sample": [(r.get("viewCount") or 0, archidekt.age_days(r.get("updatedAt"), now))
                                              for r in results]}
        tiered = []
        for r in results:
            if archidekt.prefilter(r, ident, 0):
                continue
            t = archidekt.tier_of(r.get("viewCount") or 0, archidekt.age_days(r.get("updatedAt"), now), floors)
            if t:
                tiered.append((t, -(r.get("viewCount") or 0), r["id"], r))
        tiered.sort(key=lambda x: x[:3])
        floors_used[(ident, b)]["eligible"] = Counter(t for t, *_ in tiered)
        good, fetched, per_cmd, art_cmd = defaultdict(set), 0, Counter(), {}
        for t, _, _, r in tiered:
            if fetched >= args.archidekt_fetch:
                break
            if len(set().union(*[good[x] for x in range(1, t + 1)])) >= args.fetch_until:
                break  # this tier and the ones before it already fill the cell
            if t == 4 and len(set().union(good[1], good[2], good[3])) >= args.minimum + 3:
                break  # T4 is only for cells T1-T3 leave near or under the minimum
            if r["id"] in seen:
                continue
            # Search results don't name the commander, but the featured art is
            # usually the commander's: skip a third deck of a commander the
            # cell already has two good decks of.
            art = r.get("customFeatured") or r.get("featured")
            if art and art in art_cmd and per_cmd[art_cmd[art]] >= 2:
                continue
            seen.add(r["id"])
            fetched += 1
            deck = archidekt.fetch(r["id"])
            parsed = archidekt.parse(deck) if deck else None
            if not parsed:
                continue
            real = parsed["identity"]
            db = deck.get("edhBracket") or b
            names = [x for x, _ in parsed["commanders"]]
            c = check_candidate(archidekt_candidate(real, db, r, deck, parsed, ranks.lookup(real, names), salt,
                                                    not args.no_spellbook, t, now))
            if (real, c["bracket"]) not in wanted:
                continue  # an identity/bracket outside this run, after the rules moved it
            out.append(c)
            by_cell[(real, c["bracket"])].append(c)   # the bracket the rules put it in
            if not c["flags"] and (real, c["bracket"]) == (ident, b):
                ck = tuple(sorted(names))
                good[t].add(ck)
                per_cmd[ck] += 1
                if art:
                    art_cmd[art] = ck
        stats[(ident, b)] = fetched
        log(f"  archidekt {n}/{len(cells)} {ident or 'C'}/B{b}: {len(results)} results ({pages} pages), "
            f"floors {floors['recent']}/{floors['old']}, fetched {fetched}, "
            f"usable commanders T1 {len(good[1])} T2 {len(good[2])} T3 {len(good[3])} T4 {len(good[4])}")
    searcher.shutdown()
    return out, floors_used


def fill_from_edhrec_deeper(cells, by_cell, salt, args, log):
    """Fallback: EDHREC average decks for commanders past --top, only for cells
    Archidekt couldn't fill."""
    want = defaultdict(set)
    for ident, b in cells:
        want[ident].add(b)
    out, have_ids = [], {c["id"] for cell in by_cell.values() for c in cell}
    for ident, brackets in want.items():
        cmds = top_commanders(ident, args.deep_top)[args.top:]
        if cmds:
            cutoff = sorted(c["num_decks"] for c in cmds)[len(cmds) // 4]
        for cmd in cmds:
            for c in harvest_commander(ident, cmd, args.min_decks, salt, not args.no_spellbook):
                check_candidate(c)
                if c["bracket"] in brackets and c["id"] not in have_ids:
                    c["niche"] = cmd["num_decks"] <= cutoff and len(cmds) >= 4
                    out.append(c)
                    by_cell[(ident, c["bracket"])].append(c)
        log(f"  edhrec deeper {ident or 'C'}: {sum(1 for c in out if c['colors'] == ident)} candidates")
    return out


def select_cell(cands, target, minimum, pad_to=None):
    """Real decks first, in tier order, then EDHREC average decks only to pad a
    thin cell up to `pad_to` (default `minimum`).

    Passes (each fills toward `target`):
      1. T1 decks, one per commander     2. T2 decks, one per commander
      3. a second T1/T2 deck for a commander, only with a different primary
         strategy                         4. T3 decks (one per commander, then
         a second with a different strategy)
      5. only up to `minimum`: T4 real decks
      6. only up to `pad_to`: EDHREC average decks, one per new commander
    New commanders from T2 come before second builds from T1: a random picker
    gains more from another commander than from a second take on one, and T2
    holds the same popularity bar, just a longer update window. T3 (older,
    very popular decks) is the real relaxation, so it comes last.
    Within a pass: no review notes first, then the least used primary strategy
    (spread), then most viewed."""
    def primary(c):
        return (c["strategies"] or ["?"])[0]

    def key(c):
        if c["source_type"] == "edhrec-average":
            return (len(c["review"]), used_primary[primary(c)], c["commander_rank"], c["id"])
        return (len(c["review"]), used_primary[primary(c)], bool(c.get("theorycrafted")), -(c.get("views") or 0), c["id"])

    ok = [c for c in cands if not c["flags"]]
    chosen, used_primary, used_cmd = [], Counter(), defaultdict(list)

    def take(pool, repeat, limit):
        left = [c for c in pool if c not in chosen]
        while left and len(chosen) < limit:
            best = min(left, key=key)
            left.remove(best)
            ck = tuple(sorted(best["commanders"]))
            if used_cmd[ck] and (not repeat or len(used_cmd[ck]) >= 2 or primary(best) in used_cmd[ck]
                                 or best["review"]):
                continue
            used_cmd[ck].append(primary(best))
            used_primary[primary(best)] += 1
            chosen.append(best)

    real = [c for c in ok if c["source_type"] != "edhrec-average"]
    take([c for c in real if c.get("tier") == "T1"], False, target)
    take([c for c in real if c.get("tier") == "T2"], False, target)
    take([c for c in real if c.get("tier") in ("T1", "T2")], True, target)
    t3 = [c for c in real if c.get("tier") == "T3"]
    take(t3, False, target)
    take(t3, True, target)
    t4 = [c for c in real if c.get("tier") == "T4"]
    take(t4, False, minimum)
    take(t4, True, minimum)
    filler = [c for c in ok if c["source_type"] == "edhrec-average"]
    pad_to = max(pad_to or minimum, minimum)
    take(filler, False, pad_to)
    take(filler, True, minimum)
    if len(chosen) < minimum:
        # Last resort, only to reach the minimum: a few cells (four-color
        # bracket 5) hold only two or three commanders on Archidekt. Allow up
        # to three decks per commander there, same strategy or not.
        for pool in (real, filler):
            for c in sorted((c for c in pool if c not in chosen), key=key):
                ck = tuple(sorted(c["commanders"]))
                if len(chosen) < minimum and len(used_cmd[ck]) < 3:
                    used_cmd[ck].append(primary(c))
                    c["same_commander_relaxed"] = True
                    chosen.append(c)
    return chosen


def _pct(values, q):
    v = sorted(values)
    return v[min(len(v) - 1, int(q * len(v)))] if v else 0


def write_report(identities, cands, selected, args, floors, now):
    by_cell = defaultdict(list)
    for c in cands:
        by_cell[(c["colors"], c["bracket"])].append(c)
    sel_cell = defaultdict(list)
    for c in selected:
        sel_cell[(c["colors"], c["bracket"])].append(c)
    tiers = ("T1", "T2", "T3", "T4", "filler")
    src_c = Counter(c["source_type"] for c in cands)
    tier_s = Counter(c["tier"] for c in selected)
    real_s = sum(1 for c in selected if c["source_type"] != "edhrec-average")
    n_cells = len(identities) * 5
    rec, old = archidekt.FLOOR["recent"], archidekt.FLOOR["old"]  # (share, min rank, lo, solid)
    L = ["# Discovery coverage report", "",
         f"Run {now:%Y-%m-%d}. Real player decks from Archidekt first, in tiers; EDHREC average decks only as "
         f"filler where real decks can't reach {args.minimum} per cell. Moxfield is not used (no sanctioned "
         "automated access, see SPEC.md section 5). Every deck is checked with Commander Spellbook's bracket "
         "rules (computed locally) plus the real-deck checks in runner/archidekt.py.", "",
         f"- Selected: **{len(selected)}** decks in {n_cells} cells (target {args.target}, minimum {args.minimum})",
         f"- Real decks: **{real_s}** ({100 * real_s / max(len(selected), 1):.1f}%), "
         f"EDHREC average filler: **{tier_s['filler']}** ({100 * tier_s['filler'] / max(len(selected), 1):.1f}%)",
         "- By tier: " + ", ".join(f"{t}: **{tier_s[t]}**" for t in tiers),
         f"- Candidates: {len(cands)} (" + ", ".join(f"{k}: {v}" for k, v in src_c.most_common()) + ")"
         f"; rejected for hard flags: {sum(1 for c in cands if c['flags'])}",
         f"- Cells at target: {sum(1 for k in sel_cell if len(sel_cell[k]) >= args.target)}, "
         f"under {args.minimum}: {sum(1 for i in identities for b in range(1, 6) if len(sel_cell[(i, b)]) < args.minimum)}", ""]

    # ---- thresholds
    samples = [x for f in floors.values() for x in f.get("sample", [])]
    L += ["## Thresholds", "",
          "| Tier | Last updated | Popularity (Archidekt views) |", "|---|---|---|",
          f"| T1 | within {archidekt.TIER_MAX_AGE_DAYS[1]} days (6 months) | at least the cell's *recent floor* |",
          f"| T2 | within {archidekt.TIER_MAX_AGE_DAYS[2]} days (12 months) | at least the cell's *recent floor* |",
          f"| T3 | within {archidekt.TIER_MAX_AGE_DAYS[3]} days (24 months) | at least the cell's *T3 floor* |",
          f"| T4 | within {archidekt.TIER_MAX_AGE_DAYS[3]} days | at least {rec[2]}; only up to the cell minimum |",
          "| filler | EDHREC average deck | only up to the cell minimum |", "",
          f"- *Recent floor* = views of the deck at the top {rec[0]:.0%} of that cell on Archidekt (but at least "
          f"its top {rec[1]} decks qualify), clamped to **{rec[2]}..{rec[3]}** views.",
          f"- *T3 floor* = views at the top {old[0]:.0%} of the cell (at least its top {old[1]}), "
          f"clamped to **{old[2]}..{old[3]}** views.",
          "- Cells are exact color identity x declared bracket. Archidekt reports at most 1000 decks per cell, so for "
          "big cells the share is of the top 1000 and the solid cap applies.",
          f"- Likes (Archidekt points) are recorded but not used: search results don't carry them and most decks have 0.", ""]
    if samples:
        for label, lo, hi in (("updated within 6 months", 0, 183), ("6-12 months", 184, 365), ("12-24 months", 366, 730)):
            v = [x for x, a in samples if lo <= a <= hi]
            if v:
                L.append(f"- Views of the searched decks (each cell's most viewed) {label} (n={len(v)}): median {_pct(v, .5)}, "
                         f"75th pct {_pct(v, .75)}, 90th {_pct(v, .9)}, 97th {_pct(v, .97)}")
        fr = [f["recent"] for f in floors.values()]
        fo = [f["old"] for f in floors.values()]
        L += [f"- Recent floor per cell: {sum(1 for x in fr if x == rec[3])} cells at the solid {rec[3]}, "
              f"{sum(1 for x in fr if x == rec[2])} at the minimum {rec[2]}, median {_pct(fr, .5)}",
              f"- T3 floor per cell: {sum(1 for x in fo if x == old[3])} cells at {old[3]}, "
              f"{sum(1 for x in fo if x == old[2])} at {old[2]}, median {_pct(fo, .5)}", ""]

    # ---- grid
    L += ["## Selected decks per cell", "",
          "Each cell: total selected, then T1/T2/T3/T4/filler. Bold = under the target.", "",
          "| Colors | B1 | B2 | B3 | B4 | B5 |", "|---|---|---|---|---|---|"]
    filler_cells, gaps = [], []
    for ident in identities:
        row = [ident or "C"]
        for b in range(1, 6):
            sc = sel_cell[(ident, b)]
            t = Counter(c["tier"] for c in sc)
            cell = f"{len(sc)}: " + "/".join(str(t[x]) for x in tiers)
            row.append(cell if len(sc) >= args.target else f"**{cell}**")
            if t["filler"]:
                filler_cells.append((ident or "C", b, t["filler"], len(sc) - t["filler"]))
            if len(sc) < args.minimum:
                gaps.append((ident or "C", b, len(sc)))
        L.append("| " + " | ".join(row) + " |")

    if floors:
        L += ["", "## Popularity floors per cell", "",
              "recent floor / T3 floor (Archidekt decks in the cell, capped at 1000).", "",
              "| Colors | B1 | B2 | B3 | B4 | B5 |", "|---|---|---|---|---|---|"]
        for ident in identities:
            row = [ident or "C"]
            for b in range(1, 6):
                f = floors.get((ident, b))
                row.append(f"{f['recent']} / {f['old']} ({f['count']})" if f else "-")
            L.append("| " + " | ".join(row) + " |")

    L += ["", "## Cells using EDHREC average filler", ""]
    L += [f"- {i} bracket {b}: {n} filler, {r} real" for i, b, n, r in filler_cells] or ["None"]

    def kinds(key, pool):
        k = Counter()
        for c in pool:
            for f in c[key]:
                f = re.sub(r"^\d+ (lands)", r"N \1", f)
                f = re.sub(r"\d+ (Game Changer|card\(s\))", r"N \1", f)
                f = re.sub(r"^size \d+ \(not 100\)", "size not 100", f)
                k[f.split(":")[0].split(" (")[0].lstrip("0123456789 ")] += 1
        return [f"- {a}: {n}" for a, n in k.most_common()] or ["- none"]
    real_c = [c for c in cands if c["source_type"] != "edhrec-average"]
    real_sel = [c for c in selected if c["source_type"] != "edhrec-average"]
    L += ["", "## Real decks", "",
          f"- Full lists read: **{len(real_c)}**, passed every check: **{sum(1 for c in real_c if not c['flags'])}**, "
          f"selected: **{len(real_sel)}**",
          f"- Selected views: median {_pct([c['views'] for c in real_sel], .5)}, min {min((c['views'] for c in real_sel), default=0)}; "
          f"likes: median {_pct([c.get('likes') or 0 for c in real_sel], .5)}, "
          f"with any like {sum(1 for c in real_sel if c.get('likes'))}",
          f"- Selected last updated: median {_pct([c['age_days'] for c in real_sel], .5)} days ago, "
          f"oldest {max((c['age_days'] for c in real_sel), default=0)} days",
          f"- Theorycrafted (never built in paper): {sum(1 for c in real_sel if c.get('theorycrafted'))}",
          f"- Same commander twice in a cell (different primary strategy): "
          f"{sum(n - 1 for n in Counter((c['colors'], c['bracket'], tuple(sorted(c['commanders']))) for c in selected).values() if n > 1)}",
          f"- Titles replaced with \"<Commander> (<Bracket>)\": " +
          (", ".join(f"{k} {v}" for k, v in Counter(c['renamed'] for c in real_sel if c.get('renamed')).most_common()) or "none"),
          "", "Rejections (hard flags on real decks; a deck can have several):", ""]
    L += kinds("flags", real_c)

    L += ["", "## Hard flags, EDHREC average decks (not selected)", ""] + kinds("flags", [c for c in cands if c["source_type"] == "edhrec-average"])
    L += ["", "## Review notes on selected decks", ""] + kinds("review", selected)

    L += ["", "## Spellbook tag vs. bracket (selected)", "",
          "| Bracket | " + " | ".join(SPELLBOOK_NAMES[t] for t in "ECOPSR") + " |",
          "|---|" + "---|" * 6]
    for b in range(1, 6):
        cnt = Counter((c.get("spellbook") or {}).get("tag") for c in selected if c["bracket"] == b)
        L.append(f"| {b} | " + " | ".join(str(cnt.get(t, 0)) for t in "ECOPSR") + " |")
    unknown = Counter(n for c in selected for n in (c.get("spellbook") or {}).get("unknown_cards", []))
    if unknown:
        L += ["", f"Card names Spellbook doesn't know (top 10 of {len(unknown)}): " + ", ".join(f"{n} ({k})" for n, k in unknown.most_common(10))]

    L += ["", "## Strategy spread (selected)", ""]
    sc = Counter(s for c in selected for s in c["strategies"])
    L += [f"- {TAXONOMY['strategies'][k]['label']}: {v}" for k, v in sc.most_common()]
    missing = [TAXONOMY["strategies"][k]["label"] for k in TAXONOMY["strategies"] if k not in sc]
    if missing:
        L += ["", "Strategies with no selected deck: " + ", ".join(missing)]
    L += ["", "## Vibe spread (selected)", ""]
    vc = Counter(v for c in selected for v in c["vibes"])
    L += [f"- {TAXONOMY['vibes'][k]['label']}: {v}" for k, v in vc.most_common()]

    L += ["", f"## Gaps (cells under {args.minimum})", ""]
    L += [f"- {i} bracket {b}: {s} selected" for i, b, s in gaps] or ["None"]

    L += ["", "## Examples", ""]
    for c in [c for c in real_c if c["flags"]][:10]:
        L.append(f"- HARD [{c['name']}]({c['source']}): " + "; ".join(c["flags"]))
    for c in [c for c in selected if c["review"]][:10]:
        L.append(f"- review [{c['name']}]({c['source']}): " + "; ".join(c["review"]))
    for c in [c for c in real_sel if c.get("renamed")][:10]:
        L.append(f"- renamed ({c['renamed']}): \"{c['original_name']}\" -> \"{c['name']}\"")
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "coverage.md").write_text("\n".join(L) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=15, help="commanders per color identity")
    ap.add_argument("--min-decks", type=int, default=30, help="min EDHREC decks behind an average deck")
    ap.add_argument("--target", type=int, default=15, help="decks to select per cell")
    ap.add_argument("--min", type=int, default=6, dest="minimum",
                    help="decks per cell at least (low-view T4 real decks may fill up to this)")
    ap.add_argument("--pad-to", type=int, default=15,
                    help="cells with fewer real decks than this are padded with EDHREC average decks")
    ap.add_argument("--identities", help="comma list, e.g. WB,G,C (C = colorless)")
    ap.add_argument("--no-spellbook", action="store_true")
    ap.add_argument("--spellbook-budget", type=int, default=0,
                    help="extra real Spellbook API checks this run (~30 s each), to keep measuring the local estimate")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--no-archidekt", action="store_true", help="skip real decks from Archidekt")
    ap.add_argument("--archidekt-depth", type=int, default=100,
                    help="EDHREC commanders per identity used to rank real decks' commanders")
    ap.add_argument("--archidekt-fetch", type=int, default=60,
                    help="full Archidekt deck lists to read per cell at most")
    ap.add_argument("--fetch-until", type=int, default=20,
                    help="stop reading lists for a cell once this many distinct commanders pass every check")
    ap.add_argument("--deep-top", type=int, default=40,
                    help="filler: EDHREC commanders per identity for cells real decks leave under --min")
    args = ap.parse_args()
    SPELLBOOK_BUDGET["left"] = args.spellbook_budget
    if not args.no_spellbook:
        local_estimator()  # load once, before the worker threads

    identities = all_identities()
    if args.identities:
        want = {"" if x.strip().upper() == "C" else "".join(sorted(x.strip().upper(), key=WUBRG.index))
                for x in args.identities.split(",")}
        identities = [i for i in identities if i in want]

    salt = salt_table()
    jobs = []
    for ident in identities:
        cmds = top_commanders(ident, args.top)
        if cmds:
            cutoff = sorted(c["num_decks"] for c in cmds)[len(cmds) // 4]
            for cmd in cmds:
                cmd["niche"] = cmd["num_decks"] <= cutoff and len(cmds) >= 4
        jobs += [(ident, cmd) for cmd in cmds]
    print(f"{len(identities)} identities, {len(jobs)} commanders", file=sys.stderr)

    cands = []
    with ThreadPoolExecutor(args.workers) as ex:
        futs = [ex.submit(harvest_commander, i, c, args.min_decks, salt, not args.no_spellbook) for i, c in jobs]
        for n, (fut, (_, cmd)) in enumerate(zip(futs, jobs), 1):
            for c in fut.result():
                c["niche"] = cmd.get("niche", False)
                cands.append(c)
            if n % 20 == 0:
                print(f"  {n}/{len(jobs)} commanders, {len(cands)} candidates", file=sys.stderr)

    for c in cands:
        check_candidate(c)

    by_cell = defaultdict(list)
    for c in cands:
        by_cell[(c["colors"], c["bracket"])].append(c)
    cells = [(i, b) for i in identities for b in range(1, 6)]

    def log(msg):
        print(msg, file=sys.stderr)

    now = datetime.now(timezone.utc)
    floors = {}
    if not args.no_archidekt:
        log(f"Archidekt: {len(cells)} cells")
        real, floors = harvest_archidekt(cells, by_cell, salt, args, log, now)
        cands += real
    for c in cands:
        if c["source_type"] == "edhrec-average":
            c["tier"] = "filler"

    def thin():
        return [k for k in cells
                if len(select_cell(by_cell[k], args.target, args.minimum, args.pad_to)) < args.pad_to]

    if args.deep_top > args.top:
        todo = thin()
        log(f"EDHREC past top {args.top}: {len(todo)} cells under {args.pad_to}")
        deeper = fill_from_edhrec_deeper(todo, by_cell, salt, args, log)
        for c in deeper:
            c["tier"] = "filler"
        cands += deeper

    selected = [c for k in cells for c in select_cell(by_cell[k], args.target, args.minimum, args.pad_to)]
    for c in selected:
        c["status"] = "needs_review"

    data = ROOT / "data"
    slim = [{k: v for k, v in c.items() if k != "list"} for c in cands]
    # One candidate per line: ~8k candidates stay diffable without indenting every field.
    (data / "candidates.json").write_text(
        "[\n" + ",\n".join(json.dumps(c, ensure_ascii=False) for c in slim) + "\n]\n")
    order = {i: n for n, i in enumerate(identities)}
    tier_order = {"T1": 0, "T2": 1, "T3": 2, "T4": 3, "filler": 4}
    selected.sort(key=lambda c: (order[c["colors"]], c["bracket"], tier_order[c["tier"]], c["commander_rank"], c["id"]))
    (data / "decks.json").write_text(json.dumps(selected, indent=1, ensure_ascii=False) + "\n")
    write_report(identities, cands, selected, args, floors, now)
    print(f"done: {len(cands)} candidates, {len(selected)} selected -> data/decks.json, reports/coverage.md",
          file=sys.stderr)


if __name__ == "__main__":
    main()
