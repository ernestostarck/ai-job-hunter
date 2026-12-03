"""Assisted channel against the real database, inside a transaction that is rolled back (no data kept)."""
import shutil
import unittest

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.test_api_live import api_reachable

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@unittest.skipUnless(api_reachable(), "Database not reachable in this environment")
class AssistedSubmissionTests(unittest.TestCase):
    def setUp(self):
        from app.database import SessionLocal
        from app.models import ApplicationPackage, CandidateProfile, JobOffer
        from app.services import submissions as svc
        self.svc = svc
        self.db = SessionLocal()
        self.addCleanup(self.db.close)
        self.addCleanup(self.db.rollback)
        source_cv = self.db.query(ApplicationPackage.cv_path).first()
        self.profile = self.db.get(CandidateProfile, 1)
        if source_cv is None or self.profile is None or not self.profile.full_name:
            self.skipTest("Needs a profile and at least one prepared package")
        self.offer = JobOffer(source="manual", external_id="test-assisted-rollback", url="https://example.invalid/job/1",
                              title="Backend Developer Test", company="Acme Test", countries=["Chile"], tags=[],
                              profile_types=["software_developer"], dedupe_key="acme test|backend developer test")
        self.db.add(self.offer)
        self.db.flush()
        self.package = ApplicationPackage(offer=self.offer, profile_type="software_developer", language="es",
                                          status="approved", cv_path=source_cv[0], answers=[],
                                          cover_letter=f"Estimado equipo de Acme Test:\nSaludos, {self.profile.full_name}")
        self.db.add(self.package)
        self.db.flush()
        self.package.approved_digest = svc.package_digest(self.package)

    def create(self):
        self.assertEqual(self.svc.channel_for(self.offer), "assisted")
        self.assertEqual(self.svc.preflight(self.db, self.package, False), [])
        submission = self.svc.create(self.db, self.package, self.profile, [], [])
        self.addCleanup(shutil.rmtree, self.svc.storage() / str(submission.id), True)
        return submission

    def test_evidence_confirms_and_logs_the_application(self):
        submission = self.create()
        self.assertEqual(self.svc.check_documents(submission.documents, self.profile, self.offer), [])
        self.svc.record_evidence(self.db, submission, "Recibimos tu postulación a Backend Developer Test en Acme Test.",
                                 "ACME-123", ("captura.png", PNG))
        self.db.flush()
        self.assertEqual(submission.state, "confirmed")
        self.assertEqual(submission.evidence["file"]["content_type"], "image/png")
        self.assertEqual(submission.evidence["warnings"], [])
        self.assertIsNotNone(submission.application_id)
        # Second live submission for the same offer: blocked by the rules and by the partial unique index.
        self.assertTrue(any("Ya existe" in e or "Ya registraste" in e for e in self.svc.preflight(self.db, self.package, False)))

    def test_history_is_append_only(self):
        submission = self.create()
        self.db.flush()
        with self.assertRaises(DBAPIError):
            with self.db.begin_nested():
                self.db.execute(text("UPDATE submission_events SET detail = 'x' WHERE submission_id = :id"), {"id": submission.id})

    def test_duplicate_live_submission_hits_the_unique_index(self):
        from app.models import Submission
        self.create()
        self.db.flush()
        with self.assertRaises(DBAPIError):
            with self.db.begin_nested():
                self.db.add(Submission(package_id=self.package.id, offer_id=self.offer.id, channel="assisted", state="ready",
                                       idempotency_key="k" * 40, package_digest="d" * 64))
                self.db.flush()


if __name__ == "__main__":
    unittest.main()
