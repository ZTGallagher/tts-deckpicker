"""runner/relabel.py and the weekly check's relabel detection: an Archidekt
author's new bracket label is followed when our copy is their exact list,
never below the rules' minimum, never emptying a cell. Offline."""
import unittest
from unittest import mock

from .helpers import ROOT  # noqa: F401

import check
import relabel
from .test_check import as_list, fixture_deck
import archidekt as ar


def deck(id_, bracket, colors="G", declared=None, **kw):
    d = {"id": id_, "name": id_, "colors": colors, "bracket": bracket, "flags": [], **kw}
    if declared is not None:
        d["bracket_declared"] = declared
    return d


def fake_apply(floor=1, flags=()):
    """rebracket.apply stand-in: bracket = max(label, floor)."""
    def apply(d):
        out = {k: v for k, v in d.items()}
        if floor > d["bracket"]:
            out["bracket_declared"], out["bracket"] = d["bracket"], floor
        out["flags"] = list(flags)
        return out
    return apply


def cell(n, colors="G", bracket=3, prefix="x"):
    return [deck(f"{prefix}{i}", bracket, colors) for i in range(n)]


class ApplyRelabels(unittest.TestCase):
    def run_it(self, decks, relabels, **kw):
        with mock.patch.object(relabel.rebracket, "apply", fake_apply(**kw)):
            return relabel.apply_relabels(decks, relabels, minimum=6)

    def test_moves_either_way(self):
        decks = [deck("a", 3), deck("b", 2)] + cell(6, bracket=3) + cell(6, bracket=2, prefix="y")
        new, applied, skipped = self.run_it(decks, [{"deck": "a", "to": 2}, {"deck": "b", "to": 3}])
        self.assertEqual((new[0]["bracket"], new[1]["bracket"]), (2, 3))
        self.assertEqual([e["deck"] for e in applied], ["a", "b"])
        self.assertEqual(skipped, [])
        self.assertEqual(relabel.describe(applied[0]), "author's label 3 -> 2: bracket 3 -> 2")

    def test_never_below_the_rules(self):
        decks = [deck("a", 5, declared=4)] + cell(6, bracket=5)
        new, applied, _ = self.run_it(decks, [{"deck": "a", "to": 3}], floor=5)
        self.assertEqual((new[0]["bracket"], new[0]["bracket_declared"]), (5, 3))
        self.assertEqual(relabel.describe(applied[0]), "author's label 4 -> 3: stays bracket 5 (the rules' minimum)")

    def test_keeps_cells_at_the_minimum(self):
        decks = [deck("a", 3)] + cell(5, bracket=3)   # a's cell has 6 with it
        new, applied, skipped = self.run_it(decks, [{"deck": "a", "to": 2}])
        self.assertEqual((new[0]["bracket"], applied), (3, []))
        self.assertIn("would leave G/3 with 5 decks", skipped[0]["why"])

    def test_skips_a_flagged_result_and_unknown_decks(self):
        decks = [deck("a", 3)] + cell(6, bracket=3)
        _, applied, skipped = self.run_it(decks, [{"deck": "a", "to": 2}, {"deck": "zz", "to": 2}],
                                          flags=["bad"])
        self.assertEqual(applied, [])
        self.assertEqual([s["why"][:16] for s in skipped], ["would be flagged", "not in data/deck"])

    def test_bracket_1_needs_a_joke_backup(self):
        decks = [deck("a", 2), deck("b", 2)] + cell(6, bracket=2)
        htw = {"a": "plain line", "b": {"win": "w", "backup": "joke"}}
        with mock.patch.object(relabel, "HOW_TO_WIN", mock.Mock(exists=lambda: True,
                                                                  read_text=lambda **k: __import__("json").dumps(htw))):
            _, applied, skipped = self.run_it(decks, [{"deck": "a", "to": 1}, {"deck": "b", "to": 1}])
        self.assertEqual([e["deck"] for e in applied], ["b"])
        self.assertIn("joke backup", skipped[0]["why"])

    def test_already_done_is_a_no_op(self):
        decks = [deck("a", 5, declared=4)]
        self.assertEqual(self.run_it(decks, [{"deck": "a", "to": 4}])[1:], ([], []))


class RelabelOf(unittest.TestCase):
    def setUp(self):
        self.ours = {"id": "archidekt/1", "bracket": 3, "bracket_declared": 2,
                     "list": as_list(ar.parse(fixture_deck()))}

    def test_new_label_on_the_same_list(self):
        self.assertEqual(check.relabel_of(self.ours, dict(fixture_deck(), edhBracket=4)), 4)

    def test_same_label_or_edited_list(self):
        self.assertIsNone(check.relabel_of(self.ours, fixture_deck()))   # still 2
        self.assertIsNone(check.relabel_of(self.ours, None))             # deleted
        theirs = dict(fixture_deck(), edhBracket=4)
        theirs["cards"] = theirs["cards"][1:]
        self.assertIsNone(check.relabel_of(self.ours, theirs))


if __name__ == "__main__":
    unittest.main()
