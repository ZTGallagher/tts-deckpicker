"""runner/bracket_local.py: the local Commander Spellbook bracket estimate, on a
hand-made card index and combo list (no download)."""
import unittest
from unittest import mock

from .helpers import ROOT  # noqa: F401

import bracket_local as bl


def card(name, gc=False, et=False, mld=False, legal=True, mv=2, land=False):
    return {"name": name, "gc": gc, "et": et, "mld": mld, "legal": legal, "mv": mv, "land": land}


CARDS = [
    card("Sol Ring", mv=1), card("Llanowar Elves", mv=1), card("Grizzly Bears", mv=2), card("Big Thing", mv=8),
    card("Forest", mv=0, land=True), card("Commander Guy", mv=4),
    card("Rhystic Study", gc=True, mv=3), card("Cyclonic Rift", gc=True, mv=2), card("Smothering Tithe", gc=True, mv=4),
    card("Demonic Tutor", gc=True, mv=2), card("Mana Crypt", legal=False, mv=0),
    card("Time Warp", et=True, mv=5), card("Temporal Manipulation", et=True, mv=5),
    card("Armageddon", mld=True, mv=4),
    card("Combo A", mv=2), card("Combo B", mv=2), card("Combo C", mv=3),
    card("Slow A", mv=3), card("Slow B", mv=3), card("Lock A", mv=2), card("Lock B", mv=2),
    card("Fire // Ice", mv=2), card("Delver of Secrets // Insectile Aberration", mv=1),
    card("Cmd Piece", mv=3), card("Other Piece", mv=2),
    card("Mik", mv=4), card("Zealot", mv=2), card("Belcher", mv=6),
]
INDEX = {c["name"].lower(): c for c in CARDS}
INDEX["fire"] = INDEX["fire // ice"]
INDEX["delver of secrets"] = INDEX["delver of secrets // insectile aberration"]


def variant(id_, cards, features=(("Infinite mana", "S"),), mv=4, templates=(), notable=False):
    return {"id": id_, "cards": [[n, 1, ["B"], must] for n, must in cards], "templates": list(templates),
            "features": [list(f) for f in features], "mv": mv, "notable": notable}


VARIANTS = [
    variant("fast-two", [("Combo A", False), ("Combo B", False)], mv=4),
    variant("slow-two", [("Slow A", False), ("Slow B", False)], mv=6),
    variant("three", [("Combo A", False), ("Combo B", False), ("Combo C", False)], mv=2),
    variant("lock", [("Lock A", False), ("Lock B", False)], features=(("Lock opponents out", "S"),), mv=8),
    variant("with-cmd", [("Cmd Piece", True), ("Other Piece", False)], mv=5),
    variant("templ", [("Grizzly Bears", False)], templates=[[1, ["B"], False]], mv=0),
    variant("split", [("Fire", False), ("Delver of Secrets", False)], features=(("Win the game", "C"),), mv=10),
    variant("cmd-three", [("Mik", True), ("Zealot", False), ("Belcher", False)], mv=6),
]

FILL = [("Forest", 35), ("Grizzly Bears", 1)]


