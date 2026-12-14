"""runner/discover.py: cell selection, bracket flags, tagging helpers."""
import unittest
from datetime import datetime, timezone
from unittest import mock

from .helpers import ROOT  # noqa: F401

import discover as dv


def cand(id_, cmd="A", tier="T1", strategies=("tokens",), views=100, review=(), flags=(),
         source_type="archidekt", rank=10, **kw):
    c = {"id": id_, "commanders": [cmd] if isinstance(cmd, str) else list(cmd), "tier": tier,
         "strategies": list(strategies), "views": views, "review": list(review), "flags": list(flags),
         "source_type": source_type, "commander_rank": rank}
    c.update(kw)
    return c


def filler(id_, cmd, rank=10, **kw):
    return cand(id_, cmd, tier="filler", source_type="edhrec-average", views=None, rank=rank, **kw)


def ids(chosen):
    return [c["id"] for c in chosen]


class SelectCell(unittest.TestCase):
    def test_flagged_decks_are_never_selected(self):
        cands = [cand("bad", "A", flags=["size 99 (not 100)"], views=10**6), cand("ok", "B")]
        self.assertEqual(ids(dv.select_cell(cands, 15, 1, 1)), ["ok"])
        # ...not even by the last-resort pass that fills to the minimum.
        self.assertEqual(ids(dv.select_cell(cands, 15, 6, 6)), ["ok"])

    def test_target_caps_selection(self):
        cands = [cand(f"d{i}", f"C{i}") for i in range(20)]
        self.assertEqual(len(dv.select_cell(cands, 15, 6, 15)), 15)

    def test_one_per_commander_and_t1_before_t2(self):
        cands = [cand("t2-b", "B", tier="T2", views=10**6),
                 cand("t1-a", "A", views=200), cand("t1-a-dup", "A", views=100)]
        self.assertEqual(ids(dv.select_cell(cands, 2, 1, 1)), ["t1-a", "t2-b"])

    def test_second_build_needs_a_different_primary_strategy(self):
        cands = [cand("a1", "A", strategies=["tokens"], views=300),
                 cand("a-same", "A", strategies=["tokens", "ramp"], views=200),
                 cand("a-diff", "A", strategies=["voltron"], views=100)]
        self.assertEqual(ids(dv.select_cell(cands, 15, 1, 1)), ["a1", "a-diff"])

    def test_second_build_never_has_review_notes(self):
        cands = [cand("a1", "A", strategies=["tokens"]),
                 cand("a2", "A", strategies=["voltron"], review=["two-card combo in bracket 2"])]
        self.assertEqual(ids(dv.select_cell(cands, 15, 1, 1)), ["a1"])

    def test_new_commander_from_t2_before_second_t1_build(self):
        cands = [cand("a1", "A", strategies=["tokens"], views=500),
                 cand("a2", "A", strategies=["voltron"], views=400),
                 cand("b-t2", "B", tier="T2", views=1)]
        self.assertEqual(ids(dv.select_cell(cands, 2, 1, 1)), ["a1", "b-t2"])

    def test_within_pass_no_review_then_spread_then_views(self):
        cands = [cand("reviewed", "A", review=["x"], views=10**6),
                 cand("clean-low", "B", views=10),
                 cand("clean-high", "C", views=1000)]
        self.assertEqual(ids(dv.select_cell(cands, 3, 1, 1)), ["clean-high", "clean-low", "reviewed"])
        spread = [cand("tok1", "A", strategies=["tokens"], views=1000),
                  cand("tok2", "B", strategies=["tokens"], views=900),
                  cand("ramp", "C", strategies=["ramp"], views=10)]
        self.assertEqual(ids(dv.select_cell(spread, 2, 1, 1)), ["tok1", "ramp"])

    def test_t4_only_up_to_minimum(self):
        cands = [cand("t1", "A")] + [cand(f"t4-{i}", f"T4cmd{i}", tier="T4", views=100 - i) for i in range(10)]
        chosen = dv.select_cell(cands, 15, 4, 4)
        self.assertEqual(len(chosen), 4)
        self.assertEqual(ids(chosen), ["t1", "t4-0", "t4-1", "t4-2"])

    def test_filler_pads_only_up_to_pad_to(self):
        real = [cand(f"r{i}", f"R{i}") for i in range(3)]
        fill = [filler(f"f{i}", f"F{i}", rank=i) for i in range(10)]
        chosen = dv.select_cell(real + fill, 15, 2, 5)
        self.assertEqual(ids(chosen), ["r0", "r1", "r2", "f0", "f1"])

    def test_no_filler_when_real_decks_reach_pad_to(self):
        real = [cand(f"r{i}", f"R{i}") for i in range(6)]
        fill = [filler(f"f{i}", f"F{i}") for i in range(5)]
        chosen = dv.select_cell(real + fill, 15, 6, 6)
        self.assertEqual([c["source_type"] for c in chosen], ["archidekt"] * 6)

    def test_pad_to_below_minimum_is_raised_to_minimum(self):
        fill = [filler(f"f{i}", f"F{i}", rank=i) for i in range(10)]
        self.assertEqual(len(dv.select_cell(fill, 15, 6, 2)), 6)

    def test_last_resort_allows_three_per_commander_to_reach_minimum(self):
        cands = [cand(f"a{i}", "A", views=100 - i) for i in range(5)] + [cand("b0", "B")]
        chosen = dv.select_cell(cands, 15, 6, 6)
        per_cmd = {}
        for c in chosen:
            per_cmd[c["commanders"][0]] = per_cmd.get(c["commanders"][0], 0) + 1
        self.assertEqual(per_cmd, {"A": 3, "B": 1})
        self.assertTrue(all(c.get("same_commander_relaxed") for c in chosen if c["id"] in ("a1", "a2")))
        self.assertFalse(any(c.get("same_commander_relaxed") for c in chosen if c["id"] in ("a0", "b0")))

    def test_partner_order_does_not_matter_for_commander_identity(self):
        cands = [cand("ab", ("A", "B"), views=200), cand("ba", ("B", "A"), views=100)]
        self.assertEqual(ids(dv.select_cell(cands, 15, 1, 1)), ["ab"])


