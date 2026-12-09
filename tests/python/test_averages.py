"""runner/averages.py: slugs, list cleanup, per-commander lists, index format
and slug fallbacks (EDHREC replaced by in-memory pages)."""
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from .helpers import ROOT  # noqa: F401

import averages as av
import discover as dv
from net import HTTPError


def page(commanders=(("Rhys the Redeemed", 1),), size=100, counts=None, tags=None):
    n_cmd = sum(q for _, q in commanders)
    body = {"deck": {"commander_v2": [list(c) for c in commanders],
                     "cards": {"lands": [["Forest", 30], ["Plains", 10]],
                               "creatures": [["Llanowar Elves", size - n_cmd - 40]]}}}
    if counts is not None:
        body["bracket_counts"] = {str(k): v for k, v in counts.items()}
    if tags is not None:
        body["tag_counts"] = tags
    return body


def fake_edhrec(pages):
    def edhrec(path):
        if path not in pages:
            raise HTTPError(404, path)
        return pages[path]
    return edhrec


class Slugs(unittest.TestCase):
    def test_cmd_key_is_sorted(self):
        self.assertEqual(av.cmd_key(["Tymna the Weaver", "Kraum, Ludevic's Opus"]),
                         "Kraum, Ludevic's Opus + Tymna the Weaver")

    def test_slugify(self):
        cases = {
            "Atraxa, Praetors' Voice": "atraxa-praetors-voice",
            "Clavileño, First of the Blessed": "clavileno-first-of-the-blessed",
            "Lim-Dûl the Necromancer": "lim-dul-the-necromancer",
            "  Kenrith,   the Returned King ": "kenrith-the-returned-king",
            "Tymna the Weaver Kraum, Ludevic's Opus": "tymna-the-weaver-kraum-ludevics-opus",
        }
        for name, slug in cases.items():
            self.assertEqual(av.slugify(name), slug, name)


class DeckList(unittest.TestCase):
    def test_full_list(self):
        text = av.deck_list(page(), "WG")
        self.assertTrue(text.startswith("Commander\n1 Rhys the Redeemed\n\nDeck\n"))
        self.assertEqual(sum(int(l.split(" ", 1)[0]) for l in text.splitlines() if l[:1].isdigit()), 100)

    def test_short_list_is_padded_with_basics(self):
        text = av.deck_list(page(size=98), "WG")
        self.assertIn("32 Forest", text)
        self.assertEqual(sum(int(l.split(" ", 1)[0]) for l in text.splitlines() if l[:1].isdigit()), 100)

    def test_bad_sizes_and_empty_pages_are_skipped(self):
        self.assertIsNone(av.deck_list(page(size=96), "WG"))
        self.assertIsNone(av.deck_list(page(size=101), "WG"))
        self.assertIsNone(av.deck_list({}, "WG"))
        self.assertIsNone(av.deck_list({"deck": {"commander_v2": [], "cards": {}}}, "WG"))


