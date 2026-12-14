#!/usr/bin/env python3
"""Wrap src/deckpicker.lua into a Tabletop Simulator saved object.

    python3 tools/build_object.py            # writes dist/DeckPicker.json
    python3 tools/build_object.py --install  # also copies it into TTS's Saved Objects folder
    python3 tools/build_object.py --per-cell 8       # cap embedded decks per (identity, bracket) cell
    (every build also writes dist/version.json, decks.min.json, precons.min.json and avg.min.json:
     the files tablets fetch to update themselves; see write_online)
    python3 tools/build_object.py --decks other.json # embed another deck file

The tablet works offline: this embeds every deck in data/decks.json (or up to
--per-cell decks per color identity x bracket cell), every precon in
data/precons.json, and the strategy/vibe vocabulary from data/taxonomy.json.
DATA_URL / PRECONS_URL in the Lua can later replace or extend that set.

Decklists are most of the bytes, so they are packed: every distinct line
("Sol Ring", "Commander", ...) goes once into a shared dictionary string, and
each deck stores a short code string of dictionary indices (see encode_list).
The tablet decodes a deck's list only when it is spawned or exported.
"""
import argparse
import re
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LUA = ROOT / "src" / "deckpicker.lua"
DECKS = ROOT / "data" / "decks.json"
TAXONOMY = ROOT / "data" / "taxonomy.json"
PRECONS = ROOT / "data" / "precons.json"
AVG_INDEX = ROOT / "dist" / "avg" / "index.json"   # runner/averages.py; drives the Average button
HOW_TO_WIN = ROOT / "data" / "how_to_win.json"   # {deck id: line or {"win", "backup"}}; see tools/htw_prep.py
EMBED_MARKER = "local EMBEDDED_DATA = nil --@@EMBEDDED_DATA@@"

# Fields the tablet reads; everything else in decks.json stays out of the object.
DECK_FIELDS = ("id", "name", "commanders", "colors", "bracket", "strategies", "vibes",
               "salt", "how_to_win", "backup", "source", "precon", "list")
PRECON_FIELDS = ("id", "name", "set", "set_name", "set_code", "release_date", "year", "commanders", "colors", "identity",
                 "color_identity", "how_to_win", "backup", "list", "source")


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"note: skipping {path} ({e.__class__.__name__})", file=sys.stderr)
        return None


def _deck_list(data):
    if isinstance(data, dict):
        data = data.get("decks") or data.get("precons") or []
    return data if isinstance(data, list) else []


def pick_decks(decks: list, per_cell: int = 0) -> list:
    """Decks to embed: every non-precon deck with a list, or up to `per_cell`
    per (color identity, bracket) cell when per_cell > 0.

    When capping, the best decks of each cell are kept (unflagged first, most
    popular commander first, one deck per commander before any repeats).
    """
    usable = [d for d in decks if isinstance(d, dict) and d.get("list") and not d.get("precon")]
    if per_cell <= 0:
        return usable
    cells = {}
    for d in usable:
        cells.setdefault((d.get("colors", ""), d.get("bracket")), []).append(d)
    out = []
    for key in sorted(cells, key=lambda k: (len(k[0]), k[0], k[1] or 0)):
        group = sorted(cells[key], key=lambda d: (bool(d.get("flags")), d.get("commander_rank") or 999,
                                                   str(d.get("id"))))
        firsts, repeats, seen = [], [], set()
        for d in group:
            k = tuple(d.get("commanders") or [])
            (repeats if k in seen else firsts).append(d)
            seen.add(k)
        out.extend((firsts + repeats)[:per_cell])
    return out


# ---------------------------------------------------------------- List packing
# Code alphabet: printable ASCII minus '"' and backslash (so codes sit in a plain
# Lua string) and '~' (the quantity escape). 91 symbols.
ALPHABET = "".join(chr(c) for c in range(33, 127) if chr(c) not in '"\\~')
QTY_ESC = "~"
LINE_RE = re.compile(r"^(\d+) (.+)$")


