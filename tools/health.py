#!/usr/bin/env python3
"""Health check for everything the Deck Picker depends on at runtime.

    python3 tools/health.py                 # public checks: service, GitHub files, importer
    python3 tools/health.py --cloudflare    # also Cloudflare's view (needs `wrangler login`)
    python3 tools/health.py --json          # machine-readable

Exit code: 0 all good, 1 something failed, 2 only warnings.

Checks, in order:
  service    GET /health answers, and its database answers (/health?db=1)
  auth       GET /export without a token is refused (401)
  export     GET /export with $EXPORT_TOKEN works (skipped if the variable isn't set)
  github     the published tablet, average index and one average file download;
             the published tablet's data matches this checkout's build
  importer   the deck importer the tablet spawns through answers at all
  cloudflare (--cloudflare) latest deploy, both secrets set, migrations applied,
             row counts, and the last 24 h of database use against the free plan

The service URL is read from src/deckpicker.lua (feedbackBase) unless --url is given.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LUA = ROOT / "src" / "deckpicker.lua"
WORKER = ROOT / "worker"
RAW = "https://raw.githubusercontent.com/ZTGallagher/tts-deckpicker/main/"
IMPORTER = "https://importer.rikrassen.com/"
DB_NAME = "deckpicker-feedback"
UA = "deckpicker-health/1"

# Cloudflare free plan, per day (https://developers.cloudflare.com/d1/platform/limits/).
D1_FREE = {"rows_read_24h": 5_000_000, "rows_written_24h": 100_000}
D1_FREE_STORAGE = 5 * 1024**3

OK, WARN, FAIL, SKIP = "ok", "warn", "FAIL", "skip"
results: list[dict] = []


def report(check: str, status: str, detail: str) -> None:
    results.append({"check": check, "status": status, "detail": detail})


def service_url() -> str:
    m = re.search(r"^local feedbackBase = '([^']*)'", LUA.read_text(), re.M)
    return m.group(1) if m else ""


def fetch(url: str, headers: dict | None = None, timeout: float = 15) -> tuple[int, bytes, float]:
    """(status, body, seconds). Status 0 means no HTTP answer at all."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), time.monotonic() - t0
    except urllib.error.HTTPError as e:
        return e.code, e.read(), time.monotonic() - t0
    except Exception as e:  # DNS, TLS, timeout
        return 0, str(e).encode(), time.monotonic() - t0


def check_service(url: str) -> None:
    if not url:
        report("service", FAIL, "no feedbackBase in src/deckpicker.lua and no --url")
        return
    code, body, secs = fetch(url + "/health")
    if code != 200:
        report("service", FAIL, f"{url}/health -> {code or body.decode(errors='replace')[:120]}")
        return
    report("service", OK if secs < 2 else WARN, f"{url} answers in {secs * 1000:.0f} ms")

    code, body, _ = fetch(url + "/health?db=1")
    try:
        db = json.loads(body).get("db")
    except ValueError:
        db = None
    if db is True:
        report("database", OK, "the service reaches its database")
    elif db is None:
        report("database", WARN, "this deploy doesn't report database health yet (redeploy the worker)")
    else:
        report("database", FAIL, f"the service can't reach its database: {body.decode(errors='replace')[:200]}")


def check_export(url: str) -> None:
    if not url:
        return
    code, _, _ = fetch(url + "/export?limit=1")
    report("auth", OK if code == 401 else FAIL,
           "export refuses requests without the token" if code == 401 else f"export without a token -> {code}")
    token = os.environ.get("EXPORT_TOKEN", "")
    if not token:
        report("export", SKIP, "set EXPORT_TOKEN to also check an authorized export")
        return
    code, body, _ = fetch(url + "/export?limit=1", {"Authorization": f"Bearer {token}"})
    if code == 200:
        report("export", OK, "authorized export works")
    else:
        report("export", FAIL, f"authorized export -> {code} (wrong token?)")


def local_data_version() -> str | None:
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import build_object  # noqa: PLC0415
        return build_object.data_version()
    except Exception:
        return None


def check_github(url: str) -> None:
    code, body, secs = fetch(RAW + "dist/DeckPicker.json", timeout=30)
    if code != 200:
        report("github", FAIL, f"published tablet -> {code}")
        return
    try:
        script = json.loads(body)["ObjectStates"][0]["LuaScript"]
    except (ValueError, KeyError, IndexError):
        report("github", FAIL, "published tablet isn't a valid saved object")
        return
    report("github", OK, f"published tablet downloads ({len(body) // 1024} KB, {secs:.1f} s)")

    published = re.search(r'\bversion="([^"]+)"', script)
    published = published.group(1) if published else "(none)"
    local = local_data_version()
    if local and published != local:
        report("github data", WARN, f"published data {published} != this checkout's {local} (unpushed build?)")
    else:
        report("github data", OK, f"published data version {published} matches this checkout")
    base = re.search(r"^local feedbackBase = '([^']*)'", script, re.M)
    if url and base and base.group(1) != url:
        report("github data", WARN, f"published tablet sends feedback to {base.group(1) or '(nowhere)'}, not {url}")

    code, body, _ = fetch(RAW + "dist/avg/index.json")
    if code != 200:
        report("averages", FAIL, f"average index -> {code}")
        return
    index = json.loads(body)
    slug = next(iter(index.values()))[0]
    code, _, _ = fetch(f"{RAW}dist/avg/{slug}.json")
    report("averages", OK if code == 200 else FAIL,
           f"{len(index)} commanders indexed; sample {slug}.json -> {code}")


