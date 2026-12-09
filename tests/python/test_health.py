"""tools/health.py: each failure is told apart and gets the right next step.

Every scenario fakes the replies (health.fetch / health.wrangler), so nothing
here touches the network or Cloudflare.
"""
import json
import re
import socket
import ssl
import unittest
import urllib.error
from unittest import mock

import health
from tests.python import ROOT

URL = "https://svc.test"
GOOD_SCRIPT = "local feedbackBase = '" + URL + "'\nlocal EMBEDDED_DATA = {version=\"dVERSION\"}"


def resp(code=200, body=b"", secs=0.1, error=None):
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode()
    elif isinstance(body, str):
        body = body.encode()
    return health.Resp(code, body, secs, error)


def tablet(script=GOOD_SCRIPT):
    return resp(200, {"ObjectStates": [{"LuaScript": script}]})


class Scenario(unittest.TestCase):
    """Runs checks against a table of fake replies, keyed by URL suffix."""

    def setUp(self):
        health.results.clear()
        self.replies = {}
        patcher = mock.patch.object(health, "fetch", side_effect=self._fetch)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name, value in (("local_data_version", "dVERSION"), ("built_data_version", "dVERSION")):
            p = mock.patch.object(health, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def _fetch(self, url, headers=None, timeout=15):
        for suffix in sorted(self.replies, key=len, reverse=True):   # longest match wins
            if url.endswith(suffix):
                r = self.replies[suffix]
                return r(headers) if callable(r) else r
        raise AssertionError(f"unexpected fetch {url}")

    def result(self, check):
        found = [r for r in health.results if r["check"] == check]
        self.assertTrue(found, f"no result for {check}: {health.results}")
        return found[-1]

    def assertHint(self, check, status, hint_key):
        r = self.result(check)
        self.assertEqual(r["status"], status, r)
        self.assertEqual(r["hint"], health.HINTS[hint_key], f"{check}: wrong hint for {r['detail']}")


class ServiceFailures(Scenario):
    def run_service(self, health_reply, db_reply=None):
        self.replies["/health"] = health_reply
        self.replies["/health?db=1"] = db_reply or resp(200, {"ok": True, "db": True})
        health.check_service(URL)

    def test_all_good(self):
        self.run_service(resp(200, {"ok": True}))
        self.assertEqual(self.result("service")["status"], health.OK)
        self.assertEqual(self.result("database")["status"], health.OK)
        self.assertIsNone(self.result("service")["hint"])

    def test_no_url(self):
        health.check_service("")
        self.assertHint("service", health.FAIL, "no_url")

    def test_certificate_not_ready(self):
        self.run_service(resp(0, "SSL: handshake failure", error="tls"))
        self.assertHint("service", health.FAIL, "tls")

    def test_dns(self):
        self.run_service(resp(0, "nodename nor servname provided", error="dns"))
        self.assertHint("service", health.FAIL, "dns")

    def test_timeout(self):
        self.run_service(resp(0, "timed out", error="timeout"))
        self.assertHint("service", health.FAIL, "timeout")

    def test_deleted_worker(self):
        for body in ("<html>There is nothing here yet</html>", "error code: 1042"):
            health.results.clear()
            self.run_service(resp(404, body))
            self.assertHint("service", health.FAIL, "not_found")

    def test_daily_limit(self):
        self.run_service(resp(429, "<html>error code: 1027</html>"))
        self.assertHint("service", health.FAIL, "daily_limit")

    def test_rate_limited(self):
        self.run_service(resp(429, "<html>error code: 1015</html>"))
        self.assertHint("service", health.FAIL, "rate_limited")

    def test_crash(self):
        for reply in (resp(500, {"ok": False, "error": "internal error"}), resp(503, "error code: 1101")):
            health.results.clear()
            self.run_service(reply)
            self.assertHint("service", health.FAIL, "worker_crash")

    def test_paused(self):
        self.run_service(resp(200, {"ok": True, "paused": True}), resp(200, {"ok": True, "db": True, "paused": True}))
        self.assertHint("service", health.WARN, "paused")

    def test_slow(self):
        self.run_service(resp(200, {"ok": True}, secs=3.5))
        self.assertHint("service", health.WARN, "slow")

    def test_database_down(self):
        self.run_service(resp(200, {"ok": True}), resp(503, {"ok": False, "db": False}))
        self.assertHint("database", health.FAIL, "db_down")

    def test_old_deploy_without_database_check(self):
        self.run_service(resp(200, {"ok": True}), resp(200, {"ok": True}))
        self.assertHint("database", health.WARN, "db_old")


class ExportFailures(Scenario):
    def run_export(self, anon, authed=None, token=""):
        self.replies["/export?limit=1"] = lambda headers: authed if headers else anon
        with mock.patch.dict("os.environ", {"EXPORT_TOKEN": token} if token else {}, clear=False):
            if not token:
                import os
                os.environ.pop("EXPORT_TOKEN", None)
            health.check_export(URL)

    def test_open_without_token_is_a_security_failure(self):
        self.run_export(resp(200, {"items": []}))
        self.assertHint("auth", health.FAIL, "auth_open")
        self.assertIn("SECURITY", self.result("auth")["hint"])

    def test_no_token_set_is_skipped(self):
        self.run_export(resp(401))
        self.assertEqual(self.result("auth")["status"], health.OK)
        self.assertEqual(self.result("export")["status"], health.SKIP)

    def test_wrong_token(self):
        self.run_export(resp(401), resp(401), token="x" * 64)
        self.assertHint("export", health.FAIL, "token_wrong")

    def test_truncated_token(self):
        self.run_export(resp(401), resp(401), token="abc123")
        self.assertHint("export", health.FAIL, "token_short")

    def test_good_token(self):
        self.run_export(resp(401), resp(200, {"items": []}), token="x" * 64)
        self.assertEqual(self.result("export")["status"], health.OK)


class GitHubFailures(Scenario):
    def setUp(self):
        super().setUp()
        self.replies["dist/avg/index.json"] = resp(200, {"A": ["a-slug", []]})
        self.replies["dist/avg/a-slug.json"] = resp(200, {"lists": {}})
        self.replies["dist/version.json"] = resp(200, {"version": "dVERSION"})

    def test_all_good(self):
        self.replies["dist/DeckPicker.json"] = tablet()
        health.check_github(URL)
        self.assertEqual({r["status"] for r in health.results}, {health.OK})

    def test_not_pushed_or_private(self):
        self.replies["dist/DeckPicker.json"] = resp(404, "404: Not Found")
        health.check_github(URL)
        self.assertHint("github", health.FAIL, "gh_missing")

    def test_broken_object(self):
        self.replies["dist/DeckPicker.json"] = resp(200, "{not json")
        health.check_github(URL)
        self.assertHint("github", health.FAIL, "gh_invalid")

    def test_unpushed_build(self):
        self.replies["dist/DeckPicker.json"] = tablet(GOOD_SCRIPT.replace("dVERSION", "dOLD"))
        health.check_github(URL)
        self.assertHint("github data", health.WARN, "gh_push")

    def test_data_changed_without_rebuild(self):
        self.replies["dist/DeckPicker.json"] = tablet()
        with mock.patch.object(health, "local_data_version", return_value="dNEWER"):
            health.check_github(URL)
        self.assertHint("github data", health.WARN, "gh_rebuild")

    def test_tablet_points_elsewhere(self):
        self.replies["dist/DeckPicker.json"] = tablet(GOOD_SCRIPT.replace(URL, "https://old.test"))
        health.check_github(URL)
        self.assertHint("github data", health.WARN, "gh_base")

    def test_version_file_disagrees_with_tablet(self):
        self.replies["dist/DeckPicker.json"] = tablet()
        self.replies["dist/version.json"] = resp(200, {"version": "dOTHER"})
        health.check_github(URL)
        self.assertHint("online data", health.WARN, "gh_push")

    def test_version_file_missing(self):
        self.replies["dist/DeckPicker.json"] = tablet()
        self.replies["dist/version.json"] = resp(404)
        health.check_github(URL)
        self.assertHint("online data", health.WARN, "gh_push")

    def test_average_index_missing(self):
        self.replies["dist/DeckPicker.json"] = tablet()
        self.replies["dist/avg/index.json"] = resp(404)
        health.check_github(URL)
        self.assertHint("averages", health.FAIL, "avg_index")

    def test_average_file_missing(self):
        self.replies["dist/DeckPicker.json"] = tablet()
        self.replies["dist/avg/a-slug.json"] = resp(404)
        health.check_github(URL)
        self.assertHint("averages", health.FAIL, "avg_file")


class ImporterFailures(Scenario):
    def test_down_and_erroring(self):
        for reply, status in ((resp(0, "timed out", error="timeout"), health.FAIL), (resp(502), health.WARN)):
            health.results.clear()
            self.replies["importer.rikrassen.com/"] = reply
            health.check_importer()
            self.assertHint("importer", status, "importer")


class CloudflareFailures(Scenario):
    def run_cf(self, replies):
        """replies: first matching (args substring -> (code, output))."""
        def fake(*args):
            joined = " ".join(args)
            for key, value in replies.items():
                if key in joined:
                    return value
            return 0, "[]"
        with mock.patch.object(health, "wrangler", side_effect=fake):
            health.check_cloudflare()

    GOOD = {
        "whoami": (0, "You are logged in"),
        "deployments": (0, '[{"created_on": "2026-12-09T19:03:23Z"}]'),
        "secret list": (0, '[{"name": "HASH_SALT"}, {"name": "EXPORT_TOKEN"}]'),
        "migrations list": (0, "No migrations to apply!"),
        "d1 execute": (0, '[{"results": [{"feedback": 1, "spawns": 2, "raters": 1}]}]'),
        "d1 info": (0, '{"rows_read_24h": 10, "rows_written_24h": 5, "database_size": 70000}'),
    }

    def test_all_good(self):
        self.run_cf(self.GOOD)
        self.assertEqual({r["status"] for r in health.results}, {health.OK})

    def test_not_logged_in(self):
        self.run_cf({"whoami": (1, "You are not authenticated.")})
        self.assertHint("cloudflare", health.FAIL, "cf_login")

    def test_missing_secret(self):
        self.run_cf({**self.GOOD, "secret list": (0, '[{"name": "HASH_SALT"}]')})
        self.assertHint("cf secrets", health.FAIL, "cf_secrets")
        self.assertIn("EXPORT_TOKEN", self.result("cf secrets")["detail"])

    def test_pending_migration(self):
        self.run_cf({**self.GOOD, "migrations list": (0, "│ 0003_more.sql │ ❌ │")})
        self.assertHint("cf migrations", health.FAIL, "cf_migrate")
        self.assertIn("0003_more.sql", self.result("cf migrations")["detail"])

    def test_database_gone(self):
        self.run_cf({**self.GOOD, "d1 execute": (1, "Couldn't find DB with name 'deckpicker-feedback'")})
        self.assertHint("cf data", health.FAIL, "cf_db")

    def test_heavy_usage(self):
        self.run_cf({**self.GOOD, "d1 info": (0, '{"rows_read_24h": 10, "rows_written_24h": 95000}')})
        self.assertHint("cf usage", health.FAIL, "cf_usage")


class Classify(unittest.TestCase):
    """Telling apart the ways a request gets no HTTP answer at all."""

    def test_kinds(self):
        cases = {
            urllib.error.URLError(ssl.SSLError(1, "[SSL: SSLV3_ALERT_HANDSHAKE_FAILURE]")): "tls",
            urllib.error.URLError(socket.gaierror(8, "nodename nor servname provided")): "dns",
            urllib.error.URLError(TimeoutError("timed out")): "timeout",
            socket.timeout("timed out"): "timeout",
            urllib.error.URLError(ConnectionRefusedError(61, "Connection refused")): "refused",
            urllib.error.URLError(OSError("something else")): "no_answer",
        }
        for exc, kind in cases.items():
            self.assertEqual(health.classify(exc), kind, repr(exc))

    def test_fetch_reports_the_kind(self):
        err = urllib.error.URLError(ssl.SSLError(1, "handshake failure"))
        with mock.patch("urllib.request.urlopen", side_effect=err):
            r = health.fetch(URL + "/health")
        self.assertEqual((r.code, r.error), (0, "tls"))


class Hints(unittest.TestCase):
    def test_every_task_named_in_a_hint_exists(self):
        taskfile = (ROOT / "Taskfile.yml").read_text()
        defined = set(re.findall(r"^  ([\w:]+):\s*$", taskfile, re.M))
        for key, text in health.HINTS.items():
            for task in re.findall(r"`task ([\w:]+)`", text):
                self.assertIn(task, defined, f"hint {key!r} names `task {task}`, which isn't in Taskfile.yml")

    def test_every_hint_is_used(self):
        source = (ROOT / "tools" / "health.py").read_text()
        source = source[source.index("def report("):]   # outside the HINTS table itself
        for key in health.HINTS:
            if key in ("tls", "dns", "timeout", "refused", "no_answer"):
                continue   # reached through Resp.error, not a literal
            self.assertTrue(f'"{key}"' in source, f"hint {key!r} is never reported")

    def test_render_shows_hints_only_for_problems(self):
        rows = [
            {"check": "a", "status": health.OK, "detail": "fine", "hint": None},
            {"check": "b", "status": health.FAIL, "detail": "broken", "hint": "do the thing"},
        ]
        out = health.render(rows)
        self.assertEqual(out.count("->"), 1)
        self.assertIn("-> do the thing", out)


if __name__ == "__main__":
    unittest.main()
