"""Sincronización de Gmail (email_sync.sync) y revisión manual, contra PostgreSQL real.

Aislamiento:
- todo ocurre dentro de una transacción que se revierte al terminar cada test (los commits internos son savepoints);
- se usa una integración propia (provider «gmail_test») y postulaciones de prueba: no se tocan el buzón, la
  integración real ni las postulaciones existentes;
- Gmail se simula sin red y se verifica que nunca se envía un correo.

Los tests marcados con expectedFailure documentan defectos conocidos (G-A, G-B, G-D del plan de validación de Gmail):
describen el comportamiento exigido y pasan a ser tests normales cuando el defecto se corrige.
"""
import base64
import re
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from unittest import mock

TEST_PROVIDER = "gmail_test"
TEST_URL = "https://example.invalid/gmail-sync-test/"


def fake_request(path="/api/gmail/test", session=True):
    """Petición mínima para las rutas: actor_of() la usa para saber quién actúa (sesión del navegador)."""
    from types import SimpleNamespace
    from app.core.security import SESSION_COOKIE
    return SimpleNamespace(headers={}, cookies={SESSION_COOKIE: "x"} if session else {}, url=SimpleNamespace(path=path))


def db_reachable() -> bool:
    try:
        from sqlalchemy import text
        from app.database import engine
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def raw(gmail_id, received, subject, body, sender="Talento Acme <talento@acme.cl>", thread=None, headers=()):
    data = base64.urlsafe_b64encode(body.encode()).decode().rstrip("=")
    return {"id": gmail_id, "threadId": thread or f"th{gmail_id}", "internalDate": str(int(received.timestamp() * 1000)),
            "payload": {"mimeType": "multipart/alternative", "headers": [
                {"name": "From", "value": sender}, {"name": "Subject", "value": subject}, *headers],
                "parts": [{"mimeType": "text/plain", "body": {"data": data}}]}}


class FakeGmail:
    """Buzón simulado con la semántica que usa email_sync: lista ids del más nuevo al más antiguo, con tope."""

    def __init__(self):
        self.messages: dict[str, dict] = {}
        self.fail_once: dict[str, Exception] = {}
        self.fail_always: dict[str, Exception] = {}
        self.list_error: Exception | None = None
        self.list_errors: list[Exception] = []  # se consumen uno por llamada (fallos transitorios que luego se recuperan)
        self.list_calls = 0
        self.fetched: list[str] = []
        self.attempts: dict[str, int] = {}

    def add(self, message: dict):
        self.messages[message["id"]] = message

    def list_message_ids(self, token, query, limit):
        self.list_calls += 1
        if self.list_errors:
            raise self.list_errors.pop(0)
        if self.list_error:
            raise self.list_error
        after = int(re.search(r"after:(\d+)", query).group(1)) * 1000
        found = [m for m in self.messages.values() if int(m["internalDate"]) > after]
        found.sort(key=lambda m: int(m["internalDate"]), reverse=True)
        return [m["id"] for m in found[:limit]]

    def get_message(self, token, message_id):
        self.attempts[message_id] = self.attempts.get(message_id, 0) + 1
        if message_id in self.fail_always:
            raise self.fail_always[message_id]
        if message_id in self.fail_once:
            raise self.fail_once.pop(message_id)
        self.fetched.append(message_id)
        return self.messages[message_id]


@unittest.skipUnless(db_reachable(), "Base de datos no disponible en este entorno")
class SyncTestCase(unittest.TestCase):
    def setUp(self):
        from sqlalchemy.orm import sessionmaker
        from app.database import engine
        from app.models import EmailIntegration
        from app.services import email_sync, gmail_client
        self.sync_module, self.gmail_module = email_sync, gmail_client

        connection = engine.connect()
        outer = connection.begin()
        self.addCleanup(connection.close)
        self.addCleanup(outer.rollback)
        self.Session = sessionmaker(bind=connection, autoflush=False, expire_on_commit=False,
                                    join_transaction_mode="create_savepoint")
        self.db = self.Session()
        self.addCleanup(self.db.close)
        self.db.add(EmailIntegration(provider=TEST_PROVIDER, status="connected", refresh_token_encrypted="x", messages_seen=0))
        self.db.commit()

        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.gmail = FakeGmail()
        self.app_ids: set[int] = set()
        # Reloj controlado: la hora de la base de la sincronización (_now) avanza con advance(); las esperas dentro de
        # una pasada (_sleep) se registran y avanzan un reloj monotónico simulado, sin dormir de verdad.
        self.offset = timedelta(0)
        self.monotonic = 1000.0
        self.slept: list[float] = []
        real_now = email_sync._now

        def fake_sleep(seconds):
            self.slept.append(seconds)
            self.monotonic += seconds

        original_integration, original_candidates = email_sync.integration, email_sync.candidates
        patches = [
            mock.patch.object(email_sync, "_now", lambda: real_now() + self.offset),
            mock.patch.object(email_sync, "_clock", lambda: self.monotonic),
            mock.patch.object(email_sync, "_sleep", fake_sleep),
            mock.patch.object(email_sync, "SessionLocal", self.Session),
            mock.patch.object(email_sync, "integration", lambda db, provider=None: original_integration(db, TEST_PROVIDER)),
            mock.patch.object(email_sync, "candidates",
                              lambda db: [c for c in original_candidates(db) if c.get("application_id") in self.app_ids]),
            mock.patch.object(email_sync, "_access_token", return_value="token"),
            mock.patch.object(gmail_client, "decrypt", return_value="refresh"),
            mock.patch.object(gmail_client, "list_message_ids", self.gmail.list_message_ids),
            mock.patch.object(gmail_client, "get_message", self.gmail.get_message),
        ]
        self.send_raw = mock.patch.object(gmail_client, "send_raw").start()
        self.addCleanup(mock.patch.stopall)
        for patch in patches:
            patch.start()

    def tearDown(self):
        self.send_raw.assert_not_called()  # la sincronización nunca envía correos

    # ------------------------------------------------------------ utilidades
    def application(self, status="submitted", company="Acme SpA", role="Backend Developer", days_ago=20):
        from app.models import Application
        app = Application(company=company, role=role, job_url=f"{TEST_URL}{len(self.app_ids)}-{status}", status=status,
                          submitted_at=self.now - timedelta(days=days_ago))
        self.db.add(app)
        self.db.commit()
        self.app_ids.add(app.id)
        return app

    def at(self, days=0, hours=0):
        return self.now - timedelta(days=days, hours=hours)

    def advance(self, minutes):
        """Avanza la hora de la sincronización (para que venza el próximo intento de un correo)."""
        self.offset += timedelta(minutes=minutes)

    def run_sync(self):
        return self.sync_module.sync()

    def stored(self, gmail_id):
        from app.models import EmailMessage
        self.db.expire_all()
        return self.db.query(EmailMessage).filter_by(gmail_id=gmail_id).one_or_none()

    def integration_row(self):
        from app.models import EmailIntegration
        self.db.expire_all()
        return self.db.query(EmailIntegration).filter_by(provider=TEST_PROVIDER).one()

    def status_of(self, app):
        self.db.expire_all()
        return self.db.get(type(app), app.id).status