def list_lines(text: str):
    """(qty, string) per line; qty 0 = a literal line ('Commander', '', 'Deck')."""
    for line in text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n").split("\n"):
        m = LINE_RE.match(line)
        yield (int(m.group(1)), m.group(2)) if m else (0, line)


class ListPacker:
    """Shared dictionary + variable-length index codes.

    Dictionary entries are sorted by frequency. An index v is written as:
      v < k1                    one symbol
      v < k1 + k2*A             lead symbol in [k1, k1+k2) + 1 symbol
      otherwise                 lead symbol in [k1+k2, A) + 2 symbols
    A line with qty != 1 is prefixed by '~' and the qty written the same way.
    """

    def __init__(self, texts):
        freq = {}
        for t in texts:
            for _, s in list_lines(t):
                freq[s] = freq.get(s, 0) + 1
        self.words = sorted(freq, key=lambda w: (-freq[w], w))
        if any("\n" in w for w in self.words):
            raise SystemExit("list line contains a newline")
        self.index = {w: i for i, w in enumerate(self.words)}
        counts = [freq[w] for w in self.words]
        A = len(ALPHABET)
        best = None
        for k1 in range(1, A):
            for k2 in range(0, A - k1):
                k3 = A - k1 - k2
                if k1 + k2 * A + k3 * A * A < len(counts):
                    continue
                size = sum(counts[:k1]) + 2 * sum(counts[k1:k1 + k2 * A]) + 3 * sum(counts[k1 + k2 * A:])
                if best is None or size < best[0]:
                    best = (size, k1, k2)
        if best is None:
            raise SystemExit(f"too many distinct list lines to pack: {len(counts)}")
        _, self.k1, self.k2 = best

    def num(self, v: int) -> str:
        A, k1, k2 = len(ALPHABET), self.k1, self.k2
        if v < k1:
            return ALPHABET[v]
        v -= k1
        if v < k2 * A:
            return ALPHABET[k1 + v // A] + ALPHABET[v % A]
        v -= k2 * A
        if v >= (A - k1 - k2) * A * A:
            raise ValueError("value too large to pack")
        return ALPHABET[k1 + k2 + v // (A * A)] + ALPHABET[(v // A) % A] + ALPHABET[v % A]

    def encode(self, text: str) -> str:
        out = []
        for qty, s in list_lines(text):
            if qty != 1:
                out.append(QTY_ESC + self.num(qty))
            out.append(self.num(self.index[s]))
        return "".join(out)

    def decode(self, code: str) -> str:
        """Python twin of the Lua decoder, used to verify the build."""
        A, k1, k2 = len(ALPHABET), self.k1, self.k2
        val = {c: i for i, c in enumerate(ALPHABET)}
        i, lines = 0, []

        def read(i):
            v = val[code[i]]
            if v < k1:
                return v, i + 1
            if v < k1 + k2:
                return k1 + (v - k1) * A + val[code[i + 1]], i + 2
            return k1 + k2 * A + ((v - k1 - k2) * A + val[code[i + 1]]) * A + val[code[i + 2]], i + 3

        while i < len(code):
            qty = 1
            if code[i] == QTY_ESC:
                qty, i = read(i + 1)
            idx, i = read(i)
            lines.append(self.words[idx] if qty == 0 else f"{qty} {self.words[idx]}")
        return "\n".join(lines)

    def lua_header(self) -> dict:
        # words as a list, not one newline-joined string: TTS's Lua needs ~5 s to
        # split 20k lines at runtime (about 0.23 ms per piece, whatever the method),
        # while its compiler builds a table literal while the object loads.
        return {"alphabet": ALPHABET, "k1": self.k1, "k2": self.k2, "words": list(self.words)}


_HTW = None


def with_how_to_win(d: dict) -> dict:
    """Fill a missing how_to_win from data/how_to_win.json."""
    global _HTW
    if _HTW is None:
        _HTW = (_load(HOW_TO_WIN) if HOW_TO_WIN.exists() else None) or {}
    entry = _HTW.get(d.get("id"))
    if isinstance(entry, str):
        entry = {"win": entry}
    if entry and not d.get("how_to_win"):
        d = d | {"how_to_win": entry.get("win"), "backup": entry.get("backup")}
    return d


def trim_deck(d: dict) -> dict:
    d = with_how_to_win(d)
    # Drop empty values, but keep 0 (0 == False in Python, so test identity).
    def empty(v):
        return v is None or v is False or (isinstance(v, (str, list)) and len(v) == 0)
    return {k: d[k] for k in DECK_FIELDS if not empty(d.get(k))} | {"colors": d.get("colors", "")}


def trim_precon(p: dict) -> dict:
    p = with_how_to_win(p)
    return {k: p[k] for k in PRECON_FIELDS if p.get(k) not in (None, [], "")}


def selected(per_cell: int = 0) -> tuple[list, list]:
    """The decks and precons a build ships: embedded and published alike."""
    decks = pick_decks(_deck_list(_load(DECKS)) if DECKS.exists() else [], per_cell)
    precons = []
    if PRECONS.exists():
        precons = [p for p in _deck_list(_load(PRECONS)) if isinstance(p, dict) and isinstance(p.get("list"), str)]
    return decks, precons


def avg_for(decks: list, precons: list) -> dict | None:
    """The average-deck index, cut to commanders the build ships."""
    avg = _load(AVG_INDEX) if AVG_INDEX.exists() else None
    if not isinstance(avg, dict):
        return None
    wanted = {" + ".join(sorted(d.get("commanders") or [])) for d in decks + precons}
    return {k: v for k, v in avg.items() if k in wanted}


def embedded_data(per_cell: int = 0) -> dict:
    data = {"decks": [], "precons": [], "taxonomy": {}}
    decks, precons = selected(per_cell)
    tax = _load(TAXONOMY) if TAXONOMY.exists() else None
    if isinstance(tax, dict):
        data["taxonomy"] = {
            "strategies": [[k, v.get("label", k), v.get("tagline", "")] for k, v in tax.get("strategies", {}).items()],
            "vibes": [[k, v.get("label", k), v.get("tagline", "")] for k, v in tax.get("vibes", {}).items()],
        }
    packer = ListPacker([d["list"] for d in decks if isinstance(d.get("list"), str)] +
                        [p["list"] for p in precons])
    data["packed"] = packer.lua_header()

    def packed(entry: dict) -> dict:
        lst = entry.pop("list", None)
        if isinstance(lst, str):
            code = packer.encode(lst)
            if packer.decode(code) != "\n".join(f"{q} {w}" if q else w for q, w in list_lines(lst)):
                raise SystemExit(f"list packing round-trip failed for {entry.get('id')}")
            entry["l"] = code
        elif lst:
            entry["list"] = lst   # [{qty,name}] arrays pass through unpacked
        return entry

    data["decks"] = [packed(trim_deck(d)) for d in decks]
    data["precons"] = [packed(trim_precon(p)) for p in precons]
    # Sent with feedback so ratings can be tied to the data the player saw.
    data["version"] = data_version()
    avg = avg_for(decks, precons)
    if avg is not None:
        data["avg"] = avg
    return data


def write_online(per_cell: int = 0) -> dict:
    """The files a tablet fetches to update itself without being re-saved.

    version.json is tiny and fetched on every load; the other three only when
    its version differs from the tablet's built-in data. They hold exactly
    what embedded_data() embeds, as plain lists, one entry per line.
    """
    decks, precons = selected(per_cell)
    avg = avg_for(decks, precons) or {}
    out = OUT.parent
    write_min([trim_deck(d) for d in decks], out / "decks.min.json")
    write_min([trim_precon(p) for p in precons], out / "precons.min.json")
    write_min([{"id": k, "slug": v[0], "lists": v[1]} for k, v in sorted(avg.items())], out / "avg.min.json")
    info = {"version": data_version(), "decks": len(decks), "precons": len(precons), "avg": len(avg),
            "chart": BRACKET_CHART}
    (out / "version.json").write_text(json.dumps(info) + "\n", encoding="utf-8")
    return info


def coverage(decks: list) -> dict:
    cells = {}
    for d in decks:
        k = (d.get("colors", ""), d.get("bracket"))
        cells[k] = cells.get(k, 0) + 1
    return cells


def lua_long_string(s: str) -> str:
    level = 1
    # The closing bracket must not appear inside, nor be completed by the text's
    # own last characters ("x]=" + "]=]" would close one character early).
    while f"]{'=' * level}]" in s or s.endswith("]" + "=" * level):
        level += 1
    eq = "=" * level
    return f"[{eq}[{s}]{eq}]"


LUA_KEYWORDS = set("and break do else elseif end false for function goto if in local nil not or "
                   "repeat return then true until while".split())


def lua_literal(v) -> str:
    """Python data -> Lua table constructor source.

    The sample is embedded as Lua source, not JSON: TTS's JSON.decode needs
    ~14 s for ~500 KB, while the script compiler parses a table literal instantly.
    """
    if v is None:
        return "nil"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        if v != v or v in (float("inf"), float("-inf")):
            raise ValueError(f"can't embed {v!r}: Lua has no literal for it")
        return repr(v)
    if isinstance(v, str):
        if "\n" in v and "\r" not in v:
            # Lua drops a newline right after the opening bracket, so one is
            # always added; a string that itself starts with "\n" survives.
            return lua_long_string("\n" + v)
        out = []
        for ch in v:
            if ch in '"\\':
                out.append("\\" + ch)
            elif ch == "\n":
                out.append("\\n")
            elif ord(ch) < 32:
                out.append(f"\\{ord(ch):03d}")
            else:
                out.append(ch)
        return '"' + "".join(out) + '"'
    if isinstance(v, (list, tuple)):
        return "{" + ",".join(lua_literal(x) for x in v if x is not None) + "}"
    if isinstance(v, dict):
        parts = []
        for k, x in v.items():
            if x is None:
                continue
            # Bare keys only for ASCII identifiers (standard Lua rejects "ñ=");
            # the spaces keep "[ [=[...]=] ]" from reading as a long string.
            bare = k.isascii() and k.isidentifier() and k not in LUA_KEYWORDS
            lit = lua_literal(k)
            key = k if bare else f"[ {lit} ]" if lit.startswith("[") else f"[{lit}]"
            parts.append(f"{key}={lua_literal(x)}")
        return "{" + ",".join(parts) + "}"
    raise TypeError(f"can't embed {type(v).__name__}")


def embed(lua: str, data: dict) -> str:
    if EMBED_MARKER not in lua:
        raise SystemExit(f"marker not found in {LUA.relative_to(ROOT)}: {EMBED_MARKER}")
    return lua.replace(EMBED_MARKER, "local EMBEDDED_DATA = " + lua_literal(data), 1)


def write_min(decks: list, path: Path):
    """JSON array with exactly one deck per line: the format DATA_URL must serve.

    The tablet splits on newlines and decodes each line on its own (a few per
    frame), because decoding one multi-megabyte JSON string in TTS takes minutes.
    Written as ASCII; see the comment below.
    """
    # ASCII only (\uXXXX escapes): TTS's Lua patterns compare only a character's
    # low byte, so an emoji whose UTF-16 unit ends in 0A or 7B splits a line or
    # breaks brace matching.
    lines = (json.dumps(d, ensure_ascii=True, separators=(",", ":")) for d in decks)
    path.write_text("[\n" + ",\n".join(lines) + "\n]\n", encoding="utf-8")
    print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size / 1024:.0f} KB, {len(decks)} entries)")


