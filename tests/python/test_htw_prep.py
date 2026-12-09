"""tools/htw_prep.py: Archidekt descriptions (Quill delta -> text) and list parsing."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from .helpers import FIXTURES

import htw_prep


class PrimerText(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "deck.json"
        self.requested = []

        def cache_path(method, url, body):
            self.requested.append((method, url, body))
            return self.cache
        p = mock.patch.object(htw_prep.net, "_cache_path", side_effect=cache_path)
        p.start()
        self.addCleanup(p.stop)

    def write(self, description):
        self.cache.write_text(json.dumps({"status": 200, "data": {"description": description}}))

    def test_quill_delta_fixture(self):
        self.cache.write_text((FIXTURES / "archidekt_description_quill.json").read_text())
        text = htw_prep.primer_text("archidekt/123456")
        self.assertEqual(text, "Elfball Play elves, make mana. Win with Craterhoof Behemoth.")
        self.assertEqual(self.requested, [("GET", "https://archidekt.com/api/decks/123456/", None)])

    def test_plain_text_description(self):
        self.write("Just   words\nhere")
        self.assertEqual(htw_prep.primer_text("archidekt/1"), "Just words here")

    def test_json_that_is_not_a_delta_is_kept_as_text(self):
        for raw in ("[1, 2]", "42", '"quoted"', '{"ops": ["not-a-dict"]}'):
            self.write(raw)
            self.assertEqual(htw_prep.primer_text("archidekt/1"), raw, raw)

    def test_truncation(self):
        self.write(json.dumps({"ops": [{"insert": "x" * 50}]}))
        self.assertEqual(htw_prep.primer_text("archidekt/1", limit=10), "x" * 10 + "...")
        self.assertEqual(htw_prep.primer_text("archidekt/1", limit=50), "x" * 50)

    def test_no_description_or_not_archidekt(self):
        self.write(None)
        self.assertEqual(htw_prep.primer_text("archidekt/1"), "")
        self.cache.write_text(json.dumps({"status": 404, "data": None}))
        self.assertEqual(htw_prep.primer_text("archidekt/1"), "")
        self.cache.unlink()
        self.assertEqual(htw_prep.primer_text("archidekt/1"), "")
        self.assertEqual(htw_prep.primer_text("edhrec-avg/x/core"), "")


class CardsOf(unittest.TestCase):
    def test_sections_and_names(self):
        text = "Commander\n1 Rhys the Redeemed\n\nDeck\n1x Sol Ring (C21) 263\n30 Forest\n  1 Fire // Ice  \n"
        self.assertEqual(htw_prep.cards_of(text), [
            ("commander", "Rhys the Redeemed"), ("deck", "Sol Ring"), ("deck", "Forest"), ("deck", "Fire // Ice")])
        self.assertEqual(htw_prep.cards_of(None), [])


if __name__ == "__main__":
    unittest.main()
