import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.services import application_prep as prep
from app.services import submissions as svc
from app.services.submission_adapters import PilotAdapter, validate_schema

PROFILE = SimpleNamespace(full_name="Ana María Pérez Soto", email="ana@example.com", phone="+56 9 1234 5678",
                          linkedin_url="https://www.linkedin.com/in/ana", github_url=None, portfolio_url=None,
                          location_country="Chile")
SCHEMA = validate_schema({"fields": [
    {"name": "first_name", "label": "Nombre", "type": "text", "required": True, "max_length": 100},
    {"name": "last_name", "label": "Apellidos", "type": "text", "required": True, "max_length": 100},
    {"name": "email", "label": "Correo", "type": "email", "required": True},
    {"name": "github", "label": "GitHub", "type": "url", "required": False},
    {"name": "resume", "label": "CV", "type": "file", "required": True, "accept": [".pdf", ".docx"]},
    {"name": "q_availability", "label": "¿Disponibilidad?", "type": "select", "required": True, "options": ["Inmediata", "1 mes"]},
    {"name": "q_salary", "label": "¿Pretensión de renta?", "type": "text", "required": True},
    {"name": "consent_data", "label": "Acepto el tratamiento de mis datos", "type": "checkbox", "required": True, "consent": True},
]})


def package(answers):
    return SimpleNamespace(answers=answers, cover_letter="Carta", status="approved", approved_digest="x")


class SchemaTests(unittest.TestCase):
    def test_untrusted_schema_is_bounded(self):
        for bad in ({"fields": []}, {"fields": [{"name": "../x", "type": "text"}]},
                    {"fields": [{"name": "a", "type": "script"}]},
                    {"fields": [{"name": "a", "type": "text"}, {"name": "a", "type": "text"}]}, []):
            with self.assertRaises(ValueError):
                validate_schema(bad)
        clean = validate_schema({"fields": [{"name": "a", "type": "text", "label": "x\x00y" + "z" * 500}]})
        self.assertNotIn("\x00", clean[0]["label"])
        self.assertLessEqual(len(clean[0]["label"]), 300)

    def test_adapter_rejects_non_http_url(self):
        with self.assertRaises(ValueError):
            PilotAdapter("file:///etc/passwd")


class MappingTests(unittest.TestCase):
    def test_profile_fields_answers_and_select_canonicalization(self):
        result = svc.map_form(SCHEMA, PROFILE, package([
            {"question": "¿Disponibilidad?", "answer": "inmediata", "status": "answered"},
            {"question": "¿Pretensión de renta?", "answer": "A convenir", "status": "answered", "field": "q_salary"}]), {"consent_data"})
        values = {f["name"]: f["value"] for f in result["fields"]}
        self.assertEqual((values["first_name"], values["last_name"]), ("Ana", "María Pérez Soto"))
        self.assertEqual(values["q_availability"], "Inmediata")
        self.assertEqual(values["resume"], "cv")
        self.assertEqual(values["consent_data"], "true")
        self.assertEqual(result["errors"], [])

    def test_consent_is_never_assumed(self):
        result = svc.map_form(SCHEMA, PROFILE, package([]), set())
        consent = next(f for f in result["fields"] if f["name"] == "consent_data")
        self.assertIsNone(consent["value"])
        self.assertEqual(result["missing_consents"], ["Acepto el tratamiento de mis datos"])

    def test_pending_or_missing_answers_block_and_are_reported(self):
        result = svc.map_form(SCHEMA, PROFILE, package([{"question": "¿Pretensión de renta?", "answer": "x", "status": "pending"}]), set())
        self.assertEqual({f["name"] for f in result["unanswered"]}, {"q_availability", "q_salary"})
        self.assertTrue(any("Pretensión" in e for e in result["errors"]))

    def test_invalid_option_is_an_error(self):
        result = svc.map_form(SCHEMA, PROFILE, package([{"question": "¿Disponibilidad?", "answer": "mañana", "status": "answered"},
                                                        {"question": "¿Pretensión de renta?", "answer": "x", "status": "answered"}]), set())
        self.assertTrue(any("debe ser una de" in e for e in result["errors"]))

    def test_unanswered_questions_go_back_to_the_package(self):
        item = package([])
        result = svc.map_form(SCHEMA, PROFILE, item, set())
        self.assertTrue(svc.add_unanswered_questions(item, result["unanswered"]))
        self.assertEqual((item.status, item.approved_digest), ("draft", None))
        self.assertEqual({a["field"] for a in item.answers}, {"q_availability", "q_salary"})
        self.assertEqual(next(a for a in item.answers if a["field"] == "q_availability")["options"], ["Inmediata", "1 mes"])
        self.assertFalse(svc.add_unanswered_questions(item, result["unanswered"]))  # idempotent


