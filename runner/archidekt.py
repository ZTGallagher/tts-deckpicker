"""Archidekt: the source of real player decks for every cell of the grid.

Archidekt has public Commander decks searchable by exact color identity and
the owner's declared bracket, most viewed first (60 per page, `count` capped at
1000, roughly ten searches a minute before it answers 429):

    /api/decks/v3/?colors=U,G&deckFormat=3&edhBracket=<b>&orderBy=-viewCount&page=<n>
    /api/decks/<id>/                      full list with categories, views, points (likes)

Search results carry views and updatedAt, so tiers (recently updated + popular
for the cell, see FLOOR) are decided before any list is fetched.

The owner's bracket is a claim, not a fact, so every deck goes through the same
checks as EDHREC candidates (discover.bracket_flags + Spellbook rules computed
locally) plus a few stricter ones, since a single person's label is noisier
than an average of hundreds of decks (see archidekt_flags()).

Only mainboard + commander cards count. A card belongs to its *first* category;
it is out of the deck if that category is Maybeboard/Sideboard or has
includedInDeck=false (Archidekt's own rule: "Sideboard" is sometimes marked
included, so it is excluded by name too).
"""
from __future__ import annotations

import re
from datetime import datetime

from net import HTTPError, request_json

API = "https://archidekt.com/api/decks"
SEARCH_TTL_DAYS = 7      # search results move (views, new decks)
DECK_TTL_DAYS = 30       # a deck list we already checked rarely needs a refetch

# Brackets only exist since Feb 2025; an older update date means the declared
# bracket was never revisited.
MIN_UPDATED = "2025-02-01"
COLOR_LETTER = {"White": "W", "Blue": "U", "Black": "B", "Red": "R", "Green": "G"}
WUBRG = "WUBRG"
OUT_OF_DECK = {"maybeboard", "sideboard", "considering"}
# Scryfall layouts whose full "A // B" name is the card name; for everything
# else (transform, MDFC, adventure, flip) EDHREC and the importer use the front.
FULL_NAME_LAYOUTS = {"split", "aftermath"}
# Real decks run roughly 30-45 lands; far outside that is a meme ("ONLY LANDS")
# or an unfinished list.
MIN_LANDS, MAX_LANDS = 24, 50
# Deck titles are shown on the tablet; swap a crude or meaningless one for
# "<Commander> (<Bracket name>)" (see clean_title()).
CRUDE = re.compile(r"\b(fuck\w*|shit\w*|cunt|bitch\w*|dicks?|cocks?|pussy|nigg\w*|fag\w*|retard\w*|rape)\b", re.I)
_COLOR_WORDS = ("white|blue|black|red|green|colou?rless|azorius|orzhov|boros|selesnya|dimir|izzet|simic|rakdos|"
                "golgari|gruul|esper|jeskai|bant|mardu|abzan|naya|grixis|sultai|temur|jund|five[- ]?colou?r|wubrg|"
                "[wubrgc]{1,5}")
JUNK_TITLE = re.compile(
    r"^(?:(?:mono[- ]?)?(?:" + _COLOR_WORDS + r")(?: deck)?|good|bad|ok|okay|test\w*|deck|new deck|my deck|"
    r"untitled(?: deck)?|commander|edh|cmdr|wip|draft|temp|tbd|idk|asdf\w*|qwe\w*|placeholder|precon|"
    r"upgraded precon|copy|xxx+|lol|yes|no|stuff|cards|pile|brew)\s*[#.\d]*$", re.I)
COPY_TITLE = re.compile(r"^\s*copy of\b|\(copy\)|\s[-_]\s*copy\s*\d*$", re.I)


def clean_title(title: str, commanders: list[str], bracket_name: str) -> tuple[str, str | None]:
    """(title to show, reason it was replaced or None). Crude words, copies
    ("Copy of ...") and titles that say nothing ("red", "Good", "test", a lone
    number or emoji) become "<Commander> (<Bracket name>)"."""
    t = " ".join((title or "").split())
    fallback = f"{' + '.join(commanders)} ({bracket_name})"
    alnum = re.sub(r"[^0-9A-Za-z]", "", t)
    if not t:
        return fallback, "empty"
    if CRUDE.search(t):
        return fallback, "crude"
    if COPY_TITLE.search(t):
        return fallback, "copy"
    if len(alnum) < 3 or alnum.isdigit() or JUNK_TITLE.match(t.strip(" !?.-_*~'\"")):
        return fallback, "junk"
    if len(t) > 60:
        t = t[:59].rstrip(" -|,:;([{") + "\u2026"
    return t, None
ANY_NUMBER = re.compile(r"a deck can have any number of cards named", re.I)


