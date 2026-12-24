"""Tests against a local fake API: no request ever leaves the machine."""

import hashlib
import hmac
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import hyjobs
from hyjobs import HyJobs


class FakeAPI(BaseHTTPRequestHandler):
    """Answers from ``routes``: ``(method, path) -> list of (status, body, headers)``, one per call."""

    routes = {}
    calls = []

    def log_message(self, *args):  # keep the test output quiet
        pass

    def _answer(self):
        url = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        FakeAPI.calls.append(
            {
                "method": self.command,
                "path": url.path,
                "query": {k: v[0] for k, v in parse_qs(url.query).items()},
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "body": json.loads(body) if body else None,
            }
        )
        answers = FakeAPI.routes.get((self.command, url.path)) or [(404, {"title": "Not Found", "status": 404}, {})]
        status, payload, headers = answers.pop(0) if len(answers) > 1 else answers[0]
        raw = b"" if payload is None else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/problem+json" if status >= 400 else "application/json")
        self.send_header("X-Request-Id", "3f9a1c0e7b2d4e5f8a6c1b0d9e7f2a4c")
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = do_PATCH = do_DELETE = _answer


class ClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeAPI)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        FakeAPI.routes = {}
        FakeAPI.calls = []
        self.client = HyJobs(api_key="hy_test_key", base_url=self.base_url, max_retries=1)

    def test_list_sends_the_key_and_the_filters_as_the_api_reads_them(self):
        FakeAPI.routes[("GET", "/v1/jobs")] = [(200, {"data": [{"id": "a"}], "next_cursor": None, "limit": 20}, {})]
        page = self.client.jobs.list(country=["FR", "BE"], remote=True, q="data engineer", limit=20, cursor=None)
        call = FakeAPI.calls[0]
        self.assertEqual(call["headers"]["x-api-key"], "hy_test_key")
        self.assertTrue(call["headers"]["user-agent"].startswith("hyjobs-python/"))
        self.assertEqual(call["query"], {"country": "FR,BE", "remote": "true", "q": "data engineer", "limit": "20"})
        self.assertIsInstance(page, hyjobs.Page)
        self.assertEqual(page.data, [{"id": "a"}])
        self.assertIsNone(page.next_cursor)
        self.assertEqual(page.headers["X-Request-Id"], "3f9a1c0e7b2d4e5f8a6c1b0d9e7f2a4c")

    def test_iterate_follows_next_cursor_and_stops_at_max_items(self):
        FakeAPI.routes[("GET", "/v1/jobs")] = [
            (200, {"data": [{"id": "1"}, {"id": "2"}], "next_cursor": "c2", "limit": 2}, {}),
            (200, {"data": [{"id": "3"}], "next_cursor": None, "limit": 2}, {}),
        ]
        ids = [job["id"] for job in self.client.jobs.iterate(country="DE", limit=2)]
        self.assertEqual(ids, ["1", "2", "3"])
        self.assertEqual(FakeAPI.calls[1]["query"], {"country": "DE", "limit": "2", "cursor": "c2"})

        FakeAPI.calls = []
        FakeAPI.routes[("GET", "/v1/jobs")] = [(200, {"data": [{"id": "1"}, {"id": "2"}], "next_cursor": "c2", "limit": 2}, {})]
        self.assertEqual(len(list(self.client.jobs.iterate(max_items=1))), 1)
        self.assertEqual(len(FakeAPI.calls), 1)

    def test_get_escapes_the_id(self):
        FakeAPI.routes[("GET", "/v1/jobs/abc%2F1")] = [(200, {"id": "abc/1"}, {})]
        FakeAPI.routes[("GET", "/v1/jobs/abc/1")] = [(200, {"id": "wrong"}, {})]
        self.assertEqual(self.client.jobs.get("abc/1")["id"], "abc/1")

    def test_health_needs_no_key(self):
        FakeAPI.routes[("GET", "/health")] = [(200, {"status": "ok"}, {})]
        self.assertEqual(self.client.health(), {"status": "ok"})
        self.assertNotIn("x-api-key", FakeAPI.calls[0]["headers"])

    def test_errors_become_typed_exceptions_with_the_problem_details(self):
        FakeAPI.routes[("GET", "/v1/jobs")] = [
            (400, {"title": "Bad Request", "status": 400, "detail": "parameter refused", "errors": [{"name": "limit"}]}, {})
        ]
        with self.assertRaises(hyjobs.BadRequestError) as caught:
            self.client.jobs.list(limit=999)
        self.assertEqual(caught.exception.status, 400)
        self.assertEqual(caught.exception.errors, [{"name": "limit"}])
        self.assertEqual(caught.exception.request_id, "3f9a1c0e7b2d4e5f8a6c1b0d9e7f2a4c")

        FakeAPI.routes[("GET", "/v1/jobs")] = [(403, {"status": 403, "feature": "advanced_filters"}, {})]
        with self.assertRaises(hyjobs.PermissionDeniedError) as caught:
            self.client.jobs.list(city="München")
        self.assertEqual(caught.exception.feature, "advanced_filters")

        FakeAPI.routes[("GET", "/v1/jobs/x")] = [(401, {"status": 401, "detail": "Unknown API key."}, {})]
        with self.assertRaises(hyjobs.AuthenticationError):
            self.client.jobs.get("x")

    def test_a_429_is_retried_after_retry_after_then_raised(self):
        FakeAPI.routes[("GET", "/v1/jobs")] = [
            (429, {"status": 429}, {"Retry-After": "1"}),
            (200, {"data": [], "next_cursor": None, "limit": 20}, {}),
        ]
        started = time.monotonic()
        self.assertEqual(self.client.jobs.list().data, [])
        self.assertGreaterEqual(time.monotonic() - started, 0.9)
        self.assertEqual(len(FakeAPI.calls), 2)

        FakeAPI.calls = []
        FakeAPI.routes[("GET", "/v1/jobs")] = [(429, {"status": 429}, {"Retry-After": "1"})]
        client = HyJobs(api_key="k", base_url=self.base_url, max_retries=0)
        with self.assertRaises(hyjobs.RateLimitError) as caught:
            client.jobs.list()
        self.assertEqual(caught.exception.retry_after, 1)
        self.assertEqual(len(FakeAPI.calls), 1)

    def test_webhooks_routes(self):
        hook = {"id": 42, "name": "Data jobs", "secret": "whsec_x"}
        FakeAPI.routes[("POST", "/v1/webhooks")] = [(201, hook, {})]
        FakeAPI.routes[("PATCH", "/v1/webhooks/42")] = [(200, hook, {})]
        FakeAPI.routes[("DELETE", "/v1/webhooks/42")] = [(204, None, {})]
        FakeAPI.routes[("POST", "/v1/webhooks/42/rotate-secret")] = [(200, hook, {})]
        FakeAPI.routes[("GET", "/v1/webhooks/42/deliveries")] = [(200, {"data": []}, {})]

        created = self.client.webhooks.create(
            name="Data jobs", url="https://example.com/hyjobs", filters={"country": ["FR", "BE"]}, events=["job.created"]
        )
        self.assertEqual(created["secret"], "whsec_x")
        self.assertEqual(
            FakeAPI.calls[0]["body"],
            {"name": "Data jobs", "url": "https://example.com/hyjobs", "filters": {"country": "FR,BE"}, "events": ["job.created"]},
        )
        self.client.webhooks.update(42, name="Renamed")
        self.assertEqual(FakeAPI.calls[1]["body"], {"name": "Renamed"})
        self.assertIsNone(self.client.webhooks.delete(42))
        self.client.webhooks.rotate_secret(42)
        self.client.webhooks.deliveries(42, limit=10)
        self.assertEqual(FakeAPI.calls[-1]["query"], {"limit": "10"})

    def test_an_unreachable_api_raises_a_connection_error(self):
        client = HyJobs(api_key="k", base_url="http://127.0.0.1:9", max_retries=0, timeout=2)
        with self.assertRaises(hyjobs.APIConnectionError):
            client.health()

    def test_an_api_key_is_required(self):
        with self.assertRaises(ValueError):
            HyJobs(api_key="")


