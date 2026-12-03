"""Email Integration API: connect Gmail (read only), sync, review emails and application history."""
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from ..core.audit import record_action
from ..core.config import settings
from ..core.security import actor_of, require_api_token, session_origins
from ..database import SessionLocal
from ..models import Application, ApplicationEvent, EmailMessage, EmailSyncItem, EmailSyncRun
from ..services import email_agent as agent
from ..services import email_sync
from ..services import gmail_client as gmail

router = APIRouter(prefix="/api")
protected = [Depends(require_api_token)]


class MessageReview(BaseModel):
    action: Literal["link", "unlink", "dismiss", "acknowledge"]
    application_id: int | None = Field(default=None, ge=1)
    apply_status: bool = False


class QueueDismiss(BaseModel):
    reason: str | None = Field(default=None, max_length=300)


def _run_view(r: EmailSyncRun) -> dict:
    duration = (r.finished_at - r.started_at).total_seconds() if r.finished_at else None
    return {"id": r.id, "started_at": r.started_at, "finished_at": r.finished_at, "duration_seconds": duration,
            "status": r.status, "listed": r.listed, "queued": r.queued, "processed": r.processed, "ignored": r.ignored,
            "linked": r.linked, "pending": r.pending, "errors": r.errors, "backlog": r.backlog, "failed": r.failed,
            "checkpoint_before": r.checkpoint_before, "checkpoint_after": r.checkpoint_after, "reason": r.reason}


def _queue_item(i: EmailSyncItem) -> dict:
    """Solo metadatos: la cola nunca guarda contenido (muchos de estos correos ni siquiera se descargaron)."""
    return {"id": i.id, "gmail_id": i.gmail_id, "state": i.state, "attempts": i.attempts, "last_error": i.last_error,
            "discovered_at": i.discovered_at, "last_attempt_at": i.last_attempt_at, "next_attempt_at": i.next_attempt_at,
            "dismissed_at": i.dismissed_at, "note": i.note}


def _conflict_filter(query):
    """Pendientes cuyo hilo tiene algún correo vinculado: si no heredaron el vínculo es porque hay ambigüedad o
    contradicción. Se calcula al vuelo (sin columna), así refleja siempre el estado actual de los vínculos."""
    linked = aliased(EmailMessage)
    thread_linked = select(linked.id).where(linked.thread_id == EmailMessage.thread_id, linked.state == "linked",
                                            linked.application_id.isnot(None)).exists()
    return query.filter(EmailMessage.state == "pending", EmailMessage.thread_id.isnot(None), thread_linked)


def _message(m: EmailMessage) -> dict:
    return {"id": m.id, "received_at": m.received_at, "from_name": m.from_name, "from_address": m.from_address,
            "subject": m.subject, "excerpt": m.body_excerpt, "category": m.category,
            "category_label": agent.CATEGORY_LABELS.get(m.category, m.category), "state": m.state,
            "application_id": m.application_id, "match_score": m.match_score, "match_reasons": m.match_reasons,
            "action": m.action, "needs_action": m.needs_action, "reviewed_at": m.reviewed_at}


@router.get("/gmail/status", dependencies=protected)
def status():
    with SessionLocal() as db:
        item = email_sync.integration(db)
        db.commit()
        counts = dict(db.query(EmailMessage.state, func.count(EmailMessage.id)).group_by(EmailMessage.state).all())
        alerts = db.query(func.count(EmailMessage.id)).filter(EmailMessage.needs_action.is_(True),
                                                              EmailMessage.reviewed_at.is_(None)).scalar()
        queue = email_sync.queue_counts(db, item.id)
        last_run = db.query(EmailSyncRun).filter_by(integration_id=item.id).order_by(EmailSyncRun.started_at.desc(), EmailSyncRun.id.desc()).first()
        conflicts = _conflict_filter(db.query(func.count(EmailMessage.id))).scalar()
        sender = email_sync.integration(db, email_sync.SEND_PROVIDER)
        db.commit()
        return {"configured": gmail.configured(), "status": item.status, "email_address": item.email_address,
                "queue": queue, "last_run": _run_view(last_run) if last_run else None, "conflicts": conflicts,
                "send_status": sender.status, "send_connected_at": sender.connected_at,
                "scope": item.scope, "connected_at": item.connected_at, "last_sync_at": item.last_sync_at,
                "last_sync_status": item.last_sync_status, "last_error": item.last_error,
                "messages_seen": item.messages_seen, "counts": counts, "alerts": alerts,
                "redirect_uri": settings.gmail_redirect_uri, "poll_minutes": settings.gmail_poll_minutes}


