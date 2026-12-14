"""runner/archidekt.py: deck parsing, title cleaning, tiers and floors."""
import json
import unittest
from datetime import datetime, timezone

from .helpers import FIXTURES

import archidekt as ar

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def load_deck():
    return json.loads((FIXTURES / "archidekt_deck.json").read_text(encoding="utf-8"))


def entry(name, qty=1, cats=("Main",), ci=("Green",), types=("Creature",), supers=(), legal="legal",
          layout="normal", text="", deleted=None):
    return {"quantity": qty, "categories": list(cats), "deletedAt": deleted,
            "card": {"oracleCard": {"name": name, "colorIdentity": list(ci), "types": list(types),
                                    "superTypes": list(supers), "legalities": {"commander": legal},
                                    "layout": layout, "text": text}}}


class Parse(unittest.TestCase):
    def test_fixture_deck(self):
        p = ar.parse(load_deck())
        self.assertEqual(p["commanders"], [("Rhys the Redeemed", 1)])
        self.assertEqual(p["identity"], "WG")
        self.assertEqual(p["problems"], [])
        self.assertEqual(p["owner_tags"], ["Elves", "Ramp"])
        cards = dict(p["cards"])
        self.assertEqual(cards["Forest"], 34)
        self.assertEqual(cards["Slime Against Humanity"], 3, "'any number' cards are not duplicates")
        # Out of the deck: Maybeboard, Sideboard (even if marked included), a custom
        # category with includedInDeck=false, a card whose FIRST category is Maybeboard,
        # and a deleted entry.
        for gone in ("Maybe Card", "Side Card", "Excluded Card", "First Maybe Card", "Deleted Card"):
            self.assertNotIn(gone, cards)
        # Transform/MDFC cards use the front face; split cards keep the full name.
        self.assertIn("Kessig Prowler", cards)
        self.assertIn("Prepare // Fight", cards)
        self.assertEqual(p["cards"], sorted(p["cards"]))

    def test_no_commander(self):
        deck = load_deck()
        for c in deck["categories"]:
            c["isPremier"] = False
        self.assertIsNone(ar.parse(deck))

    def with_cards(self, *extra):
        deck = load_deck()
        deck["cards"] += [e for e in extra]
        return ar.parse(deck)["problems"]

    def test_off_identity(self):
        probs = self.with_cards(entry("Counterspell", ci=("Blue",)))
        self.assertTrue(any("outside color identity: Counterspell" in p for p in probs))

    def test_not_singleton_but_basics_ok(self):
        probs = self.with_cards(entry("Sol Ring", qty=2, ci=()))
        self.assertTrue(any(p.startswith("not singleton: Sol Ring") for p in probs))
        self.assertEqual(self.with_cards(entry("Wastes", 2, ci=(), types=("Land",), supers=("Basic",))), [])

    def test_illegal_card(self):
        probs = self.with_cards(entry("Mana Crypt", ci=(), legal="banned"))
        self.assertTrue(any("not legal in Commander: Mana Crypt" in p for p in probs))

    def test_land_count_bounds(self):
        deck = load_deck()
        for e in deck["cards"]:
            if e["card"]["oracleCard"]["name"] == "Forest":
                e["quantity"] = 10
        self.assertTrue(any("lands" in p for p in ar.parse(deck)["problems"]))
        deck["cards"].append(entry("Bala Ged Recovery", 1, types=("Sorcery", "Land"), layout="modal_dfc"))
        lands = [p for p in ar.parse(deck)["problems"] if "lands" in p]
        self.assertEqual(lands, ["10 lands (joke or unfinished deck?)"], "MDFC lands don't count as lands")

    def test_partner_identity_and_commander_setup(self):
        deck = load_deck()
        deck["cards"].append(entry("Tymna the Weaver", cats=("Commander",), ci=("White", "Black")))
        p = ar.parse(deck)
        self.assertEqual(p["identity"], "WBG")  # Rhys (WG) + Tymna (WB)
        deck["cards"].append(entry("Thrasios, Triton Hero", cats=("Commander",), ci=("Green", "Blue")))
        self.assertTrue(any(x.startswith("commander setup") for x in ar.parse(deck)["problems"]))


class Titles(unittest.TestCase):
    def check(self, title, reason, cmd=("Marwyn, the Nurturer",)):
        shown, why = ar.clean_title(title, list(cmd), "Core")
        self.assertEqual(why, reason, title)
        if reason:
            self.assertEqual(shown, f"{' + '.join(cmd)} (Core)")
        return shown

    def test_replaced(self):
        for title, reason in (("", "empty"), ("   ", "empty"), ("Fuck this deck", "crude"),
                              ("Copy of Elfball", "copy"), ("Elfball (copy)", "copy"), ("Elfball - Copy 2", "copy"),
                              ("red", "junk"), ("Mono-Green", "junk"), ("Golgari Deck", "junk"),
                              ("test 3", "junk"), ("12345", "junk"), ("🐉🐉", "junk"), ("Untitled Deck #2", "junk")):
            self.check(title, reason)

    def test_kept(self):
        for title in ("Elfball", "Cocktail Hour", "Dickens' Tale of Two Elves", "Good Stuff Elves", "Green Machine"):
            self.assertEqual(self.check(title, None), title)

    def test_whitespace_and_length(self):
        self.assertEqual(self.check("  Elf   ball  ", None), "Elf ball")
        long = self.check("A" * 30 + " " + "B" * 40, None)
        self.assertTrue(long.endswith("…"))
        self.assertLessEqual(len(long), 60)

    def test_partners_in_fallback(self):
        self.check("deck", "junk", cmd=("Tymna the Weaver", "Thrasios, Triton Hero"))


