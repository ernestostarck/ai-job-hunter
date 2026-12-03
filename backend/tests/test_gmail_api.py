"""G-C: API de Gmail (revisión manual, cola, historial) y auditoría de acciones de negocio.

Mismo aislamiento que test_email_sync: PostgreSQL real dentro de una transacción revertida, integración propia,
Gmail simulado y ningún correo enviado. Las pruebas HTTP usan TestClient sin iniciar el ciclo de vida de la app
(no arranca el programador de tareas) y con las sesiones de base de datos redirigidas a la transacción de prueba.
"""
import unittest
from datetime import timedelta
from unittest import mock

from fastapi import HTTPException

from tests.test_email_sync import INTERVIEW, SyncTestCase, db_reachable, fake_request, raw

PENDING_EMAIL = ("Entrevista", "Te invitamos a una entrevista para el cargo de analista.")
OTHER_SENDER = "RRHH <rrhh@otraempresa.cl>"


@unittest.skipUnless(db_reachable(), "Base de datos no disponible en este entorno")
class GmailApiTestCase(SyncTestCase):
    def setUp(self):
        super().setUp()
        from app.api import gmail as gmail_api
        self.api = gmail_api
        mock.patch.object(gmail_api, "SessionLocal", self.Session).start()

    def events(self, **filters):
        from app.models import AuditEvent
        self.db.expire_all()
        return self.db.query(AuditEvent).filter(AuditEvent.action.isnot(None)).filter_by(**filters).order_by(AuditEvent.id).all()

    def pending_message(self, gmail_id="p1"):
        self.gmail.add(raw(gmail_id, self.at(1), *PENDING_EMAIL, sender=OTHER_SENDER))
        self.run_sync()
        message = self.stored(gmail_id)
        self.assertEqual(message.state, "pending")
        return message

    def review(self, message, **data):
        return self.api.review_message(message.id, self.api.MessageReview(**data), fake_request(f"/api/gmail/messages/{message.id}"))

    def expect_409(self, fn, *args):
        with self.assertRaises(HTTPException) as error:
            fn(*args)
        self.assertEqual(error.exception.status_code, 409)
        return error.exception.detail

    def queue_item(self, gmail_id, state="failed", attempts=5):
        from app.models import EmailSyncItem
        item = EmailSyncItem(integration_id=self.integration_row().id, gmail_id=gmail_id, state=state, attempts=attempts,
                             last_error="TransientGmailError: Google respondió HTTP 503")
        self.db.add(item)
        self.db.commit()
        return item


