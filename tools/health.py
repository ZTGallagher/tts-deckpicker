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

Every warning or failure prints a "->" line with the likely cause and what to
run next (see HINTS). The checks only read: nothing here changes anything.

The service URL is read from src/deckpicker.lua (feedbackBase) unless --url is given.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LUA = ROOT / "src" / "deckpicker.lua"
BUILT = ROOT / "dist" / "DeckPicker.json"
WORKER = ROOT / "worker"
RAW = "https://raw.githubusercontent.com/ZTGallagher/tts-deckpicker/main/"
IMPORTER = "https://importer.rikrassen.com/"
DB_NAME = "deckpicker-feedback"
UA = "deckpicker-health/1"
STATUS_PAGE = "https://www.cloudflarestatus.com"

# Cloudflare free plan, per day (https://developers.cloudflare.com/d1/platform/limits/).
D1_FREE = {"rows_read_24h": 5_000_000, "rows_written_24h": 100_000}
D1_FREE_STORAGE = 5 * 1024**3

OK, WARN, FAIL, SKIP = "ok", "warn", "FAIL", "skip"
results: list[dict] = []

# What to do next, per failure. Every `task ...` named here must exist in
# Taskfile.yml (tests/python/test_health.py checks).
HINTS = {
    # --- reaching a host at all
    "tls": "The HTTPS certificate isn't ready. Normal for a few minutes after a workers.dev subdomain "
           "is created or renamed: wait 5-15 min and rerun. If it persists, check " + STATUS_PAGE,
    "dns": "The address doesn't resolve. Check your internet connection; if that's fine, the "
           "workers.dev subdomain may have been renamed in the Cloudflare dashboard (then update "
           "feedbackBase in src/deckpicker.lua, `task build`, push).",
    "timeout": "No answer within the time limit. Your network or Cloudflare is slow: rerun, and check "
               + STATUS_PAGE,
    "refused": "The connection was refused. Usually a local network problem (VPN, firewall, proxy).",
    "no_answer": "No HTTP answer. Check your internet connection and rerun.",
    # --- the service
    "no_url": "Set `local feedbackBase = 'https://...'` in src/deckpicker.lua, or pass --url.",
    "not_found": "Nothing is deployed at this address: the Worker was deleted (`task cf:down`) or "
                 "renamed. `task health:all` shows Cloudflare's view; `task cf:up` brings it back.",
    "paused": "The service is paused on purpose (`task cf:pause`): ratings and recent-deck memory are "
              "off, spawning still works. `task cf:resume` turns it back on.",
    "daily_limit": "The free plan's daily request limit is used up (Cloudflare error 1027). It resets "
                   "at 00:00 UTC. If that's unexpected, `task cf:stats` and `task cf:logs` show who is "
                   "calling; `task cf:pause` stops it.",
    "rate_limited": "Cloudflare is rate-limiting this address (error 1015 / HTTP 429). Wait a minute and "
                    "rerun; if players hit it too, `task cf:logs`.",
    "worker_crash": "The Worker crashed (HTTP 500 / Cloudflare 1101-1102), most likely a bad deploy. "
                    "`task cf:logs` shows the error while you rerun; `task cf:rollback` restores the "
                    "previous version.",
    "unexpected": "Unexpected reply. `task cf:logs` shows what the service saw; `task health:all` checks "
                  "Cloudflare's side.",
    "slow": "Slow, but answering. Rerun; if it stays slow, check " + STATUS_PAGE,
    "db_old": "This deploy predates the database check: `task cf:deploy`.",
    "db_down": "The Worker is up but its database isn't answering. Check " + STATUS_PAGE + " (D1); "
               "`task health:all` shows whether the database still exists (if it was deleted, recreate "
               "it per worker/README.md and restore the newest file in backups/).",
    # --- export
    "auth_open": "SECURITY: ratings download without the token. A deploy broke the check: "
                 "`task cf:rollback` now, then fix and redeploy.",
    "token_short": "EXPORT_TOKEN is shorter than 32 characters, so it can't be the real one: copy it "
                   "again from your password manager.",
    "token_wrong": "The service has a different EXPORT_TOKEN (it was replaced, or this shell has an old "
                   "value). Use the newest one from your password manager; to replace it: "
                   "`cd worker && openssl rand -hex 32 | tee /dev/tty | npx wrangler secret put EXPORT_TOKEN`.",
    # --- GitHub
    "gh_missing": "Not on GitHub's main branch. Push (`git push`) and check the repo is still public. "
                  "If you pushed in the last few minutes, GitHub's file cache may lag: rerun shortly.",
    "gh_invalid": "The published dist/DeckPicker.json isn't a valid TTS object. `task build`, check it "
                  "loads in TTS (`task test:tts`), commit and push.",
    "gh_rebuild": "This checkout's data changed since the last build: `task build`, then commit and push.",
    "gh_push": "This checkout's build isn't on GitHub yet: commit dist/DeckPicker.json and push. If you "
               "just pushed, GitHub's file cache can lag a few minutes.",
    "gh_base": "The published tablet points at a different feedback service: `task build`, commit, push.",
    "avg_index": "dist/avg/index.json isn't on GitHub: commit dist/avg and push.",
    "avg_file": "The index lists an average-deck file GitHub doesn't have: `task data:averages`, then "
                "`task build`, commit dist/avg and push.",
    # --- importer
    "importer": "The deck importer is a third-party service: players can't spawn decks until it's back, "
                "and nothing on our side fixes it. Check again later.",
    # --- Cloudflare
    "cf_login": "`task cf:login` (opens a browser), then rerun.",
    "cf_secrets": "Missing secrets make the service refuse requests. `task cf:up` creates any that are "
                  "missing (a new HASH_SALT makes past raters look new).",
    "cf_migrate": "`task cf:migrate` applies them (`task cf:backup` first if you want a safety copy).",
    "cf_db": "The database can't be queried. `cd worker && npx wrangler d1 list` shows whether it exists; "
             "if it was deleted, recreate it per worker/README.md and restore from backups/.",
    "cf_usage": "Heavy use for the free plan. `task cf:stats` and `task cf:logs` show the traffic; "
                "`task cf:pause` stops it if it's abuse.",
    "cf_cli": "wrangler failed; rerun with `task health:all`, or run the wrangler command by hand in worker/.",
}