# ------------------------------------------------------------------ tiers
# Real decks are accepted in tiers, tried in order per cell until it is full:
#   T1  updated within 6 months  and views >= the cell's popularity floor
#   T2  updated within 12 months and views >= the cell's popularity floor
#   T3  updated within 24 months and views >= the cell's (much higher) T3 floor
#   T4  updated within 24 months and views >= the absolute minimum (60): only
#       to reach the cell minimum where T1-T3 can't (tiny four-color cells),
#       still ahead of EDHREC average filler
# A cell's floor is "top TOP_SHARE of that cell's decks by views", clamped to
# [FLOOR_MIN, FLOOR_SOLID]: big cells hit the solid absolute threshold, niche
# ones (a 4-color bracket 1 deck) get a lower floor but must still be near the
# top of their own cell. Values chosen from the observed distributions; see
# reports/coverage.md ("Thresholds").
TIER_MAX_AGE_DAYS = {1: 183, 2: 365, 3: 730}
FLOOR = {  # tier group -> (top share of cell, at least this many decks, absolute minimum, solid threshold)
    "recent": (0.10, 25, 60, 300),   # T1 and T2
    "old": (0.03, 8, 300, 2000),     # T3
}
# Pages of 60 searched per cell (most viewed first): stop once the views drop
# below this, or once enough recent, solid decks are in hand.
HARVEST_MIN_VIEWS = 100
HARVEST_MAX_PAGES = 8
HARVEST_ENOUGH = 120
HARVEST_SMALL_CELL = 300


def views_at_share(results: list[dict], count: int, share: float, min_rank: int = 0) -> int | None:
    """Views of the deck at the top `share` of a cell (results sorted by views),
    but never above the `min_rank`-th deck: in a cell of 60 decks the top 10%
    is six decks, too few to survive the checks."""
    if not results:
        return None
    i = max(0, min(len(results) - 1, max(int(share * max(count, len(results))), min_rank - 1)))
    return results[i].get("viewCount") or 0


def cell_floors(results: list[dict], count: int) -> dict[str, int]:
    out = {}
    for group, (share, min_rank, lo, solid) in FLOOR.items():
        v = views_at_share(results, count, share, min_rank)
        out[group] = solid if v is None else min(solid, max(lo, v))
    return out


def tier_of(views: int, age: int, floors: dict[str, int]) -> int | None:
    if age <= TIER_MAX_AGE_DAYS[1] and views >= floors["recent"]:
        return 1
    if age <= TIER_MAX_AGE_DAYS[2] and views >= floors["recent"]:
        return 2
    if age <= TIER_MAX_AGE_DAYS[3] and views >= floors["old"]:
        return 3
    if age <= TIER_MAX_AGE_DAYS[3] and views >= FLOOR["recent"][2]:
        return 4  # last resort, only to reach a cell's minimum (see discover.select_cell)
    return None


def search_cell_all(ident: str, bracket: int, now: datetime) -> tuple[list[dict], int, int]:
    """(results most viewed first, the cell's deck count (capped at 1000), pages read)."""
    out, page, count = [], 1, 0
    while page <= HARVEST_MAX_PAGES:
        d = search_cell(ident, bracket, page)
        rs = d.get("results") or []
        count = max(count, d.get("count") or 0)
        out += rs
        enough = sum(1 for r in out if age_days(r.get("updatedAt"), now) <= TIER_MAX_AGE_DAYS[2]
                     and (r.get("viewCount") or 0) >= FLOOR["recent"][3])
        small = count <= HARVEST_SMALL_CELL  # read tiny cells to the end
        if (not d.get("next") or not rs or enough >= HARVEST_ENOUGH
                or (not small and (rs[-1].get("viewCount") or 0) < HARVEST_MIN_VIEWS)):
            break
        page += 1
    return out, count, min(page, HARVEST_MAX_PAGES)


def search_cell(ident: str, bracket: int, page: int = 1) -> dict:
    """One page (60 decks, the API ignores pageSize) of Commander decks with
    exactly this color identity and declared bracket, most viewed first.

    The `colors` filter takes letter codes ("U,G"; "C" = colorless) and matches
    the identity exactly. Full color names ("Blue,Green") are silently mapped
    to the wrong identities (Blue -> UB, Green -> RG, Colorless -> R), so never
    use them. `count` is capped at 1000."""
    colors = ",".join(ident) or "C"
    url = (f"{API}/v3/?colors={colors}&deckFormat=3&edhBracket={bracket}&orderBy=-viewCount"
           + (f"&page={page}" if page > 1 else ""))
    try:
        return request_json(url, max_age_days=SEARCH_TTL_DAYS) or {}
    except HTTPError:
        return {}


def fetch(deck_id: int) -> dict | None:
    try:
        return request_json(f"{API}/{deck_id}/", max_age_days=DECK_TTL_DAYS)
    except HTTPError:
        return None


def deck_colors(result: dict) -> str:
    cols = result.get("colors") or {}
    return "".join(c for c in WUBRG if cols.get(c))


