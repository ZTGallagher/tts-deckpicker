"""runner/check.py, the weekly deck check: list parsing, what counts as new,
upstream changes, the image URLs it samples and the report. Offline."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from .helpers import FIXTURES

import archidekt as ar
import check


def fixture_deck():
    return json.loads((FIXTURES / "archidekt_deck.json").read_text())


def as_list(parsed):
    lines = ["Commander"] + [f"{q} {n}" for n, q in parsed["commanders"]] + ["", "Deck"]
    return "\n".join(lines + [f"{q} {n}" for n, q in parsed["cards"]])


class ParseList(unittest.TestCase):
    def test_sections_and_quantities(self):
        cmds, cards = check.parse_list("Commander\n1 Rhys the Redeemed\n\nDeck\n34 Forest\n1x Prepare // Fight\n")
        self.assertEqual(cmds, [("Rhys the Redeemed", 1)])
        self.assertEqual(cards, [("Forest", 34), ("Prepare // Fight", 1)])

    def test_no_headers_means_main_deck(self):
        self.assertEqual(check.parse_list("1 Sol Ring\n2 Island"), ([], [("Sol Ring", 1), ("Island", 2)]))


class Rules(unittest.TestCase):
    def deck(self, **kw):
        lst = "Commander\n1 A\n\nDeck\n" + "\n".join(f"1 C{i}" for i in range(99))
        return {"id": "archidekt/1", "commanders": ["A"], "bracket": 2, "list": lst, **kw}

    def test_known_flags_are_not_new(self):
        sb = {"game_changers": ["Rhystic Study"], "banned": [], "tag": "C", "tag_name": "Core", "min_bracket": 2}
        hard, _ = check.rule_findings(self.deck(), sb)
        self.assertEqual(hard, ["1 Game Changer(s) in bracket 2: Rhystic Study"])
        hard, _ = check.rule_findings(self.deck(flags=hard), sb)
        self.assertEqual(hard, [], "a flag the deck already carried isn't reported again")

    def test_new_ban(self):
        sb = {"game_changers": [], "banned": ["Dockside Extortionist"], "tag": "C", "min_bracket": 2}
        hard, _ = check.rule_findings(self.deck(), sb)
        self.assertEqual(hard, ["banned: Dockside Extortionist"])

    def test_clean(self):
        self.assertEqual(check.rule_findings(self.deck(), {"tag": "C", "min_bracket": 2}), ([], []))


class CardTable(unittest.TestCase):
    def test_unknown_names(self):
        decks = [{"id": "a", "list": "1 Sol Ring\n1 Renamed Card"}, {"id": "b", "list": "1 Renamed Card"}]
        out = check.check_card_table(decks, [], {"Sol Ring"})
        self.assertEqual(len(out), 1)
        self.assertIn("'Renamed Card'", out[0]["detail"])
        self.assertIn("2 deck(s)", out[0]["detail"])


class Upstream(unittest.TestCase):
    def setUp(self):
        self.parsed = ar.parse(fixture_deck())
        self.ours = {"id": "archidekt/1", "list": as_list(self.parsed)}

    def test_unchanged(self):
        self.assertIsNone(check.upstream_change(self.ours, fixture_deck()))

    def test_gone(self):
        self.assertIn("gone", check.upstream_change(self.ours, None))

    def test_edited(self):
        theirs = fixture_deck()
        theirs["cards"] = [c for c in theirs["cards"]
                           if not c["card"]["oracleCard"]["name"].startswith("Kessig Prowler")]
        self.assertIn("+0 / -1", check.upstream_change(self.ours, theirs))

    def test_fetch_errors(self):
        from urllib.error import HTTPError
        decks = [dict(self.ours, id="archidekt/1", source_type="archidekt"),
                 dict(self.ours, id="archidekt/2", source_type="archidekt"),
                 {"id": "edhrec-avg/x/core", "source_type": "edhrec-average"}]

        def fake(url, max_age_days):
            if "/1/" in url:
                raise HTTPError(url, 404, "Not Found", None, None)
            raise HTTPError(url, 500, "Server Error", None, None)
        with mock.patch.object(check, "request_json", fake):
            out = {o["deck"]: o["detail"] for o in check.check_upstream(decks, workers=1)}
        self.assertIn("gone", out["archidekt/1"])
        self.assertIn("fetch failed", out["archidekt/2"], "a server error isn't reported as a deleted deck")
        self.assertNotIn("edhrec-avg/x/core", out, "only Archidekt decks are re-fetched")


class Images(unittest.TestCase):
    def test_urls_match_the_tablet(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "cards.txt"
            p.write_text("# header\nDelver of Secrets\t6904ea2047da95a008739fdde2604d4b\td\t\tInsectile Aberration\n"
                         "*55998d0d54e1472d82f1d1d6fd8c3d26\tFaerie Rogue\t\n")
            urls = check.image_urls(5, seed=1, path=p)
        base = "https://img.klrmngr.com/display/"
        self.assertEqual(urls, [base + "front/6/9/6904ea20-47da-95a0-0873-9fdde2604d4b.webp",
                                base + "back/6/9/6904ea20-47da-95a0-0873-9fdde2604d4b.webp"])


class Report(unittest.TestCase):
    def test_render(self):
        md = check.render({"date": "2026-12-14", "decks": 2, "precons": 1,
                           "ran": {"rules": True, "upstream": False},
                           "problems": [{"kind": "rules", "deck": "archidekt/1", "name": "X", "detail": "banned: Y"}],
                           "notes": []})
        self.assertIn("**1 problem(s)**", md)
        self.assertIn("Skipped this run: upstream.", md)
        self.assertIn("- `archidekt/1` X: banned: Y", md)


if __name__ == "__main__":
    unittest.main()
