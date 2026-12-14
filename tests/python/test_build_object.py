"""tools/build_object.py on small synthetic inputs: how-to-win merge, trimming,
deck picking, list packing, avg filtering, data_version, embedding."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from .helpers import ROOT  # noqa: F401  (offline guards + sys.path)

import build_object as bo


def deck(id_, commanders=("Alpha",), colors="G", bracket=2, **kw):
    d = {"id": id_, "name": id_, "commanders": list(commanders), "colors": colors, "bracket": bracket,
         "strategies": ["tokens"], "vibes": ["chill"], "salt": 2, "source": "https://example/" + id_,
         "precon": False, "how_to_win": None,
         "list": f"Commander\n1 {commanders[0]}\n\nDeck\n1 Sol Ring\n98 Forest\n"}
    d.update(kw)
    return d


class HowToWinMerge(unittest.TestCase):
    HTW = {
        "s": "Swing with big creatures.",
        "d": {"win": "Drain everyone.", "backup": "Apologise politely."},
        "w": {"win": "Only a win line."},
    }

    def setUp(self):
        p = mock.patch.object(bo, "_HTW", dict(self.HTW))
        p.start()
        self.addCleanup(p.stop)

    def test_string_entry_sets_how_to_win_only(self):
        out = bo.with_how_to_win({"id": "s"})
        self.assertEqual(out["how_to_win"], "Swing with big creatures.")
        self.assertIsNone(out.get("backup"))
        self.assertNotIn("backup", bo.trim_deck(deck("s")))

    def test_dict_entry_sets_win_and_backup(self):
        out = bo.trim_deck(deck("d"))
        self.assertEqual(out["how_to_win"], "Drain everyone.")
        self.assertEqual(out["backup"], "Apologise politely.")

    def test_dict_without_backup(self):
        out = bo.trim_deck(deck("w"))
        self.assertEqual(out["how_to_win"], "Only a win line.")
        self.assertNotIn("backup", out)

    def test_existing_how_to_win_is_not_overwritten(self):
        out = bo.with_how_to_win({"id": "d", "how_to_win": "Hand-written."})
        self.assertEqual(out["how_to_win"], "Hand-written.")
        self.assertNotIn("backup", out)

    def test_unknown_id_unchanged_and_input_not_mutated(self):
        src = {"id": "zzz", "how_to_win": None}
        self.assertEqual(bo.with_how_to_win(src), src)
        src2 = {"id": "d"}
        bo.with_how_to_win(src2)
        self.assertEqual(src2, {"id": "d"}, "with_how_to_win must not mutate its argument")

    def test_precons_get_how_to_win_too(self):
        out = bo.trim_precon({"id": "d", "name": "P", "list": "Commander\n1 X\n"})
        self.assertEqual((out["how_to_win"], out["backup"]), ("Drain everyone.", "Apologise politely."))


class Trimming(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(bo, "_HTW", {})
        p.start()
        self.addCleanup(p.stop)

    def test_trim_deck_keeps_only_tablet_fields(self):
        d = deck("a", spellbook={"tag": "E"}, flags=[], review=["x"], views=500, author="someone",
                 tier="T1", edhrec_top_tags=["tokens"], status="needs_review")
        out = bo.trim_deck(d)
        self.assertLessEqual(set(out), set(bo.DECK_FIELDS))
        for k in ("id", "name", "commanders", "colors", "bracket", "strategies", "vibes", "salt", "source", "list"):
            self.assertEqual(out[k], d[k], k)
        # Empty / false values are left out so the object stays small...
        self.assertNotIn("precon", out)
        self.assertNotIn("how_to_win", out)
        self.assertNotIn("vibes", bo.trim_deck(deck("b", vibes=[])))

    def test_colorless_deck_keeps_empty_colors(self):
        self.assertEqual(bo.trim_deck(deck("c", colors=""))["colors"], "")
        self.assertEqual(bo.trim_deck({"id": "nocolors", "list": "x"})["colors"], "")

    def test_trim_precon_fields(self):
        p = {"id": "precon/x/y", "name": "Y", "set_code": "X", "set_name": "Set X", "release_date": "2020-01-01",
             "year": 2020, "commanders": ["C"], "colors": "WU", "list": "Commander\n1 C\n", "source": "s",
             "alt_commanders": ["D"], "variants": [], "notes": ["n"], "mtgjson_file": "f", "size": 100,
             "precon": True, "source_type": "mtgjson-precon"}
        out = bo.trim_precon(p)
        self.assertLessEqual(set(out), set(bo.PRECON_FIELDS))
        for k in ("id", "name", "set_code", "set_name", "release_date", "year", "commanders", "colors", "list"):
            self.assertEqual(out[k], p[k], k)


class PickDecks(unittest.TestCase):
    def test_all_usable_decks_without_cap(self):
        decks = [deck("a"), deck("b", precon=True), deck("c", list=""), "junk", deck("d", list=None)]
        self.assertEqual([d["id"] for d in bo.pick_decks(decks)], ["a"])

    def test_per_cell_cap_prefers_unflagged_popular_distinct_commanders(self):
        decks = [
            deck("flagged", ("A",), commander_rank=1, flags=["x"]),
            deck("a1", ("A",), commander_rank=1),
            deck("a2", ("A",), commander_rank=1),
            deck("b1", ("B",), commander_rank=5),
            deck("c1", ("C",), commander_rank=9),
            deck("other-cell", ("A",), colors="W", commander_rank=1),
        ]
        picked = [d["id"] for d in bo.pick_decks(decks, per_cell=3)]
        self.assertEqual(picked, ["a1", "b1", "c1", "other-cell"])
        picked = [d["id"] for d in bo.pick_decks(decks, per_cell=4)]
        self.assertEqual(picked, ["a1", "b1", "c1", "a2", "other-cell"], "repeats come after firsts, flagged last")


class ListPacking(unittest.TestCase):
    LISTS = [
        "Commander\n1 Atraxa, Praetors' Voice\n\nDeck\n1 Sol Ring\n10 Forest\n1 Clavileño, First of the Blessed\n",
        "Commander\r\n1 Kenrith, the Returned King\r\n\r\nDeck\r\n1 Sol Ring\r\n12 Plains\r\n",
        "Commander\n2 Weird \"Quoted\" \\ Card\n\nDeck\n1 Sol Ring\n",
    ]

    def expected(self, text):
        return "\n".join(f"{q} {w}" if q else w for q, w in bo.list_lines(text))

    def test_round_trip(self):
        p = bo.ListPacker(self.LISTS)
        for text in self.LISTS:
            code = p.encode(text)
            self.assertEqual(p.decode(code), self.expected(text))
            self.assertTrue(set(code) <= set(bo.ALPHABET) | {bo.QTY_ESC})
            self.assertNotIn('"', code)
            self.assertNotIn("\\", code)

    def test_line_endings_and_literal_lines(self):
        self.assertEqual(list(bo.list_lines("Commander\r\n1 A\r\n\r\nDeck\r\n3 B\r\n")),
                         [(0, "Commander"), (1, "A"), (0, ""), (0, "Deck"), (3, "B")])

    def test_most_frequent_line_gets_shortest_code(self):
        p = bo.ListPacker(self.LISTS + ["1 Sol Ring\n1 Sol Ring"])
        self.assertEqual(p.words[0], "Sol Ring")
        self.assertEqual(len(p.num(p.index["Sol Ring"])), 1)

    def test_two_and_three_symbol_codes(self):
        words = [f"Card {i}" for i in range(400)]
        text = "\n".join(f"{(i % 7) + 1} {w}" for i, w in enumerate(words))
        p = bo.ListPacker([text])
        p.k1, p.k2 = 1, 1   # force all three code lengths
        lengths = {len(p.num(v)) for v in range(len(words))}
        self.assertEqual(lengths, {1, 2, 3})
        self.assertEqual(p.decode(p.encode(text)), text)

    def test_header_words_match_dictionary(self):
        p = bo.ListPacker(self.LISTS)
        h = p.lua_header()
        self.assertEqual(h["words"], p.words)
        self.assertEqual(h["alphabet"], bo.ALPHABET)
        self.assertEqual(len(bo.ALPHABET), 91)


class FixtureFiles(unittest.TestCase):
    """embedded_data() / data_version() against a temp copy of every input file."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        self.paths = {"DECKS": d / "decks.json", "PRECONS": d / "precons.json", "TAXONOMY": d / "taxonomy.json",
                      "HOW_TO_WIN": d / "how_to_win.json", "AVG_INDEX": d / "index.json"}
        decks = [deck("a", ("Zed", "Amy"), colors="WG", bracket=1),
                 deck("b", ("Solo",), list="Commander\n1 Solo\n\nDeck\n1 Sol Ring\n2 Island\n"),
                 deck("p-in-decks", precon=True)]
        precons = {"decks": [
            {"id": "precon/x/one", "name": "One", "commanders": ["Pre Con"], "colors": "",
             "list": "Commander\n1 Pre Con\n\nDeck\n1 Sol Ring\n", "alt_commanders": []},
            {"id": "precon/x/nolist", "name": "No list", "commanders": ["Nope"], "list": None},
        ]}
        tax = {"strategies": {"tokens": {"label": "Tokens", "tagline": "Go wide"}, "x": {}},
               "vibes": {"chill": {"label": "Chill", "tagline": "Relax"}}}
        htw = {"a": {"win": "W", "backup": "B"}, "b": "Line", "precon/x/one": "Precon line"}
        avg = {"Amy + Zed": ["amy-zed", [["all", "All brackets", 50]]],
               "Pre Con": ["pre-con", [["all", "All brackets", 40]]],
               "Not In Pool": ["nip", [["all", "All brackets", 99]]],
               "Solo + Zed": ["s", []]}
        for key, obj in (("DECKS", decks), ("PRECONS", precons), ("TAXONOMY", tax), ("HOW_TO_WIN", htw),
                         ("AVG_INDEX", avg)):
            self.paths[key].write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        for key, path in self.paths.items():
            p = mock.patch.object(bo, key, path)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(bo, "_HTW", None)
        p.start()
        self.addCleanup(p.stop)

    def test_embedded_data(self):
        data = bo.embedded_data()
        self.assertEqual([d["id"] for d in data["decks"]], ["a", "b"])
        self.assertEqual([p["id"] for p in data["precons"]], ["precon/x/one"])
        # Lists are packed into "l" codes that decode back to the original lines.
        packer = bo.ListPacker([])
        packer.words = list(data["packed"]["words"])
        packer.k1, packer.k2 = data["packed"]["k1"], data["packed"]["k2"]
        for d in data["decks"] + data["precons"]:
            self.assertNotIn("list", d)
            self.assertTrue(packer.decode(d["l"]).startswith("Commander\n1 "))
        self.assertEqual(packer.decode(data["decks"][1]["l"]), "Commander\n1 Solo\n\nDeck\n1 Sol Ring\n2 Island")
        a = data["decks"][0]
        self.assertEqual((a["how_to_win"], a["backup"]), ("W", "B"))
        self.assertEqual(data["decks"][1]["how_to_win"], "Line")
        self.assertEqual(data["precons"][0]["how_to_win"], "Precon line")
        self.assertEqual(data["taxonomy"]["strategies"], [["tokens", "Tokens", "Go wide"], ["x", "x", ""]])
        self.assertEqual(data["taxonomy"]["vibes"], [["chill", "Chill", "Relax"]])
        # Only commanders actually in the pool (sorted " + " key, precons included).
        self.assertEqual(set(data["avg"]), {"Amy + Zed", "Pre Con"})
        self.assertEqual(data["version"], bo.data_version())

    def test_per_cell_limits_embedded_decks(self):
        self.assertEqual(len(bo.embedded_data(per_cell=1)["decks"]), 2)  # two different cells

    def test_data_version_deterministic_and_input_sensitive(self):
        v = bo.data_version()
        self.assertRegex(v, r"^d[0-9a-f]{10}$")
        self.assertEqual(v, bo.data_version())
        seen = {v}
        for key, path in self.paths.items():
            original = path.read_bytes()
            path.write_bytes(original + b" ")
            changed = bo.data_version()
            self.assertNotIn(changed, seen, f"changing {key} must change the version")
            seen.add(changed)
            path.write_bytes(original)
            self.assertEqual(bo.data_version(), v, f"restoring {key} must restore the version")

    def test_data_version_with_missing_file(self):
        v = bo.data_version()
        self.paths["HOW_TO_WIN"].unlink()
        missing = bo.data_version()
        self.assertNotEqual(missing, v)
        self.assertEqual(missing, bo.data_version())


