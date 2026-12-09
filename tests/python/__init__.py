"""Offline Python tests for the Deck Picker data pipeline and build.

    python3 -m unittest discover -s tests/python -t .

Importing this package puts runner/ and tools/ on sys.path and replaces every
network entry point with a guard that fails the test, so nothing here can
reach EDHREC, Archidekt, Spellbook or Scryfall. Tests that need responses
patch the module function they call (e.g. discover.edhrec) with fixtures.
"""
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for sub in ("runner", "tools"):
    p = str(ROOT / sub)
    if p not in sys.path:
        sys.path.insert(0, p)


def _offline(*args, **kwargs):
    raise AssertionError(f"test tried to use the network: {args[:1]!r}")


urllib.request.urlopen = _offline

import net  # noqa: E402  (runner/net.py; patched before any module binds its names)

net.request_json = _offline
net.is_cached = lambda *a, **k: False