class Tiers(unittest.TestCase):
    def results(self, views):
        return [{"viewCount": v} for v in views]

    def test_views_at_share_respects_min_rank(self):
        rs = self.results(range(1000, 0, -10))   # 100 results
        self.assertEqual(ar.views_at_share(rs, 100, 0.10, 0), rs[10]["viewCount"])
        self.assertEqual(ar.views_at_share(rs, 100, 0.10, 25), rs[24]["viewCount"])
        self.assertEqual(ar.views_at_share(rs, 10_000, 0.5, 0), rs[-1]["viewCount"], "clamped to the last result")
        self.assertIsNone(ar.views_at_share([], 0, 0.1))

    def test_cell_floors_are_clamped(self):
        huge = ar.cell_floors(self.results([10**6] * 100), 1000)
        self.assertEqual(huge, {"recent": ar.FLOOR["recent"][3], "old": ar.FLOOR["old"][3]})
        tiny = ar.cell_floors(self.results([1] * 5), 5)
        self.assertEqual(tiny, {"recent": ar.FLOOR["recent"][2], "old": ar.FLOOR["old"][2]})
        empty = ar.cell_floors([], 0)
        self.assertEqual(empty, {"recent": ar.FLOOR["recent"][3], "old": ar.FLOOR["old"][3]})

    def test_tier_of(self):
        floors = {"recent": 300, "old": 2000}
        self.assertEqual(ar.tier_of(300, 10, floors), 1)
        self.assertEqual(ar.tier_of(300, 200, floors), 2)
        self.assertEqual(ar.tier_of(2000, 500, floors), 3)
        self.assertEqual(ar.tier_of(60, 10, floors), 4)
        self.assertEqual(ar.tier_of(60, 700, floors), 4)
        self.assertIsNone(ar.tier_of(59, 10, floors))
        self.assertIsNone(ar.tier_of(10**6, 800, floors), "older than 24 months is never used")

    def test_age_days(self):
        self.assertEqual(ar.age_days("2026-11-01T12:00:00Z", NOW), 29)
        self.assertEqual(ar.age_days("2026-11-01T12:00:00.123456+00:00", NOW), 29)
        self.assertEqual(ar.age_days(None, NOW), 99999)
        self.assertEqual(ar.age_days("garbage", NOW), 99999)


class Prefilter(unittest.TestCase):
    def r(self, **kw):
        base = {"deckFormat": 3, "size": 100, "viewCount": 500, "updatedAt": "2026-06-01T00:00:00Z",
                "colors": {"U": 1, "G": 2}}
        base.update(kw)
        return base

    def test_reasons(self):
        self.assertIsNone(ar.prefilter(self.r(), "UG"))
        self.assertEqual(ar.prefilter(self.r(private=True), "UG"), "private")
        self.assertEqual(ar.prefilter(self.r(deckFormat=1), "UG"), "not commander")
        self.assertEqual(ar.prefilter(self.r(size=60), "UG"), "incomplete")
        self.assertEqual(ar.prefilter(self.r(viewCount=5), "UG", 10), "few views")
        self.assertEqual(ar.prefilter(self.r(updatedAt="2024-12-31T00:00:00Z"), "UG"), "stale")
        self.assertEqual(ar.prefilter(self.r(), "G"), "other colors")
        self.assertIsNone(ar.prefilter(self.r(colors={}), ""))

    def test_deck_colors_in_wubrg_order(self):
        self.assertEqual(ar.deck_colors({"colors": {"G": 3, "W": 1, "B": 0, "U": 2}}), "WUG")


class ArchidektFlags(unittest.TestCase):
    def test_flags(self):
        def flags(b, **sb):
            return ar.archidekt_flags({"bracket": b, "spellbook": sb})
        self.assertEqual(flags(2, min_bracket=3, tag_name="Powerful"), [])
        self.assertTrue(flags(1, min_bracket=3, tag_name="Powerful"))
        # Two-card combos are the bracket rules' job (they move the deck up).
        self.assertEqual(flags(2, two_card_combos=1, two_card_examples=["A + B"]), [])
        self.assertTrue(flags(4, tag="C", tag_name="Core"))
        self.assertEqual(flags(4, tag="P", tag_name="Powerful"), [])
        # "Too weak for its label" goes by the owner's label, not where the rules moved it.
        moved = {"bracket": 4, "bracket_declared": 2, "spellbook": {"tag": "E", "tag_name": "Exhibition"}}
        self.assertEqual(ar.archidekt_flags(moved), [])

    def test_tag_slug(self):
        self.assertEqual(ar.tag_slug("  +1/+1 Counters! "), "1-1-counters")
        self.assertEqual(ar.tag_slug("Group Hug"), "group-hug")


if __name__ == "__main__":
    unittest.main()