def sb(**kw):
    base = {"tag": "E", "tag_name": "Exhibition", "game_changers": [], "banned": [], "mass_land_denial": [],
            "extra_turns": [], "two_card_combos": 0, "two_card_examples": [], "min_bracket": 1}
    base.update(kw)
    return base


class ApplyBracketRules(unittest.TestCase):
    def c(self, bracket, **sbkw):
        return {"id": "archidekt/1", "bracket": bracket, "spellbook": sb(**sbkw)}

    def test_moves_up_and_keeps_the_label(self):
        c = dv.apply_bracket_rules(self.c(2, two_card_combos=1, two_card_examples=["A + B"]))
        self.assertEqual((c["bracket"], c["bracket_declared"]), (4, 2))
        self.assertIn("two-card combo", c["bracket_rules"][0])

    def test_never_moves_down(self):
        c = dv.apply_bracket_rules(self.c(4))
        self.assertEqual(c["bracket"], 4)
        self.assertNotIn("bracket_declared", c)

    def test_back_to_the_label_when_the_reason_goes(self):
        c = dv.apply_bracket_rules(dict(self.c(4), bracket_declared=3, bracket_rules=["old"]))
        self.assertEqual((c["bracket"], c.get("bracket_rules")), (3, None))

    def test_new_decks_are_filed_by_the_rules(self):
        c = cand("x", "A", bracket=2, edhrec_top_tags=[], salt=1)
        c["spellbook"] = sb(game_changers=["Rhystic Study"])
        c["size"], c["commanders"] = 100, ["A"]
        dv.check_candidate(c)
        self.assertEqual((c["bracket"], c["bracket_declared"]), (3, 2))
        self.assertEqual(c["flags"], [])