class StateMachineTests(unittest.TestCase):
    def test_terminal_states_are_final_and_uncertain_cannot_be_cancelled(self):
        for state in ("confirmed", "failed", "cancelled"):
            self.assertEqual(svc.TRANSITIONS[state], set())
        self.assertNotIn("cancelled", svc.TRANSITIONS["uncertain"])
        self.assertNotIn("submitting", svc.TRANSITIONS["uncertain"])  # never resent before a status lookup

    def test_invalid_transition_raises(self):
        db = mock.Mock()
        item = SimpleNamespace(id=1, state="confirmed")
        with self.assertRaises(svc.SubmissionError):
            svc.transition(db, item, "submitting", "user")
        db.add.assert_not_called()


class DocumentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(svc.settings, "cv_storage_path", self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        cv = Path(self.tmp.name) / "source.docx"
        cv.write_bytes(prep.letter_docx("Ana María Pérez Soto\nDesarrolladora").getvalue())
        self.package = SimpleNamespace(cv_path=str(cv), cover_letter="Estimado equipo de Acme:\nPostulo al cargo.",
                                       answers=[], profile_type="software_developer", language="es")
        self.offer = SimpleNamespace(company="Acme", title="Backend Developer")

    def test_frozen_documents_match_candidate_and_offer(self):
        docs = svc.freeze_documents(7, self.package, PROFILE)
        self.assertEqual(svc.check_documents(docs, PROFILE, self.offer), [])

    def test_tampering_and_wrong_offer_are_detected(self):
        docs = svc.freeze_documents(8, self.package, PROFILE)
        Path(docs[0]["path"]).write_bytes(Path(docs[0]["path"]).read_bytes() + b"x")
        errors = svc.check_documents(docs, PROFILE, SimpleNamespace(company="Otra", title="Otro cargo"))
        self.assertTrue(any("cambió" in e for e in errors))
        self.assertTrue(any("no menciona" in e for e in errors))

    def test_files_outside_storage_are_refused(self):
        docs = svc.freeze_documents(9, self.package, PROFILE)
        docs[0]["path"] = self.package.cv_path  # outside the submissions folder
        self.assertTrue(any("Falta" in e for e in svc.check_documents(docs, PROFILE, self.offer)))

    def test_digest_changes_with_any_reviewed_content(self):
        before = svc.package_digest(self.package)
        self.package.answers = [{"question": "q", "answer": "a"}]
        self.assertNotEqual(before, svc.package_digest(self.package))


class EvidenceTests(unittest.TestCase):
    def submission(self, **kw):
        return SimpleNamespace(id=1, channel="assisted", state="ready", offer=SimpleNamespace(company="Acme", title="Dev"), **kw)

    def test_evidence_requires_real_proof_and_safe_file_types(self):
        db = mock.Mock()
        with self.assertRaises(svc.SubmissionError):
            svc.record_evidence(db, self.submission(), "ok", "", None)
        with self.assertRaises(svc.SubmissionError):
            svc.record_evidence(db, self.submission(), "", "", ("x.png", b"<html><script>"))
        with self.assertRaises(svc.SubmissionError):
            svc.record_evidence(db, SimpleNamespace(id=1, channel="pilot_ats", state="ready"), "x" * 50, "", None)


if __name__ == "__main__":
    unittest.main()


class SelectAlignmentTests(unittest.TestCase):
    def test_free_text_answer_to_a_select_goes_back_to_pending_with_options(self):
        item = package([{"question": "¿Disponibilidad?", "answer": "cuando quieran", "status": "answered"},
                        {"question": "¿Pretensión de renta?", "answer": "A convenir", "status": "answered"}])
        self.assertTrue(svc.align_select_answers(item, SCHEMA))
        first = item.answers[0]
        self.assertEqual((first["status"], first["answer"], first["field"]), ("pending", "", "q_availability"))
        self.assertEqual(first["options"], ["Inmediata", "1 mes"])
        self.assertEqual((item.status, item.approved_digest), ("draft", None))
        self.assertEqual(item.answers[1]["status"], "answered")  # las preguntas abiertas no se tocan

    def test_valid_option_is_kept_and_canonicalized(self):
        item = package([{"question": "¿Disponibilidad?", "answer": "inmediata", "status": "answered"}])
        svc.align_select_answers(item, SCHEMA)
        self.assertEqual((item.answers[0]["answer"], item.answers[0]["status"]), ("Inmediata", "answered"))