def data_version() -> str:
    """A short hash of every input file: the same data always gives the same
    version, so rebuilding without data changes leaves the object unchanged."""
    import hashlib
    h = hashlib.sha256()
    for f in (DECKS, PRECONS, TAXONOMY, HOW_TO_WIN, AVG_INDEX):
        h.update(f.name.encode())
        h.update(f.read_bytes() if f.exists() else b"-")
    return "d" + h.hexdigest()[:10]


OUT = ROOT / "dist" / "DeckPicker.json"
# The Saved Objects thumbnail: TTS shows <name>.png beside <name>.json (256x256),
# a question mark without one. Made from assets/thumbnail.svg by tools/thumbnail.swift.
# The bracket chart tablets draw on their underside (served from this repo).
# A new chart gets a new file name: TTS caches images by URL.
BRACKET_CHART = "https://raw.githubusercontent.com/ZTGallagher/tts-deckpicker/main/assets/bracket-chart-2026-12-14.png"
THUMBNAIL = ROOT / "assets" / "DeckPicker.png"

SAVED_OBJECT_DIRS = [
    Path.home() / "Library/Tabletop Simulator/Saves/Saved Objects",          # macOS
    Path.home() / "Documents/My Games/Tabletop Simulator/Saves/Saved Objects",  # Windows
    Path.home() / ".local/share/Tabletop Simulator/Saves/Saved Objects",     # Linux
]


