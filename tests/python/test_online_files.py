"""The published online files (dist/version.json, *.min.json) match the build.

Tablets compare version.json with their built-in data version and, when it
differs, replace their data with these files. So they must hold exactly what
the build embeds, one entry per line, and be committed together with it.
"""
import json
import unittest

import build_object as b
from tests.python import ROOT

DIST = ROOT / "dist"


def lines(name):
    text = (DIST / name).read_text(encoding="utf-8")
    rows = text.strip().splitlines()
    assert rows[0] == "[" and rows[-1] == "]", f"{name} isn't a one-entry-per-line array"
    return [json.loads(r.rstrip(",")) for r in rows[1:-1]]


class OnlineFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.info = json.loads((DIST / "version.json").read_text())
        cls.decks, cls.precons = b.selected()

    def test_version_matches_the_build(self):
        self.assertEqual(self.info["version"], b.data_version(),
                         "dist/version.json is stale: run `task build` and commit dist/")
        obj = json.loads((DIST / "DeckPicker.json").read_text(encoding="utf-8"))
        script = obj["ObjectStates"][0]["LuaScript"]
        self.assertTrue(f'version="{self.info["version"]}"' in script,
                        "dist/DeckPicker.json and dist/version.json come from different builds")

    def test_decks_are_exactly_the_embedded_ones(self):
        online = lines("decks.min.json")
        self.assertEqual(len(online), self.info["decks"])
        self.assertEqual([d["id"] for d in online], [d["id"] for d in self.decks])
        self.assertEqual(online, [b.trim_deck(d) for d in self.decks])

    def test_precons_are_exactly_the_embedded_ones(self):
        online = lines("precons.min.json")
        self.assertEqual(len(online), self.info["precons"])
        self.assertEqual(online, [b.trim_precon(p) for p in self.precons])

    def test_average_index_matches(self):
        online = lines("avg.min.json")
        self.assertEqual(len(online), self.info["avg"])
        expected = b.avg_for(self.decks, self.precons)
        self.assertEqual({e["id"]: [e["slug"], e["lists"]] for e in online}, expected)

    def test_every_entry_has_an_id(self):
        # The tablet's line reader drops lines without an id or name.
        for name in ("decks.min.json", "precons.min.json", "avg.min.json"):
            for e in lines(name):
                self.assertTrue(e.get("id"), f"{name}: entry without id")


if __name__ == "__main__":
    unittest.main()