class SyncBehaviourTests(SyncTestCase):
    """Comportamiento actual correcto que debe conservarse."""

    def test_new_messages_are_processed_once_and_never_refetched(self):
        self.gmail.add(raw("m1", self.at(2), "Tu pedido", "Tu pedido de supermercado llega mañana."))
        self.gmail.add(raw("m2", self.at(1), "Newsletter", "Novedades de la semana."))
        first = self.run_sync()
        self.assertEqual((first["status"], first["listed"], first["new"], first["errors"]), ("ok", 2, 2, 0))
        second = self.run_sync()
        self.assertEqual((second["new"], second["errors"]), (0, 0))
        self.assertEqual(sorted(self.gmail.fetched), ["m1", "m2"], "un id ya procesado no se vuelve a descargar")
        self.assertEqual(self.integration_row().messages_seen, 2)

    def test_unrelated_emails_keep_only_their_id(self):
        self.gmail.add(raw("m1", self.at(1), "Tu pedido", "Tu pedido de supermercado llega mañana."))
        self.run_sync()
        message = self.stored("m1")
        self.assertEqual((message.state, message.category), ("ignored", "unrelated"))
        self.assertIsNone(message.subject)
        self.assertIsNone(message.body_excerpt)
        self.assertIsNone(message.from_address)

    def test_conclusive_email_links_and_moves_status_forward(self):
        from app.models import ApplicationEvent
        app = self.application("submitted")
        self.gmail.add(raw("m1", self.at(1), "Entrevista Backend Developer",
                           "Nos gustaría invitarte a una entrevista para el cargo Backend Developer en Acme."))
        result = self.run_sync()
        self.assertEqual(result["linked"], 1)
        message = self.stored("m1")
        self.assertEqual((message.state, message.application_id, message.category), ("linked", app.id, "interview"))
        self.assertEqual(self.status_of(app), "interview")
        event = self.db.query(ApplicationEvent).filter_by(application_id=app.id, email_message_id=message.id).one()
        self.assertEqual((event.from_status, event.to_status, event.source), ("submitted", "interview", "email"))

    def test_status_never_moves_backwards(self):
        app = self.application("interview")
        self.gmail.add(raw("m1", self.at(1), "Postulación recibida Backend Developer",
                           "Hemos recibido tu postulación al cargo Backend Developer en Acme."))
        self.run_sync()
        self.assertEqual(self.stored("m1").state, "linked")
        self.assertEqual(self.status_of(app), "interview")

    def test_final_states_are_protected_and_raise_an_alert(self):
        app = self.application("rejected")
        self.gmail.add(raw("m1", self.at(1), "Entrevista Backend Developer",
                           "Nos gustaría invitarte a una entrevista para el cargo Backend Developer en Acme."))
        self.run_sync()
        message = self.stored("m1")
        self.assertEqual(self.status_of(app), "rejected")
        self.assertTrue(message.needs_action)
        self.assertIn("Estado final", message.action)

    def test_inconclusive_recruiting_email_waits_for_review(self):
        self.application("submitted")
        self.gmail.add(raw("m1", self.at(1), "Entrevista", "Te invitamos a una entrevista para el cargo de analista.",
                           sender="RRHH <rrhh@otraempresa.cl>"))
        self.run_sync()
        message = self.stored("m1")
        self.assertEqual((message.state, message.application_id), ("pending", None))

    def test_reauthorization_is_recorded(self):
        self.gmail.list_error = self.gmail_module.ReauthorizationRequired("rechazado")
        result = self.run_sync()
        self.assertEqual(result["status"], "reauthorize")
        row = self.integration_row()
        self.assertEqual((row.status, row.last_sync_status), ("reauthorize", "reauthorize"))

    def test_gmail_error_on_one_message_is_partial_and_counted(self):
        self.gmail.add(raw("m1", self.at(2), "Tu pedido", "Tu pedido llega mañana."))
        self.gmail.add(raw("m2", self.at(1), "Tu pedido", "Tu pedido llega pasado mañana."))
        self.gmail.fail_once["m1"] = self.gmail_module.GmailError("HTTP 500")
        result = self.run_sync()
        self.assertEqual((result["status"], result["errors"], result["new"]), ("partial", 1, 1))
        self.assertEqual(self.integration_row().last_sync_status, "partial")

    def test_concurrent_run_is_skipped(self):
        self.assertTrue(self.sync_module._sync_lock.acquire(blocking=False))
        try:
            self.assertEqual(self.run_sync()["status"], "skipped")
        finally:
            self.sync_module._sync_lock.release()

    def test_disconnected_mailbox_does_nothing(self):
        row = self.integration_row()
        row.status = "disconnected"
        self.db.commit()
        self.assertEqual(self.run_sync(), {"status": "disconnected"})
        self.assertEqual(self.gmail.fetched, [])