class SignatureTest(unittest.TestCase):
    secret = "whsec_test_secret"
    body = b'{"id":"e1","type":"job.created","webhook_id":42,"data":[{"id":"a"}]}'

    def sign(self, t, body=None):
        mac = hmac.new(self.secret.encode(), str(t).encode() + b"." + (body or self.body), hashlib.sha256).hexdigest()
        return f"t={t},v1={mac}"

    def test_a_good_signature_is_accepted_and_the_event_decoded(self):
        now = 1796843190
        self.assertTrue(hyjobs.verify_signature(self.secret, self.sign(now), self.body, now=now + 10))
        event = hyjobs.construct_event(self.secret, self.sign(now), self.body.decode(), now=now)
        self.assertEqual(event["type"], "job.created")

    def test_a_wrong_old_or_malformed_signature_is_refused(self):
        now = 1796843190
        self.assertFalse(hyjobs.verify_signature("whsec_other", self.sign(now), self.body, now=now))
        self.assertFalse(hyjobs.verify_signature(self.secret, self.sign(now), self.body + b" ", now=now))
        self.assertFalse(hyjobs.verify_signature(self.secret, self.sign(now), self.body, now=now + 301))
        self.assertFalse(hyjobs.verify_signature(self.secret, "garbage", self.body, now=now))
        self.assertFalse(hyjobs.verify_signature(self.secret, None, self.body, now=now))
        with self.assertRaises(hyjobs.SignatureVerificationError):
            hyjobs.construct_event(self.secret, self.sign(now), self.body, now=now + 301)


if __name__ == "__main__":
    unittest.main()
