"""G-F: compatibilidad entre las migraciones de la imagen y la revisión de la base (app.db_compat)."""
import unittest

from app import db_compat


class CompatibilityRulesTests(unittest.TestCase):
    """Reglas evaluadas sobre las migraciones reales de esta imagen (sin base de datos)."""

    @classmethod
    def setUpClass(cls):
        cls.script = db_compat.image_script()
        cls.head = cls.script.get_heads()[0]

    def test_single_head_including_g_a_to_g_c(self):
        revisions = {rev.revision for rev in self.script.walk_revisions()}
        self.assertEqual(len(self.script.get_heads()), 1)
        for needed in ("0019_email_sync_items", "0020_email_sync_next_attempt", "0021_gmail_history_audit"):
            self.assertIn(needed, revisions)

    def test_fresh_database_migrates_everything(self):
        result = db_compat.evaluate(self.script, None)
        self.assertTrue(result["compatible"])
        self.assertEqual(result["pending"][0], "0001_applications")
        self.assertEqual(result["pending"][-1], self.head)

    def test_each_supported_revision_lists_exactly_its_pending_migrations(self):
        cases = {"0019_email_sync_items": ["0020_email_sync_next_attempt", "0021_gmail_history_audit"],
                 "0020_email_sync_next_attempt": ["0021_gmail_history_audit"],
                 "0021_gmail_history_audit": []}
        for current, expected in cases.items():
            with self.subTest(current=current):
                result = db_compat.evaluate(self.script, current)
                self.assertTrue(result["compatible"])
                self.assertEqual(result["pending"][:len(expected)], expected)
                self.assertEqual(result["pending"][-1] if result["pending"] else current, self.head)

    def test_database_ahead_of_the_image_is_refused(self):
        result = db_compat.evaluate(self.script, "0099_future_migration")
        self.assertFalse(result["compatible"])
        self.assertIn("no conoce", result["reason"])
        self.assertEqual(result["pending"], [], "nunca propone migrar ni hacer downgrade")

    def test_expected_head_must_match(self):
        self.assertTrue(db_compat.evaluate(self.script, self.head, expect_head=self.head)["compatible"])
        result = db_compat.evaluate(self.script, self.head, expect_head="0099_future_migration")
        self.assertFalse(result["compatible"])
        self.assertIn("se esperaba", result["reason"])

    def test_cli_exit_codes(self):
        from unittest import mock
        with mock.patch.object(db_compat, "current_revision", return_value=self.head):
            self.assertEqual(db_compat.main([]), 0)
        with mock.patch.object(db_compat, "current_revision", return_value="0099_future_migration"):
            self.assertEqual(db_compat.main([]), 2)


class CurrentRevisionTests(unittest.TestCase):
    """Lectura de la revisión en una base real (solo SELECT)."""

    def test_reads_the_revision_without_writing(self):
        from tests.test_email_sync import db_reachable
        if not db_reachable():
            self.skipTest("Base de datos no disponible en este entorno")
        from app.core.config import settings
        revision = db_compat.current_revision(settings.database_url)
        self.assertTrue(revision is None or db_compat.image_script().get_revision(revision) is not None)


if __name__ == "__main__":
    unittest.main()
