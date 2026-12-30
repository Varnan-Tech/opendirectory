"""
Offline tests for fetch.py. No API key, nothing leaves the machine.

    python3 -m unittest discover -s scripts -p "test_*.py"
"""

import http.server
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))

import fetch  # noqa: E402

FIXTURE = str(Path(__file__).parent.parent / "evals" / "fixtures" / "sample-response.json")
NOW = datetime(2026, 12, 23, 22, 0, tzinfo=timezone.utc)
KEY = "tja_test_NOT_A_REAL_KEY"
PARAMS = {"title": '"Growth Engineer"', "country": "US", "window": "30d"}
TIMEOUT = fetch.ScanError("Could not reach The Jobs API (timeout).", partial_ok=True)


def job(job_id, title="Growth Engineer", org="Northwind Robotics", **extra):
    record = {
        "id": job_id,
        "title": title,
        "organization": org,
        "url": f"https://careers.northwind-robotics.example/jobs/{job_id}",
        "posted_at": "2026-12-20T15:00:00.000Z",
        "first_seen_at": "2026-12-20T18:00:00.000Z",
        "locations": [{"label": "Austin, TX"}],
    }
    record.update(extra)
    return record


def ok(jobs, cursor=None):
    return 200, {}, json.dumps({"jobs": jobs, "next_cursor": cursor}).encode()


def problem(status, headers=None, **fields):
    return status, headers or {}, json.dumps(dict(fields, status=status)).encode()


class Stub:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []
        self.sleeps = []

    def get(self, url, headers, timeout=None):
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        self.calls.append({"url": url, "headers": dict(headers), "query": query})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def fetch(self, max_jobs=200, max_requests=10):
        return fetch.fetch_jobs(KEY, PARAMS, max_jobs, max_requests, get=self.get, sleep=self.sleeps.append)


def cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = fetch.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def companies(raw, roles=("Growth Engineer",)):
    return fetch.build_report(raw, list(roles), NOW)["companies"]


class LocalServer:
    def __init__(self, status, headers=None, body=b"{}"):
        self.requests = []
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                outer.requests.append(dict(self.headers.items()))
                self.send_response(status)
                for name, value in (headers or {}).items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1/jobs"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class TransportTests(unittest.TestCase):
    HEADERS = {"Authorization": f"Bearer {KEY}"}

    def serve(self, *args, **kwargs):
        server = LocalServer(*args, **kwargs)
        self.addCleanup(server.close)
        return server

    def test_status_headers_and_body_come_back(self):
        server = self.serve(429, {"Retry-After": "7"}, b'{"quota_exceeded": "job"}')
        status, headers, body = fetch.http_get(server.url, self.HEADERS, 5)
        self.assertEqual((status, fetch.retry_after_seconds(headers, 1.0)), (429, 7.0))
        self.assertEqual(json.loads(body), {"quota_exceeded": "job"})
        self.assertEqual(server.requests[0]["Authorization"], f"Bearer {KEY}")

    def test_redirect_is_not_followed(self):
        other = self.serve(200)
        server = self.serve(302, {"Location": other.url})
        self.assertEqual(fetch.http_get(server.url, self.HEADERS, 5)[0], 302)
        self.assertEqual(other.requests, [])

    def test_connection_failure(self):
        server = LocalServer(200)
        server.close()
        with self.assertRaises(fetch.ScanError) as caught:
            fetch.http_get(server.url, self.HEADERS, 2)
        self.assertNotIn(KEY, str(caught.exception))


