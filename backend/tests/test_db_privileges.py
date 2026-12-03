"""Fase 9: la API usa un rol con privilegios mínimos (se ejecuta dentro del contenedor de la API)."""
import os
import unittest

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.test_api_live import api_reachable


@unittest.skipUnless(api_reachable(), "API not running in this environment")
class LeastPrivilegeTests(unittest.TestCase):
    def setUp(self):
        from app.core.config import settings
        from app.database import engine
        if not settings.uses_app_role:
            self.skipTest("Instalación sin rol de aplicación")
        self.settings, self.engine = settings, engine

    def denied(self, statement: str):
        with self.engine.connect() as conn:
            with self.assertRaises(DBAPIError, msg=statement):
                with conn.begin():
                    conn.execute(text(statement))

    def test_api_connects_as_the_limited_role_without_the_owner_secret(self):
        with self.engine.connect() as conn:
            row = conn.execute(text("SELECT current_user, rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = current_user")).one()
        self.assertEqual(row[0], self.settings.postgres_app_user)
        self.assertEqual(row[1:], (False, False, False))
        self.assertFalse(os.path.exists("/run/secrets/postgres_password"), "la API no debe tener la clave del dueño")

    def test_schema_cannot_be_changed(self):
        self.denied("CREATE TABLE intrusa (id int)")
        self.denied("ALTER TABLE job_offers ADD COLUMN intrusa int")
        self.denied("DROP TABLE report_runs")
        self.denied("ALTER TABLE audit_events DISABLE TRIGGER audit_events_no_change")

    def test_history_tables_are_insert_only_even_without_triggers(self):
        for table in ("audit_events", "submission_events", "application_events", "policy_decisions", "autonomy_policies"):
            with self.engine.connect() as conn:
                grants = {r[0] for r in conn.execute(text(
                    "SELECT privilege_type FROM information_schema.role_table_grants WHERE table_name = :t AND grantee = current_user"), {"t": table})}
            self.assertEqual(grants, {"SELECT", "INSERT"}, table)
        self.denied("DELETE FROM audit_events")
        self.denied("TRUNCATE audit_events")

    def test_migration_version_is_read_only(self):
        self.denied("UPDATE alembic_version SET version_num = version_num")

    def test_session_limits(self):
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text("SHOW statement_timeout")).scalar(), "2min")
            self.assertEqual(conn.execute(text("SHOW idle_in_transaction_session_timeout")).scalar(), "5min")


if __name__ == "__main__":
    unittest.main()