class ManualReviewTests(SyncTestCase):
    """La revisión manual (vincular, descartar, reconocer) sigue disponible y respeta las mismas reglas de estado."""

    def setUp(self):
        super().setUp()
        from app.api import gmail as gmail_api
        self.api = gmail_api
        mock.patch.object(gmail_api, "SessionLocal", self.Session).start()
        self.application("submitted", company="Initech", role="Analista")  # sin relación con el remitente: queda pendiente
        self.gmail.add(raw("m1", self.at(1), "Entrevista", "Te invitamos a una entrevista para el cargo de analista.",
                           sender="RRHH <rrhh@otraempresa.cl>"))
        self.run_sync()
        self.message = self.stored("m1")
        self.assertEqual(self.message.state, "pending")

    def review(self, **data):
        return self.api.review_message(self.message.id, self.api.MessageReview(**data), fake_request())

    def test_link_applies_status_only_when_asked(self):
        app = self.application("submitted", company="Globex", role="Data Analyst")
        result = self.review(action="link", application_id=app.id, apply_status=False)
        self.assertEqual((result["state"], self.status_of(app)), ("linked", "submitted"))
        self.review(action="link", application_id=app.id, apply_status=True)
        self.assertEqual(self.status_of(app), "interview")

    def test_manual_link_never_touches_a_final_state(self):
        app = self.application("offer_received", company="Globex", role="Data Analyst")
        self.review(action="link", application_id=app.id, apply_status=True)
        self.assertEqual(self.status_of(app), "offer_received")

    def test_dismiss_and_acknowledge(self):
        self.review(action="acknowledge")
        self.assertEqual(self.stored("m1").state, "pending")
        self.assertIsNotNone(self.stored("m1").reviewed_at)
        self.review(action="dismiss")
        self.assertEqual(self.stored("m1").state, "dismissed")

    def test_ignored_messages_cannot_be_reviewed(self):
        from fastapi import HTTPException
        self.gmail.add(raw("m2", self.at(1), "Tu pedido", "Tu pedido llega mañana."))
        self.run_sync()
        with self.assertRaises(HTTPException) as error:
            self.api.review_message(self.stored("m2").id, self.api.MessageReview(action="dismiss"), fake_request())
        self.assertEqual(error.exception.status_code, 404)


class QueueAndCheckpointTests(SyncTestCase):
    """G-A: cola de sincronización, reanudación y checkpoint que nunca pasa sobre pendientes o fallidos."""

    def queue(self):
        from app.models import EmailSyncItem
        self.db.expire_all()
        return {i.gmail_id: i for i in self.db.query(EmailSyncItem).filter_by(integration_id=self.integration_row().id)}

    def backlog(self, count=5):
        for day in range(count + 5, 5, -1):  # correos entre hace count+5 y hace 6 días
            self.gmail.add(raw(f"b{day}", self.at(day), "Tu pedido", f"Pedido {day}"))

    # G1: antes fallaba (expectedFailure en G-E)
    def test_backlog_beyond_the_per_run_cap_is_recovered(self):
        self.backlog()
        with mock.patch.object(self.sync_module.settings, "gmail_max_messages_per_sync", 3):
            for _ in range(3):
                self.run_sync()
        self.assertEqual([gid for gid in self.gmail.messages if self.stored(gid) is None], [],
                         "ningún correo de la ventana puede quedar sin procesar")

    # G3: antes fallaba (expectedFailure en G-E)
    def test_checkpoint_never_passes_a_failed_message(self):
        self.gmail.add(raw("old", self.at(5), "Tu pedido", "Pedido antiguo"))
        self.gmail.add(raw("new", self.at(0, hours=2), "Tu pedido", "Pedido nuevo"))
        self.gmail.fail_once["old"] = self.gmail_module.GmailError("HTTP 503")
        self.run_sync()
        self.assertIsNone(self.integration_row().watermark, "con un correo fallido pendiente el checkpoint no avanza")
        self.advance(6)  # G-B: el reintento queda programado (espera creciente), no inmediato
        self.run_sync()
        self.assertIsNotNone(self.stored("old"), "el correo que falló debe reintentarse y procesarse")
        self.assertEqual(self.queue()["old"].attempts, 1)
        self.assertEqual(self.integration_row().watermark, self.at(0, hours=2), "al vaciarse la cola, el más reciente")

    # G3: antes fallaba (expectedFailure en G-E)
    def test_processing_error_is_retried(self):
        self.gmail.add(raw("old", self.at(5), "Tu pedido", "Pedido antiguo"))
        self.gmail.add(raw("new", self.at(0, hours=2), "Tu pedido", "Pedido nuevo"))
        original, calls = self.sync_module.process, {"n": 0}

        def flaky(db, message, pool):
            if message["id"] == "old" and calls["n"] == 0:
                calls["n"] += 1
                raise RuntimeError("falla simulada")
            return original(db, message, pool)

        with mock.patch.object(self.sync_module, "process", flaky), self.assertLogs(self.sync_module.logger, "ERROR") as logs:
            self.run_sync()
            self.advance(6)
            self.run_sync()
        self.assertIsNotNone(self.stored("old"))
        # G-B: el error inesperado queda en el log (tipo y ubicación) sin el texto del error, que podría traer contenido
        self.assertTrue(any("RuntimeError at test_email_sync.py" in line for line in logs.output))
        self.assertFalse(any("falla simulada" in line for line in logs.output))

    def test_checkpoint_waits_until_the_backlog_is_drained(self):
        self.backlog()
        with mock.patch.object(self.sync_module.settings, "gmail_max_messages_per_sync", 3):
            first = self.run_sync()
            self.assertEqual((first["new"], first["backlog"]), (3, 2))
            self.assertIsNone(self.integration_row().watermark)
            second = self.run_sync()
        self.assertEqual((second["new"], second["backlog"], second["failed"]), (2, 0, 0))
        self.assertEqual(self.integration_row().watermark, self.at(6))

    def test_oldest_messages_are_processed_first(self):
        self.backlog()
        with mock.patch.object(self.sync_module.settings, "gmail_max_messages_per_sync", 2):
            self.run_sync()
        self.assertEqual(self.gmail.fetched, ["b10", "b9"])

    def test_interrupted_run_resumes_without_duplicates(self):
        from app.models import EmailMessage
        self.backlog()
        original = self.gmail.get_message

        def crash_on_third(token, message_id):
            if len(self.gmail.fetched) == 2:
                raise SystemExit("corte simulado")  # caída del proceso a mitad de la pasada
            return original(token, message_id)

        with mock.patch.object(self.gmail_module, "get_message", crash_on_third), self.assertRaises(SystemExit):
            self.run_sync()
        self.assertFalse(self.sync_module._sync_lock.locked(), "el candado se libera aunque la pasada se corte")
        self.assertIsNone(self.integration_row().watermark)
        self.run_sync()
        ids = [gid for (gid,) in self.db.query(EmailMessage.gmail_id).filter(EmailMessage.gmail_id.like("b%"))]
        self.assertEqual(sorted(ids), sorted(self.gmail.messages), "todos procesados, cada uno una sola vez")
        self.assertTrue(all(item.state == "done" for item in self.queue().values()))

    def test_message_failing_every_time_ends_as_failed_and_visible(self):
        self.gmail.add(raw("bad", self.at(3), "Tu pedido", "Pedido"))
        self.gmail.add(raw("ok", self.at(2), "Tu pedido", "Pedido"))
        with mock.patch.object(self.sync_module.settings, "gmail_max_attempts", 2):
            for _ in range(2):
                self.gmail.fail_once["bad"] = self.gmail_module.GmailError("HTTP 500")
                result = self.run_sync()
                self.advance(30)  # vence la espera del próximo intento
            self.gmail.fetched.clear()
            after = self.run_sync()
        item = self.queue()["bad"]
        self.assertEqual((item.state, item.attempts), ("failed", 2))
        self.assertEqual(item.last_error, "GmailError: HTTP 500")
        self.assertEqual((result["status"], result["failed"]), ("partial", 1))
        self.assertEqual((after["status"], after["failed"]), ("partial", 1), "sigue visible en cada pasada")
        self.assertNotIn("bad", self.gmail.fetched, "un fallido no se reintenta solo indefinidamente")
        self.assertIsNone(self.integration_row().watermark, "un fallido detiene el checkpoint")

    def test_listing_at_the_ceiling_is_partial_and_keeps_the_checkpoint(self):
        self.backlog(3)
        with mock.patch.object(self.sync_module.settings, "gmail_list_ceiling", 3):
            result = self.run_sync()
        self.assertEqual(result["status"], "partial")
        row = self.integration_row()
        self.assertIn("tope del listado", row.last_error)
        self.assertIsNone(row.watermark)

    def test_queue_is_idempotent_and_skips_already_processed_messages(self):
        from app.models import EmailMessage
        self.db.add(EmailMessage(gmail_id="legacy", received_at=self.at(2), category="unrelated", state="ignored"))
        self.db.commit()
        self.gmail.add(raw("legacy", self.at(2), "Tu pedido", "Pedido"))
        self.gmail.add(raw("m1", self.at(1), "Tu pedido", "Pedido"))
        first, second = self.run_sync(), self.run_sync()
        self.assertEqual((first["queued"], second["queued"]), (1, 0))
        self.assertNotIn("legacy", self.gmail.fetched, "lo procesado antes de la cola no se vuelve a descargar")
        self.assertEqual(list(self.queue()), ["m1"])

    def test_queue_never_stores_email_content(self):
        from app.models import EmailSyncItem
        columns = set(EmailSyncItem.__table__.columns.keys())
        self.assertEqual(columns, {"id", "integration_id", "gmail_id", "state", "attempts", "last_error",
                                   "discovered_at", "last_attempt_at", "next_attempt_at", "processed_at",
                                   "dismissed_at", "note"})


