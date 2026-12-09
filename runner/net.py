"""Small, polite HTTP client for the discovery runner.

- Identifies itself with a real User-Agent (Scryfall/Spellbook/EDHREC etiquette).
- Rate-limits per host.
- Caches every response on disk under .cache/ so re-runs are free and offline.
"""
import hashlib
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache" / "http"
USER_AGENT = "tts-deckpicker-discovery/0.1 (+https://github.com/ZTGallagher/tts-deckpicker)"

# Minimum seconds between requests to the same host. A "host/path-prefix" key
# gives that part of a host its own, slower pace (longest match wins).
HOST_INTERVAL = {
    "json.edhrec.com": 0.25,
    "archidekt.com": 0.6,
    # Archidekt's deck search answers 429 (Retry-After: 60) after about ten
    # searches a minute; deck lists (/api/decks/<id>/) are fine at 0.6 s.
    "archidekt.com/api/decks/v3/": 7.0,
    "backend.commanderspellbook.com": 1.5,
    "mtgjson.com": 0.5,
    "api.scryfall.com": 0.12,
}
DEFAULT_INTERVAL = 1.0

# Hosts whose endpoints are expensive: never more than this many requests in flight.
# Spellbook's bracket estimate takes ~30 s and answers 429 to parallel callers.
HOST_CONCURRENCY = {"backend.commanderspellbook.com": 1}
_slots: dict[str, threading.Semaphore] = {}


def _slot(host: str) -> threading.Semaphore:
    with _global:
        return _slots.setdefault(host, threading.BoundedSemaphore(HOST_CONCURRENCY.get(host, 8)))

_locks: dict[str, threading.Lock] = {}
_last: dict[str, float] = {}
_global = threading.Lock()


def _pace_key(url: str) -> str:
    """The HOST_INTERVAL key that governs this URL."""
    u = urlparse(url)
    best = u.netloc
    for key in HOST_INTERVAL:
        if "/" in key and (u.netloc + u.path).startswith(key) and len(key) > len(best):
            best = key
    return best


def _wait_turn(host: str):
    with _global:
        lock = _locks.setdefault(host, threading.Lock())
    with lock:
        gap = HOST_INTERVAL.get(host, DEFAULT_INTERVAL)
        delta = time.monotonic() - _last.get(host, 0)
        if delta < gap:
            time.sleep(gap - delta)
        _last[host] = time.monotonic()


TRANSIENT = (429, 500, 502, 503, 504)


def _block(host: str, seconds: float):
    """Back off: no request to this host from any thread for `seconds`."""
    with _global:
        _last[host] = max(_last.get(host, 0), time.monotonic() + seconds)


def _cache_path(method: str, url: str, body: bytes | None) -> Path:
    key = hashlib.sha256(method.encode() + url.encode() + (body or b"")).hexdigest()
    return CACHE / key[:2] / f"{key}.json"


def is_cached(url: str, method: str = "GET", payload=None, max_age_days: float = 7) -> bool:
    """True if a non-transient response for this request is cached and fresh."""
    body = json.dumps(payload, sort_keys=True).encode() if payload is not None else None
    path = _cache_path(method, url, body)
    if not path.exists() or (time.time() - path.stat().st_mtime) >= max_age_days * 86400:
        return False
    try:
        return json.loads(path.read_text()).get("status") not in TRANSIENT
    except ValueError:
        return False


class HTTPError(Exception):
    def __init__(self, status: int, url: str):
        super().__init__(f"HTTP {status} for {url}")
        self.status = status


def request_json(url: str, method: str = "GET", payload=None, max_age_days: float = 7, retries: int = 6):
    body = json.dumps(payload, sort_keys=True).encode() if payload is not None else None
    path = _cache_path(method, url, body)
    if path.exists() and (time.time() - path.stat().st_mtime) < max_age_days * 86400:
        cached = json.loads(path.read_text())
        if cached.get("status") in TRANSIENT:
            path.unlink()  # old runs cached rate limits; retry them
        elif cached.get("status") != 200:
            raise HTTPError(cached["status"], url)
        else:
            return cached["data"]

    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    host = _pace_key(url)
    for attempt in range(retries):
        req = urllib.request.Request(url, data=body, method=method, headers=headers)
        try:
            with _slot(host):
                _wait_turn(host)
                with urllib.request.urlopen(req, timeout=120) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    status = 200
        except urllib.error.HTTPError as e:
            status = e.code
            data = None
            if status in TRANSIENT:
                if attempt < retries - 1:
                    retry_after = e.headers.get("Retry-After", "")
                    wait = float(retry_after) if retry_after.isdigit() else 2 ** attempt * 5
                    _block(host, wait)
                    continue
                raise HTTPError(status, url)  # transient: never cached
        except (urllib.error.URLError, TimeoutError):
            if attempt < retries - 1:
                time.sleep(2 ** attempt * 3)
                continue
            raise
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"status": status, "url": url, "data": data}))
        if status != 200:
            raise HTTPError(status, url)
        return data
    raise HTTPError(0, url)
