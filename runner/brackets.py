"""The official Commander Brackets rules (beta, December 14, 2026).

Source: https://magic.wizards.com/en/news/announcements/commander-brackets-beta-update-december-14-2026

The Game Changers list is kept here, not read from Commander Spellbook's or
Scryfall's card flags: those follow official updates days late, and the
"Permanent Fast Mana" category exists only here. Update this file with each
official announcement (next check-ins: 2027-03-08, 06-21, 10-04, 12-13).

Rules, unless a table agrees otherwise:
  1 Exhibition    no Game Changers; at most 1 extra turn; no two-card combos; no MLD
  2 Battlecruiser same as 1
  3 Clash         up to 3 Game Changers, none Permanent Fast Mana; at most 1 extra
                  turn; no two-card combos; no MLD
  4 High-Power    up to 6 Game Changers, at most 3 Permanent Fast Mana; no MLD
  5 Unlimited     no restrictions (includes cEDH)
"Extra turns" is intent ("do you intend to take more than one additional
turn?"); the announced heuristic is more than one extra-turn card.
"""
from __future__ import annotations

RULES_DATE = "2026-12-14"
NAMES = {1: "Exhibition", 2: "Battlecruiser", 3: "Clash", 4: "High-Power", 5: "Unlimited"}

# The five official categories; together they are the whole Game Changers list.
CATEGORIES: dict[str, list[str]] = {
    "Disruption": [
        "Aura Shards", "Braids, Cabal Minion", "Cyclonic Rift", "Drannith Magistrate", "Farewell",
        "Fierce Guardianship", "Force of Will", "Glacial Chasm", "Grand Arbiter Augustin IV", "Humility",
        "Narset, Parter of Veils", "Notion Thief", "Opposition Agent", "Orcish Bowmasters",
        "Teferi's Protection", "Tergrid, God of Fright", "The Tabernacle at Pendrell Vale",
    ],
    "Tutors": [
        "Crop Rotation", "Demonic Consultation", "Demonic Tutor", "Enlightened Tutor", "Entomb", "Gamble",
        "Gifts Ungiven", "Imperial Seal", "Intuition", "Mystical Tutor", "Natural Order",
        "Survival of the Fittest", "Tainted Pact", "Vampiric Tutor", "Worldly Tutor",
    ],
    "Resource Advantage": [
        "Bolas's Citadel", "Field of the Dead", "Griselbrand", "Jeska's Will", "Mana Drain", "Necropotence",
        "Rhystic Study", "Seedborn Muse", "Smothering Tithe", "Sylvan Primordial", "The One Ring",
    ],
    "Permanent Fast Mana": [
        "Ancient Tomb", "Chrome Mox", "Gaea's Cradle", "Gemstone Caverns", "Grim Monolith",
        "Lion's Eye Diamond", "Mana Vault", "Mishra's Workshop", "Mox Amber", "Mox Diamond", "Mox Opal",
        "Serra's Sanctum",
    ],
    "Combo Pieces": ["Ad Nauseam", "Displacer Kitten", "Thassa's Oracle", "Underworld Breach"],
}
GAME_CHANGERS = frozenset(n for names in CATEGORIES.values() for n in names)
FAST_MANA = frozenset(CATEGORIES["Permanent Fast Mana"])


def _key(name: str) -> str:
    return name.strip().lower()


_GC_KEYS = {_key(n) for n in GAME_CHANGERS}
_FAST_KEYS = {_key(n) for n in FAST_MANA}


def _match(name: str, keys: set[str]) -> bool:
    return _key(name) in keys or _key(name.split(" // ")[0]) in keys


def is_game_changer(name: str) -> bool:
    return _match(name, _GC_KEYS)


def is_fast_mana(name: str) -> bool:
    return _match(name, _FAST_KEYS)


def game_changers(cards) -> list[str]:
    """Game Changers in a list of (name, qty), one entry per copy, sorted."""
    return sorted(n for n, q in cards for _ in range(q) if is_game_changer(n))


def floor(cards, spellbook: dict) -> tuple[int, list[str]]:
    """The lowest bracket whose rules this deck meets, and the reasons it can't
    go lower. `cards` is every card (commanders included) as (name, qty);
    `spellbook` supplies what needs combo and card-text knowledge: two-card
    combos, extra-turn cards and mass land denial (discover.spellbook_check).
    Brackets 1 and 2 have the same rules; the difference is intent, so the
    floor is never 2."""
    gc = game_changers(cards)
    fast = [n for n in gc if is_fast_mana(n)]
    combos = spellbook.get("two_card_combos") or 0
    turns = spellbook.get("extra_turns") or []
    mld = spellbook.get("mass_land_denial") or []
    why: list[tuple[int, str]] = []
    if mld:
        why.append((5, "mass land denial: " + ", ".join(mld)))
    if len(gc) > 6:
        why.append((5, f"{len(gc)} Game Changers (bracket 4 allows 6)"))
    if len(fast) > 3:
        why.append((5, f"{len(fast)} fast-mana Game Changers (bracket 4 allows 3): " + ", ".join(fast)))
    if 3 < len(gc) <= 6:
        why.append((4, f"{len(gc)} Game Changers (bracket 3 allows 3)"))
    if 0 < len(fast) <= 3:
        why.append((4, "fast-mana Game Changer (not allowed in bracket 3): " + ", ".join(fast)))
    if combos:
        examples = "; ".join(spellbook.get("two_card_examples") or [])
        why.append((4, "two-card combo (bracket 3 allows none)" + (f": {examples}" if examples else "")))
    if len(turns) > 1:
        why.append((4, f"{len(turns)} extra-turn cards (brackets 1-3 allow 1): " + ", ".join(turns)))
    if 0 < len(gc) <= 3 and not fast:
        why.append((3, "Game Changer: " + ", ".join(gc)))
    if not why:
        return 1, []
    top = max(b for b, _ in why)
    return top, [w for b, w in why if b == top]