class Estimate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with mock.patch.object(bl, "load_cards", return_value=INDEX), \
                mock.patch.object(bl, "load_variants", return_value=VARIANTS):
            cls.est = bl.Estimator()

    def run_est(self, main, commanders=(("Commander Guy", 1),)):
        return self.est.estimate(list(commanders), FILL + list(main))

    def test_plain_deck_is_exhibition(self):
        r = self.run_est([("Sol Ring", 1), ("Llanowar Elves", 1)])
        self.assertEqual(r["tag"], "E")
        self.assertEqual((r["combos"], r["two_card_combos"], r["game_changers"]), (0, 0, []))

    def test_avg_mv_ignores_lands_and_unknown_cards(self):
        r = self.run_est([("Big Thing", 1), ("Not A Real Card", 1)])
        self.assertEqual(r["unknown_cards"], ["Not A Real Card"])
        self.assertEqual(r["avg_mv"], round((4 + 2 + 8) / 3, 2))  # commander, bears, big thing

    def test_game_changers(self):
        one = self.run_est([("Rhystic Study", 1)])
        self.assertEqual((one["tag"], one["game_changers"]), ("P", ["Rhystic Study"]))
        three = self.run_est([("Rhystic Study", 1), ("Cyclonic Rift", 1), ("Smothering Tithe", 1)])
        self.assertEqual(three["tag"], "P")
        four = self.run_est([("Rhystic Study", 1), ("Cyclonic Rift", 1), ("Smothering Tithe", 1),
                             ("Demonic Tutor", 1)])
        self.assertEqual(four["tag"], "R")

    def test_banned_card_wins_over_everything(self):
        r = self.run_est([("Mana Crypt", 1), ("Rhystic Study", 1), ("Armageddon", 1)])
        self.assertEqual((r["tag"], r["banned"]), ("B", ["Mana Crypt"]))

    def test_extra_turns(self):
        self.assertEqual(self.run_est([("Time Warp", 1)])["tag"], "C")
        two = self.run_est([("Time Warp", 1), ("Temporal Manipulation", 1)])
        self.assertEqual((two["tag"], two["extra_turns"]), ("R", ["Temporal Manipulation", "Time Warp"]))

    def test_mass_land_denial(self):
        r = self.run_est([("Armageddon", 1)])
        self.assertEqual((r["tag"], r["mass_land_denial"]), ("R", ["Armageddon"]))

    def test_fast_two_card_combo_is_ruthless(self):
        r = self.run_est([("Combo A", 1), ("Combo B", 1)])
        self.assertEqual(r["tag"], "R")
        self.assertEqual(r["two_card_combos"], 1)
        self.assertEqual(r["two_card_examples"], ["Combo A + Combo B"])
        self.assertEqual(r["fastest_combo"], 4)

    def test_slower_two_card_combo_is_powerful(self):
        r = self.run_est([("Slow A", 1), ("Slow B", 1)])
        self.assertEqual((r["tag"], r["two_card_combos"], r["fastest_combo"]), ("P", 1, 3))

    def test_three_card_combo_is_not_two_card(self):
        r = self.run_est([("Combo A", 1), ("Combo C", 1), ("Combo B", 1)])
        # The two-card subset still fires; the three-card one counts as a combo but not two-card.
        self.assertEqual((r["combos"], r["two_card_combos"]), (2, 1))

    def test_missing_piece_means_no_combo(self):
        self.assertEqual(self.run_est([("Combo A", 1)])["combos"], 0)

    def test_lock_feature_is_spicy(self):
        self.assertEqual(self.run_est([("Lock A", 1), ("Lock B", 1)])["tag"], "S")

    def test_must_be_commander_piece(self):
        in_zone = self.est.estimate([("Cmd Piece", 1)], FILL + [("Other Piece", 1)])
        self.assertEqual(in_zone["combos"], 1)
        self.assertEqual(in_zone["tag"], "P")
        in_deck = self.run_est([("Cmd Piece", 1), ("Other Piece", 1)])
        self.assertEqual(in_deck["combos"], 0, "a must-be-commander piece in the 99 doesn't enable the combo")

    def test_two_card_counts_the_commander(self):
        """The official rule counts every card, commander included: commander +
        one card is a two-card combo, commander + two cards is not (Spellbook's
        own 'two-card' leaves the commander out)."""
        r = self.est.estimate([("Cmd Piece", 1)], FILL + [("Other Piece", 1)])
        self.assertEqual((r["two_card_combos"], r["two_card_examples"]), (1, ["Cmd Piece + Other Piece"]))
        r = self.est.estimate([("Mik", 1)], FILL + [("Zealot", 1), ("Belcher", 1)])
        self.assertEqual((r["combos"], r["two_card_combos"]), (1, 0))

    def test_template_combos_are_skipped(self):
        self.assertNotIn("templ", [self.est.variants[i]["id"] for ids in self.est.by_card.values() for i in ids])

    def test_case_and_double_faced_names(self):
        r = self.est.estimate([("commander guy", 1)],
                              FILL + [("RHYSTIC STUDY", 1), ("Fire // Ice", 1),
                                      ("Delver of Secrets // Insectile Aberration", 1)])
        self.assertEqual(r["unknown_cards"], [])
        self.assertEqual(r["game_changers"], ["RHYSTIC STUDY"])
        # Split-card front face and DFC front face both match the combo pieces.
        self.assertEqual(r["two_card_combos"], 0)   # status C: borderline, not "relevant"
        self.assertEqual(r["tag"], "P")             # from the game changer

    def test_result_shape_matches_what_discover_reads(self):
        r = self.run_est([])
        for k in ("source", "tag", "tag_name", "game_changers", "banned", "mass_land_denial", "extra_turns",
                  "combos", "two_card_combos", "two_card_examples", "fastest_combo", "unknown_cards", "avg_mv"):
            self.assertIn(k, r)
        self.assertEqual(r["tag_name"], bl.NAMES[r["tag"]])


class Classify(unittest.TestCase):
    def setUp(self):
        self.est = bl.Estimator.__new__(bl.Estimator)

    def test_speed_from_mana_value(self):
        for mv, speed in ((0, 5), (4, 4), (6, 3), (8, 2), (9, 1)):
            self.assertEqual(self.est._classify(variant("v", [("A", False)], mv=mv), set())["speed"], speed)

    def test_library_pieces_and_commanders_do_not_count(self):
        v = variant("v", [("A", False), ("B", False), ("C", False)])
        v["cards"][2][2] = ["L"]
        self.assertTrue(self.est._classify(v, set())["definitely_two"])
        v = variant("v", [("A", False), ("B", False), ("Cmd", False)])
        self.assertTrue(self.est._classify(v, {"cmd"})["definitely_two"])
        self.assertFalse(self.est._classify(v, set())["definitely_two"])

    def test_feature_regexes(self):
        def flags(feature):
            return self.est._classify(variant("v", [("A", False)], features=((feature, "S"),)), set())
        self.assertTrue(flags("Infinite extra turns")["extra_turn"])
        self.assertFalse(flags("Infinite extra turns for target opponent")["extra_turn"])
        self.assertTrue(flags("Mass land destruction")["mld"])
        self.assertTrue(flags("Opponents skip all their future turns")["skip_turns"])
        self.assertTrue(flags("You control your opponents")["control_all"])


if __name__ == "__main__":
    unittest.main()