class TransientErrorSyncTests(SyncTestCase):
    """G-B: errores transitorios y permanentes durante la sincronización (Gmail simulado, sin red)."""

    def queue_item(self, gmail_id):
        from app.models import EmailSyncItem
        self.db.expire_all()
        return self.db.query(EmailSyncItem).filter_by(integration_id=self.integration_row().id, gmail_id=gmail_id).one()

    def transient(self, message="Google respondió HTTP 503", retry_after=None):
        return self.gmail_module.TransientGmailError(message, retry_after)

    # G2: antes fallaba (expectedFailure en G-E)
    def test_network_error_listing_is_recorded(self):
        self.gmail.list_error = urllib.error.URLError("sin conexión")
        result = self.run_sync()
        self.assertEqual(result["status"], "error")
        row = self.integration_row()
        self.assertEqual(row.last_sync_status, "error")
        self.assertTrue(row.last_error)

    # G2: antes fallaba (expectedFailure en G-E). Ahora el timeout se reintenta dentro de la pasada; si persiste,
    # el correo queda en cola con su intento y la pasada sigue con el resto.
    def test_timeout_on_one_message_does_not_abort_the_run(self):
        self.gmail.add(raw("m1", self.at(2), "Tu pedido", "Pedido 1"))
        self.gmail.add(raw("m2", self.at(1), "Tu pedido", "Pedido 2"))
        self.gmail.fail_always["m1"] = TimeoutError("timed out")
        result = self.run_sync()
        self.assertEqual((result["status"], result["errors"]), ("partial", 1))
        self.assertIsNotNone(self.stored("m2"))
        self.assertEqual(self.gmail.attempts["m1"], 3, "3 intentos dentro de la pasada (gmail_call_attempts)")

    def test_timeout_listing_keeps_the_checkpoint_and_shows_error(self):
        previous = self.at(3)
        row = self.integration_row()
        row.watermark, row.last_sync_status = previous, "ok"
        self.db.commit()
        self.gmail.list_error = TimeoutError("timed out")
        result = self.run_sync()
        row = self.integration_row()
        self.assertEqual((result["status"], row.last_sync_status), ("error", "error"), "una pasada fallida no queda como OK")
        self.assertEqual(row.watermark, previous, "el checkpoint no se mueve si no se pudo listar")
        self.assertIn("No se pudo listar Gmail", row.last_error)
        self.assertIn("TransientGmailError", row.last_error)
        self.assertEqual(self.gmail.list_calls, 3)
        self.assertEqual(self.slept, [2.0, 4.0], "espera creciente entre intentos")

    def test_error_state_is_replaced_by_the_next_successful_run(self):
        self.gmail.list_error = ConnectionResetError("reset")
        self.assertEqual(self.run_sync()["status"], "error")
        self.gmail.list_error = None
        self.assertEqual(self.run_sync()["status"], "ok")
        row = self.integration_row()
        self.assertEqual((row.last_sync_status, row.last_error), ("ok", None))

    def test_connection_error_is_retried_within_the_run(self):
        self.gmail.add(raw("m1", self.at(1), "Tu pedido", "Pedido"))
        self.gmail.list_errors = [ConnectionResetError("reset"), self.transient()]
        result = self.run_sync()
        self.assertEqual((result["status"], result["new"]), ("ok", 1), "se recupera tras dos fallos transitorios")
        self.assertEqual(self.gmail.list_calls, 3)

    def test_retry_after_is_respected(self):
        self.gmail.add(raw("m1", self.at(1), "Tu pedido", "Pedido"))
        self.gmail.list_errors = [self.transient("Google respondió HTTP 429 (límite de uso)", retry_after=7)]
        self.assertEqual(self.run_sync()["status"], "ok")
        self.assertEqual(self.slept, [7])

    def test_retry_after_longer_than_the_cap_is_scheduled_instead_of_waited(self):
        self.gmail.add(raw("m1", self.at(1), "Tu pedido", "Pedido"))
        self.gmail.fail_always["m1"] = self.transient("Google respondió HTTP 429 (límite de uso)", retry_after=3600)
        before = self.sync_module._now()
        result = self.run_sync()
        item = self.queue_item("m1")
        self.assertEqual(self.slept, [], "no se espera dentro de la pasada más allá del tope")
        self.assertEqual((result["status"], item.state, item.attempts), ("partial", "pending", 1))
        self.assertGreaterEqual(item.next_attempt_at, before + timedelta(seconds=3600))

    def test_each_transient_http_status_is_retried(self):
        for code in (500, 502, 503, 504):
            with self.subTest(code=code):
                self.gmail.list_errors = [self.transient(f"Google respondió HTTP {code}")]
                calls = self.gmail.list_calls
                self.assertEqual(self.run_sync()["status"], "ok")
                self.assertEqual(self.gmail.list_calls - calls, 2)

    def test_failed_message_persists_next_attempt_and_is_not_refetched_while_waiting(self):
        self.gmail.add(raw("m1", self.at(1), "Tu pedido", "Pedido"))
        self.gmail.fail_once["m1"] = self.transient()
        with mock.patch.object(self.sync_module.settings, "gmail_call_attempts", 1):
            before = self.sync_module._now()
            self.run_sync()
            item = self.queue_item("m1")
            self.assertEqual((item.state, item.attempts), ("pending", 1))
            self.assertEqual(item.last_error, "TransientGmailError: Google respondió HTTP 503")
            self.assertGreaterEqual(item.next_attempt_at, before + timedelta(minutes=5))
            self.assertLess(item.next_attempt_at, before + timedelta(minutes=6))
            for _ in range(2):  # dentro del período de espera: no se vuelve a descargar
                self.run_sync()
            self.assertEqual(self.gmail.attempts["m1"], 1)
            self.advance(6)
            self.run_sync()
        self.assertEqual(self.gmail.attempts["m1"], 2)
        self.assertIsNotNone(self.stored("m1"))
        self.assertIsNone(self.queue_item("m1").next_attempt_at, "al procesarse se limpia la hora de reintento")

    def test_backoff_between_runs_grows_and_is_capped(self):
        self.gmail.add(raw("m1", self.at(1), "Tu pedido", "Pedido"))
        self.gmail.fail_always["m1"] = self.transient()
        waits = []
        with mock.patch.object(self.sync_module.settings, "gmail_call_attempts", 1), \
                mock.patch.object(self.sync_module.settings, "gmail_max_attempts", 10), \
                mock.patch.object(self.sync_module.settings, "gmail_item_retry_max_minutes", 30):
            for _ in range(5):
                before = self.sync_module._now()
                self.run_sync()
                waits.append(round((self.queue_item("m1").next_attempt_at - before).total_seconds() / 60))
                self.advance(31)
        self.assertEqual(waits, [5, 10, 20, 30, 30])

    def test_exhausted_attempts_end_as_failed(self):
        self.gmail.add(raw("m1", self.at(1), "Tu pedido", "Pedido"))
        self.gmail.fail_always["m1"] = self.transient()
        with mock.patch.object(self.sync_module.settings, "gmail_max_attempts", 2):
            first = self.run_sync()
            self.advance(10)
            second = self.run_sync()
        item = self.queue_item("m1")
        self.assertEqual((item.state, item.attempts, item.next_attempt_at), ("failed", 2, None))
        self.assertEqual((first["status"], second["status"], second["failed"]), ("partial", "partial", 1))
        self.assertEqual(self.gmail.attempts["m1"], 6, "3 intentos por pasada × 2 pasadas")

    def test_permanent_error_fails_immediately_without_retries(self):
        self.gmail.add(raw("m1", self.at(2), "Tu pedido", "Pedido"))
        self.gmail.add(raw("m2", self.at(1), "Tu pedido", "Pedido"))
        self.gmail.fail_always["m1"] = self.gmail_module.PermanentGmailError("Gmail respondió HTTP 404 (el correo ya no existe)")
        result = self.run_sync()
        item = self.queue_item("m1")
        self.assertEqual((item.state, item.attempts), ("failed", 1))
        self.assertEqual(self.gmail.attempts["m1"], 1, "un error permanente no se reintenta")
        self.assertEqual((result["status"], result["failed"]), ("partial", 1))
        self.assertIsNotNone(self.stored("m2"))

    def test_permanent_error_listing_is_an_error_without_retries(self):
        self.gmail.list_error = self.gmail_module.PermanentGmailError("Gmail respondió HTTP 403 (permisos insuficientes)")
        result = self.run_sync()
        self.assertEqual(result["status"], "error")
        self.assertEqual(self.gmail.list_calls, 1)
        self.assertIn("permisos insuficientes", self.integration_row().last_error)
        self.assertEqual(self.integration_row().status, "connected", "un 403 no se confunde con reautorización")

    def test_expired_access_token_is_renewed_once(self):
        self.gmail.add(raw("m1", self.at(1), "Tu pedido", "Pedido"))
        self.gmail.list_errors = [self.gmail_module.AccessTokenExpired("Token de acceso rechazado")]
        with mock.patch.object(self.sync_module, "_access_token", return_value="token") as access:
            result = self.run_sync()
        self.assertEqual((result["status"], result["new"]), ("ok", 1))
        self.assertEqual(self.gmail.list_calls, 2, "el listado se reintenta una sola vez tras renovar el token")
        # token del listado + token renovado + token de la descarga (en producción este último sale de la caché)
        self.assertEqual(access.call_count, 3)
        self.assertEqual(self.integration_row().status, "connected")

    def test_token_rejected_even_after_renewal_requires_reauthorization(self):
        expired = self.gmail_module.AccessTokenExpired("Token de acceso rechazado")
        self.gmail.list_errors = [expired, expired]
        result = self.run_sync()
        row = self.integration_row()
        self.assertEqual((result["status"], row.status), ("reauthorize", "reauthorize"))
        self.assertEqual(self.gmail.list_calls, 2, "sin ciclos: una sola renovación")

    def test_revoked_refresh_token_is_not_retried(self):
        with mock.patch.object(self.sync_module, "_access_token",
                               side_effect=self.gmail_module.ReauthorizationRequired("Google rechazó la autorización")) as access:
            result = self.run_sync()
        self.assertEqual(result["status"], "reauthorize")
        self.assertEqual(access.call_count, 1)
        self.assertEqual(self.gmail.list_calls, 0)

    def test_transient_error_renewing_the_token_is_an_error(self):
        with mock.patch.object(self.sync_module, "_access_token", side_effect=self.transient("Google respondió HTTP 500")) as access:
            result = self.run_sync()
        self.assertEqual(result["status"], "error")
        self.assertEqual(access.call_count, 3)
        self.assertEqual(self.integration_row().status, "connected")

    def test_consecutive_transient_failures_stop_the_run_without_spending_the_rest(self):
        for day in range(9, 3, -1):
            self.gmail.add(raw(f"n{day}", self.at(day), "Tu pedido", f"Pedido {day}"))
            self.gmail.fail_always[f"n{day}"] = TimeoutError("timed out")  # red caída para todos
        result = self.run_sync()
        self.assertEqual((result["status"], result["errors"]), ("partial", 3))
        self.assertIn("fallos transitorios seguidos", self.integration_row().last_error)
        untouched = [gid for gid in self.gmail.messages if gid not in self.gmail.attempts]
        self.assertEqual(len(untouched), 3, "los demás no gastan intentos")
        self.assertTrue(all(self.queue_item(gid).attempts == 0 for gid in untouched))
        self.assertIsNone(self.integration_row().watermark)

    def test_time_budget_stops_the_run_and_keeps_the_rest_queued(self):
        for day in range(9, 5, -1):
            self.gmail.add(raw(f"t{day}", self.at(day), "Tu pedido", f"Pedido {day}"))
        original = self.gmail.get_message

        def slow(token, message_id):
            self.monotonic += 100  # cada descarga tarda 100 s simulados
            return original(token, message_id)

        with mock.patch.object(self.gmail_module, "get_message", slow), \
                mock.patch.object(self.sync_module.settings, "gmail_sync_time_budget_seconds", 250):
            result = self.run_sync()
        self.assertEqual((result["status"], result["new"], result["backlog"]), ("partial", 3, 1))
        self.assertIn("tiempo máximo", self.integration_row().last_error)
        self.assertIsNone(self.integration_row().watermark)

    def test_unexpected_programming_errors_are_not_swallowed_outside_message_processing(self):
        with mock.patch.object(self.sync_module, "_enqueue", side_effect=KeyError("bug")), self.assertRaises(KeyError):
            self.run_sync()
        self.assertFalse(self.sync_module._sync_lock.locked())