class FetchTests(unittest.TestCase):
    def test_request_shape(self):
        stub = Stub(ok([job(1)]))
        stub.fetch()
        call = stub.calls[0]
        self.assertEqual(call["headers"]["Authorization"], f"Bearer {KEY}")
        self.assertNotIn(KEY, call["url"])
        self.assertEqual(call["query"], dict(PARAMS, limit="100"))
        self.assertEqual(fetch.build_title_query(["Head of DevRel", 'Growth "Engineer"']),
                         '"Head of DevRel" OR "Growth Engineer"')

    def test_empty_page_with_cursor_keeps_going(self):
        stub = Stub(ok([job(1)], "c2"), ok([], 3), ok([job(2)], None))
        result = stub.fetch()
        self.assertEqual([j["id"] for j in result["jobs"]], [1, 2])
        self.assertEqual([c["query"].get("cursor") for c in stub.calls], [None, "c2", "3"])
        self.assertEqual((result["stop_reason"], result["flags"]), ("complete", []))

    def test_job_bound(self):
        stub = Stub(ok([job(i) for i in range(100)], "c2"), ok([job(i) for i in range(100, 160)], "c3"))
        result = stub.fetch(max_jobs=150)
        self.assertEqual([c["query"]["limit"] for c in stub.calls], ["100", "50"])
        self.assertEqual((len(result["jobs"]), result["job_records_returned"]), (150, 160))
        self.assertEqual(result["stop_reason"], "max_jobs")

    def test_request_bound(self):
        stub = Stub(ok([job(1)], "c2"), ok([job(2)], "c3"))
        result = stub.fetch(max_requests=2)
        self.assertEqual((result["stop_reason"], result["requests_made"]), ("max_requests", 2))

    def test_bad_cursor_stops(self):
        self.assertEqual(Stub(ok([job(1)], "same"), ok([job(2)], "same")).fetch()["stop_reason"], "bad_cursor")
        for cursor in ({"next": 1}, True, ""):
            self.assertEqual(Stub(ok([job(1)], cursor)).fetch()["stop_reason"], "bad_cursor")

    def test_errors_that_are_not_retried(self):
        cases = [
            (problem(400, detail="Unknown region\x1b[31m\n" + "x" * 900), "Unknown region"),
            (problem(401), "https://thejobsapi.com/dashboard/keys"),
            (problem(402), "trial has ended"),
            (problem(403), "does not include US"),
            (problem(429, {"Retry-After": "1"}, quota_exceeded="job"), "job allowance"),
            (problem(429, {"Retry-After": "3600"}), "rate limit"),
            ((301, {"Location": "https://elsewhere.example/"}, b""), "301"),
            ((200, {}, b"<html>"), "could not read"),
            ((200, {}, b'{"jobs": "nope"}'), "could not read"),
            (TIMEOUT, "Could not reach"),
        ]
        for response, expected in cases:
            stub = Stub(response)
            with self.assertRaises(fetch.ScanError) as caught:
                stub.fetch()
            message = str(caught.exception)
            self.assertIn(expected, message)
            self.assertNotIn(KEY, message)
            self.assertNotIn("\x1b", message)
            self.assertLess(len(message), 600)
            self.assertEqual((len(stub.calls), stub.sleeps), (1, []))

    def test_rate_limit_and_outages_are_retried(self):
        stub = Stub(problem(429, {"retry-after": "3"}), ok([job(1)]))
        self.assertEqual(len(stub.fetch()["jobs"]), 1)
        self.assertEqual(stub.sleeps, [3.0])
        for status, retry_after in ((502, "soon"), (503, "-5"), (504, "nan")):
            stub = Stub(problem(status, {"Retry-After": retry_after}), ok([job(1)]))
            self.assertEqual(stub.fetch()["requests_made"], 2)
            self.assertEqual(stub.sleeps, [2.0])

    def test_retries_are_bounded(self):
        stub = Stub(*[problem(429, {"Retry-After": "1"})] * 3)
        with self.assertRaises(fetch.ScanError):
            stub.fetch()
        self.assertEqual((len(stub.calls), len(stub.sleeps)), (fetch.MAX_RETRIES + 1, fetch.MAX_RETRIES))
        stub = Stub(problem(503))
        with self.assertRaises(fetch.ScanError):
            stub.fetch(max_requests=1)
        self.assertEqual(stub.sleeps, [])

    def test_failure_after_first_page_keeps_results(self):
        for failure in (problem(429, quota_exceeded="request"), TIMEOUT, (200, {}, b"not json")):
            result = Stub(ok([job(1)], "c2"), failure).fetch()
            self.assertEqual(len(result["jobs"]), 1)
            self.assertEqual(result["stop_reason"], "error_after_partial_results")
            self.assertIn("partial", result["flags"][0])
        with self.assertRaises(fetch.ScanError):
            Stub(ok([job(1)], "c2"), problem(401)).fetch()