@router.post("/gmail/connect", dependencies=protected)
def connect(request: Request, purpose: Literal["read", "send"] = "read"):
    """purpose=read: lectura (seguimiento). purpose=send: solo envío del reporte diario a tu dirección."""
    origin = request.headers.get("origin") or ""
    return_to = origin if origin in session_origins() else "http://localhost:3000"
    try:
        if purpose == "send" and email_sync.integration_status("read") != "connected":
            raise gmail.GmailError("Conecta primero Gmail en modo lectura")
        return {"authorization_url": gmail.authorization_url(return_to, purpose)}
    except gmail.GmailError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/gmail/oauth/callback", include_in_schema=False)
def oauth_callback(state: str = Query(default="", max_length=200), code: str = Query(default="", max_length=2000),
                   error: str = Query(default="", max_length=200)):
    """Google redirects the browser here. No session cookie arrives on this cross-site navigation, so the request
    is authenticated by the single-use state (10 min) bound to the PKCE verifier created by /gmail/connect."""
    entry = gmail.consume_state(state) if state else None
    if entry is None:
        raise HTTPException(status_code=400, detail="Autorización inválida o vencida; vuelve a conectar Gmail desde el panel")
    target = entry["return_to"] if urlsplit(entry["return_to"]).scheme in ("http", "https") else "http://localhost:3000"
    if error or not code:
        return RedirectResponse(f"{target}/?gmail=denied", status_code=303)
    try:
        email_sync.complete_authorization(code, entry["verifier"], entry.get("purpose", "read"))
    except gmail.GmailError:
        return RedirectResponse(f"{target}/?gmail=error", status_code=303)
    return RedirectResponse(f"{target}/?gmail={'send_connected' if entry.get('purpose') == 'send' else 'connected'}", status_code=303)


@router.post("/gmail/sync", dependencies=protected)
def sync_now():
    if not gmail.configured():
        raise HTTPException(status_code=409, detail="Gmail no está configurado")
    return email_sync.sync()


@router.post("/gmail/disconnect", dependencies=protected)
def disconnect(purpose: Literal["read", "send"] = "read"):
    email_sync.disconnect(purpose)
    return {"status": "disconnected"}


@router.get("/gmail/messages", dependencies=protected)
def list_messages(state: Literal["pending", "linked", "dismissed", "alerts", "conflicts"] = "pending",
                  limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0)):
    with SessionLocal() as db:
        query = db.query(EmailMessage)
        if state == "alerts":
            query = query.filter(EmailMessage.needs_action.is_(True), EmailMessage.reviewed_at.is_(None))
        elif state == "conflicts":
            query = _conflict_filter(query)
        else:
            query = query.filter(EmailMessage.state == state)
        return [_message(m) for m in query.order_by(EmailMessage.received_at.desc(), EmailMessage.id.desc()).offset(offset).limit(limit)]


def _conflict(detail: str):
    raise HTTPException(status_code=409, detail=detail)


