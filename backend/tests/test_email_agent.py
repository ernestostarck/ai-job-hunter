import base64
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from app.services import email_agent as agent
from app.services import gmail_client as gmail

NOW = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)


def raw(subject, body, sender="Talento Acme <talento@acme.cl>", html=False, headers=()):
    data = base64.urlsafe_b64encode(body.encode()).decode().rstrip("=")
    part = {"mimeType": "text/html" if html else "text/plain", "body": {"data": data}}
    return {"id": "abc123", "threadId": "t1", "internalDate": str(int(NOW.timestamp() * 1000)),
            "payload": {"mimeType": "multipart/alternative", "headers": [
                {"name": "From", "value": sender}, {"name": "Subject", "value": subject}, *headers], "parts": [part]}}


ACME = {"key": "app:1", "application_id": 1, "company": "Acme SpA", "role": "Backend Developer",
        "since": NOW - timedelta(days=3), "codes": []}
GLOBEX = {"key": "app:2", "application_id": 2, "company": "Globex", "role": "Data Analyst",
          "since": NOW - timedelta(days=3), "codes": ["PIL-1234ABCD"]}


class ClassificationTests(unittest.TestCase):
    def test_categories(self):
        cases = {
            "received": ("Postulación recibida", "Hola, hemos recibido tu postulación al cargo Backend Developer."),
            "interview": ("Entrevista", "Nos gustaría invitarte a una entrevista. ¿Tienes disponibilidad para una entrevista el jueves?"),
            "technical_test": ("Siguiente etapa", "Te enviamos el desafío técnico en HackerRank, tienes 3 días."),
            "rejection": ("Tu postulación", "Gracias por postular. Lamentamos informarte que decidimos avanzar con otros candidatos."),
            "offer": ("Propuesta", "Nos complace ofrecerte el cargo; adjuntamos la carta oferta."),
            "info_request": ("Antecedentes", "Necesitamos que nos envíes tu certificado de título."),
            "unrelated": ("Tu pedido", "Tu pedido de supermercado llega mañana."),
        }
        for expected, (subject, body) in cases.items():
            self.assertEqual(agent.classify(subject, body), expected, body)

    def test_conditional_mentions_are_not_events(self):
        body = ("Gracias por postular, hemos recibido tu postulación. Si tu perfil avanza, te contactaremos para "
                "coordinar una entrevista y una prueba técnica.")
        self.assertEqual(agent.classify("Postulación recibida", body), "received")

    def test_english(self):
        self.assertEqual(agent.classify("Your application", "Thank you for applying. Unfortunately we decided to move forward with other candidates."), "rejection")
        self.assertEqual(agent.classify("Next steps", "We would like to schedule an interview with you."), "interview")


class JobContextTests(unittest.TestCase):
    def test_only_recruiting_emails_are_kept_without_a_link(self):
        self.assertTrue(agent.has_job_context("Tu postulación", "Gracias por tu interés en el cargo de analista."))
        self.assertTrue(agent.has_job_context("Next steps", "We reviewed your application for the Data Analyst position."))
        self.assertFalse(agent.has_job_context("Re: Consulta ceremonia de titulación 2026", "Necesitamos coordinar una reunión con los titulados."))
        self.assertFalse(agent.has_job_context("HR courses have been updated", "Please complete the new modules of your course."))

    def test_ats_senders(self):
        self.assertTrue(agent.from_ats("no-reply@hire.lever.co"))
        self.assertFalse(agent.from_ats("news@udemy.com"))


class ParsingTests(unittest.TestCase):
    def test_html_is_reduced_to_text_and_scripts_dropped(self):
        parsed = agent.parse(raw("Hola", "<html><body><p>Hemos recibido</p><script>alert(1)</script>"
                                 "<img src='https://tracker/x.png'></body></html>", html=True))
        self.assertIn("Hemos recibido", parsed["body"])
        self.assertNotIn("alert", parsed["body"])
        self.assertEqual(parsed["from_address"], "talento@acme.cl")

    def test_own_reports_are_recognized(self):
        parsed = agent.parse(raw("AI Job Hunter · 30-11-2026", "Postulaciones enviadas hoy",
                                 headers=[{"name": "Message-ID", "value": "<123.456@ai-job-hunter.local>"}]))
        self.assertTrue(parsed["own_report"])
        self.assertFalse(agent.parse(raw("Hola", "x"))["own_report"])
        # Gmail reescribe el Message-ID al enviar por API: valen la cabecera propia o el asunto enviado a uno mismo.
        self.assertTrue(agent.parse(raw("x", "y", headers=[{"name": "X-AI-Job-Hunter", "value": "daily-report"}]))["own_report"])
        self.assertTrue(agent.parse(raw("AI Job Hunter · 30-11-2026 · 0 enviadas", "y", sender="yo@gmail.com",
                                        headers=[{"name": "To", "value": "yo@gmail.com"}]))["own_report"])

    def test_unsubscribe_footer_marks_bulk(self):
        self.assertTrue(agent.parse(raw("Curso", "Nuevo contenido. Si no quieres recibir más, unsubscribe aquí."))["bulk"])

    def test_bulk_detection(self):
        parsed = agent.parse(raw("Ofertas", "x", headers=[{"name": "List-Unsubscribe", "value": "<mailto:u@x>"}]))
        self.assertTrue(parsed["bulk"])