def build(data: dict) -> dict:
    lua = embed(LUA.read_text(encoding="utf-8"), data)
    tablet = {
        "GUID": "dp0001",
        "Name": "BlockSquare",
        "Transform": {
            "posX": 0, "posY": 1, "posZ": 0,
            "rotX": 0, "rotY": 180, "rotZ": 0,
            "scaleX": 14.54, "scaleY": 0.6, "scaleZ": 9.64,
        },
        "Nickname": "Deck Picker",
        "Description": "",
        "GMNotes": "",
        "ColorDiffuse": {"r": 0.20, "g": 0.25, "b": 0.33},
        "Locked": False,
        "Grid": True,
        "Snap": True,
        "Autoraise": True,
        "Sticky": True,
        "Tooltip": True,
        "LuaScript": lua,
        "LuaScriptState": "",
        "XmlUI": "",
    }
    return {
        "SaveName": "",
        "GameMode": "",
        "Gravity": 0.5,
        "PlayArea": 0.5,
        "Date": "",
        "Table": "",
        "Sky": "",
        "Note": "",
        "Rules": "",
        "XmlUI": "",
        "LuaScript": "",
        "LuaScriptState": "",
        "ObjectStates": [tablet],
        "TabStates": {},
        "VersionNumber": "",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--install", action="store_true", help="copy into TTS Saved Objects")
    ap.add_argument("--per-cell", type=int, default=0,
                    help="embed at most N decks per (color identity, bracket) cell (default 0 = all)")
    ap.add_argument("--decks", type=Path, default=None,
                    help="deck data to embed instead of data/decks.json")
    args = ap.parse_args()
    if args.decks:
        global DECKS
        DECKS = args.decks.resolve()

    data = embedded_data(args.per_cell)
    write_online(args.per_cell)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    obj = build(data)
    OUT.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    size = OUT.stat().st_size / 1024
    script_kb = len(obj["ObjectStates"][0]["LuaScript"].encode("utf-8")) / 1024
    cells = coverage(data["decks"])
    all_cells = coverage(pick_decks(_deck_list(_load(DECKS)) if DECKS.exists() else []))
    missing = sorted(set(all_cells) - set(cells))
    thin = min(cells.values()) if cells else 0
    print(f"wrote {OUT.relative_to(ROOT)} ({size:.0f} KB, script {script_kb:.0f} KB): "
          f"{len(data['decks'])} decks in {len(cells)} identity x bracket cells (min {thin} per cell), "
          f"{len(data['precons'])} precons, {len(data['packed']['words'])} distinct list lines")
    if missing:
        print(f"warning: cells with data but nothing embedded: {missing}", file=sys.stderr)

    if args.install:
        target = next((d for d in SAVED_OBJECT_DIRS if d.parent.is_dir()), None)
        if target is None:
            print("TTS Saves folder not found; copy dist/DeckPicker.json (and assets/DeckPicker.png, "
                  "renamed to sit beside it) manually", file=sys.stderr)
            return 1
        target.mkdir(exist_ok=True)
        shutil.copy2(OUT, target / "DeckPicker.json")
        if THUMBNAIL.exists():
            shutil.copy2(THUMBNAIL, target / "DeckPicker.png")
        print(f"installed to {target / 'DeckPicker.json'}" + (" (+ thumbnail)" if THUMBNAIL.exists() else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