class EmbedAndBuild(unittest.TestCase):
    def test_embed_replaces_marker_once(self):
        lua = "a\n" + bo.EMBED_MARKER + "\nb\n-- " + bo.EMBED_MARKER
        out = bo.embed(lua, {"x": 1})
        self.assertTrue(out.startswith("a\nlocal EMBEDDED_DATA = {x=1}\nb\n"))
        self.assertEqual(out.count(bo.EMBED_MARKER), 1)

    def test_embed_without_marker_fails(self):
        with self.assertRaises(SystemExit):
            bo.embed("local EMBEDDED_DATA = nil", {})

    def test_build_wraps_script_in_one_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            lua = Path(tmp) / "x.lua"
            lua.write_text("print(1)\n" + bo.EMBED_MARKER + "\n", encoding="utf-8")
            with mock.patch.object(bo, "LUA", lua):
                obj = bo.build({"decks": [], "version": "d0"})
        self.assertEqual(len(obj["ObjectStates"]), 1)
        script = obj["ObjectStates"][0]["LuaScript"]
        self.assertIn('local EMBEDDED_DATA = {decks={},version="d0"}', script)
        json.dumps(obj)  # must be serialisable as written by main()

    def test_coverage_counts_cells(self):
        cells = bo.coverage([deck("a"), deck("b"), deck("c", colors="", bracket=5)])
        self.assertEqual(cells, {("G", 2): 2, ("", 5): 1})


class Thumbnail(unittest.TestCase):
    def test_png_256(self):
        import struct
        data = bo.THUMBNAIL.read_bytes()
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n", "assets/DeckPicker.png isn't a PNG")
        self.assertEqual(struct.unpack(">II", data[16:24]), (256, 256), "TTS thumbnails are 256x256")


if __name__ == "__main__":
    unittest.main()


class BracketChart(unittest.TestCase):
    def test_chart_is_in_the_repo_and_the_tablet(self):
        name = bo.BRACKET_CHART.rsplit("/", 1)[1]
        self.assertTrue((bo.ROOT / "assets" / name).exists(), name)
        self.assertIn(bo.BRACKET_CHART, (bo.ROOT / "src" / "deckpicker.lua").read_text(),
                      "the tablet's built-in chart is the one version.json names")

