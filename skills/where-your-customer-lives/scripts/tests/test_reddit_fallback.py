import io
import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fetch  # noqa: E402

# Sample rows shaped like the published dataset schema of the fallback Actor.
ACTOR_ROWS = [
    {
        "type": "post",
        "id": "t3_abc123",
        "title": "CRM pricing problem for small teams",
        "body": "We keep hitting limits on our CRM plan.",
        "author": "u/example_user",
        "subreddit": "r/SaaS",
        "score": 42,
        "num_comments": 7,
        "url": "https://www.reddit.com/r/SaaS/comments/abc123/crm_pricing_problem/",
        "created_at": "2026-11-02T10:15:00.000Z",
    },
    {
        "type": "comment",
        "id": "t1_zzz999",
        "body": "same here",
        "subreddit": "r/SaaS",
    },
]

REDDIT_JSON = {
    "data": {
        "children": [
            {
                "data": {
                    "id": "def456",
                    "title": "CRM pricing alternative thread",
                    "selftext": "Looking for a CRM alternative.",
                    "score": 30,
                    "num_comments": 4,
                    "created_utc": 1762000000,
                    "permalink": "/r/SaaS/comments/def456/crm_alternative/",
                    "subreddit": "SaaS",
                }
            }
        ]
    }
}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class RedditFallbackTests(unittest.TestCase):
    def setUp(self):
        fetch.quiet = True

    def run_search(self, reddit_side_effect, token, actor_rows=ACTOR_ROWS):
        calls = []

        def fake_urlopen(req, context=None, timeout=None):
            calls.append(req)
            return FakeResponse(json.dumps(actor_rows).encode("utf-8"))

        with mock.patch.object(fetch, "APIFY_API_TOKEN", token), \
             mock.patch.object(fetch, "fetch_json", side_effect=reddit_side_effect) as fj, \
             mock.patch.object(fetch.urllib.request, "urlopen", side_effect=fake_urlopen), \
             mock.patch.object(fetch.time, "sleep", return_value=None):
            results = fetch.search_reddit(["crm pricing"], ["SaaS"])
        return results, calls, fj

    def test_blocked_without_token_returns_nothing_and_calls_no_actor(self):
        results, calls, _ = self.run_search(lambda *a, **k: None, "")
        self.assertEqual(results, [])
        self.assertEqual(calls, [])

    def test_blocked_with_token_uses_fallback(self):
        results, calls, _ = self.run_search(lambda *a, **k: None, "test-token")
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(results), 1)
        post = results[0]
        self.assertEqual(post["id"], "abc123")
        self.assertEqual(post["source"], "reddit")
        self.assertEqual(post["title"], "CRM pricing problem for small teams")
        self.assertEqual(post["body_excerpt"], "We keep hitting limits on our CRM plan.")
        self.assertEqual(post["score"], 42)
        self.assertEqual(post["comments"], 7)
        self.assertEqual(post["subreddit"], "SaaS")
        self.assertEqual(post["url"], "https://www.reddit.com/r/SaaS/comments/abc123/crm_pricing_problem/")
        self.assertEqual(post["created_at"], "2026-11-02T10:15:00+00:00")
        self.assertEqual(post["matched_query"], "crm pricing")
        self.assertIn("pain_score", post)

    def test_fallback_request_shape_and_token_in_header(self):
        _, calls, _ = self.run_search(lambda *a, **k: None, "test-token")
        req = calls[0]
        self.assertEqual(req.get_method(), "POST")
        self.assertTrue(req.full_url.startswith(
            "https://api.apify.com/v2/acts/khadinakbar~reddit-posts-comments-scraper/run-sync-get-dataset-items"))
        self.assertNotIn("test-token", req.full_url)
        self.assertEqual(req.get_header("Authorization"), "Bearer test-token")
        body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(body["searchQuery"], "crm pricing")
        self.assertEqual(body["withinSubreddit"], "SaaS")
        self.assertEqual(body["sortBy"], "top")
        self.assertEqual(body["timeFilter"], "year")
        self.assertEqual(body["maxPosts"], 25)
        self.assertFalse(body["includeComments"])
        self.assertFalse(body["includeSubredditAnalytics"])

    def test_working_reddit_json_never_calls_fallback(self):
        results, calls, _ = self.run_search(lambda *a, **k: REDDIT_JSON, "test-token")
        self.assertEqual(calls, [])
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["id"], "def456")
        self.assertEqual(results[0]["url"], "https://www.reddit.com/r/SaaS/comments/def456/crm_alternative/")

    def test_empty_reddit_result_does_not_call_fallback(self):
        results, calls, _ = self.run_search(lambda *a, **k: {"data": {"children": []}}, "test-token")
        self.assertEqual(results, [])
        self.assertEqual(calls, [])

    def test_fallback_http_error_returns_nothing(self):
        def failing(req, context=None, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

        with mock.patch.object(fetch, "APIFY_API_TOKEN", "bad-token"), \
             mock.patch.object(fetch, "fetch_json", return_value=None), \
             mock.patch.object(fetch.urllib.request, "urlopen", side_effect=failing), \
             mock.patch.object(fetch.time, "sleep", return_value=None):
            self.assertEqual(fetch.search_reddit(["crm pricing"], ["SaaS"]), [])

    def test_fallback_rows_keep_relevance_filter(self):
        rows = [dict(ACTOR_ROWS[0], title="Unrelated cooking post", body="Pasta recipe")]
        results, _, _ = self.run_search(lambda *a, **k: None, "test-token", actor_rows=rows)
        self.assertEqual(results, [])

    def test_output_keys_match_reddit_json_path(self):
        direct, _, _ = self.run_search(lambda *a, **k: REDDIT_JSON, "")
        fallback, _, _ = self.run_search(lambda *a, **k: None, "test-token")
        self.assertEqual(sorted(direct[0].keys()), sorted(fallback[0].keys()))


if __name__ == "__main__":
    unittest.main()
