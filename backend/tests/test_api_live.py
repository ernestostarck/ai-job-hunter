"""Integration tests against the running API (inside the api container: http://127.0.0.1:8000)."""
import json
import os
import re
import unittest
import urllib.error
import urllib.request

BASE = os.environ.get("AJH_API_URL", "http://127.0.0.1:8000")
TOKEN_FILE = "/run/secrets/api_token"


def call(method, path, body=None, headers=None):
    data = body if isinstance(body, bytes) else (json.dumps(body).encode() if body is not None else None)
    request = urllib.request.Request(BASE + path, method=method, data=data,
                                     headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def api_reachable():
    try:
        urllib.request.urlopen(BASE + "/api/auth/session", timeout=3)
        return os.path.exists(TOKEN_FILE)
    except Exception:
        return False


@unittest.skipUnless(api_reachable(), "API not running in this environment")
class LiveApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.auth = {"Authorization": "Bearer " + open(TOKEN_FILE).read().strip()}

    def test_every_api_route_requires_authentication(self):
        from app.main import app
        skipped = {"/api/auth/session", "/api/gmail/oauth/callback"}  # callback: single-use OAuth state
        for route in app.routes:
            path = getattr(route, "path", "")
            if not path.startswith("/api/") or path in skipped:
                continue
            concrete = re.sub(r"\{[^}]+\}", "1", path)
            for method in sorted(getattr(route, "methods", set()) - {"HEAD", "OPTIONS"}):
                status, _, _ = call(method, concrete, {} if method != "GET" else None)
                self.assertIn(status, (401, 403), f"{method} {path} answered {status} without credentials")

    def test_bearer_token_is_accepted_and_wrong_token_rejected(self):
        self.assertEqual(call("GET", "/api/health", headers=self.auth)[0], 200)
        self.assertEqual(call("GET", "/api/health", headers={"Authorization": "Bearer " + "0" * 64})[0], 401)

    def test_security_headers(self):
        _, headers, _ = call("GET", "/api/health", headers=self.auth)
        self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(headers.get("X-Frame-Options"), "DENY")
        self.assertIn("default-src 'none'", headers.get("Content-Security-Policy", ""))
        self.assertEqual(headers.get("Cache-Control"), "no-store")

    def test_oversized_body_is_rejected(self):
        # The server answers 413 from Content-Length before reading the body, so the client may see a reset.
        try:
            status, _, _ = call("POST", "/api/applications", b"x" * (12 * 1024 * 1024), self.auth)
        except urllib.error.URLError as error:
            self.assertIsInstance(error.reason, (ConnectionResetError, BrokenPipeError))
            return
        self.assertEqual(status, 413)

    def test_login_from_foreign_origin_is_rejected(self):
        status, _, _ = call("POST", "/api/auth/session", {"token": "x" * 40}, {"Origin": "http://evil.example"})
        self.assertEqual(status, 403)

    def test_unknown_host_header_is_rejected(self):
        status, _, _ = call("GET", "/api/health", headers={**self.auth, "Host": "evil.example"})
        self.assertEqual(status, 400)

    def test_validation_errors_do_not_leak_internals(self):
        status, _, body = call("POST", "/api/applications", {"company": "", "role": "x", "job_url": "javascript:alert(1)"}, self.auth)
        self.assertEqual(status, 422)
        self.assertNotIn(b"Traceback", body)


if __name__ == "__main__":
    unittest.main()