def check_importer() -> None:
    code, body, secs = fetch(IMPORTER)
    if code == 0:
        report("importer", FAIL, f"{IMPORTER} unreachable: {body.decode(errors='replace')[:120]}")
    elif code >= 500:
        report("importer", WARN, f"{IMPORTER} -> {code}")
    else:
        report("importer", OK, f"{IMPORTER} answers ({code}, {secs * 1000:.0f} ms)")


def wrangler(*args: str) -> tuple[int, str]:
    npx = shutil.which("npx")
    if not npx:
        return 127, "npx not found"
    p = subprocess.run([npx, "--no-install", "wrangler", *args], cwd=WORKER, capture_output=True,
                       text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


def wrangler_json(*args: str, flag: str = "--json"):
    code, out = wrangler(*args, flag)
    if code != 0:
        raise RuntimeError(out.strip().splitlines()[-1] if out.strip() else f"exit {code}")
    start = min((i for i in (out.find("["), out.find("{")) if i >= 0), default=-1)
    return json.loads(out[start:])


def check_cloudflare() -> None:
    code, out = wrangler("whoami")
    if code != 0 or "not authenticated" in out.lower():
        report("cloudflare", FAIL, "wrangler isn't logged in: run `task cf:login`")
        return
    try:
        deps = wrangler_json("deployments", "list")
        last = deps[-1] if isinstance(deps, list) and deps else {}
        report("cf deploy", OK, f"last deployed {last.get('created_on', '?')[:19].replace('T', ' ')} UTC")
    except Exception as e:
        report("cf deploy", WARN, f"couldn't list deployments: {e}")

    try:
        names = {s.get("name") for s in wrangler_json("secret", "list", flag="--format=json")}
        missing = {"HASH_SALT", "EXPORT_TOKEN"} - names
        report("cf secrets", FAIL if missing else OK,
               f"missing: {', '.join(sorted(missing))}" if missing else "HASH_SALT and EXPORT_TOKEN are set")
    except Exception as e:
        report("cf secrets", WARN, f"couldn't list secrets: {e}")

    code, out = wrangler("d1", "migrations", "list", DB_NAME, "--remote")
    if code != 0:
        report("cf migrations", WARN, "couldn't list migrations")
    elif "No migrations to apply" in out:
        report("cf migrations", OK, "all migrations applied")
    else:
        pending = re.findall(r"(\d{4}_[\w-]+\.sql)", out)
        report("cf migrations", FAIL, f"not applied: {', '.join(pending) or 'see `task cf:migrate`'}")

    try:
        rows = wrangler_json("d1", "execute", DB_NAME, "--remote", "--command",
                             "SELECT (SELECT COUNT(*) FROM feedback) AS feedback, "
                             "(SELECT COUNT(*) FROM spawns) AS spawns, "
                             "(SELECT COUNT(*) FROM raters) AS raters")
        r = rows[0]["results"][0]
        report("cf data", OK, f"{r['feedback']} ratings, {r['spawns']} spawns logged, {r['raters']} raters")
    except Exception as e:
        report("cf data", FAIL, f"couldn't query the database: {e}")

    try:
        info = wrangler_json("d1", "info", DB_NAME)
        parts, worst = [], 0.0
        for key, limit in D1_FREE.items():
            used = int(info.get(key) or 0)
            worst = max(worst, used / limit)
            parts.append(f"{key.replace('_24h', '').replace('_', ' ')} {used:,}/{limit:,}")
        size = int(info.get("database_size") or 0)
        worst = max(worst, size / D1_FREE_STORAGE)
        parts.append(f"size {size / 1024:.0f} KB")
        status = FAIL if worst >= 0.9 else WARN if worst >= 0.5 else OK
        report("cf usage", status, f"last 24 h: {', '.join(parts)} ({worst:.1%} of the free plan's daily cap)")
    except Exception as e:
        report("cf usage", WARN, f"couldn't read database usage: {e}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--url", help="service URL (default: feedbackBase in src/deckpicker.lua)")
    ap.add_argument("--cloudflare", action="store_true", help="also check Cloudflare via wrangler")
    ap.add_argument("--json", action="store_true", help="print results as JSON")
    args = ap.parse_args()

    url = (args.url or service_url()).rstrip("/")
    check_service(url)
    check_export(url)
    check_github(url)
    check_importer()
    if args.cloudflare:
        check_cloudflare()

    if args.json:
        print(json.dumps(results, indent=2))
    else:
        mark = {OK: "  ok  ", WARN: " warn ", FAIL: " FAIL ", SKIP: " skip "}
        for r in results:
            print(f"{mark[r['status']]} {r['check']:<14} {r['detail']}")
    statuses = {r["status"] for r in results}
    return 1 if FAIL in statuses else 2 if WARN in statuses else 0


if __name__ == "__main__":
    sys.exit(main())
