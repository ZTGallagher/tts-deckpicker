#!/usr/bin/env python3
"""Card table for the tablet's backup spawner: every card name in our lists ->
the Scryfall printing whose image to show, whether it has a back face, and the
tokens it makes.

    python3 runner/cards.py            # writes dist/cards.txt (Scryfall bulk data, cached 7 days)
    python3 runner/cards.py --check    # only report names that don't resolve

Normally the tablet spawns through rikrassen's importer. When that fails it
builds the deck itself (SPEC §3) and fetches this file once per session, from
the same place as the average decks. It is plain text, one card per line, so
the tablet finds a name with a plain string search instead of decoding a
megabyte of JSON (which takes TTS minutes):

    # header line
    Delver of Secrets\t6904ea2047da95a008739fdde260...\td\t\tInsectile Aberration
    Bitterblossom\tb9640cbf...\t\t55998d0d...
    *55998d0d...\tFaerie Rogue\t

card line:  name, Scryfall id without dashes, flags ('d' = double-faced: the
            back face becomes a second TTS state), token ids (comma-separated),
            and for double-faced cards the back face's name
token line: '*' + id, token name, flags

Names are written exactly as they appear in our lists (data/decks.json,
data/precons.json, dist/avg/*.json), so the tablet needs no normalization.

Images are never loaded from Scryfall: the tablet builds img.klrmngr.com
display/*.webp URLs from the id (SPEC §3). That mirror's large JPEGs miss recent
sets; its WebP copies (what rikrassen's server uses too) had every card we
sampled. The printing shown is the newest plain one (regular frame, paper, not
a promo) released at least MIRROR_LAG_DAYS ago, so a brand-new set never
outruns the mirror.
"""
import argparse
import datetime as dt
import gzip
import json
import re
import sys
import time
import unicodedata
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from net import USER_AGENT, request_json  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
BULK = ROOT / ".cache" / "bulk"
OUT = ROOT / "dist" / "cards.txt"
BULK_INDEX = "https://api.scryfall.com/bulk-data/default-cards"   # every English printing
MAX_AGE = 7 * 86400
MIRROR_LAG_DAYS = 30

DECKS = ROOT / "data" / "decks.json"
PRECONS = ROOT / "data" / "precons.json"
AVG = ROOT / "dist" / "avg"

# Layouts that are never a card in a Commander deck.
NOT_DECK_CARDS = {"art_series", "token", "double_faced_token", "emblem", "vanguard", "scheme"}
# Set types whose printings look like the card players know.
PLAIN_SET_TYPES = {"core", "expansion", "commander", "masters", "draft_innovation", "starter",
                   "duel_deck", "from_the_vault", "spellbook", "premium_deck", "planechase",
                   "archenemy", "arsenal", "token"}
FANCY_FRAMES = {"showcase", "extendedart", "inverted", "etched", "fullart"}
LINE_RE = re.compile(r"^(\d+)x? (.+)$")


def download_bulk() -> Path:
    """Scryfall's default-cards bulk file (every English printing), cached."""
    path = BULK / "default-cards.jsonl.gz"
    if path.exists() and time.time() - path.stat().st_mtime < MAX_AGE:
        return path
    meta = request_json(BULK_INDEX, max_age_days=1)
    url = meta.get("jsonl_download_uri") or meta["download_uri"]
    BULK.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    tmp = path.with_suffix(".part")
    with urllib.request.urlopen(req, timeout=600) as resp, open(tmp, "wb") as out:
        while chunk := resp.read(1 << 20):
            out.write(chunk)
    tmp.replace(path)
    return path


def is_dfc(card: dict) -> bool:
    """Two faces with an image each (transform, modal DFC, ...). Split, adventure
    and flip cards have one image and stay single-faced."""
    faces = card.get("card_faces") or []
    return not card.get("image_uris") and len(faces) >= 2 and all(f.get("image_uris") for f in faces[:2])


def slim(c: dict) -> dict:
    """The few fields this module reads (the full file is ~110k printings)."""
    faces = c.get("card_faces") or []
    return {
        "id": c["id"],
        "oracle_id": c.get("oracle_id") or (faces[0].get("oracle_id") if faces else None) or c["id"],
        "name": c["name"],
        "layout": c.get("layout"),
        "released": c.get("released_at") or "",
        "image": bool(c.get("image_uris") or (faces and faces[0].get("image_uris")))
                 and c.get("image_status") not in ("missing", "placeholder"),
        "digital": bool(c.get("digital")),
        "plain": (c.get("set_type") in PLAIN_SET_TYPES and c.get("set") != "plst"
                  and not c.get("promo") and not c.get("full_art") and not c.get("textless")
                  and c.get("border_color") in ("black", "white")
                  and not FANCY_FRAMES & set(c.get("frame_effects") or [])),
        "dfc": is_dfc(c),
        "back": faces[1].get("name", "") if is_dfc(c) else "",
        "tokens": [(p["id"], p.get("name") or "Token") for p in c.get("all_parts") or []
                   if p.get("component") == "token" and p.get("id") != c["id"]],
    }


def read_bulk(path: Path):
    """Slim records from a Scryfall bulk file (.jsonl, .jsonl.gz or a JSON array)."""
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as f:
        first = f.read(1)
        f.seek(0)
        if first == "[":
            for c in json.load(f):
                yield slim(c)
            return
        for line in f:
            if line.strip():
                yield slim(json.loads(line))


def fold(name: str) -> str:
    """Loose key: lowercase, accents and punctuation dropped."""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9/]+", "", s)


