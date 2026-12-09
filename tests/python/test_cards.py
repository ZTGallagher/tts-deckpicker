"""runner/cards.py: the backup spawner's card table (name -> Scryfall printing,
back face, tokens), and that the committed dist/cards.txt covers every list."""
import datetime as dt
import re
import unittest

from .helpers import ROOT

import cards as cd

TODAY = dt.date(2026, 12, 9)


def card(id, name, oracle="o", released="2020-01-01", **kw):
    c = {"id": id, "oracle_id": oracle, "name": name, "layout": "normal", "released_at": released,
         "set": "abc", "set_type": "expansion", "border_color": "black", "image_status": "highres_scan",
         "image_uris": {"large": "x"}}
    c.update(kw)
    return c


def index(*cards):
    return cd.CardIndex((cd.slim(c) for c in cards), today=TODAY)


class PrintingChoice(unittest.TestCase):
    def test_newest_plain_printing_old_enough_for_the_mirror(self):
        ix = index(
            card("old", "Sol Ring", released="2010-01-01"),
            card("mid", "Sol Ring", released="2024-01-01"),
            card("promo", "Sol Ring", released="2025-01-01", promo=True),
            card("fancy", "Sol Ring", released="2025-02-01", frame_effects=["showcase"]),
            card("list", "Sol Ring", released="2025-03-01", set="plst"),
            card("sld", "Sol Ring", released="2025-04-01", set_type="box"),
            card("new", "Sol Ring", released="2026-11-20"),          # newer than the mirror lag
            card("mtgo", "Sol Ring", released="2025-05-01", digital=True),
        )
        self.assertEqual(ix.resolve("Sol Ring")["id"], "mid")

    def test_falls_back_to_whatever_exists(self):
        ix = index(card("only", "New Card", released="2026-12-01", promo=True))
        self.assertEqual(ix.resolve("New Card")["id"], "only")

    def test_no_image_is_last_resort(self):
        ix = index(card("a", "X", released="2020-01-01", image_status="missing"),
                   card("b", "X", released="2026-12-05"))
        self.assertEqual(ix.resolve("X")["id"], "b")


class Names(unittest.TestCase):
    def setUp(self):
        faces = [{"name": "Delver of Secrets", "image_uris": {"large": "f"}},
                 {"name": "Insectile Aberration", "image_uris": {"large": "b"}}]
        split = [{"name": "Fire"}, {"name": "Ice"}]
        self.ix = index(
            card("dlv", "Delver of Secrets // Insectile Aberration", oracle="d", layout="transform",
                 image_uris=None, card_faces=faces),
            card("fi", "Fire // Ice", oracle="f", layout="split", card_faces=split),
            card("lim", "Lim-Dûl's Vault", oracle="l"),
            card("art", "Sol Ring", oracle="art", layout="art_series"),
            card("sol", "Sol Ring", oracle="s"),
        )

    def test_lookups(self):
        r = self.ix.resolve
        self.assertEqual(r("Delver of Secrets")["id"], "dlv")
        self.assertEqual(r("Delver of Secrets // Insectile Aberration")["id"], "dlv")
        self.assertEqual(r("insectile aberration")["id"], "dlv")
        self.assertEqual(r("Fire // Ice")["id"], "fi")
        self.assertEqual(r("Lim-Dul's Vault")["id"], "lim")        # accents folded
        self.assertEqual(r("Sol Ring")["id"], "sol")                # art series ignored
        self.assertIsNone(r("Not A Card"))

    def test_double_faced(self):
        self.assertTrue(self.ix.resolve("Delver of Secrets")["dfc"])
        self.assertEqual(self.ix.resolve("Delver of Secrets")["back"], "Insectile Aberration")
        text, _ = cd.build_table({"Delver of Secrets"}, self.ix)
        self.assertTrue(text.split("\n")[1].endswith("\td\t\tInsectile Aberration"))
        self.assertFalse(self.ix.resolve("Fire // Ice")["dfc"])    # split card: one image


class Table(unittest.TestCase):
    def test_format_and_tokens(self):
        tok_old = card("11111111-0000-0000-0000-000000000001", "Faerie Rogue", oracle="fr",
                       layout="token", set_type="token", released="2015-01-01")
        tok_new = card("11111111-0000-0000-0000-000000000002", "Faerie Rogue", oracle="fr",
                       layout="token", set_type="token", released="2026-12-01")
        bb = card("22222222-0000-0000-0000-000000000003", "Bitterblossom", oracle="bb",
                  all_parts=[{"component": "token", "id": tok_new["id"], "name": "Faerie Rogue"},
                             {"component": "combo_piece", "id": "33333333-0000-0000-0000-000000000004"}])
        ix = index(tok_old, tok_new, bb)
        text, missing = cd.build_table({"Bitterblossom", "Nope"}, ix)
        self.assertEqual(missing, ["Nope"])
        lines = text.rstrip("\n").split("\n")
        self.assertTrue(lines[0].startswith("# Deck Picker card table"))
        # The token link is swapped for the printing the mirror is sure to have.
        self.assertEqual(lines[1], "Bitterblossom\t22222222000000000000000000000003\t\t11111111000000000000000000000001")
        self.assertEqual(lines[2], "*11111111000000000000000000000001\tFaerie Rogue\t")


class CommittedTable(unittest.TestCase):
    """dist/cards.txt must know every card in every list the tablet can spawn.
    Fix: python3 runner/cards.py (after discover / averages / precon updates)."""

    @classmethod
    def setUpClass(cls):
        cls.text = (ROOT / "dist" / "cards.txt").read_text(encoding="utf-8")
        cls.lines = cls.text.rstrip("\n").split("\n")

    def test_every_list_name_is_in_the_table(self):
        names = {l.split("\t", 1)[0] for l in self.lines[1:] if not l.startswith("*")}
        missing = sorted(cd.all_list_names() - names)
        self.assertEqual(missing[:20], [], f"{len(missing)} list names missing from dist/cards.txt")

    def test_line_format(self):
        self.assertTrue(self.lines[0].startswith("# Deck Picker card table v1"))
        tokens = set()
        card_re = re.compile(r"^[^\t*#][^\t]*\t[0-9a-f]{32}\t(d?)\t((?:[0-9a-f]{32})(?:,[0-9a-f]{32})*)?(\t[^\t]+)?$")
        tok_re = re.compile(r"^\*([0-9a-f]{32})\t[^\t]+\td?$")
        refs = set()
        for line in self.lines[1:]:
            if line.startswith("*"):
                m = tok_re.match(line)
                self.assertTrue(m, line)
                tokens.add(m.group(1))
            else:
                m = card_re.match(line)
                self.assertTrue(m, line)
                self.assertEqual(bool(m.group(1)), bool(m.group(3)), "back face name iff double-faced: " + line)
                refs.update(filter(None, (m.group(2) or "").split(",")))
        self.assertEqual(refs - tokens, set(), "token ids without a token line")


if __name__ == "__main__":
    unittest.main()