def report(check: str, status: str, detail: str, hint: str | None = None) -> None:
    results.append({"check": check, "status": status, "detail": detail,
                    "hint": HINTS[hint] if hint else None})


def service_url() -> str:
    m = re.search(r"^local feedbackBase = '([^']*)'", LUA.read_text(), re.M)
    return m.group(1) if m else ""


@dataclass
class Resp:
    code: int          # HTTP status; 0 = no HTTP answer
    body: bytes
    secs: float
    error: str | None = None   # tls | dns | timeout | refused | no_answer, when code == 0

    def json(self):
        try:
            return json.loads(self.body)
        except ValueError:
            return None

    def cf_error(self) -> int | None:
        """Cloudflare's own error code (e.g. 1027) from its error pages."""
        m = re.search(rb"error code:?\s*(\d{4})", self.body, re.I)
        return int(m.group(1)) if m else None


def classify(exc: BaseException) -> str:
    """Why a request got no HTTP answer at all."""
    reason = getattr(exc, "reason", exc)
    text = str(reason).lower()
    if isinstance(reason, (ssl.SSLError, ssl.CertificateError)) or "ssl" in text or "certificate" in text:
        return "tls"
    if isinstance(reason, socket.gaierror) or "nodename" in text or "name or service" in text \
            or "getaddrinfo" in text:
        return "dns"
    if isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in text:
        return "timeout"
    if isinstance(reason, ConnectionRefusedError) or "refused" in text:
        return "refused"
    return "no_answer"


def fetch(url: str, headers: dict | None = None, timeout: float = 15) -> Resp:
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return Resp(r.status, r.read(), time.monotonic() - t0)
    except urllib.error.HTTPError as e:
        return Resp(e.code, e.read(), time.monotonic() - t0)
    except Exception as e:  # DNS, TLS, timeout, refused
        return Resp(0, str(e).encode(), time.monotonic() - t0, classify(e))


def why_failed(r: Resp) -> str:
    """The HINTS key for a service reply that isn't a plain 200."""
    if r.code == 0:
        return r.error or "no_answer"
    cf = r.cf_error()
    data = r.json() or {}
    if cf == 1027:
        return "daily_limit"
    if cf == 1015 or r.code == 429:
        return "rate_limited"
    if r.code == 503 and data.get("error") == "paused":
        return "paused"
    if cf in (1101, 1102) or r.code == 500:
        return "worker_crash"
    # No Worker at this address: Cloudflare's 1042 page (our Worker's own 404s are JSON).
    if cf == 1042 or (r.code == 404 and not data):
        return "not_found"
    return "unexpected"