class BracketFlags(unittest.TestCase):
    def c(self, bracket=2, size=100, commanders=("A",), id_="archidekt/1", **sbkw):
        return {"id": id_, "bracket": bracket, "size": size, "commanders": list(commanders), "spellbook": sb(**sbkw)}

    def test_clean_deck(self):
        self.assertEqual(dv.bracket_flags(self.c()), ([], []))

    def test_excluded_decks_are_hard_flagged(self):
        self.assertTrue(dv.EXCLUDED_DECKS)
        for deck_id in dv.EXCLUDED_DECKS:
            hard, _ = dv.bracket_flags(self.c(id_=deck_id))
            self.assertTrue(any("excluded by hand" in f for f in hard), deck_id)
            # Hard even when the Spellbook check errored (which returns early).
            c = self.c(id_=deck_id)
            c["spellbook"] = {"error": "boom"}
            self.assertTrue(dv.bracket_flags(c)[0])

    def test_excluded_deck_is_never_selected(self):
        deck_id = next(iter(dv.EXCLUDED_DECKS))
        c = cand(deck_id, "A", views=10**6)
        c["flags"], c["review"] = dv.bracket_flags(self.c(id_=deck_id))
        self.assertEqual(ids(dv.select_cell([c, cand("other", "B")], 15, 6, 6)), ["other"])

    def test_size(self):
        self.assertIn("size 99 (not 100)", dv.bracket_flags(self.c(size=99))[0])
        self.assertTrue(dv.bracket_flags(self.c(size=101))[0])

    def test_deck_size_exception(self):
        whtz = ("Whtz, the Bibliophile",)
        self.assertEqual(dv.bracket_flags(self.c(size=200, commanders=whtz))[0], [])
        self.assertEqual(dv.bracket_flags(self.c(size=250, commanders=whtz))[0], [])
        self.assertTrue(dv.bracket_flags(self.c(size=100, commanders=whtz))[0])

    def test_game_changers(self):
        gc = ["Rhystic Study", "Demonic Tutor", "Smothering Tithe", "Necropotence", "Force of Will",
              "Cyclonic Rift", "Mana Drain"]
        hard = lambda b, cards, **kw: dv.bracket_flags(self.c(bracket=b, game_changers=cards, **kw))[0]
        self.assertTrue(hard(1, gc[:1]))
        self.assertTrue(hard(2, gc[:1]))
        self.assertEqual(hard(3, gc[:3]), [])
        self.assertTrue(hard(3, gc[:4]))
        self.assertEqual(hard(4, gc[:6]), [])
        self.assertTrue(hard(4, gc[:7]), "bracket 4 allows 6")
        self.assertEqual(hard(5, gc), [])
        self.assertTrue(hard(2, ["not a game changer"]) == [], "only the official list counts")

    def test_fast_mana(self):
        hard = lambda b, cards: dv.bracket_flags(self.c(bracket=b, game_changers=cards))[0]
        self.assertTrue(hard(3, ["Ancient Tomb"]), "no fast-mana Game Changers in bracket 3")
        self.assertEqual(hard(4, ["Ancient Tomb", "Mox Diamond", "Chrome Mox"]), [])
        self.assertTrue(hard(4, ["Ancient Tomb", "Mox Diamond", "Chrome Mox", "Mana Vault"]))

    def test_banned_is_hard_in_every_bracket(self):
        for b in range(1, 6):
            self.assertTrue(dv.bracket_flags(self.c(bracket=b, banned=["Mana Crypt"]))[0])

    def test_combos_turns_and_land_denial(self):
        combo = dict(two_card_combos=1, two_card_examples=["A + B"])
        self.assertTrue(dv.bracket_flags(self.c(bracket=3, **combo))[0], "no two-card combos in bracket 3")
        self.assertEqual(dv.bracket_flags(self.c(bracket=4, tag="R", tag_name="Ruthless", min_bracket=4, **combo)),
                         ([], []))
        self.assertEqual(dv.bracket_flags(self.c(bracket=2, extra_turns=["Time Warp"]))[0], [], "one is fine")
        self.assertTrue(dv.bracket_flags(self.c(bracket=3, extra_turns=["Time Warp", "Temporal Manipulation"]))[0])
        self.assertTrue(dv.bracket_flags(self.c(bracket=4, mass_land_denial=["Armageddon"]))[0])
        self.assertEqual(dv.bracket_flags(self.c(bracket=5, mass_land_denial=["Armageddon"]))[0], [])

    def test_spellbook_tag_disagreement(self):
        _, review = dv.bracket_flags(self.c(bracket=2, tag="R", tag_name="Ruthless", min_bracket=4))
        self.assertTrue(any("suggests bracket 4" in r for r in review))
        _, review = dv.bracket_flags(self.c(bracket=5, tag="E", tag_name="Exhibition", min_bracket=1))
        self.assertTrue(any("weaker" in r for r in review))