class ReportTests(unittest.TestCase):
    def test_bad_records_and_duplicates(self):
        raw = [job(1), "not a job", None, job(2, title=""), job(3, organization=None),
               job(4, url="javascript:alert(1)"), job(5, id=None), job(1),
               job(6, url="https://careers.northwind-robotics.example/jobs/1"), job(7)]
        stats = fetch.build_report(raw, ["Growth Engineer"], NOW)["stats"]
        self.assertEqual((stats["postings_kept"], stats["malformed_skipped"], stats["duplicates_removed"]),
                         (2, 6, 2))

    def test_odd_field_types(self):
        kept = fetch.normalize_job(job(1, title="Growth\x1b[2J Engineer\n", url=None,
                                       apply_url="https://apply.example/1", locations="Austin",
                                       employment_types="FULL_TIME", salary="lots", remote="yes",
                                       posted_at=20261220, first_seen_at="yesterday",
                                       description_text="word " * 2000), descriptions=True)
        self.assertEqual(kept["title"], "Growth [2J Engineer")
        self.assertEqual(kept["url"], "https://apply.example/1")
        self.assertEqual((kept["locations"], kept["employment_types"]), ([], []))
        self.assertEqual((kept["salary"], kept["remote"], kept["posted_at"], kept["first_seen_at"]),
                         (None, None, None, None))
        self.assertLessEqual(len(kept["description_excerpt"]), fetch.EXCERPT_CHARS)
        self.assertNotIn("description_excerpt", fetch.normalize_job(job(1, description_text="x")))

    def test_salary_is_not_converted(self):
        cases = [
            ({"min": 0, "max": 1200, "currency": "USD", "period": "WEEK"}, "up to USD 1,200 per week"),
            ({"min": 55, "max": 70, "currency": "USD", "period": "HOUR"}, "USD 55 to 70 per hour"),
            ({"min": 102960, "max": 120120, "currency": "CAD", "period": "YEAR"}, "CAD 102,960 to 120,120 per year"),
            ({"min": 4200, "max": None, "currency": "EUR", "period": "MONTH"}, "EUR 4,200 per month"),
            ({"min": None, "max": None, "currency": "USD", "period": "YEAR"}, None),
            ({"min": True, "max": "9", "currency": "USD"}, None),
            (None, None),
        ]
        for salary, expected in cases:
            self.assertEqual(fetch.format_salary(salary), expected)

    def test_role_matching(self):
        roles = ["Growth Engineer", "Engineer"]
        self.assertEqual(fetch.match_role("Senior Growth Engineer, Platform", roles), "Growth Engineer")
        self.assertEqual(fetch.match_role("Staff Engineer", roles), "Engineer")
        self.assertIsNone(fetch.match_role("Engineering Manager", roles))

    def test_grouping_and_score(self):
        raw = [job(1, title="Head of Developer Relations"), job(2, organization="northwind  robotics."),
               job(3, organization="Zeta"), job(4, organization="Alpha")]
        ranked = companies(raw, ["Head of Developer Relations", "Growth Engineer"])
        self.assertEqual([c["company"] for c in ranked], ["Northwind Robotics", "Alpha", "Zeta"])
        top = ranked[0]
        self.assertEqual(top["score_breakdown"],
                         {"role_breadth": 30, "open_roles": 10, "recency": 20, "leadership": 15})
        self.assertEqual((top["intent_score"], top["tier"]), (75, "hot"))

    def test_score_is_capped(self):
        roles = ["Head of Growth", "Growth Engineer", "RevOps Manager", "Data Engineer"]
        raw = [job(i, title=f"{role} {i}") for i, role in enumerate(roles * 4)]
        top = companies(raw, roles)[0]
        self.assertEqual(top["intent_score"], 100)
        self.assertEqual(len(top["postings"]), len(raw))

    def test_older_leadership_posting_still_has_evidence(self):
        roles = ["Head of Growth", "Growth Engineer"]
        older = job(11, title=roles[0], posted_at="2026-12-10T12:00:00Z")
        top = companies([job(i) for i in range(1, 11)] + [older], roles)[0]
        self.assertEqual(top["score_breakdown"]["leadership"], 15)
        self.assertEqual(top["postings"][-1]["url"], older["url"])

    def test_recency(self):
        cases = [("2026-12-20T00:00:00Z", 20), ("2026-12-12T00:00:00Z", 14), ("2026-11-28T00:00:00Z", 8),
                 ("2026-08-01T00:00:00Z", 2), ("2027-03-01T00:00:00Z", 20), (None, 20)]
        for posted, points in cases:
            self.assertEqual(companies([job(1, posted_at=posted)])[0]["score_breakdown"]["recency"], points)
        undated = companies([job(1, posted_at=None, first_seen_at=None)])[0]
        self.assertEqual((undated["score_breakdown"]["recency"], undated["newest_posting_days"]), (2, None))

    def test_lead_generation_is_not_leadership(self):
        for title, points in (("Lead Generation Specialist", 0), ("Lead Growth Engineer", 15)):
            self.assertEqual(companies([job(1, title=title)])[0]["score_breakdown"]["leadership"], points)