class AveragesFor(unittest.TestCase):
    def run_for(self, pages, min_decks=30, themes=2):
        with mock.patch.object(dv, "edhrec", fake_edhrec(pages)):
            return av.averages_for(["Rhys the Redeemed"], "rhys", "WG", min_decks, themes)

    def test_lists_and_labels(self):
        tags = [{"slug": "elves", "value": "Elves", "count": 400}, {"slug": "tokens", "value": "Tokens", "count": 300},
                {"slug": "ramp", "value": "Ramp", "count": 200}]
        pages = {
            "average-decks/rhys": page(counts={1: 10, 2: 500, 3: 40, 4: 0}, tags=tags),
            "average-decks/rhys/core": page(),
            "average-decks/rhys/upgraded": page(size=90),        # unusable list: skipped
            "average-decks/rhys/elves": page(),
            # tokens page missing (HTTP error): skipped, the next theme takes its place
            "average-decks/rhys/ramp": page(),
        }
        r = self.run_for(pages)
        self.assertEqual(r["slug"], "rhys")
        self.assertEqual(r["commanders"], ["Rhys the Redeemed"])
        self.assertEqual(list(r["lists"]), ["all", "b2", "t:elves", "t:ramp"])
        self.assertEqual(r["lists"]["all"]["decks"], 550)
        self.assertEqual(r["lists"]["b2"]["label"], dv.TAXONOMY["brackets"]["2"]["name"])
        self.assertEqual(r["lists"]["t:elves"], {"label": "Elves", "decks": 400, "list": av.deck_list(page(), "WG")})

    def test_theme_below_min_stops_theme_search(self):
        tags = [{"slug": "elves", "value": "Elves", "count": 10}, {"slug": "ramp", "value": "Ramp", "count": 900}]
        pages = {"average-decks/rhys": page(counts={2: 100}, tags=tags), "average-decks/rhys/ramp": page()}
        r = self.run_for(pages)
        self.assertNotIn("t:ramp", r["lists"], "tags are assumed sorted by count; the first weak one ends the search")

    def test_nothing_usable(self):
        self.assertIsNone(self.run_for({}))
        self.assertIsNone(self.run_for({"average-decks/rhys": page(size=10, counts={2: 5})}))


class Main(unittest.TestCase):
    """main(): pool from decks + precons, slug fallbacks, index format."""

    def test_index_and_fallbacks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            decks = [{"id": "a", "commanders": ["Zed", "Amy"], "colors": "WU"},
                     {"id": "b", "commanders": ["Known Guy"], "colors": "G"},
                     {"id": "c", "commanders": ["Nobody Home"], "colors": "R"},
                     {"id": "d", "commanders": []}]
            precons = {"decks": [{"id": "p", "commanders": ["Amy", "Zed"], "colors": "WU"}]}
            (root / "data" / "decks.json").write_text(json.dumps(decks))
            (root / "data" / "precons.json").write_text(json.dumps(precons))
            out = root / "dist" / "avg"
            tried = []

            def fake_for(names, slug, ident, min_decks, themes):
                tried.append((tuple(names), slug))
                if slug in ("edhrec-known", "amy-zed"):
                    return {"name": " + ".join(names), "commanders": list(names), "slug": slug,
                            "lists": {"all": {"label": "All brackets", "decks": 77, "list": "Commander\n1 X\n"},
                                      "t:x": {"label": "X", "decks": 31, "list": "Commander\n1 X\n"}}}
                return None

            with mock.patch.object(av, "ROOT", root), mock.patch.object(av, "OUT", out), \
                    mock.patch.object(av, "known_slugs", return_value={"Known Guy": "edhrec-known"}), \
                    mock.patch.object(av, "averages_for", side_effect=fake_for), \
                    mock.patch("sys.argv", ["averages.py"]), redirect_stderr(io.StringIO()):
                self.assertEqual(av.main(), 0)

            index = json.loads((out / "index.json").read_text())
            self.assertEqual(index, {
                "Amy + Zed": ["amy-zed", [["all", "All brackets", 77], ["t:x", "X", 31]]],
                "Known Guy": ["edhrec-known", [["all", "All brackets", 77], ["t:x", "X", 31]]],
            })
            for key, (slug, lists) in index.items():
                f = json.loads((out / f"{slug}.json").read_text())
                self.assertEqual(av.cmd_key(f["commanders"]), key)
                self.assertEqual([k for k, _, _ in lists], list(f["lists"]))
            # Known EDHREC slug first; otherwise slugify(names), then reversed partner order.
            self.assertEqual([s for n, s in tried if n == ("Known Guy",)], ["edhrec-known"])
            self.assertEqual([s for n, s in tried if n == ("Zed", "Amy")], ["zed-amy", "amy-zed"])
            self.assertEqual([s for n, s in tried if n == ("Nobody Home",)], ["nobody-home"])
            self.assertEqual(len([n for n, _ in tried if set(n) == {"Amy", "Zed"}]), 2, "pool is deduplicated")


if __name__ == "__main__":
    unittest.main()