def short(r: Resp) -> str:
    if r.code == 0:
        return f"no answer ({r.error}): {r.body.decode(errors='replace')[:100]}"
    cf = r.cf_error()
    return f"HTTP {r.code}" + (f" (Cloudflare error {cf})" if cf else "")


def check_service(url: str) -> None:
    if not url:
        report("service", FAIL, "no feedbackBase in src/deckpicker.lua and no --url", "no_url")
        return
    r = fetch(url + "/health")
    if r.code != 200:
        report("service", FAIL, f"{url}/health -> {short(r)}", why_failed(r))
        return
    if (r.json() or {}).get("paused"):
        report("service", WARN, f"{url} answers, but is paused", "paused")
    elif r.secs >= 2:
        report("service", WARN, f"{url} answers in {r.secs * 1000:.0f} ms", "slow")
    else:
        report("service", OK, f"{url} answers in {r.secs * 1000:.0f} ms")

    r = fetch(url + "/health?db=1")
    db = (r.json() or {}).get("db")
    if db is True:
        report("database", OK, "the service reaches its database")
    elif db is None and r.code == 200:
        report("database", WARN, "this deploy doesn't report database health", "db_old")
    elif db is False:
        report("database", FAIL, "the service can't reach its database", "db_down")
    else:
        report("database", FAIL, f"database check -> {short(r)}", why_failed(r))


def check_export(url: str) -> None:
    if not url:
        return
    r = fetch(url + "/export?limit=1")
    if r.code == 401:
        report("auth", OK, "export refuses requests without the token")
    elif r.code == 200:
        report("auth", FAIL, "export answers WITHOUT the token", "auth_open")
    else:
        report("auth", FAIL, f"export without a token -> {short(r)}", why_failed(r))

    token = os.environ.get("EXPORT_TOKEN", "")
    if not token:
        report("export", SKIP, "set EXPORT_TOKEN to also check an authorized export")
        return
    r = fetch(url + "/export?limit=1", {"Authorization": f"Bearer {token}"})
    if r.code == 200:
        report("export", OK, "authorized export works")
    elif r.code == 401:
        report("export", FAIL, "the service rejects this EXPORT_TOKEN",
               "token_short" if len(token) < 32 else "token_wrong")
    else:
        report("export", FAIL, f"authorized export -> {short(r)}", why_failed(r))


def local_data_version() -> str | None:
    """The version this checkout's data would build to."""
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import build_object  # noqa: PLC0415
        return build_object.data_version()
    except Exception:
        return None


def built_data_version() -> str | None:
    """The version inside this checkout's dist/DeckPicker.json."""
    try:
        m = re.search(r'\bversion="([^"]+)"', BUILT.read_text(encoding="utf-8"))
        return m.group(1) if m else None
    except OSError:
        return None


def check_github(url: str) -> None:
    r = fetch(RAW + "dist/DeckPicker.json", timeout=30)
    if r.code != 200:
        report("github", FAIL, f"published tablet -> {short(r)}",
               "gh_missing" if r.code == 404 else (r.error or "no_answer") if r.code == 0 else "unexpected")
        return
    try:
        script = json.loads(r.body)["ObjectStates"][0]["LuaScript"]
    except (ValueError, KeyError, IndexError, TypeError):
        report("github", FAIL, "published tablet isn't a valid saved object", "gh_invalid")
        return
    report("github", OK, f"published tablet downloads ({len(r.body) // 1024} KB, {r.secs:.1f} s)")

    published = re.search(r'\bversion="([^"]+)"', script)
    published = published.group(1) if published else "(none)"
    local, built = local_data_version(), built_data_version()
    if local and built and built != local:
        report("github data", WARN, f"this checkout's data ({local}) is newer than its build ({built})",
               "gh_rebuild")
    elif local and published != local:
        report("github data", WARN, f"published data {published} != this checkout's {local}", "gh_push")
    else:
        report("github data", OK, f"published data version {published} matches this checkout")
    r = fetch(RAW + "dist/version.json")
    online = (r.json() or {}).get("version") if r.code == 200 else None
    if online != published:
        report("online data", WARN, f"published version.json says {online or r.code}, the published tablet "
               f"{published}: tablets would download data that doesn't match their own", "gh_push")
    else:
        report("online data", OK, f"version.json matches the published tablet ({online})")
    base = re.search(r"^local feedbackBase = '([^']*)'", script, re.M)
    if url and base and base.group(1) != url:
        report("github data", WARN, f"published tablet sends feedback to {base.group(1) or '(nowhere)'}, "
               f"not {url}", "gh_base")

    r = fetch(RAW + "dist/avg/index.json")
    if r.code != 200:
        report("averages", FAIL, f"average index -> {short(r)}", "avg_index" if r.code == 404 else r.error or "unexpected")
        return
    index = r.json() or {}
    if not index:
        report("averages", FAIL, "the published average index is empty or invalid", "avg_index")
        return
    slug = next(iter(index.values()))[0]
    r = fetch(f"{RAW}dist/avg/{slug}.json")
    if r.code == 200:
        report("averages", OK, f"{len(index)} commanders indexed; sample {slug}.json downloads")
    else:
        report("averages", FAIL, f"sample {slug}.json -> {short(r)}", "avg_file")