class ManualAuditTests(GmailApiTestCase):
    def test_link_is_audited_with_the_session_actor(self):
        app = self.application("submitted", company="Initech", role="Analista")
        message = self.pending_message()
        self.review(message, action="link", application_id=app.id)
        [event] = self.events(action="email.link")
        self.assertEqual((event.actor, event.email_message_id, event.application_id), ("browser_session", message.id, app.id))
        self.assertEqual((event.from_value, event.to_value, event.method, event.status_code), (None, str(app.id), "EVENT", 200))
        self.assertEqual(event.path, f"/api/gmail/messages/{message.id}")

    def test_relink_keeps_previous_and_new_application(self):
        first = self.application("submitted", company="Initech", role="Analista")
        second = self.application("submitted", company="Globex", role="Data Analyst")
        message = self.pending_message()
        self.review(message, action="link", application_id=first.id)
        self.review(message, action="link", application_id=second.id)
        [event] = self.events(action="email.relink")
        self.assertEqual((event.from_value, event.to_value, event.application_id), (str(first.id), str(second.id), second.id))
        self.assertEqual(self.stored("p1").application_id, second.id)

    def test_unlink_returns_to_pending_and_never_reverts_the_status(self):
        app = self.application("submitted", company="Initech", role="Analista")
        message = self.pending_message()
        self.review(message, action="link", application_id=app.id, apply_status=True)
        self.assertEqual(self.status_of(app), "interview")
        self.review(message, action="unlink")
        self.assertEqual((self.stored("p1").state, self.stored("p1").application_id), ("pending", None))
        self.assertEqual(self.status_of(app), "interview", "desvincular no retrocede el estado")
        [event] = self.events(action="email.unlink")
        self.assertEqual((event.from_value, event.to_value), (str(app.id), None))
        self.expect_409(lambda: self.review(message, action="unlink"))

    def test_status_change_is_audited_and_final_states_are_protected(self):
        app = self.application("submitted", company="Initech", role="Analista")
        final = self.application("offer_received", company="Globex", role="Data Analyst")
        message = self.pending_message()
        self.review(message, action="link", application_id=app.id, apply_status=True)
        [event] = self.events(action="email.status_change")
        self.assertEqual((event.from_value, event.to_value, event.actor), ("submitted", "interview", "browser_session"))
        self.review(message, action="link", application_id=final.id, apply_status=True)
        self.assertEqual(self.status_of(final), "offer_received")
        self.assertEqual(len(self.events(action="email.status_change")), 1, "un estado final no genera cambio")

    def test_dismiss_and_acknowledge_are_audited_once(self):
        message = self.pending_message()
        self.review(message, action="acknowledge")
        self.expect_409(lambda: self.review(message, action="acknowledge"))
        self.review(message, action="dismiss")
        self.expect_409(lambda: self.review(message, action="dismiss"))
        self.assertEqual(len(self.events(action="email.acknowledge")), 1)
        [dismiss] = self.events(action="email.dismiss")
        self.assertEqual((dismiss.from_value, dismiss.to_value), ("pending", "dismissed"))
        self.expect_409(lambda: self.review(message, action="link", application_id=self.application("submitted").id))

    def test_repeating_a_link_without_effect_is_409_without_event(self):
        app = self.application("submitted", company="Initech", role="Analista")
        message = self.pending_message()
        self.review(message, action="link", application_id=app.id)
        self.expect_409(lambda: self.review(message, action="link", application_id=app.id))
        self.assertEqual(len(self.events(email_message_id=message.id)), 1)

    def test_failed_operation_leaves_no_event(self):
        app = self.application("submitted", company="Initech", role="Analista")
        message = self.pending_message()
        with mock.patch.object(self.sync_module, "change_status", side_effect=RuntimeError("falla")), self.assertRaises(RuntimeError):
            self.review(message, action="link", application_id=app.id, apply_status=True)
        self.assertEqual(self.events(email_message_id=message.id), [], "operación revertida: sin evento")
        self.assertEqual(self.stored("p1").state, "pending")

    def test_missing_application_and_ignored_messages(self):
        message = self.pending_message()
        with self.assertRaises(HTTPException) as error:
            self.review(message, action="link", application_id=999999)
        self.assertEqual(error.exception.status_code, 404)
        with self.assertRaises(HTTPException) as error:
            self.review(message, action="link")
        self.assertEqual(error.exception.status_code, 422)


class SystemAuditTests(GmailApiTestCase):
    def test_automatic_actions_are_audited_as_system(self):
        app = self.application("submitted")
        self.gmail.add(raw("m1", self.at(1), *INTERVIEW))
        self.run_sync()
        message = self.stored("m1")
        actions = {(e.action, e.actor, e.from_value, e.to_value) for e in self.events(email_message_id=message.id)}
        self.assertEqual(actions, {("email.link", "system", None, str(app.id)), ("email.status_change", "system", "submitted", "interview")})

    def test_audit_rows_have_no_email_content(self):
        self.application("submitted")
        self.gmail.add(raw("m1", self.at(1), *INTERVIEW))
        self.run_sync()
        for event in self.events():
            text = " ".join(str(v) for v in (event.path, event.target, event.from_value, event.to_value, event.reason) if v)
            self.assertNotIn("invitarte", text)
            self.assertNotIn("talento@acme.cl", text)


