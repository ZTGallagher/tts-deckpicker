"""Integration checks on the committed data and build output: data/*.json,
dist/avg/, dist/DeckPicker.json. These read real files (no network) and fail
when a pipeline run or a hand edit leaves the data inconsistent, or when the
committed object is stale (fix: python3 tools/build_object.py)."""
import json
import re
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from .helpers import LUAJIT, ROOT, lua_eval_dump, py_dump

import brackets
import build_object as bo
import discover as dv
from check import parse_list as parse_cards
import averages as av

DATA = ROOT / "data"
DIST = ROOT / "dist"
# runner/discover.py --min default: every identity x bracket cell holds at least this many decks.
MIN_PER_CELL = 6
DECK_ID = re.compile(r"^(archidekt/\d+|edhrec-avg/[a-z0-9-]+/(exhibition|core|upgraded|optimized|cedh))$")
PRECON_ID = re.compile(r"^precon/[a-z0-9]+/[a-z0-9-]+$")
LIST_LINE = re.compile(r"^(\d+) (\S.*)$")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def parse_list(text):
    """(commander names, total card count) of a deck list in importer format."""
    lines = text.rstrip("\n").split("\n")
    assert lines[0] == "Commander", lines[:1]
    blank = lines.index("")
    assert lines[blank + 1] == "Deck"
    commanders, total = [], 0
    for i, line in enumerate(lines):
        if i in (0, blank, blank + 1):
            continue
        m = LIST_LINE.match(line)
        assert m, f"bad list line {line!r}"
        total += int(m.group(1))
        if i < blank:
            commanders.append(m.group(2))
    return commanders, total


class Decks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.decks = load(DATA / "decks.json")
        cls.precons = load(DATA / "precons.json")["decks"]
        cls.tax = load(DATA / "taxonomy.json")

    def test_ids_unique_and_well_formed(self):
        ids = [d["id"] for d in self.decks]
        self.assertEqual([i for i, n in Counter(ids).items() if n > 1], [])
        self.assertEqual([i for i in ids if not DECK_ID.match(i)], [])
        pids = [p["id"] for p in self.precons]
        self.assertEqual([i for i, n in Counter(pids).items() if n > 1], [])
        self.assertEqual([i for i in pids if not PRECON_ID.match(i)], [])
        self.assertEqual(set(ids) & set(pids), set())

    def test_every_cell_has_the_minimum(self):
        cells = bo.coverage(bo.pick_decks(self.decks))
        expected = {(i, b) for i in dv.all_identities() for b in range(1, 6)}
        self.assertEqual(len(expected), 160)
        self.assertEqual(sorted(expected - set(cells)), [], "cells with no decks")
        self.assertEqual(sorted(set(cells) - expected), [], "decks outside the 32 x 5 grid")
        thin = {k: n for k, n in cells.items() if n < MIN_PER_CELL}
        self.assertEqual(thin, {}, f"cells under {MIN_PER_CELL} decks")

    def test_no_deck_below_its_bracket_rules(self):
        """Every deck meets the official bracket rules for its bracket. Game
        Changers and fast mana are recomputed from the list; combo, extra-turn
        and land-denial findings come from the deck's stored Spellbook check
        (fix: python3 runner/rebracket.py --write)."""
        stale, low, down = [], [], []
        for d in self.decks:
            sb = d.get("spellbook") or {}
            if sb.get("rules") != brackets.RULES_DATE:
                stale.append(d["id"])
                continue
            cmds, cards = parse_cards(d["list"])
            least, why = brackets.floor(cmds + cards, sb)
            if d["bracket"] < least:
                low.append(f'{d["id"]}: bracket {d["bracket"]}, rules say {least}+ ({"; ".join(why)})')
            if d.get("bracket_declared", d["bracket"]) > d["bracket"]:
                down.append(d["id"])
        self.assertEqual(stale, [], f"Spellbook checks from before the {brackets.RULES_DATE} rules")
        self.assertEqual(low, [], "decks below the bracket rules")
        self.assertEqual(down, [], "decks moved below their source's label")

    def test_deck_fields(self):
        brackets = {int(b) for b in self.tax["brackets"]}
        for d in self.decks:
            with self.subTest(id=d["id"]):
                self.assertIn(d["bracket"], brackets)
                self.assertTrue(d["name"].strip())
                self.assertTrue(d["commanders"])
                self.assertFalse(d.get("precon"))
                self.assertEqual(d.get("flags"), [], "hard-flagged decks must not be selected")
                self.assertTrue(d["source"].startswith("https://"))
                commanders, total = parse_list(d["list"])
                self.assertEqual(commanders, d["commanders"], "list's Commander section matches commanders")
                self.assertEqual(total, d["size"])
                self.assertGreaterEqual(total, 100)

    def test_precon_lists(self):
        for p in self.precons:
            with self.subTest(id=p["id"]):
                commanders, _ = parse_list(p["list"])
                self.assertEqual(commanders, p["commanders"])
                self.assertEqual(p["colors"], "".join(c for c in "WUBRG" if c in p["colors"]))

    def test_excluded_decks_stay_out(self):
        ids = {d["id"] for d in self.decks}
        self.assertEqual(ids & set(dv.EXCLUDED_DECKS), set())

    def test_tags_exist_in_taxonomy(self):
        strategies, vibes = set(self.tax["strategies"]), set(self.tax["vibes"])
        bad_s = Counter(s for d in self.decks for s in d.get("strategies") or [] if s not in strategies)
        bad_v = Counter(v for d in self.decks for v in d.get("vibes") or [] if v not in vibes)
        self.assertEqual((bad_s, bad_v), (Counter(), Counter()))
        for kind in ("strategies", "vibes"):
            for key, v in self.tax[kind].items():
                self.assertTrue(v.get("label"), f"{kind}.{key} has no label")

    def test_how_to_win(self):
        htw = load(DATA / "how_to_win.json")
        decks = {d["id"]: d for d in self.decks}
        known = set(decks) | {p["id"] for p in self.precons}
        self.assertEqual(sorted(set(htw) - known), [], "how_to_win.json keys must be real deck/precon ids")
        self.assertEqual(sorted(known - set(htw)), [], "every deck and precon has a how-to-win line")
        for key, v in htw.items():
            with self.subTest(id=key):
                if isinstance(v, dict):
                    self.assertLessEqual(set(v), {"win", "backup"})
                    self.assertTrue((v.get("win") or "").strip())
                else:
                    self.assertIsInstance(v, str)
                    self.assertTrue(v.strip())
                if key in decks and decks[key]["bracket"] == 1:
                    # Bracket 1 (Exhibition) decks carry a joke backup plan.
                    self.assertIsInstance(v, dict)
                    self.assertTrue((v.get("backup") or "").strip())