class MatchingTests(unittest.TestCase):
    def test_sender_domain_and_role_link_reliably(self):
        parsed = agent.parse(raw("Backend Developer", "Hemos recibido tu postulación al cargo Backend Developer en Acme."))
        result = agent.match(parsed, [ACME, GLOBEX])
        self.assertEqual(result["candidate"]["key"], "app:1")

    def test_receipt_code_links(self):
        parsed = agent.parse(raw("Confirmación", "Tu código de postulación es PIL-1234ABCD", sender="no-reply@ats.example"))
        self.assertEqual(agent.match(parsed, [ACME, GLOBEX])["candidate"]["key"], "app:2")

    def test_words_alone_never_link(self):
        parsed = agent.parse(raw("Entrevista", "Te invitamos a una entrevista para el cargo Backend Developer.",
                                 sender="rrhh@otraempresa.cl"))
        result = agent.match(parsed, [ACME])
        self.assertIsNone(result["candidate"])  # role matches but there is no evidence of the company

    def test_ambiguous_company_with_two_applications_stays_pending(self):
        other = {**ACME, "key": "app:3", "application_id": 3, "role": "Frontend Developer"}
        parsed = agent.parse(raw("Actualización", "Gracias por tu interés en Acme.", sender="talento@acme.cl"))
        self.assertIsNone(agent.match(parsed, [ACME, other])["candidate"])

    def test_email_older_than_application_is_not_linked(self):
        old = {**ACME, "since": NOW + timedelta(days=5)}
        parsed = agent.parse(raw("Backend Developer", "Hemos recibido tu postulación al cargo Backend Developer en Acme."))
        self.assertIsNone(agent.match(parsed, [old])["candidate"])


class StatusTests(unittest.TestCase):
    def test_forward_only_and_final_states_untouched(self):
        self.assertEqual(agent.status_change("submitted", "interview"), "interview")
        self.assertEqual(agent.status_change("interview", "technical_test"), "technical_test")
        self.assertIsNone(agent.status_change("interview", "received"))
        self.assertIsNone(agent.status_change("rejected", "interview"))
        self.assertIsNone(agent.status_change("offer_received", "rejection"))
        self.assertEqual(agent.status_change("interview", "rejection"), "rejected")
        self.assertIsNone(agent.status_change("submitted", "info_request"))


class TokenCryptoTests(unittest.TestCase):
    def test_refresh_token_is_encrypted_and_authenticated(self):
        with tempfile.TemporaryDirectory() as tmp:
            key = Path(tmp) / "k.txt"
            key.write_text("ab" * 32)
            with mock.patch.object(gmail.settings, "gmail_token_key_file", key):
                blob = gmail.encrypt("1//refresh-token")
                self.assertNotIn("refresh", blob)
                self.assertEqual(gmail.decrypt(blob), "1//refresh-token")
                tampered = base64.b64decode(blob)
                tampered = base64.b64encode(tampered[:-1] + bytes([tampered[-1] ^ 1])).decode()
                with self.assertRaises(Exception):
                    gmail.decrypt(tampered)

    def test_oauth_state_is_single_use(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Path(tmp) / "c.json"
            client.write_text('{"web": {"client_id": "x.apps.googleusercontent.com", "client_secret": "s"}}')
            with mock.patch.object(gmail.settings, "gmail_client_file", client):
                url = gmail.authorization_url("http://localhost:3000")
            self.assertIn("gmail.readonly", url)
            self.assertNotIn("gmail.send", url)
            self.assertIn("code_challenge_method=S256", url)
            state = url.split("state=")[1].split("&")[0]
            self.assertIsNotNone(gmail.consume_state(state))
            self.assertIsNone(gmail.consume_state(state))

    def test_send_authorization_is_separate_and_send_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Path(tmp) / "c.json"
            client.write_text('{"web": {"client_id": "x.apps.googleusercontent.com", "client_secret": "s"}}')
            with mock.patch.object(gmail.settings, "gmail_client_file", client):
                url = gmail.authorization_url("http://localhost:3000", "send")
            self.assertIn("gmail.send", url)
            self.assertNotIn("gmail.readonly", url)
            state = url.split("state=")[1].split("&")[0]
            self.assertEqual(gmail.consume_state(state)["purpose"], "send")

    def test_client_file_must_be_a_google_oauth_client(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Path(tmp) / "c.json"
            for content in ("", "{}", '{"web": {"client_id": "abc", "client_secret": "s"}}'):
                client.write_text(content)
                with mock.patch.object(gmail.settings, "gmail_client_file", client):
                    self.assertIsNone(gmail.client_config())


if __name__ == "__main__":
    unittest.main()