class CardIndex:
    """Picks one printing per card (per Oracle id) and looks list names up."""

    def __init__(self, printings, today: dt.date | None = None):
        cutoff = ((today or dt.date.today()) - dt.timedelta(days=MIRROR_LAG_DAYS)).isoformat()

        def rank(p):
            return (p["image"], not p["digital"], p["released"] <= cutoff, p["plain"], p["released"])

        self.best: dict[str, dict] = {}      # oracle id -> chosen printing
        self.oracle_of: dict[str, str] = {}  # printing id -> oracle id (to swap token printings)
        self.token_names: dict[str, str] = {}
        for p in printings:
            self.oracle_of[p["id"]] = p["oracle_id"]
            for tid, tname in p["tokens"]:
                self.token_names.setdefault(tid, tname)
            cur = self.best.get(p["oracle_id"])
            if cur is None or rank(p) > rank(cur):
                self.best[p["oracle_id"]] = p
        self.exact: dict[str, dict] = {}
        self.loose: dict[str, dict] = {}
        # Plain cards first, so a name shared with an Un-card or playtest card keeps the real one.
        for p in sorted(self.best.values(), key=lambda p: (not p["plain"], p["released"])):
            if p["layout"] in NOT_DECK_CARDS:
                continue
            faces = p["name"].split(" // ") if " // " in p["name"] else []
            for key in [p["name"], *faces]:
                self.exact.setdefault(key, p)
                self.exact.setdefault(key.lower(), p)
                self.loose.setdefault(fold(key), p)

    def resolve(self, name: str) -> dict | None:
        for key in (name, name.lower()):
            if key in self.exact:
                return self.exact[key]
        if " // " in name:                      # "A // B" in a list, "A" on Scryfall
            hit = self.resolve(name.split(" // ")[0])
            if hit:
                return hit
        return self.loose.get(fold(name))

    def token(self, printing_id: str) -> dict | None:
        """The chosen printing of the token a card links to (any printing of it)."""
        oid = self.oracle_of.get(printing_id)
        return self.best.get(oid) if oid else None

    def tokens(self, card: dict) -> list[tuple[str, str, bool]]:
        """(id, name, double-faced) of each distinct token the card makes."""
        out, seen = [], set()
        for tid, tname in card["tokens"]:
            t = self.token(tid)
            row = (t["id"], t["name"], t["dfc"]) if t else (tid, tname, False)
            if row[0] not in seen:
                seen.add(row[0])
                out.append(row)
        return out


def list_names(text: str):
    for line in text.replace("\r", "").split("\n"):
        m = LINE_RE.match(line.strip())
        if m:
            yield m.group(2).strip()


def all_list_names() -> set[str]:
    """Every card name in the deck pool, the precons and the average decks."""
    names: set[str] = set()

    def add(entries):
        for d in entries:
            if isinstance(d, dict) and isinstance(d.get("list"), str):
                names.update(list_names(d["list"]))

    if DECKS.exists():
        decks = json.loads(DECKS.read_text(encoding="utf-8"))
        add(decks if isinstance(decks, list) else decks.get("decks", []))
    if PRECONS.exists():
        p = json.loads(PRECONS.read_text(encoding="utf-8"))
        add(p if isinstance(p, list) else p.get("precons") or p.get("decks") or [])
    for f in sorted(AVG.glob("*.json")) if AVG.exists() else []:
        if f.name != "index.json":
            add(json.loads(f.read_text(encoding="utf-8")).get("lists", {}).values())
    return names


def hexid(uuid: str) -> str:
    return uuid.replace("-", "")


def build_table(names, index: CardIndex, source: str = "") -> tuple[str, list[str]]:
    """The cards.txt text, and the names that didn't resolve."""
    lines, missing, tokens = [], [], {}
    for name in sorted(names):
        c = index.resolve(name) if "\t" not in name and "\n" not in name else None
        if c is None:
            missing.append(name)
            continue
        toks = index.tokens(c)
        for tid, tname, tdfc in toks:
            tokens[tid] = (tname, tdfc)
        line = f"{name}\t{hexid(c['id'])}\t{'d' if c['dfc'] else ''}\t" + ",".join(hexid(t[0]) for t in toks)
        if c["dfc"] and c["back"]:
            line += "\t" + c["back"]
        lines.append(line)
    token_lines = [f"*{hexid(tid)}\t{tname}\t{'d' if tdfc else ''}"
                   for tid, (tname, tdfc) in sorted(tokens.items())]
    header = ("# Deck Picker card table v1 (runner/cards.py). name, Scryfall id, flags (d = double-faced), "
              "token ids, back face name; '*' lines are tokens: id, name, flags. " + source).rstrip()
    return header + "\n" + "\n".join(lines + token_lines) + "\n", missing


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--bulk", type=Path, help="use this Scryfall bulk file instead of downloading")
    ap.add_argument("--check", action="store_true", help="report unresolved names, write nothing")
    args = ap.parse_args()

    path = args.bulk or download_bulk()
    index = CardIndex(read_bulk(path))
    names = all_list_names()
    text, missing = build_table(names, index, f"Source: Scryfall {path.name}.")
    if missing:
        print(f"{len(missing)} names not found on Scryfall: {', '.join(missing[:20])}", file=sys.stderr)
    if args.check:
        return 1 if missing else 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)} ({len(text.encode()) / 1024:.0f} KB): "
          f"{len(names) - len(missing)} of {len(names)} names, {text.count(chr(10) + '*')} tokens")
    return 0


if __name__ == "__main__":
    sys.exit(main())