def check_importer() -> None:
    r = fetch(IMPORTER)
    if r.code == 0:
        report("importer", FAIL, f"{IMPORTER} -> {short(r)}", "importer")
    elif r.code >= 500:
        report("importer", WARN, f"{IMPORTER} -> {short(r)}", "importer")
    else:
        report("importer", OK, f"{IMPORTER} answers ({r.code}, {r.secs * 1000:.0f} ms)")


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
    if code == 127:
        report("cloudflare", FAIL, "npx not found", "cf_cli")
        return
    if code != 0 or "not authenticated" in out.lower():
        report("cloudflare", FAIL, "wrangler isn't logged in", "cf_login")
        return
    try:
        deps = wrangler_json("deployments", "list")
        last = deps[-1] if isinstance(deps, list) and deps else {}
        if last:
            report("cf deploy", OK, f"last deployed {last.get('created_on', '?')[:19].replace('T', ' ')} UTC")
        else:
            report("cf deploy", FAIL, "no deployments: the Worker doesn't exist", "not_found")
    except Exception as e:
        report("cf deploy", WARN, f"couldn't list deployments: {e}",
               "not_found" if "not found" in str(e).lower() else "cf_cli")

    try:
        names = {s.get("name") for s in wrangler_json("secret", "list", flag="--format=json")}
        missing = {"HASH_SALT", "EXPORT_TOKEN"} - names
        if missing:
            report("cf secrets", FAIL, f"missing: {', '.join(sorted(missing))}", "cf_secrets")
        else:
            report("cf secrets", OK, "HASH_SALT and EXPORT_TOKEN are set")
    except Exception as e:
        report("cf secrets", WARN, f"couldn't list secrets: {e}", "cf_cli")

    code, out = wrangler("d1", "migrations", "list", DB_NAME, "--remote")
    if code != 0:
        report("cf migrations", WARN, "couldn't list migrations", "cf_db" if "not found" in out.lower() else "cf_cli")
    elif "No migrations to apply" in out:
        report("cf migrations", OK, "all migrations applied")
    else:
        pending = re.findall(r"(\d{4}_[\w-]+\.sql)", out)
        report("cf migrations", FAIL, f"not applied: {', '.join(pending) or '(see wrangler output)'}",
               "cf_migrate")

    try:
        rows = wrangler_json("d1", "execute", DB_NAME, "--remote", "--command",
                             "SELECT (SELECT COUNT(*) FROM feedback) AS feedback, "
                             "(SELECT COUNT(*) FROM spawns) AS spawns, "
                             "(SELECT COUNT(*) FROM raters) AS raters")
        r = rows[0]["results"][0]
        report("cf data", OK, f"{r['feedback']} ratings, {r['spawns']} spawns logged, {r['raters']} raters")
    except Exception as e:
        report("cf data", FAIL, f"couldn't query the database: {e}", "cf_db")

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
        report("cf usage", status, f"last 24 h: {', '.join(parts)} ({worst:.1%} of the free plan's daily cap)",
               "cf_usage" if status != OK else None)
    except Exception as e:
        report("cf usage", WARN, f"couldn't read database usage: {e}", "cf_cli")


def render(rows: list[dict]) -> str:
    mark = {OK: "  ok  ", WARN: " warn ", FAIL: " FAIL ", SKIP: " skip "}
    out = []
    for r in rows:
        out.append(f"{mark[r['status']]} {r['check']:<14} {r['detail']}")
        if r.get("hint") and r["status"] != OK:
            out.append(f"{'':21}-> {r['hint']}")
    return "\n".join(out)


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

    print(json.dumps(results, indent=2) if args.json else render(results))
    statuses = {r["status"] for r in results}
    return 1 if FAIL in statuses else 2 if WARN in statuses else 0


if __name__ == "__main__":
    sys.exit(main())
