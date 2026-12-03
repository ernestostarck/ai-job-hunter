"""Email Integration: poll Gmail (read only), process recruiting emails and keep each application's history.

Per message:
1. parse locally (links and images are never fetched) and classify with deterministic rules;
2. link it to one application only with conclusive evidence (email_agent.match);
3. linked: store an excerpt as evidence, move the status forward (never backwards, never out of a final state)
   and write an application_events row; an assisted submission waiting for proof is confirmed by the
   company's own email;
4. not conclusive but recruiting-related: pending for the person to review;
5. anything else: only the message id is kept (so it is not read again) — no subject, sender or content.

Polling (G-A): every id in the window goes through the email_sync_items queue (pending -> done | failed), processed
oldest first and at most GMAIL_MAX_MESSAGES_PER_SYNC per run; the watermark only advances when nothing is pending or
failed and the listing was complete, so no message is skipped silently and an interrupted run resumes where it stopped.
"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from ..core.audit import SYSTEM, record_action
from ..core.config import settings
from ..database import SessionLocal
from ..models import Application, ApplicationEvent, EmailIntegration, EmailMessage, EmailSyncItem, EmailSyncRun, Submission
from . import email_agent as agent
from . import gmail_client as gmail
from . import submissions as submission_svc

logger = logging.getLogger(__name__)
PROVIDER = "gmail"
EXCLUDE = "-in:sent -in:drafts -in:chats -in:spam -in:trash"
_sync_lock = threading.Lock()
_access: dict[str, tuple[str, float]] = {}


def _now() -> datetime:
    return datetime.now(timezone.utc)


SEND_PROVIDER = "gmail_send"
PROVIDERS = {"read": PROVIDER, "send": SEND_PROVIDER}


def integration(db, provider: str = PROVIDER) -> EmailIntegration:
    item = db.query(EmailIntegration).filter_by(provider=provider).one_or_none()
    if item is None:
        item = EmailIntegration(provider=provider, status="disconnected", messages_seen=0)
        db.add(item)
        db.flush()
    return item


def send_access_token() -> str:
    """Token del permiso de envío; marca la autorización para reconectar si Google la rechaza."""
    with SessionLocal() as db:
        item = integration(db, SEND_PROVIDER)
        db.commit()
        if item.status != "connected" or not item.refresh_token_encrypted:
            raise gmail.GmailError("El envío con Gmail no está autorizado")
        refresh_token = gmail.decrypt(item.refresh_token_encrypted)
    try:
        return _access_token(refresh_token)
    except gmail.ReauthorizationRequired:
        with SessionLocal() as db:
            integration(db, SEND_PROVIDER).status = "reauthorize"
            db.commit()
        raise


def read_access_token() -> str | None:
    with SessionLocal() as db:
        item = integration(db, PROVIDER)
        db.commit()
        if item.status != "connected" or not item.refresh_token_encrypted:
            return None
        refresh_token = gmail.decrypt(item.refresh_token_encrypted)
    return _access_token(refresh_token)


def _access_token(refresh_token: str) -> str:
    key = hashlib.sha256(refresh_token.encode()).hexdigest()
    cached = _access.get(key)
    if cached and cached[1] > time.monotonic():
        return cached[0]
    token, expires = gmail.refresh(refresh_token)
    _access[key] = (token, expires)
    return token


# ---------------------------------------------------------------- OAuth completion / disconnect

def complete_authorization(code: str, verifier: str, purpose: str = "read") -> str:
    tokens = gmail.exchange_code(code, verifier, purpose)
    # gmail.send no permite leer el perfil: la dirección se toma de la conexión de lectura.
    address = gmail.profile(tokens["access_token"]).get("emailAddress", "") if purpose == "read" else ""
    with SessionLocal() as db:
        item = integration(db, PROVIDERS[purpose])
        if purpose == "send":
            address = integration(db, PROVIDER).email_address or ""
        if item.email_address and item.email_address != address:
            item.watermark = None  # another mailbox: start from the look-back window again
        item.email_address, item.scope = address[:320], str(tokens.get("scope", ""))[:300]
        item.refresh_token_encrypted = gmail.encrypt(tokens["refresh_token"])
        item.status, item.connected_at, item.last_error = "connected", _now(), None
        db.commit()
    _access.clear()
    return address


def disconnect(purpose: str = "read") -> None:
    with SessionLocal() as db:
        item = integration(db, PROVIDERS[purpose])
        if item.refresh_token_encrypted:
            try:
                gmail.revoke(gmail.decrypt(item.refresh_token_encrypted))
            except Exception:  # undecryptable or offline: the local token is destroyed regardless
                pass
        item.refresh_token_encrypted, item.status = None, "disconnected"
        db.commit()
    _access.clear()


# ---------------------------------------------------------------- candidates and status changes

def candidates(db) -> list[dict]:
    items = []
    for app in db.query(Application).filter(Application.status != "withdrawn"):
        codes = []
        for sub in db.query(Submission).filter(Submission.application_id == app.id):
            codes += [(sub.receipt or {}).get("receipt_id"), (sub.evidence or {}).get("code")]
        items.append({"key": f"app:{app.id}", "application_id": app.id, "company": app.company, "role": app.role,
                      "since": app.submitted_at or app.created_at, "codes": [c for c in codes if c], "status": app.status})
    for sub in db.query(Submission).filter(Submission.channel == "assisted", Submission.state == "ready"):
        items.append({"key": f"sub:{sub.id}", "submission_id": sub.id, "company": sub.offer.company, "role": sub.offer.title,
                      "since": sub.created_at, "codes": [], "status": None})
    return items


def change_status(db, application: Application, new_status: str, source: str, message: EmailMessage | None, detail: str) -> None:
    db.add(ApplicationEvent(application_id=application.id, from_status=application.status, to_status=new_status,
                            source=source, email_message_id=message.id if message else None, detail=detail[:2000]))
    application.status = new_status
    if new_status == "submitted" and application.submitted_at is None:
        application.submitted_at = _now()


def _apply(db, message: EmailMessage, candidate: dict, parsed: dict, inherited: bool = False) -> None:
    label = agent.CATEGORY_LABELS[message.category]
    if candidate.get("submission_id"):
        submission = db.get(Submission, candidate["submission_id"])
        if submission.state != "ready" or message.category not in agent.TARGET_STATUS:
            message.state, message.application_id = "pending", None
            return
        text = f"Correo de {parsed['from_name'] or parsed['from_address']} ({parsed['received_at']:%Y-%m-%d %H:%M} UTC): " \
               f"{parsed['subject']}\n\n{agent.excerpt(parsed['body'])[:4000]}"
        submission_svc.record_evidence(db, submission, text, "", None, actor="system")
        db.flush()
        application = db.get(Application, submission.application_id)
        message.action = "Envío asistido confirmado con el correo de la empresa"
        record_action(db, actor=SYSTEM, action="email.assisted_confirm", email_message_id=message.id,
                      application_id=application.id, from_value="ready", to_value=submission.state,
                      reason=f"Envío asistido #{submission.id} confirmado por el correo de la empresa")
    else:
        application = db.get(Application, candidate["application_id"])
    message.application_id = application.id
    if inherited:
        record_action(db, actor=SYSTEM, action="email.thread_inherit", email_message_id=message.id, application_id=application.id,
                      from_value=None, to_value=application.id, reason="Mismo hilo de Gmail que un correo vinculado a esta postulación")
    else:
        record_action(db, actor=SYSTEM, action="email.link", email_message_id=message.id, application_id=application.id,
                      from_value=None, to_value=application.id, reason=f"Evidencia concluyente (puntaje {message.match_score})")
    new_status = agent.status_change(application.status, message.category)
    if new_status:
        actions = [message.action] if message.action else []
        actions.append(f"Estado: {application.status} → {new_status}")
        record_action(db, actor=SYSTEM, action="email.status_change", email_message_id=message.id, application_id=application.id,
                      from_value=application.status, to_value=new_status, reason=f"Correo clasificado como {label}")
        change_status(db, application, new_status, "email", message, f"{label}: {parsed['subject'][:200]}")
        message.action = "; ".join(actions)[:300]
    else:
        db.add(ApplicationEvent(application_id=application.id, from_status=application.status, to_status=application.status,
                                source="email", email_message_id=message.id, detail=f"{label}: {parsed['subject'][:200]}"))
        if agent.TARGET_STATUS.get(message.category) and agent.STATUS_RANK.get(application.status, 0) >= 9:
            message.needs_action = True
            message.action = f"Estado final ({application.status}): revisa este correo"
    if message.category == "info_request":
        message.needs_action = True
        message.action = ((message.action + "; ") if message.action else "") + "Alerta: la empresa pide información"


def process(db, raw: dict, pool: list[dict]) -> EmailMessage:
    parsed = agent.parse(raw)
    if parsed["own_report"]:
        message = EmailMessage(gmail_id=parsed["gmail_id"], received_at=parsed["received_at"], category="unrelated", state="ignored")
        db.add(message)
        return message
    category = agent.classify(parsed["subject"], parsed["body"])
    result = agent.match(parsed, pool)
    candidate, reasons = result["candidate"], list(result["reasons"])
    # G5: herencia por hilo. Solo cuenta un vínculo previo explícito (correo «linked» del mismo hilo con postulación
    # vigente); nunca el remitente por sí solo. Ambiguo o contradicho por la evidencia directa: queda para revisión.
    inherited, conflict = False, None
    thread_apps = thread_links(db, parsed["thread_id"])
    if len(thread_apps) > 1:
        conflict = f"Hilo vinculado a varias postulaciones ({', '.join(f'#{a}' for a in sorted(thread_apps))}): revísalo"
    elif len(thread_apps) == 1:
        thread_app = next(iter(thread_apps))
        direct_app = _candidate_application(db, candidate)
        if candidate is None:
            candidate = next((c for c in pool if c.get("application_id") == thread_app), None) \
                or {"key": f"app:{thread_app}", "application_id": thread_app}
            inherited = True
            reasons.append(f"Mismo hilo que un correo vinculado a la postulación #{thread_app}")
        elif direct_app != thread_app:
            conflict = f"La evidencia apunta a otra postulación que el hilo (#{thread_app}): revísalo"
            candidate = None
    if conflict:
        candidate = None
        reasons.append(conflict)
    reliable = candidate is not None
    if category == "unrelated" and reliable:
        category = "follow_up"
    # Sin vínculo confiable: solo se guarda si trata de un proceso de selección; los envíos masivos
    # (boletines, cursos) se ignoran salvo que vengan de una plataforma de reclutamiento. Un conflicto de hilo
    # siempre se guarda para revisión.
    keep = reliable or bool(conflict) or (category not in ("unrelated", "follow_up")
                                          and agent.has_job_context(parsed["subject"], parsed["body"])
                                          and (not parsed["bulk"] or agent.from_ats(parsed["from_address"])))
    if not keep:
        message = EmailMessage(gmail_id=parsed["gmail_id"], received_at=parsed["received_at"], category="unrelated", state="ignored")
        db.add(message)
        return message
    message = EmailMessage(
        gmail_id=parsed["gmail_id"], thread_id=parsed["thread_id"], received_at=parsed["received_at"],
        from_name=parsed["from_name"] or None, from_address=parsed["from_address"] or None, subject=parsed["subject"],
        body_excerpt=agent.excerpt(parsed["body"]), body_sha256=hashlib.sha256(parsed["body"].encode()).hexdigest(),
        category=category, state="linked" if reliable else "pending", match_score=result["score"],
        match_reasons=reasons, action=conflict[:300] if conflict else None,
        needs_action=category in ("interview", "technical_test", "offer", "info_request"))
    db.add(message)
    db.flush()
    if reliable:
        _apply(db, message, candidate, parsed, inherited=inherited)
    return message


def thread_links(db, thread_id: str | None) -> set[int]:
    """Postulaciones vigentes (no retiradas) a las que está vinculado algún correo «linked» de este hilo."""
    if not thread_id:
        return set()
    rows = db.query(EmailMessage.application_id).join(Application, Application.id == EmailMessage.application_id) \
        .filter(EmailMessage.thread_id == thread_id, EmailMessage.state == "linked", Application.status != "withdrawn").distinct()
    return {app_id for (app_id,) in rows}


def _candidate_application(db, candidate: dict | None) -> int | None:
    if candidate is None:
        return None
    if candidate.get("application_id"):
        return candidate["application_id"]
    submission = db.get(Submission, candidate["submission_id"]) if candidate.get("submission_id") else None
    return submission.application_id if submission else None


# ---------------------------------------------------------------- sync queue (G-A)
# Cada correo de la ventana pasa por email_sync_items: pending -> done | failed. La cola permite recuperar ventanas
# mayores que el tope por pasada, reanudar tras una interrupción y reintentar fallos sin perderlos. El checkpoint
# (watermark) solo avanza cuando no queda nada pendiente ni fallido y el listado fue completo.

def _enqueue(db, integration_id: int, ids: list[str]) -> int:
    """Agrega a la cola los ids listados que aún no se procesaron. Idempotente (restricción única)."""
    if not ids:
        return 0
    processed = {gid for (gid,) in db.query(EmailMessage.gmail_id).filter(EmailMessage.gmail_id.in_(ids))}
    # Procesados antes de existir la cola (o en una pasada interrumpida tras guardar el correo): se marcan como hechos.
    db.query(EmailSyncItem).filter(EmailSyncItem.integration_id == integration_id, EmailSyncItem.state != "done",
                                   EmailSyncItem.gmail_id.in_(processed)) \
        .update({"state": "done", "processed_at": _now()}, synchronize_session=False)
    fresh = [gid for gid in ids if gid not in processed]
    if not fresh:
        return 0
    statement = pg_insert(EmailSyncItem).values([{"integration_id": integration_id, "gmail_id": gid, "state": "pending",
                                                  "attempts": 0} for gid in fresh])
    inserted = db.execute(statement.on_conflict_do_nothing(constraint="uq_email_sync_item").returning(EmailSyncItem.id))
    return len(inserted.all())


def _due(db, integration_id: int, ids: list[str], limit: int) -> list[str]:
    """Pendientes a procesar en esta pasada, del más antiguo al más nuevo (Gmail lista del más nuevo al más antiguo).
    Los que ya no aparecen en el listado (más antiguos que la ventana actual) van primero. Los que esperan un
    reintento (next_attempt_at en el futuro) no se descargan todavía."""
    rows = [gid for (gid,) in db.query(EmailSyncItem.gmail_id).filter(
        EmailSyncItem.integration_id == integration_id, EmailSyncItem.state == "pending",
        or_(EmailSyncItem.next_attempt_at.is_(None), EmailSyncItem.next_attempt_at <= _now()))]
    position = {gid: index for index, gid in enumerate(reversed(ids))}
    return sorted(rows, key=lambda gid: position.get(gid, -1))[:limit]


def _mark_done(db, integration_id: int, gmail_id: str) -> None:
    db.query(EmailSyncItem).filter_by(integration_id=integration_id, gmail_id=gmail_id) \
        .update({"state": "done", "processed_at": _now(), "last_attempt_at": _now(), "next_attempt_at": None},
                synchronize_session=False)


def _error_label(exc: BaseException) -> str:
    """Clase del error (y el detalle propio si es de Gmail, que nunca incluye contenido del correo)."""
    detail = f": {exc}" if isinstance(exc, gmail.GmailError) else ""
    return f"{type(exc).__name__}{detail}"[:120]


def _item_backoff(attempts: int, exc: BaseException) -> timedelta:
    """Espera creciente entre pasadas (base, 2×base, 4×base… hasta el tope); Retry-After manda si pide más."""
    minutes = min(settings.gmail_item_retry_max_minutes, settings.gmail_item_retry_base_minutes * 2 ** max(0, attempts - 1))
    wait = timedelta(minutes=minutes)
    requested = getattr(exc, "retry_after", None)
    return max(wait, timedelta(seconds=requested)) if requested else wait


def _record_failure(integration_id: int, gmail_id: str, exc: BaseException) -> str:
    """Suma un intento y programa el siguiente. Un error permanente o el máximo de intentos dejan el correo «failed»
    (visible, nunca descartado). Devuelve el estado."""
    with SessionLocal() as db:
        item = db.query(EmailSyncItem).filter_by(integration_id=integration_id, gmail_id=gmail_id).with_for_update().one()
        if item.state == "dismissed":  # descartado por la persona mientras se intentaba: no se reactiva
            db.rollback()
            return item.state
        item.attempts += 1
        item.last_error, item.last_attempt_at = _error_label(exc), _now()
        if isinstance(exc, gmail.PermanentGmailError) or item.attempts >= settings.gmail_max_attempts:
            item.state, item.next_attempt_at = "failed", None
        else:
            item.state, item.next_attempt_at = "pending", _now() + _item_backoff(item.attempts, exc)
        db.commit()
        return item.state


# ---------------------------------------------------------------- transient errors (G-B)
_clock = time.monotonic  # reemplazables en los tests
_sleep = time.sleep


def _call(fn, *args, deadline: float):
    """Llama a Gmail reintentando solo errores transitorios: pocos intentos, espera creciente con tope, Retry-After
    respetado y sin pasar el tiempo máximo de la pasada. Los errores de red crudos se tratan como transitorios."""
    attempt = 0
    while True:
        try:
            return fn(*args)
        except gmail.TransientGmailError as exc:
            error = exc
        except gmail.NETWORK_ERRORS as exc:
            error = gmail.as_transient(exc)
            error.__cause__ = exc
        attempt += 1
        wait = error.retry_after if error.retry_after is not None else settings.gmail_retry_base_seconds * 2 ** (attempt - 1)
        if attempt >= settings.gmail_call_attempts or wait > settings.gmail_retry_max_wait_seconds or _clock() + wait > deadline:
            raise error
        _sleep(wait)


def _forget_access(refresh_token: str) -> None:
    _access.pop(hashlib.sha256(refresh_token.encode()).hexdigest(), None)


class _Calls:
    """Llamadas autenticadas de una pasada: reintentos de transitorios y una renovación del token ante un 401."""

    def __init__(self, refresh_token: str, deadline: float):
        self.refresh_token, self.deadline = refresh_token, deadline

    def _token(self) -> str:
        return _call(_access_token, self.refresh_token, deadline=self.deadline)

    def run(self, fn, *args):
        try:
            return _call(fn, self._token(), *args, deadline=self.deadline)
        except gmail.AccessTokenExpired:
            _forget_access(self.refresh_token)  # token vencido: se pide uno nuevo y se reintenta una sola vez
        try:
            return _call(fn, self._token(), *args, deadline=self.deadline)
        except gmail.AccessTokenExpired as exc:
            raise gmail.ReauthorizationRequired("Google rechaza también el token de acceso renovado") from exc


def _cause(exc: BaseException) -> str:
    """Causa visible en el estado de Gmail: solo textos propios (sin tokens, credenciales ni contenido de correos)."""
    return _error_label(exc)[:300]


def _log_unexpected(message_id: str, exc: BaseException) -> None:
    """Error de programación al procesar un correo: queda en el log (tipo y ubicación, sin el texto del error, que
    podría incluir contenido del correo) y en la cola con su intento; la pasada sigue con el resto."""
    frame = traceback.extract_tb(exc.__traceback__)[-1] if exc.__traceback__ else None
    where = f"{frame.filename.rsplit('/', 1)[-1]}:{frame.lineno}" if frame else "?"
    logger.error("Email %s could not be processed (%s at %s)", message_id, type(exc).__name__, where)


def queue_counts(db, integration_id: int) -> dict:
    rows = dict(db.query(EmailSyncItem.state, func.count(EmailSyncItem.id))
                .filter(EmailSyncItem.integration_id == integration_id).group_by(EmailSyncItem.state).all())
    return {"pending": rows.get("pending", 0), "done": rows.get("done", 0), "failed": rows.get("failed", 0),
            "dismissed": rows.get("dismissed", 0)}


# ---------------------------------------------------------------- run history (G-C)

def _close_stale_runs(db, integration_id: int) -> int:
    """Pasadas que siguen «running» más allá del tiempo máximo + margen: el proceso se detuvo sin cerrarlas."""
    limit = _now() - timedelta(seconds=settings.gmail_sync_time_budget_seconds,
                               minutes=settings.gmail_run_stale_margin_minutes)
    stale = db.query(EmailSyncRun).filter(EmailSyncRun.integration_id == integration_id, EmailSyncRun.status == "running",
                                          EmailSyncRun.started_at < limit).all()
    for run in stale:
        run.status, run.finished_at = "interrupted", _now()
        run.reason = "La pasada no terminó (el proceso se detuvo o se cortó); se detectó al iniciar la siguiente"
    return len(stale)


def _start_run(integration_id: int, checkpoint: datetime | None) -> int:
    """Crea la fila de la pasada en su propia transacción, antes de listar: sobrevive a cualquier rollback posterior."""
    with SessionLocal() as db:
        _close_stale_runs(db, integration_id)
        run = EmailSyncRun(integration_id=integration_id, status="running", started_at=_now(), checkpoint_before=checkpoint)
        db.add(run)
        db.commit()
        return run.id


def _abort_run(run_id: int, exc: BaseException) -> None:
    """Corte inesperado de la pasada (excepción no controlada): se intenta cerrarla como interrumpida."""
    try:
        with SessionLocal() as db:
            run = db.get(EmailSyncRun, run_id)
            if run is not None and run.status == "running":
                run.status, run.finished_at = "interrupted", _now()
                run.reason = f"La pasada se cortó por un error inesperado ({type(exc).__name__})"
                db.commit()
    except Exception:  # noqa: BLE001 — si la base no responde, la siguiente pasada la detecta como interrumpida
        logger.warning("Could not close Gmail sync run %s", run_id)


# ---------------------------------------------------------------- polling

def sync() -> dict:
    """Scheduler and API entry point. One run at a time."""
    if not _sync_lock.acquire(blocking=False):
        return {"status": "skipped", "reason": "Ya hay una sincronización en curso"}
    try:
        with SessionLocal() as db:
            item = integration(db)
            db.commit()
            if item.status != "connected" or not item.refresh_token_encrypted:
                return {"status": item.status}
            integration_id, checkpoint = item.id, item.watermark
            refresh_token = gmail.decrypt(item.refresh_token_encrypted)
        run_id = _start_run(integration_id, checkpoint)  # G-C: historial (fila propia, confirmada antes de listar)
        try:
            return _run(run_id, integration_id, refresh_token, checkpoint)
        except BaseException as exc:  # corte inesperado: la pasada queda «interrupted» y el error sigue su curso
            _abort_run(run_id, exc)
            raise
    finally:
        _sync_lock.release()


def _run(run_id: int, integration_id: int, refresh_token: str, checkpoint: datetime | None) -> dict:
    counts = {"listed": 0, "queued": 0, "new": 0, "linked": 0, "pending": 0, "ignored": 0, "errors": 0,
              "backlog": 0, "failed": 0}
    since = (checkpoint or _now() - timedelta(days=settings.gmail_lookback_days)) - timedelta(days=1)
    calls = _Calls(refresh_token, _clock() + settings.gmail_sync_time_budget_seconds)
    try:
        ids = calls.run(gmail.list_message_ids, f"after:{int(since.timestamp())} {EXCLUDE}", settings.gmail_list_ceiling)
    except gmail.ReauthorizationRequired as exc:
        return _finish("reauthorize", str(exc), _with_queue(counts, integration_id), run_id=run_id)
    except gmail.GmailError as exc:  # transitorio agotado, permanente o renovación fallida: no se pudo listar
        return _finish("error", f"No se pudo listar Gmail: {_cause(exc)}", _with_queue(counts, integration_id), run_id=run_id)
    counts["listed"] = len(ids)
    truncated = len(ids) >= settings.gmail_list_ceiling
    with SessionLocal() as db:
        counts["queued"] = _enqueue(db, integration_id, ids)
        db.commit()
        due = _due(db, integration_id, ids, settings.gmail_max_messages_per_sync)
    newest, stopped, consecutive = None, None, 0
    for message_id in due:
        if _clock() >= calls.deadline:
            stopped = "Se alcanzó el tiempo máximo de la pasada; el resto sigue en cola"
            break
        try:
            raw = calls.run(gmail.get_message, message_id)
        except gmail.ReauthorizationRequired as exc:
            return _finish("reauthorize", str(exc), _with_queue(counts, integration_id), run_id=run_id)
        except gmail.GmailError as exc:
            counts["errors"] += 1
            _record_failure(integration_id, message_id, exc)
            consecutive = consecutive + 1 if isinstance(exc, gmail.TransientGmailError) else 0
            if consecutive >= settings.gmail_abort_after_consecutive_errors:
                stopped = f"Pasada detenida tras {consecutive} fallos transitorios seguidos ({_cause(exc)}); el resto sigue en cola"
                break
            continue
        consecutive = 0
        with SessionLocal() as db:
            try:
                message = process(db, raw, candidates(db))
                _mark_done(db, integration_id, message_id)
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                if db.query(EmailMessage.id).filter_by(gmail_id=message_id).first():
                    _mark_done(db, integration_id, message_id)  # otra pasada ya lo guardó: sin duplicarlo
                    db.commit()
                else:  # otra restricción: no se da por procesado
                    counts["errors"] += 1
                    _record_failure(integration_id, message_id, exc)
                continue
            except Exception as exc:  # noqa: BLE001 — un correo malformado no detiene la pasada; queda registrado
                db.rollback()
                _log_unexpected(message_id, exc)
                counts["errors"] += 1
                _record_failure(integration_id, message_id, exc)
                continue
            counts["new"] += 1
            counts[message.state] = counts.get(message.state, 0) + 1
            newest = max(newest or message.received_at, message.received_at)
    _with_queue(counts, integration_id)
    complete = not counts["backlog"] and not counts["failed"] and not truncated and not stopped
    if complete and ids:  # todo lo listado está procesado: el checkpoint es el correo más reciente de la ventana
        with SessionLocal() as db:
            newest = db.query(func.max(EmailMessage.received_at)).filter(EmailMessage.gmail_id.in_(ids)).scalar() or newest
    status = "partial" if counts["errors"] or counts["failed"] or truncated or stopped else "ok"
    error = stopped or (f"La ventana tiene {settings.gmail_list_ceiling} correos o más (tope del listado): "
                        "se procesan los más recientes y el checkpoint no avanza" if truncated else None) \
        or (f"{counts['errors']} correo(s) fallaron en esta pasada y se reintentarán" if counts["errors"] else None) \
        or (f"{counts['failed']} correo(s) fallidos esperan revisión" if counts["failed"] else None)
    return _finish(status, error, counts, newest if complete else None, run_id=run_id)


def _with_queue(counts: dict, integration_id: int) -> dict:
    with SessionLocal() as db:
        queue = queue_counts(db, integration_id)
    counts["backlog"], counts["failed"] = queue["pending"], queue["failed"]
    return counts


def _finish(status: str, error: str | None, counts: dict, newest: datetime | None = None, *, run_id: int) -> dict:
    """Cierra la pasada: integración, checkpoint y fila del historial en una sola transacción."""
    with SessionLocal() as db:
        item = integration(db)
        item.last_sync_at, item.last_sync_status, item.last_error = _now(), status, (error or None) and error[:300]
        item.messages_seen = (item.messages_seen or 0) + counts["new"]
        if newest and (item.watermark is None or newest > item.watermark):
            item.watermark = newest
        if status == "reauthorize":
            item.status = "reauthorize"
        run = db.get(EmailSyncRun, run_id)
        if run is not None:
            run.status, run.finished_at, run.reason = status, _now(), (error or None) and error[:300]
            run.listed, run.queued, run.processed = counts["listed"], counts["queued"], counts["new"]
            run.ignored, run.linked, run.pending = counts.get("ignored", 0), counts.get("linked", 0), counts.get("pending", 0)
            run.errors, run.backlog, run.failed = counts["errors"], counts["backlog"], counts["failed"]
            run.checkpoint_after = item.watermark
        db.commit()
    return {"status": status, "run_id": run_id, **counts}


def scheduled_sync() -> None:
    if gmail.configured():
        try:
            sync()
        except Exception as exc:
            logger.warning("Gmail sync failed (%s)", type(exc).__name__)
        try:
            from ..report import verify_pending_deliveries
            verify_pending_deliveries()
        except Exception as exc:
            logger.warning("Report delivery check failed (%s)", type(exc).__name__)


def integration_status(purpose: str) -> str:
    with SessionLocal() as db:
        status = integration(db, PROVIDERS[purpose]).status
        db.commit()
        return status
