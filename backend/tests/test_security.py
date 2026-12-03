import unittest

from fastapi import HTTPException

from app.core import security


class SessionTests(unittest.TestCase):
    def setUp(self):
        security._sessions.clear()
        security._login_failures.clear()

    def test_session_is_opaque_valid_and_revocable(self):
        session = security.create_browser_session()
        self.assertGreaterEqual(len(session), 40)
        self.assertTrue(security.is_valid_browser_session(session))
        security.revoke_browser_session(session)
        self.assertFalse(security.is_valid_browser_session(session))

    def test_forged_or_oversized_sessions_are_rejected(self):
        self.assertFalse(security.is_valid_browser_session(None))
        self.assertFalse(security.is_valid_browser_session("1700000000." + "a" * 64))
        self.assertFalse(security.is_valid_browser_session("x" * 500))

    def test_only_hash_of_session_is_stored(self):
        session = security.create_browser_session()
        self.assertNotIn(session, security._sessions)

    def test_session_limit_drops_oldest(self):
        first = security.create_browser_session()
        for _ in range(security.MAX_SESSIONS):
            security.create_browser_session()
        self.assertFalse(security.is_valid_browser_session(first))
        self.assertLessEqual(len(security._sessions), security.MAX_SESSIONS)

    def test_login_is_throttled_after_repeated_failures(self):
        for _ in range(security.LOGIN_MAX_FAILURES):
            security.check_login_allowed()
            security.record_login_failure()
        with self.assertRaises(HTTPException) as ctx:
            security.check_login_allowed()
        self.assertEqual(ctx.exception.status_code, 429)

    def test_dev_and_docker_origins_allowed_others_not(self):
        origins = security.session_origins()
        for allowed in ("http://localhost:3000", "http://127.0.0.1:3000", "http://127.0.0.1:5173"):
            self.assertIn(allowed, origins)
        self.assertNotIn("http://evil.example", origins)


if __name__ == "__main__":
    unittest.main()