class GmailClientClassificationTests(unittest.TestCase):
    """G-B: clasificación de errores reales de urllib en gmail_client (sin red: urlopen simulado)."""

    def setUp(self):
        from app.services import gmail_client
        self.gmail = gmail_client

    def http_error(self, code, body=b"{}", headers=None):
        import email.message
        import io
        message = email.message.Message()
        for key, value in (headers or {}).items():
            message[key] = value
        return urllib.error.HTTPError("https://gmail.googleapis.com/x", code, "error", message, io.BytesIO(body))

    def api_call(self, error):
        with mock.patch("urllib.request.urlopen", side_effect=error):
            self.gmail._get("/messages", "token")

    def token_call(self, error):
        with mock.patch("urllib.request.urlopen", side_effect=error):
            self.gmail._post_form(self.gmail.TOKEN_URL, {"grant_type": "refresh_token"})

    def test_transient_statuses(self):
        for code in (429, 500, 502, 503, 504):
            with self.subTest(code=code), self.assertRaises(self.gmail.TransientGmailError):
                self.api_call(self.http_error(code))

    def test_retry_after_header(self):
        with self.assertRaises(self.gmail.TransientGmailError) as error:
            self.api_call(self.http_error(429, headers={"Retry-After": "12"}))
        self.assertEqual(error.exception.retry_after, 12.0)
        with self.assertRaises(self.gmail.TransientGmailError) as error:
            self.api_call(self.http_error(503))
        self.assertIsNone(error.exception.retry_after)

    def test_network_errors_are_transient(self):
        import http.client
        import ssl
        for exc in (TimeoutError("t"), urllib.error.URLError("down"), ConnectionResetError("r"),
                    http.client.RemoteDisconnected("x"), ssl.SSLError("ssl")):
            with self.subTest(exc=type(exc).__name__), self.assertRaises(self.gmail.TransientGmailError) as error:
                self.api_call(exc)
            self.assertNotIn("gmail.googleapis.com", str(error.exception), "sin URLs ni detalles en el mensaje")

    def test_api_401_is_an_expired_access_token(self):
        with self.assertRaises(self.gmail.AccessTokenExpired):
            self.api_call(self.http_error(401))

    def test_api_403_permission_is_permanent_but_rate_limit_is_transient(self):
        with self.assertRaises(self.gmail.PermanentGmailError):
            self.api_call(self.http_error(403, b'{"error": {"errors": [{"reason": "insufficientPermissions"}]}}'))
        with self.assertRaises(self.gmail.TransientGmailError):
            self.api_call(self.http_error(403, b'{"error": {"errors": [{"reason": "userRateLimitExceeded"}]}}'))

    def test_api_404_and_other_client_errors_are_permanent(self):
        for code in (400, 404):
            with self.subTest(code=code), self.assertRaises(self.gmail.PermanentGmailError):
                self.api_call(self.http_error(code))

    def test_token_endpoint(self):
        with self.assertRaises(self.gmail.ReauthorizationRequired):
            self.token_call(self.http_error(400, b'{"error": "invalid_grant"}'))
        with self.assertRaises(self.gmail.TransientGmailError):
            self.token_call(self.http_error(503))
        with self.assertRaises(self.gmail.PermanentGmailError):
            self.token_call(self.http_error(401, b'{"error": "invalid_client"}'))
        with self.assertRaises(self.gmail.TransientGmailError):
            self.token_call(TimeoutError("t"))

    def test_all_new_errors_are_gmail_errors(self):
        for cls in (self.gmail.TransientGmailError, self.gmail.AccessTokenExpired, self.gmail.PermanentGmailError):
            self.assertTrue(issubclass(cls, self.gmail.GmailError), "compatibilidad con quien ya captura GmailError")