@router.patch("/gmail/messages/{message_id}", dependencies=protected)
def review_message(message_id: int, data: MessageReview, request: Request):
    """Revisión manual: vincular o revincular (opcionalmente aplicando el estado que implica el correo), desvincular,
    descartar o reconocer. Cada acción queda en audit_events en la misma transacción; repetir una acción sin efecto
    responde 409 y no deja evento. Nunca retrocede estados ni toca estados finales."""
    actor = actor_of(request)
    with SessionLocal() as db:
        message = db.query(EmailMessage).filter_by(id=message_id).with_for_update().one_or_none()
        if message is None or message.state == "ignored":
            raise HTTPException(status_code=404, detail="Correo no encontrado")
        now = datetime.now(timezone.utc)
        subject = (message.subject or "")[:200]
        if data.action == "dismiss":
            if message.state == "dismissed":
                _conflict("El correo ya está descartado")
            record_action(db, actor=actor, action="email.dismiss", email_message_id=message.id,
                          application_id=message.application_id, from_value=message.state, to_value="dismissed",
                          path=request.url.path)
            message.state, message.reviewed_at = "dismissed", now
        elif data.action == "acknowledge":
            if message.reviewed_at is not None:
                _conflict("El correo ya fue revisado")
            record_action(db, actor=actor, action="email.acknowledge", email_message_id=message.id,
                          application_id=message.application_id, from_value="sin revisar", to_value="revisado", path=request.url.path)
            message.reviewed_at = now  # alerta atendida: el vínculo y el estado no cambian
        elif data.action == "unlink":
            if message.state != "linked" or message.application_id is None:
                _conflict("El correo no está vinculado")
            previous = message.application_id
            record_action(db, actor=actor, action="email.unlink", email_message_id=message.id, application_id=previous,
                          from_value=previous, to_value=None, path=request.url.path,
                          reason="Desvinculado por ti (el estado de la postulación no cambia)")
            application = db.get(Application, previous)
            if application is not None:  # queda en el historial de la postulación; su estado nunca retrocede
                db.add(ApplicationEvent(application_id=previous, from_status=application.status, to_status=application.status,
                                        source="user", email_message_id=message.id, detail=f"Correo desvinculado: {subject}"))
            message.state, message.application_id, message.reviewed_at = "pending", None, now
            message.match_reasons = list(message.match_reasons or []) + ["Desvinculado por ti"]
        else:
            if data.application_id is None:
                raise HTTPException(status_code=422, detail="Indica la postulación")
            application = db.get(Application, data.application_id)
            if application is None:
                raise HTTPException(status_code=404, detail="Postulación no encontrada")
            if message.state == "dismissed":
                _conflict("El correo está descartado; no se puede vincular")
            previous = message.application_id if message.state == "linked" else None
            new_status = agent.status_change(application.status, message.category) if data.apply_status else None
            if previous == application.id and not new_status:
                _conflict("El correo ya está vinculado a esa postulación")
            if previous != application.id:
                record_action(db, actor=actor, action="email.relink" if previous else "email.link", email_message_id=message.id,
                              application_id=application.id, from_value=previous, to_value=application.id,
                              path=request.url.path, reason="Vinculado por ti")
                message.state, message.application_id = "linked", application.id
                message.match_reasons = list(message.match_reasons or []) + ["Vinculado por ti"]
            message.reviewed_at = now
            if new_status:
                record_action(db, actor=actor, action="email.status_change", email_message_id=message.id,
                              application_id=application.id, from_value=application.status, to_value=new_status,
                              path=request.url.path, reason="Confirmado por ti al vincular el correo")
                message.action = f"Estado: {application.status} → {new_status} (confirmado por ti)"
                email_sync.change_status(db, application, new_status, "user", message,
                                         f"{agent.CATEGORY_LABELS[message.category]}: {subject}")
            else:
                db.add(ApplicationEvent(application_id=application.id, from_status=application.status,
                                        to_status=application.status, source="user", email_message_id=message.id,
                                        detail=f"Correo {'revinculado' if previous else 'vinculado'}: {subject}"))
        db.commit()
        return _message(message)


# ---------------------------------------------------------------- G-C: historial y cola

@router.get("/gmail/runs", dependencies=protected)
def list_runs(limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0)):
    with SessionLocal() as db:
        item = email_sync.integration(db)
        db.commit()
        query = db.query(EmailSyncRun).filter_by(integration_id=item.id)
        rows = query.order_by(EmailSyncRun.started_at.desc(), EmailSyncRun.id.desc()).offset(offset).limit(limit).all()
        return {"items": [_run_view(r) for r in rows], "total": query.count(), "limit": limit, "offset": offset}