class CheckCandidate(unittest.TestCase):
    def base(self, source_type, **sbkw):
        return {"id": "x", "bracket": 4, "size": 100, "commanders": ["A"], "source_type": source_type,
                "strategies": [], "edhrec_top_tags": [], "salt": 1, "spellbook": sb(**sbkw),
                "pre_flags": ["1 card(s) outside color identity: X"]}

    def test_archidekt_gets_stricter_flags_and_pre_flags(self):
        c = dv.check_candidate(self.base("archidekt", tag="E", tag_name="Exhibition", min_bracket=1))
        self.assertIn("1 card(s) outside color identity: X", c["flags"])
        self.assertTrue(any("declared bracket 4" in f for f in c["flags"]))
        self.assertNotIn("pre_flags", c)
        self.assertIsInstance(c["vibes"], list)

    def test_edhrec_average_only_gets_review(self):
        c = dv.check_candidate(self.base("edhrec-average", tag="E", tag_name="Exhibition", min_bracket=1))
        self.assertFalse(any("declared bracket" in f for f in c["flags"]))
        self.assertTrue(c["review"])


class Tagging(unittest.TestCase):
    def test_all_identities(self):
        ids_ = dv.all_identities()
        self.assertEqual(len(ids_), 32)
        self.assertEqual(len(set(ids_)), 32)
        for i in ids_:
            self.assertEqual(i, "".join(c for c in "WUBRG" if c in i), "identities are in WUBRG order")
        self.assertEqual(set(dv.EDHREC_IDENTITY), set(ids_))

    def test_strategies_from_tags(self):
        tax = dv.TAXONOMY["strategies"]
        tok = tax["tokens"]["edhrec_tags"][0]
        ramp = tax["ramp"]["edhrec_tags"][0]
        tribe = dv.TAXONOMY["tribal_types"][0]
        tags = [{"slug": "not-a-tag", "count": 900}, {"slug": tok, "count": 50},
                {"slug": tribe, "count": 20}, {"slug": ramp, "count": 11}]
        picked, top = dv.strategies_from_tags(tags, 100)
        # The first mapped tag is taken even under 12%; later ones need >= 12%.
        self.assertEqual(picked, ["tokens", "tribal"])
        self.assertEqual(top[0], "not-a-tag")
        picked, _ = dv.strategies_from_tags([{"slug": ramp, "count": 1}], 1000)
        self.assertEqual(picked, ["ramp"])

    def test_strategies_capped_at_three(self):
        tax = dv.TAXONOMY["strategies"]
        tags = [{"slug": tax[s]["edhrec_tags"][0], "count": 50 - i}
                for i, s in enumerate(("tokens", "ramp", "aggro", "control")) if tax[s]["edhrec_tags"]]
        picked, _ = dv.strategies_from_tags(tags, 100)
        self.assertEqual(len(picked), 3)

    def test_salt_level(self):
        th = dv.SALT_THRESHOLDS
        self.assertEqual(dv.salt_level(0), 1)
        self.assertEqual(dv.salt_level(th[-1] + 100), len(th))
        for i, t in enumerate(th):
            self.assertEqual(dv.salt_level(t), i + 1)

    def test_pad_with_basics(self):
        cards = [("Sol Ring", 1), ("Island", 10), ("Swamp", 20)]
        out, n = dv.pad_with_basics(cards, "UB", 2)
        self.assertEqual(n, 2)
        self.assertEqual(dict(out), {"Sol Ring": 1, "Island": 10, "Swamp": 22})
        out, _ = dv.pad_with_basics([("Sol Ring", 1)], "", 3)
        self.assertEqual(dict(out), {"Sol Ring": 1, "Wastes": 3})
        out, _ = dv.pad_with_basics([("Sol Ring", 1), ("Plains", 5)], "G", 1)
        self.assertEqual(dict(out), {"Sol Ring": 1, "Plains": 5, "Forest": 1}, "never an off-identity basic")

    def test_deck_text_format(self):
        text = dv.deck_text([("A", 1), ("B", 1)], [("Sol Ring", 1), ("Forest", 30)])
        self.assertEqual(text, "Commander\n1 A\n1 B\n\nDeck\n1 Sol Ring\n30 Forest\n")

    def test_derive_vibes(self):
        def c(**kw):
            base = {"strategies": [], "bracket": 2, "salt": 1, "edhrec_top_tags": [], "commanders": ["A"],
                    "spellbook": {"avg_mv": 3.0}}
            base.update(kw)
            return dv.derive_vibes(base)
        self.assertIn("chill", c())
        self.assertNotIn("chill", c(strategies=["stax"]))
        self.assertNotIn("chill", c(spellbook={"two_card_combos": 1}))
        self.assertIn("spicy", c(bracket=3, salt=4))
        self.assertIn("fast", c(spellbook={"avg_mv": 2.2}))
        self.assertIn("durdly", c(spellbook={"avg_mv": 3.8}))
        self.assertIn("mean", c(strategies=["mill"]))
        self.assertIn("flavorful", c(strategies=["tribal"]))
        self.assertIn("jank", c(commanders=["Whtz, the Bibliophile"]))
        self.assertTrue(set(c(strategies=["tribal", "group_hug", "chaos"], bracket=4, salt=5,
                              spellbook={"avg_mv": 2.0, "two_card_combos": 2}))
                        <= set(dv.TAXONOMY["vibes"]))

    def test_owner_tag_strategies(self):
        # Owner tags map through EDHREC tag slugs, strategy keys, singular/plural and
        # tribal types; unknown tags are dropped; duplicates collapse.
        self.assertEqual(dv.owner_tag_strategies(["Tokens", "Group Hug", "nonsense", "Elves", "Go Wide",
                                                  "Counters", "Sacrifice"]),
                         ["tokens", "group_hug", "tribal", "counters", "aristocrats"])