class QueueManagementTests(GmailApiTestCase):
    def retry(self, item):
        return self.api.retry_queue_item(item.id, fake_request(f"/api/gmail/queue/{item.id}/retry"))

    def dismiss(self, item, reason=None):
        body = self.api.QueueDismiss(reason=reason) if reason is not None else None
        return self.api.dismiss_queue_item(item.id, fake_request(f"/api/gmail/queue/{item.id}/dismiss"), body)

    def test_queue_listing_by_state_with_pagination(self):
        for index in range(3):
            self.queue_item(f"f{index}")
        self.queue_item("p0", state="pending", attempts=1)
        page = self.api.list_queue(state="failed", limit=2, offset=0)
        self.assertEqual((len(page["items"]), page["total"]), (2, 3))
        self.assertEqual(len(self.api.list_queue(state="failed", limit=2, offset=2)["items"]), 1)
        self.assertEqual(self.api.list_queue(state="pending", limit=50, offset=0)["total"], 1)
        self.assertEqual(set(self.api.list_queue(state="failed", limit=1, offset=0)["items"][0]),
                         {"id", "gmail_id", "state", "attempts", "last_error", "discovered_at", "last_attempt_at",
                          "next_attempt_at", "dismissed_at", "note"}, "solo metadatos, sin contenido")

    def test_retry_keeps_attempts_and_gives_exactly_one_more_chance(self):
        self.gmail.add(raw("f1", self.at(1), "Tu pedido", "Pedido"))
        item = self.queue_item("f1", attempts=5)
        result = self.retry(item)
        self.assertEqual((result["state"], result["attempts"], result["next_attempt_at"]), ("pending", 5, None))
        self.assertEqual(self.gmail.fetched, [], "el endpoint no descarga el correo")
        self.expect_409(self.retry, item)  # doble reintento: ya está pendiente
        [event] = self.events(action="queue.retry")
        self.assertEqual((event.from_value, event.to_value, event.sync_item_id, event.actor), ("failed", "pending", item.id, "browser_session"))
        self.gmail.fail_always["f1"] = self.gmail_module.TransientGmailError("Google respondió HTTP 503")
        with mock.patch.object(self.sync_module.settings, "gmail_call_attempts", 1):
            self.run_sync()
        self.db.expire_all()
        refreshed = self.db.get(type(item), item.id)
        self.assertEqual((refreshed.state, refreshed.attempts), ("failed", 6), "una sola oportunidad más")

    def test_retried_item_is_processed_by_the_next_run(self):
        self.gmail.add(raw("f1", self.at(1), "Tu pedido", "Pedido"))
        item = self.queue_item("f1")
        self.retry(item)
        self.run_sync()
        self.assertIsNotNone(self.stored("f1"))
        self.db.expire_all()
        self.assertEqual(self.db.get(type(item), item.id).state, "done")

    def test_only_failed_items_can_be_retried(self):
        self.expect_409(self.retry, self.queue_item("p1", state="pending", attempts=1))
        self.expect_409(self.retry, self.queue_item("d1", state="done", attempts=1))

    def test_dismiss_resolves_without_deleting_and_is_never_fetched_again(self):
        self.gmail.add(raw("f1", self.at(1), "Tu pedido", "Pedido"))
        self.gmail.add(raw("ok1", self.at(2), "Tu pedido", "Otro pedido"))  # da al checkpoint un correo procesado
        item = self.queue_item("f1")
        result = self.dismiss(item, "Correo de prueba sin relación")
        self.assertEqual((result["state"], result["note"]), ("dismissed", "Correo de prueba sin relación"))
        self.assertIsNotNone(result["dismissed_at"])
        self.expect_409(self.dismiss, item)
        [event] = self.events(action="queue.dismiss")
        self.assertEqual((event.from_value, event.to_value, event.reason), ("failed", "dismissed", "Correo de prueba sin relación"))
        sync = self.run_sync()
        self.assertNotIn("f1", self.gmail.fetched)
        self.assertEqual((sync["queued"], sync["failed"], sync["backlog"]), (1, 0, 0), "f1 no se reencola (solo ok1) ni cuenta para el checkpoint")
        self.assertIsNotNone(self.integration_row().watermark, "un descartado no detiene el checkpoint")
        self.db.expire_all()
        self.assertEqual(self.db.get(type(item), item.id).state, "dismissed")

    def test_dismissed_item_is_not_reactivated_by_a_concurrent_failure(self):
        item = self.queue_item("f1", state="pending", attempts=1)
        self.dismiss(item)
        self.sync_module._record_failure(item.integration_id, "f1", self.gmail_module.TransientGmailError("x"))
        self.db.expire_all()
        self.assertEqual(self.db.get(type(item), item.id).state, "dismissed")

    def test_queue_state_persists_across_sessions(self):
        item = self.queue_item("f1")
        self.dismiss(item, "motivo")
        fresh = self.Session()
        try:
            self.assertEqual(fresh.get(type(item), item.id).state, "dismissed")
        finally:
            fresh.close()

    def test_items_of_another_integration_are_out_of_scope(self):
        from app.models import EmailIntegration, EmailSyncItem
        other = EmailIntegration(provider="gmail_other", status="connected", messages_seen=0)
        self.db.add(other)
        self.db.commit()
        foreign = EmailSyncItem(integration_id=other.id, gmail_id="z1", state="failed", attempts=5)
        self.db.add(foreign)
        self.db.commit()
        for action in (self.retry, self.dismiss):
            with self.assertRaises(HTTPException) as error:
                action(foreign)
            self.assertEqual(error.exception.status_code, 404)

    def test_dismiss_reason_is_validated(self):
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):
            self.api.QueueDismiss(reason="x" * 301)


