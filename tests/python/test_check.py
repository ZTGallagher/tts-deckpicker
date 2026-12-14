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
        self.assertEqual(hard, ["bracket 2 breaks the 2026-12-14 rules: Game Changer: Rhystic Study"])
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

    def test_relabelled(self):
        ours = dict(self.ours, bracket=3, bracket_declared=2)   # the rules moved it up
        self.assertIsNone(check.upstream_change(ours, fixture_deck()))   # fixture: still 2
        theirs = dict(fixture_deck(), edhBracket=4)
        out = check.upstream_change(ours, theirs)
        self.assertIn("relabelled it bracket 2 -> 4 (ours: 3)", out)
        self.assertIn("above ours", out)
        theirs["edhBracket"] = 3
        self.assertNotIn("above ours", check.upstream_change(ours, theirs))

    def test_fetch_errors(self):
        decks = [dict(self.ours, id="archidekt/1", source_type="archidekt"),
                 dict(self.ours, id="archidekt/2", source_type="archidekt"),
                 {"id": "edhrec-avg/x/core", "source_type": "edhrec-average"}]

        def fake(url, max_age_days, retries):
            # net.request_json's own HTTPError, as the real call raises
            raise check.HTTPError(404 if "/1/" in url else 429, url)
        with mock.patch.object(check, "request_json", fake):
            out = check.check_upstream(decks)
        by_deck = {o["deck"]: o["detail"] for o in out}
        self.assertIn("gone", by_deck["archidekt/1"], "a 404 is a deleted deck")
        self.assertNotIn("archidekt/2", by_deck, "a rate limit isn't a note of its own...")
        self.assertIn("1 of 2 decks couldn't be fetched (HTTP 429)", by_deck["archidekt"], "...it's in the summary")
        self.assertNotIn("edhrec-avg/x/core", by_deck, "only Archidekt decks are re-fetched")

    def test_gives_up_when_refused(self):
        decks = [{"id": f"archidekt/{i}", "source_type": "archidekt"} for i in range(30)]
        calls = []

        def fake(url, max_age_days, retries):
            calls.append(url)
            raise check.HTTPError(429, url)
        with mock.patch.object(check, "request_json", fake):
            out = check.check_upstream(decks)
        self.assertEqual(len(calls), check.UPSTREAM_GIVE_UP)
        self.assertEqual(len(out), 1)
        self.assertIn(f"{30 - check.UPSTREAM_GIVE_UP} not tried", out[0]["detail"])

    def test_pace_restored(self):
        import net
        before = dict(net.HOST_INTERVAL)
        with mock.patch.object(check, "request_json", lambda url, max_age_days, retries: None):
            check.check_upstream([{"id": "archidekt/1", "source_type": "archidekt", "list": ""}])
        self.assertEqual(net.HOST_INTERVAL, before)

    def test_groups_split_the_decks(self):
        decks = [{"id": f"archidekt/{i}", "source_type": "archidekt"} for i in range(400)]
        seen = []
        with mock.patch.object(check, "request_json",
                               lambda url, max_age_days, retries: seen.append(url) or None):
            for g in range(4):
                check.check_upstream(decks, groups=4, group=g)
        self.assertEqual(len(seen), 400, "four weeks re-fetch every deck exactly once")
        self.assertEqual(len(set(seen)), 400)
        sizes = [sum(check.upstream_group(d["id"], 4) == g for d in decks) for g in range(4)]
        self.assertTrue(all(70 < n < 130 for n in sizes), sizes)