class ArchidektCandidateSlug(unittest.TestCase):
    """archidekt_candidate() looks up EDHREC tags by slug when the commander pair
    is not in EDHREC's ranked list; that slug must match EDHREC's (ASCII-folded)."""

    def slug_for(self, names):
        seen = []
        parsed = {"commanders": [(n, 1) for n in names], "cards": [("Sol Ring", 1)], "owner_tags": [],
                  "problems": []}
        deck = {"id": 1, "name": "Deck", "updatedAt": "2026-01-01T00:00:00Z"}
        with mock.patch.object(dv, "edhrec_commander_tags", side_effect=lambda s: seen.append(s) or ([], 0)):
            dv.archidekt_candidate("W", 2, {}, deck, parsed, None, {}, False, 1,
                                   datetime(2026, 2, 1, tzinfo=timezone.utc))
        return seen[0]

    def test_partner_slug_sorted_and_apostrophes_dropped(self):
        self.assertEqual(self.slug_for(["Tymna the Weaver", "Kodama's Reach Guy"]),
                         "kodamas-reach-guy-tymna-the-weaver")

    def test_accented_names_are_ascii_folded(self):
        # Was a bug (fixed): the fallback slug kept the non-ASCII letter as
        # a separator ("clavile-o-first-of-the-blessed"), while EDHREC (and averages.slugify)
        # fold it to "clavileno-first-of-the-blessed", so the tag lookup misses.
        self.assertEqual(self.slug_for(["Clavileño, First of the Blessed"]), "clavileno-first-of-the-blessed")


if __name__ == "__main__":
    unittest.main()
