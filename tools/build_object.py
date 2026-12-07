#!/usr/bin/env python3
"""Wrap src/deckpicker.lua into a Tabletop Simulator saved object.

    python3 tools/build_object.py            # writes dist/DeckPicker.json
    python3 tools/build_object.py --install  # also copies it into TTS's Saved Objects folder
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LUA = ROOT / "src" / "deckpicker.lua"
OUT = ROOT / "dist" / "DeckPicker.json"

SAVED_OBJECT_DIRS = [
    Path.home() / "Library/Tabletop Simulator/Saves/Saved Objects",          # macOS
    Path.home() / "Documents/My Games/Tabletop Simulator/Saves/Saved Objects",  # Windows
    Path.home() / ".local/share/Tabletop Simulator/Saves/Saved Objects",     # Linux
]


def build() -> dict:
    lua = LUA.read_text(encoding="utf-8")
    tablet = {
        "GUID": "dp0001",
        "Name": "BlockSquare",
        "Transform": {
            "posX": 0, "posY": 1, "posZ": 0,
            "rotX": 0, "rotY": 180, "rotZ": 0,
            "scaleX": 10.0, "scaleY": 0.6, "scaleZ": 7.2,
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
    args = ap.parse_args()

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(build(), indent=2), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")

    if args.install:
        target = next((d for d in SAVED_OBJECT_DIRS if d.parent.is_dir()), None)
        if target is None:
            print("TTS Saves folder not found; copy dist/DeckPicker.json manually", file=sys.stderr)
            return 1
        target.mkdir(exist_ok=True)
        shutil.copy2(OUT, target / "DeckPicker.json")
        print(f"installed to {target / 'DeckPicker.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