class RunsAndStatusTests(GmailApiTestCase):
    def test_runs_are_paginated_newest_first(self):
        for _ in range(3):
            self.run_sync()
        page = self.api.list_runs(limit=2, offset=0)
        self.assertEqual((len(page["items"]), page["total"]), (2, 3))
        self.assertGreater(page["items"][0]["id"], page["items"][1]["id"])
        self.assertIsNotNone(page["items"][0]["duration_seconds"])

    def test_status_exposes_last_run_queue_and_conflicts(self):
        self.queue_item("f1")
        self.queue_item("d1", state="dismissed", attempts=1)
        self.run_sync()
        status = self.api.status()
        self.assertEqual(status["last_run"]["status"], "partial")
        self.assertEqual((status["queue"]["failed"], status["queue"]["dismissed"]), (1, 1))
        self.assertIn("conflicts", status)
        self.assertNotIn("refresh_token_encrypted", str(status))

    def test_message_listing_paginates(self):
        for index in range(3):
            self.gmail.add(raw(f"p{index}", self.at(index + 1), *PENDING_EMAIL, sender=OTHER_SENDER))
        self.run_sync()
        first = self.api.list_messages(state="pending", limit=2, offset=0)
        second = self.api.list_messages(state="pending", limit=2, offset=2)
        self.assertEqual((len(first), len(second)), (2, 1))
        self.assertFalse({m["id"] for m in first} & {m["id"] for m in second})


