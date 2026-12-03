"""Record every state-changing /api request in audit_events (RF-012)."""
import logging
import re
import time

from starlette.middleware.base import BaseHTTPMiddleware

from ..database import SessionLocal
from .security import actor_of

logger = logging.getLogger(__name__)
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
TARGET_RE = re.compile(r"/api/(?P<kind>[a-z-]+)(?:/[a-z-]+)*?/(?P<id>\d+)")


SYSTEM = "system"


def record_action(db, *, actor: str, action: str, email_message_id: int | None = None, application_id: int | None = None,
                  sync_item_id: int | None = None, from_value=None, to_value=None, reason: str | None = None,
                  path: str | None = None) -> None:
    """G-C: acción de negocio en audit_events, en la MISMA sesión que el cambio (si se revierte, no queda evento).

    Fila de solo inserción con method="EVENT" y status_code=200 (resultado: aplicado). actor = "system" para las
    acciones automáticas o el actor de la sesión (actor_of) para las manuales. Solo identificadores y estados:
    nunca asuntos, remitentes ni contenido de correos.
    """
    from ..models import AuditEvent
    target = (f"email:{email_message_id}" if email_message_id else f"queue:{sync_item_id}" if sync_item_id
              else f"application:{application_id}" if application_id else None)
    db.add(AuditEvent(actor=actor[:40], method="EVENT", path=(path or f"gmail/{action}")[:300], status_code=200, duration_ms=0,
                      target=target, action=action[:40], email_message_id=email_message_id, application_id=application_id,
                      sync_item_id=sync_item_id, from_value=None if from_value is None else str(from_value)[:60],
                      to_value=None if to_value is None else str(to_value)[:60], reason=(reason or None) and reason[:300]))


class AuditMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        if request.method not in MUTATING or not request.url.path.startswith("/api/"):
            return await call_next(request)
        started = time.monotonic()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            match = TARGET_RE.search(request.url.path)
            try:
                from ..models import AuditEvent
                with SessionLocal() as db:
                    db.add(AuditEvent(actor=actor_of(request), method=request.method, path=request.url.path[:300],
                                      status_code=status_code, duration_ms=int((time.monotonic() - started) * 1000),
                                      target=f"{match.group('kind')}:{match.group('id')}" if match else None))
                    db.commit()
            except Exception:  # auditing must never break the request
                logger.exception("Audit write failed")