class Scryfall(unittest.TestCase):
    def cards(self):
        return {"sol ring": {"name": "Sol Ring", "gc": False, "et": False, "mld": False, "legal": True},
                "rhystic study": {"name": "Rhystic Study", "gc": False, "et": False, "mld": False, "legal": True},
                "dockside extortionist": {"name": "Dockside Extortionist", "gc": True, "et": False,
                                          "mld": False, "legal": True},
                "bind": {"name": "Bind", "gc": False, "et": False, "mld": False, "legal": True},
                "time warp": {"name": "Time Warp", "gc": False, "et": True, "mld": False, "legal": True}}

    def oracle(self):
        def c(name, commander="legal", gc=False, **kw):
            return {"name": name, "legalities": {"commander": commander}, "game_changer": gc,
                    "layout": "normal", "set_type": "expansion", "cmc": 2.0, "type_line": "Instant", **kw}
        return [c("Sol Ring"), c("Rhystic Study", gc=True), c("Dockside Extortionist", "banned"),
                c("Bind"), c("Bind // Liberate", "not_legal", layout="split", set_type="funny"),
                c("Time Warp"), c("Brand New Card", "not_legal"),
                c("Bind the Monster // Bind the Monster", "not_legal", layout="art_series")]

    def test_overlay(self):
        cards = self.cards()
        changed = check.apply_scryfall(cards, self.oracle())
        self.assertTrue(cards["rhystic study"]["gc"], "a new Game Changer")
        self.assertFalse(cards["dockside extortionist"]["legal"], "a new ban")
        self.assertFalse(cards["dockside extortionist"]["gc"])
        self.assertTrue(cards["bind"]["legal"], "a joke card's face name doesn't shadow a real card")
        self.assertTrue(cards["time warp"]["et"], "Spellbook-only flags are kept")
        self.assertTrue(cards["brand new card"]["legal"], "not_legal (e.g. unreleased) isn't a ban")
        self.assertIn("liberate", cards, "split faces are findable")
        self.assertNotIn("bind the monster", cards, "art cards are skipped")
        self.assertEqual(changed, 2 + 3)  # two flips; Brand New Card, Bind // Liberate, Liberate added

    def test_reads_jsonl_and_json_array(self):
        rows = self.oracle()[:2]
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d, "a.jsonl"), Path(d, "b.json")
            a.write_text("\n".join(json.dumps(r) for r in rows))
            b.write_text("[\n" + ",\n".join(json.dumps(r) for r in rows) + "\n]")
            self.assertEqual(list(check.oracle_cards(a)), rows)
            self.assertEqual(list(check.oracle_cards(b)), rows)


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



class Main(unittest.TestCase):
    def test_archidekt_runs_alongside_the_rest(self):
        """The Archidekt re-check overlaps the other checks instead of
        following them, and its notes still reach the report."""
        import threading
        upstream_running = threading.Event()
        finished = threading.Event()
        seen = {}

        def upstream(decks, groups, group):
            upstream_running.set()
            finished.wait(2)
            return [{"kind": "upstream", "deck": "archidekt/1", "name": "x", "detail": "edited"}]

        def rules(decks, precons, oracle):
            # Run one after the other, this would time out and see False.
            seen["overlap"] = upstream_running.wait(2)
            finished.set()
            return [], [{"kind": "review", "deck": "a", "name": "a", "detail": "r"}]

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(check, "REPORTS", Path(tmp)), \
                mock.patch.object(check, "check_upstream", upstream), \
                mock.patch.object(check, "check_rules", rules), \
                mock.patch.object(check, "known_card_names", lambda: set()), \
                mock.patch.object(check, "check_card_table", lambda *a: []), \
                mock.patch("sys.argv", ["check.py", "--no-services", "--no-scryfall", "--limit", "3"]):
            self.assertEqual(check.main(), 0)
            report = json.loads((Path(tmp) / "deck-check.json").read_text())
        self.assertTrue(seen["overlap"])
        self.assertEqual([n["kind"] for n in report["notes"]], ["review", "upstream"])


    def test_apply_relabels_writes_decks_and_reports(self):
        import relabel
        decks = [{"id": "archidekt/1", "name": "A", "colors": "G", "bracket": 3, "list": "1 X"}]
        note = {"kind": "upstream", "deck": "archidekt/1", "name": "A", "detail": "relabelled", "relabel": 2}
        applied = [{"deck": "archidekt/1", "to": 2, "name": "A", "from": 3, "bracket_from": 3, "bracket_to": 2}]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "decks.json"
            path.write_text(json.dumps(decks))
            with mock.patch.object(check, "REPORTS", Path(tmp)), mock.patch.object(check, "DECKS", path), \
                    mock.patch.object(check, "PRECONS", Path(tmp) / "none.json"), \
                    mock.patch.object(check, "check_upstream", lambda *a: [note]), \
                    mock.patch.object(check, "check_rules", lambda *a: ([], [])), \
                    mock.patch.object(check, "known_card_names", lambda: set()), \
                    mock.patch.object(check, "check_card_table", lambda *a: []), \
                    mock.patch.object(relabel, "apply_relabels",
                                      lambda d, found: ([dict(d[0], bracket=2)], applied, [])), \
                    mock.patch("sys.argv", ["check.py", "--no-services", "--no-scryfall", "--apply-relabels"]):
                check.main()
            self.assertEqual(json.loads(path.read_text())[0]["bracket"], 2)
            report = json.loads((Path(tmp) / "deck-check.json").read_text())
            self.assertEqual(report["relabels"]["found"], [{"deck": "archidekt/1", "to": 2}])
            self.assertIn("author's label 3 -> 2: bracket 3 -> 2", (Path(tmp) / "deck-check.md").read_text())


if __name__ == "__main__":
    unittest.main()