class CliTests(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("THEJOBSAPI_KEY", None)
        blocked = mock.patch.object(fetch, "http_get", side_effect=AssertionError("network call in a test"))
        self.http_get = blocked.start()
        self.addCleanup(blocked.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name)

    def test_demo_pages_without_account_access(self):
        os.environ["THEJOBSAPI_KEY"] = KEY
        sample = {"size": 42, "matched": 2}
        stub = Stub(*[(200, {}, json.dumps({"jobs": [job(i)], "sample": sample, "next_cursor": c}).encode())
                      for i, c in [(1, "next"), (2, None)]])
        args = fetch.build_parser().parse_args(["Engineer", "--demo", "--remote-only", "--descriptions"])
        with mock.patch.object(fetch, "read_key", side_effect=AssertionError("demo read a key")):
            result = fetch.run(args, get=stub.get, log=lambda _: None)
        self.assertEqual((result["mode"], result["sample"], result["stats"]["postings_kept"]), ("demo", sample, 2))
        self.assertIn("job boards", result["source"])
        self.assertEqual(stub.calls[1]["query"], {"title": "Engineer", "limit": "100", "remote": "true", "cursor": "next"})
        for call in stub.calls:
            self.assertTrue(call["url"].startswith(fetch.DEMO_URL + "?"))
            self.assertNotIn("Authorization", call["headers"])

    def test_demo_rejects_unsupported_filters(self):
        for extra in [["Manager"], ["--country", "DE"], ["--window", "7d"], ["--keywords", "finance"]]:
            code, _, err = cli("--demo", "Engineer", *extra)
            self.assertEqual(code, 1)
            self.assertIn("--demo", err)

    def test_missing_key(self):
        code, out, err = cli("Growth Engineer", "--stdout")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("https://thejobsapi.com/sign-up", err)
        self.assertIn("--fixture", err)

    def test_malformed_key_is_not_echoed(self):
        os.environ["THEJOBSAPI_KEY"] = "tja_live_secret value\r\nX-Injected: 1"
        code, out, err = cli("Growth Engineer", "--stdout")
        self.assertEqual(code, 1)
        self.assertNotIn("secret", out + err)

    def test_bad_arguments(self):
        os.environ["THEJOBSAPI_KEY"] = KEY
        self.assertEqual(fetch.normalize_country("uk"), "GB")
        for argv in (["--country", "US"], ["Growth Engineer", "--country", "FR"],
                     ["Growth Engineer", "--window", "90d"], ["Growth Engineer", "--max-jobs", "0"],
                     ["Growth Engineer", "--max-requests", "999"], ["Growth Engineer", "--keywords", "k" * 501],
                     ["Growth Engineer", "--fixture", "/nonexistent.json"], [str(i) + "x" * 300 for i in range(8)],
                     ["Growth Engineer", "--fixture", FIXTURE, "--output", str(self.tmp / "no" / "out.json")]):
            code, _, err = cli(*argv)
            self.assertEqual(code, 1, argv)
            self.assertIn("ERROR", err)

    def test_dry_run(self):
        roles = self.tmp / "roles.txt"
        roles.write_text("# roles\nGrowth Engineer\ngrowth engineer\nRevOps Manager\n", encoding="utf-8")
        code, out, _ = cli("--roles-file", str(roles), "--dry-run", "--max-jobs", "50")
        plan = json.loads(out)
        self.assertEqual((code, plan["mode"], plan["query"]["max_jobs"]), (0, "dry_run", 50))
        self.assertEqual(plan["query"]["title_query"], '"Growth Engineer" OR "RevOps Manager"')

    def test_live_run(self):
        os.environ["THEJOBSAPI_KEY"] = KEY
        stub = Stub(ok([job(1)]), ok([]))
        self.http_get.side_effect = stub.get
        code, out, err = cli("Growth Engineer", "--keywords", "fintech", "--remote-only", "--descriptions", "--stdout")
        self.assertEqual(code, 0)
        self.assertNotIn(KEY, out + err)
        self.assertEqual(stub.calls[0]["headers"]["Authorization"], f"Bearer {KEY}")
        self.assertEqual(stub.calls[0]["query"], dict(PARAMS, q="fintech", remote="true",
                                                      description="text", limit="100"))
        self.assertEqual(json.loads(out)["usage"], {"requests_made": 1, "job_records_returned": 1})
        code, out, _ = cli("Growth Engineer", "--stdout")
        self.assertEqual((code, json.loads(out)["companies"]), (0, []))

    def test_sample_data(self):
        path = self.tmp / "out.json"
        with mock.patch.object(fetch, "datetime", wraps=datetime) as clock:
            clock.now.return_value = NOW
            code, out, _ = cli("Head of Developer Relations", "Growth Engineer", "RevOps Manager",
                               "--fixture", FIXTURE, "--output", str(path))
        self.assertEqual((code, out), (0, ""))
        result = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(result["usage"], {"requests_made": 3, "job_records_returned": 8})
        self.assertEqual([(c["company"], c["intent_score"], c["tier"]) for c in result["companies"]],
                         [("Northwind Robotics", 75, "hot"), ("Harborline Payments", 60, "hot"),
                          ("Tidewater Analytics", 43, "warm"), ("Quillfeather Labs", 28, "watch")])
        self.assertTrue(any("invented" in flag for flag in result["data_quality_flags"]))
        self.http_get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