INTERVIEW = ("Entrevista Backend Developer", "Nos gustaría invitarte a una entrevista para el cargo Backend Developer en Acme.")
REPLY = ("Re: coordinación", "¿Te acomoda el martes a las 10?")
RECRUITER = "Ana <ana.reclutadora@gmail.com>"


class ThreadInheritanceTests(SyncTestCase):
    """G5 (resuelto en G-C): herencia del vínculo por hilo de Gmail, solo desde un vínculo previo explícito e inequívoco."""

    def linked_message(self, gmail_id, app, thread, state="linked"):
        """Correo ya procesado y vinculado (o descartado) en un hilo, como lo dejaría una pasada anterior."""
        from app.models import EmailMessage
        message = EmailMessage(gmail_id=gmail_id, thread_id=thread, received_at=self.at(3), subject="Proceso", category="interview",
                               state=state, application_id=app.id, match_score=8, match_reasons=[])
        self.db.add(message)
        self.db.commit()
        return message

    def audit(self, action, email_id):
        from app.models import AuditEvent
        self.db.expire_all()
        return self.db.query(AuditEvent).filter_by(action=action, email_message_id=email_id).all()

    # G5: antes fallaba (expectedFailure en G-E)
    def test_reply_in_a_linked_thread_inherits_the_link(self):
        app = self.application("submitted")
        self.gmail.add(raw("m1", self.at(2), *INTERVIEW, thread="T1"))
        self.gmail.add(raw("m2", self.at(1), *REPLY, sender=RECRUITER, thread="T1"))
        self.run_sync()
        reply = self.stored("m2")
        self.assertEqual((reply.state, reply.application_id), ("linked", app.id))
        self.assertEqual(self.status_of(app), "interview", "heredar el vínculo nunca retrocede el estado")
        self.assertIn("Mismo hilo", " ".join(reply.match_reasons))

    def test_inheritance_is_audited_as_system(self):
        app = self.application("submitted")
        self.gmail.add(raw("m1", self.at(2), *INTERVIEW, thread="T1"))
        self.gmail.add(raw("m2", self.at(1), *REPLY, sender=RECRUITER, thread="T1"))
        self.run_sync()
        events = self.audit("email.thread_inherit", self.stored("m2").id)
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0].actor, events[0].application_id, events[0].method), ("system", app.id, "EVENT"))
        self.assertEqual(len(self.audit("email.link", self.stored("m1").id)), 1, "el primero se vinculó por evidencia")

    def test_no_previous_link_means_no_inheritance(self):
        self.application("submitted")
        self.gmail.add(raw("m2", self.at(1), *REPLY, sender=RECRUITER, thread="T9"))
        self.run_sync()
        message = self.stored("m2")
        self.assertIsNone(message.application_id)
        self.assertNotEqual(message.state, "linked")

    def test_contradictory_thread_links_stay_for_review(self):
        from app.models import EmailMessage
        acme, globex = self.application("submitted"), self.application("submitted", company="Globex", role="Data Analyst")
        self.linked_message("x1", acme, "T2")
        self.linked_message("x2", globex, "T2")
        self.gmail.add(raw("m2", self.at(1), *REPLY, sender=RECRUITER, thread="T2"))
        self.run_sync()
        message = self.stored("m2")
        self.assertEqual((message.state, message.application_id), ("pending", None), "un conflicto se guarda para revisión")
        self.assertIn("varias postulaciones", message.action)
        conflicts = self.api_conflicts()
        self.assertIn(message.id, conflicts)
        self.assertEqual((self.status_of(acme), self.status_of(globex)), ("submitted", "submitted"))
        self.assertEqual(self.db.query(EmailMessage).filter_by(gmail_id="x1").one().application_id, acme.id,
                         "los vínculos históricos del hilo no cambian")

    def test_direct_evidence_contradicting_the_thread_stays_for_review(self):
        acme = self.application("submitted")
        globex = self.application("submitted", company="Globex", role="Data Analyst")
        self.linked_message("x1", acme, "T3")
        self.gmail.add(raw("m2", self.at(1), "Entrevista Data Analyst", "Te invitamos a una entrevista para el cargo Data Analyst en Globex.",
                           sender="Talento Globex <talento@globex.com>", thread="T3"))
        self.run_sync()
        message = self.stored("m2")
        self.assertEqual((message.state, message.application_id), ("pending", None))
        self.assertIn("otra postulación", message.action)
        self.assertEqual(self.status_of(globex), "submitted", "sin vínculo no hay cambio de estado")

    def test_final_state_is_never_changed_by_inheritance(self):
        app = self.application("rejected")
        self.linked_message("x1", app, "T4")
        self.gmail.add(raw("m2", self.at(1), "Re: entrevista", "Nos gustaría invitarte a una entrevista el jueves.",
                           sender=RECRUITER, thread="T4"))
        self.run_sync()
        message = self.stored("m2")
        self.assertEqual((message.state, message.application_id), ("linked", app.id))
        self.assertEqual(self.status_of(app), "rejected")
        self.assertTrue(message.needs_action)

    def test_dismissed_messages_are_not_a_source_and_are_not_reactivated(self):
        app = self.application("submitted")
        dismissed = self.linked_message("x1", app, "T5", state="dismissed")
        self.gmail.add(raw("m2", self.at(1), *REPLY, sender=RECRUITER, thread="T5"))
        self.run_sync()
        self.assertIsNone(self.stored("m2").application_id, "un correo descartado no transmite su vínculo")
        self.assertEqual(self.stored("x1").state, "dismissed", "ni se reactiva")
        self.assertEqual(dismissed.id, self.stored("x1").id)

    def test_withdrawn_application_is_not_inherited(self):
        app = self.application("withdrawn")
        self.linked_message("x1", app, "T6")
        self.gmail.add(raw("m2", self.at(1), *REPLY, sender=RECRUITER, thread="T6"))
        self.run_sync()
        self.assertIsNone(self.stored("m2").application_id)

    def test_inheritance_creates_no_duplicates(self):
        from app.models import EmailMessage
        self.application("submitted")
        self.gmail.add(raw("m1", self.at(2), *INTERVIEW, thread="T7"))
        self.gmail.add(raw("m2", self.at(1), *REPLY, sender=RECRUITER, thread="T7"))
        self.run_sync()
        self.run_sync()
        self.assertEqual(self.db.query(EmailMessage).filter_by(gmail_id="m2").count(), 1)
        self.assertEqual(len(self.audit("email.thread_inherit", self.stored("m2").id)), 1)

    def api_conflicts(self):
        from app.api import gmail as gmail_api
        with mock.patch.object(gmail_api, "SessionLocal", self.Session):
            return [m["id"] for m in gmail_api.list_messages(state="conflicts", limit=100, offset=0)]