class AsgiClient:
    """Cliente HTTP mínimo sobre ASGI (sin dependencias nuevas): pasa por todos los middlewares reales de la app
    (host permitido, tamaño, auditoría HTTP) y no inicia su ciclo de vida, así que no arranca tareas programadas."""

    class Response:
        def __init__(self, status_code, body):
            self.status_code, self.text = status_code, body.decode("utf-8", "replace")

        def json(self):
            import json
            return json.loads(self.text)

    def __init__(self, app):
        self.app = app

    def request(self, method, path, json_body=None, headers=None):
        import asyncio
        import json
        from urllib.parse import urlsplit
        parts = urlsplit(path)
        body = json.dumps(json_body).encode() if json_body is not None else b""
        raw_headers = [(b"host", b"localhost")] + [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        if json_body is not None:
            raw_headers += [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method.upper(), "scheme": "http",
                 "path": parts.path, "raw_path": parts.path.encode(), "query_string": parts.query.encode(), "headers": raw_headers,
                 "client": ("127.0.0.1", 50000), "server": ("localhost", 80), "root_path": ""}
        sent = {"status": None, "body": b""}

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                sent["status"] = message["status"]
            elif message["type"] == "http.response.body":
                sent["body"] += message.get("body", b"")

        asyncio.run(self.app(scope, receive, send))
        return self.Response(sent["status"], sent["body"])

    def get(self, path, headers=None):
        return self.request("GET", path, headers=headers)

    def post(self, path, json=None, headers=None):
        return self.request("POST", path, json_body=json, headers=headers)


class HttpLayerTests(GmailApiTestCase):
    """Autenticación, validación y paginación a través de la capa HTTP real (cliente ASGI, sin ciclo de vida)."""

    def setUp(self):
        super().setUp()
        from app.core import audit
        from app.core.config import settings
        from app.main import app
        mock.patch.object(audit, "SessionLocal", self.Session).start()  # la auditoría HTTP también queda en la transacción
        self.client = AsgiClient(app)
        self.auth = {"Authorization": "Bearer " + settings.api_token.get_secret_value()}

    def test_authentication_is_required(self):
        for method, path in (("get", "/api/gmail/runs"), ("get", "/api/gmail/queue"), ("post", "/api/gmail/queue/1/retry"),
                             ("post", "/api/gmail/queue/1/dismiss")):
            self.assertEqual(getattr(self.client, method)(path).status_code, 401, path)

    def test_validation_errors(self):
        self.assertEqual(self.client.get("/api/gmail/queue?state=done", headers=self.auth).status_code, 422)
        self.assertEqual(self.client.get("/api/gmail/runs?limit=0", headers=self.auth).status_code, 422)
        self.assertEqual(self.client.get("/api/gmail/messages?offset=-1", headers=self.auth).status_code, 422)
        item = self.queue_item("f1")
        response = self.client.post(f"/api/gmail/queue/{item.id}/dismiss", json={"reason": "x" * 301}, headers=self.auth)
        self.assertEqual(response.status_code, 422)

    def test_retry_and_dismiss_over_http(self):
        item = self.queue_item("f1")
        self.assertEqual(self.client.post(f"/api/gmail/queue/{item.id}/retry", headers=self.auth).status_code, 200)
        response = self.client.post(f"/api/gmail/queue/{item.id}/retry", headers=self.auth)
        self.assertEqual(response.status_code, 409)
        self.assertIn("fallidos", response.json()["detail"])
        self.assertEqual(self.client.post("/api/gmail/queue/999999/retry", headers=self.auth).status_code, 404)
        self.assertEqual(self.client.post(f"/api/gmail/queue/{item.id}/dismiss", json={}, headers=self.auth).status_code, 200)
        [event] = self.events(action="queue.retry")
        self.assertEqual(event.actor, "api_token")

    def test_runs_and_queue_pagination_over_http(self):
        for index in range(3):
            self.queue_item(f"f{index}")
        body = self.client.get("/api/gmail/queue?state=failed&limit=2&offset=1", headers=self.auth).json()
        self.assertEqual((len(body["items"]), body["total"], body["offset"]), (2, 3, 1))
        self.run_sync()
        self.assertEqual(self.client.get("/api/gmail/runs", headers=self.auth).json()["total"], 1)

    def test_errors_do_not_leak_internals(self):
        response = self.client.post("/api/gmail/queue/abc/retry", headers=self.auth)
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("Traceback", response.text)


if __name__ == "__main__":
    unittest.main()