def prefilter(result: dict, ident: str, min_views: int = 0) -> str | None:
    """Cheap checks on a search result before fetching the list. Returns a reason to skip."""
    if result.get("private") or result.get("unlisted"):
        return "private"
    if result.get("deckFormat") != 3:
        return "not commander"
    if (result.get("size") or 0) < 100:
        return "incomplete"
    if (result.get("viewCount") or 0) < min_views:
        return "few views"
    if (result.get("updatedAt") or "") < MIN_UPDATED:
        return "stale"
    if deck_colors(result) != ident:
        return "other colors"
    return None


def age_days(updated_at: str | None, now: datetime) -> int:
    try:
        return (now - datetime.fromisoformat(updated_at.replace("Z", "+00:00"))).days
    except (AttributeError, ValueError):
        return 99999


def card_name(oracle: dict) -> str:
    name = oracle["name"]
    if " // " in name and oracle.get("layout") not in FULL_NAME_LAYOUTS:
        name = name.split(" // ")[0]
    return name


def parse(deck: dict) -> dict | None:
    """Mainboard + commanders of a full Archidekt deck, plus legality problems.

    Returns None if there is no commander. Otherwise a dict with commanders and
    cards as [(name, qty)], the commanders' color identity, and `problems`
    (hard flags: off-identity cards, duplicates, cards not legal in Commander)."""
    cats = {c["name"]: c for c in deck.get("categories") or []}
    premier = {n for n, c in cats.items() if c.get("isPremier")}
    commanders, cards, oracles = {}, {}, {}
    for entry in deck.get("cards") or []:
        if entry.get("deletedAt"):
            continue
        primary = (entry.get("categories") or [None])[0]
        if primary is not None:
            if primary.lower() in OUT_OF_DECK:
                continue
            if primary in cats and not cats[primary].get("includedInDeck", True):
                continue
        oracle = (entry.get("card") or {}).get("oracleCard") or {}
        if not oracle.get("name"):
            continue
        name = card_name(oracle)
        oracles[name] = oracle
        target = commanders if primary in premier else cards
        target[name] = target.get(name, 0) + (entry.get("quantity") or 1)
    if not commanders:
        return None

    ident = set()
    for n in commanders:
        ident |= {COLOR_LETTER[c] for c in oracles[n].get("colorIdentity") or [] if c in COLOR_LETTER}
    identity = "".join(c for c in WUBRG if c in ident)

    problems = []
    if len(commanders) > 2 or any(q != 1 for q in commanders.values()):
        problems.append("commander setup: " + ", ".join(f"{q} {n}" for n, q in commanders.items()))
    off = sorted(n for n in cards
                 if {COLOR_LETTER.get(c) for c in oracles[n].get("colorIdentity") or []} - ident - {None})
    if off:
        problems.append(f"{len(off)} card(s) outside color identity: " + ", ".join(off[:5]))
    dupes = sorted(n for n, q in cards.items()
                   if q > 1 and "Basic" not in (oracles[n].get("superTypes") or [])
                   and not ANY_NUMBER.search(oracles[n].get("text") or ""))
    if dupes:
        problems.append("not singleton: " + ", ".join(dupes[:5]))
    illegal = sorted(n for n in list(cards) + list(commanders)
                     if (oracles[n].get("legalities") or {}).get("commander") not in ("legal", None))
    if illegal:
        problems.append("not legal in Commander: " + ", ".join(illegal[:5]))
    lands = sum(q for n, q in cards.items()
                if "Land" in (oracles[n].get("types") or []) and oracles[n].get("layout") != "modal_dfc")
    if not MIN_LANDS <= lands <= MAX_LANDS:
        problems.append(f"{lands} lands (joke or unfinished deck?)")

    return {
        "commanders": sorted(commanders.items(), key=lambda kv: kv[0]),
        "cards": sorted(cards.items(), key=lambda kv: kv[0]),
        "identity": identity,
        "problems": problems,
        "owner_tags": [t["name"] for t in deck.get("deckTags") or [] if t.get("name")],
    }


def archidekt_flags(c: dict) -> list[str]:
    """Extra hard flags for a single owner's bracket claim. EDHREC averages only
    get these as review notes; a real deck labelled two brackets too low, a
    two-card combo in a 'casual' deck, or a 'cEDH' deck Spellbook rates as
    Exhibition/Core is more likely mislabelled than unusual."""
    # Two-card combos, Game Changers and the rest are the official rules'
    # job (discover.apply_bracket_rules moves the deck up for them). These
    # compare the owner's label with Spellbook's estimate: far too low, or a
    # high label on a deck Spellbook rates as casual.
    b, sb, out = c["bracket"], c.get("spellbook") or {}, []
    declared = c.get("bracket_declared", b)
    mb = sb.get("min_bracket")
    if mb and mb >= b + 2:
        out.append(f"bracket {b}, Spellbook {sb.get('tag_name')} (bracket {mb}+)")
    if declared >= 4 and sb.get("tag") in ("E", "C"):
        out.append(f"declared bracket {declared}, Spellbook {sb.get('tag_name')}")
    return out


def tag_slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