@router.get("/gmail/queue", dependencies=protected)
def list_queue(state: Literal["pending", "failed", "dismissed"] = "failed",
               limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0)):
    with SessionLocal() as db:
        item = email_sync.integration(db)
        db.commit()
        query = db.query(EmailSyncItem).filter_by(integration_id=item.id, state=state)
        order = {"pending": (EmailSyncItem.next_attempt_at.asc().nulls_first(), EmailSyncItem.id),
                 "failed": (EmailSyncItem.last_attempt_at.desc().nulls_last(), EmailSyncItem.id),
                 "dismissed": (EmailSyncItem.dismissed_at.desc().nulls_last(), EmailSyncItem.id)}[state]
        rows = query.order_by(*order).offset(offset).limit(limit).all()
        return {"items": [_queue_item(i) for i in rows], "total": query.count(), "limit": limit, "offset": offset}


def _locked_item(db, item_id: int) -> EmailSyncItem:
    """Elemento de la cola de la integración de Gmail (lectura), bloqueado para evitar operaciones simultáneas."""
    integration_id = email_sync.integration(db).id
    item = db.query(EmailSyncItem).filter_by(id=item_id, integration_id=integration_id).with_for_update().one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Elemento de la cola no encontrado")
    return item


@router.post("/gmail/queue/{item_id}/retry", dependencies=protected)
def retry_queue_item(item_id: int, request: Request):
    """Da UNA oportunidad más a un correo fallido: vuelve a «pending» sin reiniciar sus intentos ni descargarlo aquí;
    lo procesará la siguiente pasada autorizada. Si vuelve a fallar, queda «failed» otra vez (reglas de G-B)."""
    with SessionLocal() as db:
        item = _locked_item(db, item_id)
        if item.state != "failed":
            _conflict("Solo se pueden reintentar correos fallidos")
        record_action(db, actor=actor_of(request), action="queue.retry", sync_item_id=item.id, from_value="failed",
                      to_value="pending", path=request.url.path,
                      reason=f"Reintento manual: una oportunidad más (lleva {item.attempts} intentos)")
        item.state, item.next_attempt_at = "pending", None
        db.commit()
        return _queue_item(item)


@router.post("/gmail/queue/{item_id}/dismiss", dependencies=protected)
def dismiss_queue_item(item_id: int, request: Request, data: QueueDismiss | None = None):
    """Resuelve explícitamente un correo pendiente o fallido: no se borra, no se vuelve a descargar ni a encolar
    y deja de contar como pendiente o fallido para el checkpoint."""
    reason = ((data.reason if data else None) or "").strip() or None
    with SessionLocal() as db:
        item = _locked_item(db, item_id)
        if item.state == "dismissed":
            _conflict("El correo ya está descartado")
        if item.state not in ("pending", "failed"):
            _conflict("Solo se pueden descartar correos pendientes o fallidos")
        record_action(db, actor=actor_of(request), action="queue.dismiss", sync_item_id=item.id, from_value=item.state,
                      to_value="dismissed", path=request.url.path, reason=reason)
        item.state, item.dismissed_at, item.note, item.next_attempt_at = "dismissed", datetime.now(timezone.utc), reason, None
        db.commit()
        return _queue_item(item)


@router.get("/applications/{application_id}/events", dependencies=protected)
def application_events(application_id: int):
    with SessionLocal() as db:
        if db.get(Application, application_id) is None:
            raise HTTPException(status_code=404, detail="Postulación no encontrada")
        rows = db.query(ApplicationEvent).filter_by(application_id=application_id).order_by(ApplicationEvent.id).all()
        messages = {m.id: m for m in db.query(EmailMessage).filter(EmailMessage.id.in_([r.email_message_id for r in rows if r.email_message_id]))}
        return [{"at": r.occurred_at, "from": r.from_status, "to": r.to_status, "source": r.source, "detail": r.detail,
                 "email": _message(messages[r.email_message_id]) if r.email_message_id in messages else None} for r in rows]