class RunHistoryTests(SyncTestCase):
    """G-C: cada pasada deja su fila en email_sync_runs, también cuando falla o se corta."""

    def runs(self):
        from app.models import EmailSyncRun
        self.db.expire_all()
        return self.db.query(EmailSyncRun).filter_by(integration_id=self.integration_row().id).order_by(EmailSyncRun.id).all()

    def test_successful_run_is_recorded_with_consistent_counters(self):
        app = self.application("submitted")
        self.gmail.add(raw("m1", self.at(3), "Tu pedido", "Tu pedido llega mañana."))
        self.gmail.add(raw("m2", self.at(2), *INTERVIEW))
        self.gmail.add(raw("m3", self.at(1), "Entrevista", "Te invitamos a una entrevista para el cargo de analista.",
                           sender="RRHH <rrhh@otraempresa.cl>"))
        result = self.run_sync()
        [run] = self.runs()
        self.assertEqual(result["run_id"], run.id)
        self.assertEqual((run.status, run.listed, run.queued, run.processed), ("ok", 3, 3, 3))
        self.assertEqual((run.ignored, run.linked, run.pending, run.errors, run.backlog, run.failed), (1, 1, 1, 0, 0, 0))
        self.assertEqual(run.processed, run.ignored + run.linked + run.pending, "cada procesado se cuenta una sola vez")
        self.assertIsNone(run.checkpoint_before)
        self.assertEqual(run.checkpoint_after, self.at(1))
        self.assertIsNotNone(run.finished_at)
        self.assertGreaterEqual(run.finished_at, run.started_at)
        self.assertEqual(self.status_of(app), "interview")

    def test_partial_run_is_recorded(self):
        self.gmail.add(raw("m1", self.at(2), "Tu pedido", "Pedido"))
        self.gmail.fail_once["m1"] = self.gmail_module.GmailError("HTTP 500")
        self.run_sync()
        [run] = self.runs()
        self.assertEqual((run.status, run.errors, run.backlog), ("partial", 1, 1))
        self.assertIn("fallaron", run.reason)
        self.assertIsNone(run.checkpoint_after)

    def test_listing_failure_is_recorded_as_error(self):
        self.gmail.list_error = TimeoutError("timed out")
        self.run_sync()
        [run] = self.runs()
        self.assertEqual((run.status, run.listed), ("error", 0))
        self.assertIn("No se pudo listar Gmail", run.reason)
        self.assertIsNotNone(run.finished_at)

    def test_reauthorization_is_recorded(self):
        self.gmail.list_error = self.gmail_module.ReauthorizationRequired("rechazado")
        self.run_sync()
        self.assertEqual(self.runs()[0].status, "reauthorize")

    def test_unexpected_crash_marks_the_run_interrupted(self):
        self.gmail.add(raw("m1", self.at(1), "Tu pedido", "Pedido"))
        with mock.patch.object(self.gmail_module, "get_message", side_effect=SystemExit("corte")), self.assertRaises(SystemExit):
            self.run_sync()
        [run] = self.runs()
        self.assertEqual(run.status, "interrupted")
        self.assertIn("SystemExit", run.reason)

    def test_stale_running_row_is_detected_by_the_next_run_but_a_recent_one_is_not(self):
        from app.models import EmailSyncRun
        integration_id = self.integration_row().id
        old = EmailSyncRun(integration_id=integration_id, status="running", started_at=self.sync_module._now() - timedelta(hours=2))
        recent = EmailSyncRun(integration_id=integration_id, status="running", started_at=self.sync_module._now() - timedelta(minutes=1))
        self.db.add_all([old, recent])
        self.db.commit()
        self.run_sync()
        self.db.expire_all()
        self.assertEqual(self.db.get(EmailSyncRun, old.id).status, "interrupted")
        self.assertIn("no terminó", self.db.get(EmailSyncRun, old.id).reason)
        self.assertEqual(self.db.get(EmailSyncRun, recent.id).status, "running", "una pasada que aún puede estar activa no se toca")

    def test_previous_history_is_preserved(self):
        self.gmail.add(raw("m1", self.at(1), "Tu pedido", "Pedido"))
        self.run_sync()
        self.gmail.list_error = TimeoutError("timed out")
        self.run_sync()
        self.gmail.list_error = None
        self.run_sync()
        self.assertEqual([r.status for r in self.runs()], ["ok", "error", "ok"])

    def test_run_survives_a_rolled_back_message(self):
        self.gmail.add(raw("m1", self.at(1), "Tu pedido", "Pedido"))
        with mock.patch.object(self.sync_module, "process", side_effect=RuntimeError("falla")), \
                self.assertLogs(self.sync_module.logger, "ERROR"):
            self.run_sync()
        [run] = self.runs()
        self.assertEqual((run.status, run.errors), ("partial", 1), "el rollback del correo no borra la pasada")

    def test_disconnected_mailbox_records_no_run(self):
        row = self.integration_row()
        row.status = "disconnected"
        self.db.commit()
        self.run_sync()
        self.assertEqual(self.runs(), [])

    def test_retention_removes_only_old_finished_runs(self):
        import tempfile
        from app.models import EmailSyncItem, EmailSyncRun
        from app.services import privacy
        integration_id = self.integration_row().id
        now = self.sync_module._now()
        old = EmailSyncRun(integration_id=integration_id, status="ok", started_at=now - timedelta(days=100), finished_at=now - timedelta(days=100))
        old_running = EmailSyncRun(integration_id=integration_id, status="running", started_at=now - timedelta(days=100))
        recent = EmailSyncRun(integration_id=integration_id, status="ok", started_at=now - timedelta(days=10), finished_at=now - timedelta(days=10))
        item = EmailSyncItem(integration_id=integration_id, gmail_id="keep", state="failed", attempts=5)
        self.db.add_all([old, old_running, recent, item])
        self.db.commit()
        with mock.patch.object(privacy, "SessionLocal", self.Session), tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(privacy.settings, "cv_storage_path", folder):
            summary = privacy.run_retention()
        self.db.expunge_all()
        exists = lambda model, row_id: self.db.query(model.id).filter_by(id=row_id).first() is not None  # noqa: E731
        self.assertGreaterEqual(summary["sync_runs"], 1)
        self.assertFalse(exists(EmailSyncRun, old.id))
        self.assertTrue(exists(EmailSyncRun, old_running.id), "una pasada en curso nunca se borra")
        self.assertTrue(exists(EmailSyncRun, recent.id))
        self.assertTrue(exists(EmailSyncItem, item.id), "la cola no se toca")


if __name__ == "__main__":
    unittest.main()
