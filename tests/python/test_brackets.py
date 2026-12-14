"""runner/brackets.py: the official list and each bracket's floor; runner/rebracket.py."""
import unittest
from unittest import mock

import brackets as br
import rebracket


def sb(**kw):
    return {"two_card_combos": 0, "two_card_examples": [], "extra_turns": [], "mass_land_denial": [], **kw}


def floor(cards, **kw):
    return br.floor([(n, 1) for n in cards], sb(**kw))[0]


class OfficialList(unittest.TestCase):
    def test_size_and_categories(self):
        self.assertEqual(len(br.GAME_CHANGERS), 59)
        self.assertEqual(sum(len(v) for v in br.CATEGORIES.values()), 59, "each card in one category")
        self.assertEqual(len(br.FAST_MANA), 12)
        self.assertLessEqual(br.FAST_MANA, br.GAME_CHANGERS)

    def test_december_changes(self):
        for added in ("Griselbrand", "Sylvan Primordial", "Entomb", "Demonic Consultation", "Tainted Pact",
                      "Displacer Kitten", "Mana Drain", "Mox Opal", "Mox Amber", "Gemstone Caverns"):
            self.assertTrue(br.is_game_changer(added), added)
        for removed in ("Biorhythm", "Coalition Victory", "Consecrated Sphinx", "Panoptic Mirror", "Sol Ring"):
            self.assertFalse(br.is_game_changer(removed), removed)

    def test_names_match_loosely(self):
        self.assertTrue(br.is_game_changer("mana vault"))
        self.assertTrue(br.is_fast_mana("Mox Diamond"))
        self.assertFalse(br.is_fast_mana("Rhystic Study"))


class Floor(unittest.TestCase):
    def test_each_bracket(self):
        self.assertEqual(floor([]), 1)
        self.assertEqual(floor(["Rhystic Study"]), 3)
        self.assertEqual(floor(["Rhystic Study", "Demonic Tutor", "Necropotence"]), 3)
        self.assertEqual(floor(["Rhystic Study", "Demonic Tutor", "Necropotence", "Force of Will"]), 4)
        self.assertEqual(floor(["Ancient Tomb"]), 4, "fast mana skips bracket 3")
        self.assertEqual(floor(["Ancient Tomb", "Mox Diamond", "Chrome Mox"]), 4)
        self.assertEqual(floor(["Ancient Tomb", "Mox Diamond", "Chrome Mox", "Mana Vault"]), 5)
        self.assertEqual(floor(["Rhystic Study", "Demonic Tutor", "Necropotence", "Force of Will",
                                "Cyclonic Rift", "Mana Drain", "Entomb"]), 5)

    def test_spellbook_findings(self):
        self.assertEqual(floor([], two_card_combos=1), 4)
        self.assertEqual(floor([], extra_turns=["Time Warp"]), 1, "one extra turn is fine")
        self.assertEqual(floor([], extra_turns=["Time Warp", "Temporal Manipulation"]), 4)
        self.assertEqual(floor([], mass_land_denial=["Armageddon"]), 5)

    def test_reasons_are_the_deciding_ones(self):
        least, why = br.floor([("Ancient Tomb", 1)], sb(two_card_combos=1, two_card_examples=["A + B"]))
        self.assertEqual(least, 4)
        self.assertEqual(len(why), 2)
        self.assertTrue(any("Ancient Tomb" in w for w in why))


class Rebracket(unittest.TestCase):
    def deck(self, bracket, cards, **kw):
        lst = "Commander\n1 A\n\nDeck\n" + "\n".join(f"1 {n}" for n in cards)
        return {"id": "archidekt/1", "bracket": bracket, "list": lst, **kw}

    def run_one(self, deck, **sbkw):
        with mock.patch.object(rebracket.dv, "spellbook_check", lambda cmds, cards: sb(**sbkw)):
            return rebracket.rebracket(deck)

    def test_moves_up_to_the_floor(self):
        new, why, _ = self.run_one(self.deck(2, ["Mox Opal"]), game_changers=["Mox Opal"])
        self.assertEqual(new, 4)
        self.assertTrue(why)

    def test_never_moves_down(self):
        self.assertEqual(self.run_one(self.deck(5, ["Island"]))[:2], (5, []))
        self.assertEqual(self.run_one(self.deck(4, ["Island"]))[:2], (4, []), "old 4s that fit stay in 4")

    def test_starts_from_the_declared_label(self):
        """Run again after a rules change, a deck is judged from its source's label."""
        new, why, _ = self.run_one(self.deck(4, ["Island"], bracket_declared=2))
        self.assertEqual((new, why), (2, []))
