"""Fase 9: estado de respaldos, retención y exportación."""
import io
import json
import unittest
import zipfile
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock
from zoneinfo import ZoneInfo

from app.services import metrics
from tests.test_api_live import TOKEN_FILE, api_reachable, call

TZ = ZoneInfo("America/Santiago")


class BackupHealthTests(unittest.TestCase):
    def health(self, backup_age=None, verify_age=None, drill_age=None, failed_kind=None):
        now = datetime.now(TZ)
        def run(kind, age, status="ok"):
            return SimpleNamespace(kind=kind, status=status, created_at=now - age, file_name="x.ajhbak", size_bytes=1,
                                   detail="", copied_to=None) if age is not None else None
        latest = {"backup": run("backup", backup_age), "verify": run("verify", verify_age), "drill": run("drill", drill_age)}
        attempts = dict(latest)
        if failed_kind:
            attempts[failed_kind] = run(failed_kind, timedelta(minutes=1), "failed")

        class Query:
            def __init__(self, ok_only=False):
                self.ok_only, self.kind = ok_only, None
            def filter(self, *criteria):
                for c in criteria:
                    text = str(c.compile(compile_kwargs={"literal_binds": True}))
                    if "backup_runs.kind" in text:
                        self.kind = text.split("'")[1]
                    if "backup_runs.status" in text:
                        self.ok_only = True
                return self
            def order_by(self, *_):
                return self
            def first(self):
                return (latest if self.ok_only else attempts)[self.kind]
        db = SimpleNamespace(query=lambda *_: Query())
        return metrics.backups(db)

    def test_recent_backup_and_check_is_ok(self):
        self.assertTrue(self.health(timedelta(hours=2), timedelta(hours=2))["ok"])
        self.assertTrue(self.health(timedelta(hours=2), None, timedelta(days=3))["ok"])

    def test_old_backup_missing_check_or_failure_is_flagged(self):
        self.assertFalse(self.health(timedelta(hours=40), timedelta(hours=40))["ok"])
        self.assertFalse(self.health(timedelta(hours=2))["ok"])
        result = self.health(timedelta(hours=2), timedelta(hours=2), failed_kind="drill")
        self.assertFalse(result["ok"])
        self.assertEqual(result["failed"], ["drill"])


@unittest.skipUnless(api_reachable(), "API not running in this environment")
class PrivacyLiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.auth = {"Authorization": "Bearer " + open(TOKEN_FILE).read().strip()}

    def test_export_contains_data_but_no_secrets_or_internal_paths(self):
        status, headers, body = call("GET", "/api/privacy/export", None, self.auth)
        self.assertEqual(status, 200)
        archive = zipfile.ZipFile(io.BytesIO(body))
        names = archive.namelist()
        self.assertIn("perfil.json", names)
        self.assertIn("postulaciones.json", names)
        everything = " ".join(archive.read(n).decode("utf-8", "ignore") for n in names if n.endswith(".json"))
        self.assertNotIn("refresh_token", everything)
        self.assertNotIn("/app/data/", everything)
        token = open(TOKEN_FILE).read().strip()
        self.assertNotIn(token, everything)

    def test_inventory_and_backups(self):
        status, _, body = call("GET", "/api/privacy/inventory", None, self.auth)
        self.assertEqual(status, 200)
        self.assertIn("ids_only", json.loads(body)["email"])
        status, _, body = call("GET", "/api/privacy/backups", None, self.auth)
        self.assertEqual(status, 200)
        self.assertIn("summary", json.loads(body))

    def test_api_cannot_forge_backup_records(self):
        from sqlalchemy import text
        from sqlalchemy.exc import DBAPIError
        from app.core.config import settings
        from app.database import engine
        if not settings.uses_app_role:
            self.skipTest("Sin rol de aplicación")
        with engine.connect() as conn, self.assertRaises(DBAPIError):
            with conn.begin():
                conn.execute(text("INSERT INTO backup_runs (kind, status) VALUES ('backup', 'ok')"))


if __name__ == "__main__":
    unittest.main()
