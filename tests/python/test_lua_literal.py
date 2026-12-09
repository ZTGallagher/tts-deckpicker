"""build_object.lua_literal(): the Python -> Lua table-literal writer that every
embedded deck goes through. Structural checks run everywhere; the round-trip
checks evaluate the emitted source with luajit when it is installed."""
import unittest

from .helpers import LUAJIT, lua_eval_dump, py_dump

import build_object as bo

TRICKY_STRINGS = [
    "",
    "plain",
    'say "hi"',
    "back\\slash",
    'trailing backslash\\',
    "\\\"",
    "one\nnewline",
    "\nstarts with newline",
    "ends with newline\n",
    "\n",
    "\n\n",
    "win]]then",
    "a\n]]b",
    "a\n]=]b]==]c",
    "a\n]",
    "a\n]==",
    "[[\nnested]]",
    "carriage\rreturn",
    "crlf\r\nline",
    "tab\tand\x01control\x1f",
    "Clavileño, First of the Blessed",
    "Lim-Dûl the Necromancer — “quotes” 🐉",
    "Æther Vial\nJötun Grunt",
    "x" * 5000,
]


class Structure(unittest.TestCase):
    def test_scalars(self):
        self.assertEqual(bo.lua_literal(None), "nil")
        self.assertEqual(bo.lua_literal(True), "true")
        self.assertEqual(bo.lua_literal(False), "false")
        self.assertEqual(bo.lua_literal(7), "7")
        self.assertEqual(bo.lua_literal(0.5), "0.5")
        self.assertEqual(bo.lua_literal('a"b'), '"a\\"b"')

    def test_none_dropped_from_tables(self):
        self.assertEqual(bo.lua_literal([1, None, 2]), "{1,2}")
        self.assertEqual(bo.lua_literal({"a": None, "b": 1}), "{b=1}")

    def test_keys_that_are_not_plain_identifiers_are_bracketed(self):
        out = bo.lua_literal({"end": 1, "and": 2, "t:aristocrats": 3, "Amy + Zed": 4, "1x": 5, "ok_1": 6})
        for frag in ('["end"]=1', '["and"]=2', '["t:aristocrats"]=3', '["Amy + Zed"]=4', '["1x"]=5', "ok_1=6"):
            self.assertIn(frag, out)

    def test_unsupported_types_raise(self):
        with self.assertRaises(TypeError):
            bo.lua_literal({1, 2})

    def test_long_string_level_avoids_content(self):
        for s in ("a]]b", "a]=]b", "a]]b]=]c"):
            lit = bo.lua_long_string(s)
            eq = lit[1:lit.index("[", 1)]
            self.assertNotIn("]" + eq + "]", s)


@unittest.skipUnless(LUAJIT, "luajit not on PATH")
class LuajitRoundTrip(unittest.TestCase):
    def assertRoundTrips(self, value):
        self.assertEqual(lua_eval_dump(bo.lua_literal(value)), py_dump(value), repr(value)[:200])

    def test_tricky_strings(self):
        for s in TRICKY_STRINGS:
            with self.subTest(s=s[:40]):
                self.assertRoundTrips(s)

    def test_all_strings_in_one_table(self):
        keys = [s for s in TRICKY_STRINGS if "\n" not in s]   # see test_key_with_newline
        self.assertRoundTrips({"strings": TRICKY_STRINGS, "by_key": {s: i for i, s in enumerate(keys)}})

    def test_nested_deck_shaped_table(self):
        self.assertRoundTrips({
            "decks": [{"id": "archidekt/1", "name": 'Bob\'s "best" deck', "commanders": ["Clavileño, First of the Blessed"],
                       "colors": "", "bracket": 1, "how_to_win": "Line one.\nLine two.", "backup": None,
                       "vibes": [], "salt": 0.5}],
            "avg": {"Amy + Zed": ["amy-zed", [["t:tokens", "Tokens", 113]]]},
            "end": True, "nil": False, "version": "d0123456789",
        })

    def test_long_string_ending_in_bracket_equals(self):
        # Was a bug (fixed): lua_long_string() only checked for "]=]" inside the
        # text, but a newline string ending in "]" + "=" * level closes the bracket early
        # ("x\n]=" -> "[=[\nx\n]=]=]"), which is a Lua syntax error.
        self.assertRoundTrips("x\n]=")

    def test_key_with_newline(self):
        # Was a bug (fixed): in lua_literal(), a key containing a newline
        # becomes "[" + long string + "]", i.e. "[[=[...", which Lua reads as the start
        # of a long string. Harmless today (keys are ids and commander names).
        self.assertRoundTrips({"a\nb": 1})


if __name__ == "__main__":
    unittest.main()