class AvgIndex(unittest.TestCase):
    def test_index_entries_match_files(self):
        index = load(DIST / "avg" / "index.json")
        self.assertTrue(index)
        slugs = [v[0] for v in index.values()]
        self.assertEqual([s for s, n in Counter(slugs).items() if n > 1], [])
        for key, (slug, lists) in index.items():
            with self.subTest(key=key):
                path = DIST / "avg" / f"{slug}.json"
                self.assertTrue(path.exists(), f"{path.name} missing")
                f = load(path)
                self.assertEqual(f["slug"], slug)
                self.assertEqual(av.cmd_key(f["commanders"]), key)
                self.assertEqual([[k, v["label"], v["decks"]] for k, v in f["lists"].items()], lists)
                for k, v in f["lists"].items():
                    self.assertRegex(k, r"^(all|b[1-5]|t:[a-z0-9-]+)$")
                    commanders, total = parse_list(v["list"])
                    self.assertEqual(sorted(commanders), sorted(f["commanders"]), k)
                    self.assertEqual(total, 100, k)


class Embedded(unittest.TestCase):
    """embedded_data() on the real files, and the committed dist/DeckPicker.json."""

    @classmethod
    def setUpClass(cls):
        cls.data = bo.embedded_data()
        cls.decks = load(DATA / "decks.json")
        cls.precons = load(DATA / "precons.json")["decks"]
        cls.obj = load(DIST / "DeckPicker.json")

    def packer(self):
        p = bo.ListPacker([])
        p.words = list(self.data["packed"]["words"])
        p.k1, p.k2 = self.data["packed"]["k1"], self.data["packed"]["k2"]
        return p

    def test_every_deck_and_precon_embedded_with_its_list(self):
        self.assertEqual([d["id"] for d in self.data["decks"]], [d["id"] for d in self.decks])
        self.assertEqual({p["id"] for p in self.data["precons"]}, {p["id"] for p in self.precons})
        p = self.packer()
        src = {d["id"]: d for d in self.decks + self.precons}
        for d in self.data["decks"] + self.data["precons"]:
            self.assertEqual(p.decode(d["l"]), src[d["id"]]["list"].rstrip("\n"), d["id"])

    def test_every_embedded_deck_has_how_to_win(self):
        for d in self.data["decks"] + self.data["precons"]:
            self.assertTrue(d.get("how_to_win"), d["id"])
            if d.get("bracket") == 1:
                self.assertTrue(d.get("backup"), d["id"])

    def test_avg_index_only_for_present_commanders(self):
        present = {av.cmd_key(d["commanders"]) for d in self.decks + self.precons}
        index = load(DIST / "avg" / "index.json")
        self.assertLessEqual(set(self.data["avg"]), present)
        self.assertEqual(set(self.data["avg"]), set(index) & present)

    def test_committed_object(self):
        self.assertEqual(len(self.obj["ObjectStates"]), 1)
        script = self.obj["ObjectStates"][0]["LuaScript"]
        self.assertNotIn(bo.EMBED_MARKER, script)
        self.assertEqual(script.count("local EMBEDDED_DATA = {"), 1)
        m = re.search(r'\bversion="(d[0-9a-f]{10})"', script)
        self.assertTrue(m, "embedded data has no version")
        self.assertEqual(m.group(1), bo.data_version(),
                         "dist/DeckPicker.json is stale; run python3 tools/build_object.py")

    def test_committed_object_embeds_current_data(self):
        script = self.obj["ObjectStates"][0]["LuaScript"]
        self.assertIn("local EMBEDDED_DATA = " + bo.lua_literal(self.data) + "\n", script,
                      "dist/DeckPicker.json does not embed the current data; run python3 tools/build_object.py")

    @unittest.skipUnless(LUAJIT, "luajit not on PATH")
    def test_committed_script_compiles(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "DeckPicker.lua"
            path.write_text(self.obj["ObjectStates"][0]["LuaScript"], encoding="utf-8")
            r = subprocess.run([LUAJIT, "-bl", str(path)], capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))

    @unittest.skipUnless(LUAJIT, "luajit not on PATH")
    def test_full_embedded_data_round_trips_through_lua(self):
        self.assertEqual(lua_eval_dump(bo.lua_literal(self.data)), py_dump(self.data))


if __name__ == "__main__":
    unittest.main()
