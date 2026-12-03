import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .api.auth import router as auth_router
from .api.packages import router as packages_router
from .api.sources import router as sources_router
from .api.submissions import router as submissions_router
from .api.gmail import router as gmail_router
from .api.autonomy import router as autonomy_router
from .api.reports import router as reports_router
from .api.privacy import router as privacy_router
from .api.routes import router
from .core.config import settings
from .core.audit import AuditMiddleware
from .core.security import RequestSizeLimitMiddleware
from .report import send_daily_report
from .services.discovery import run_getonbrd
from .services.submissions import process_due
from .services.email_sync import scheduled_sync as gmail_sync
from .services.autonomy import scheduled_run as autonomy_run
from .services.privacy import scheduled_retention

logger = logging.getLogger(__name__)


class _RedactOAuthQuery(logging.Filter):
    """El registro de accesos no debe guardar el código de autorización de Google (aunque sea de un solo uso)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str) and "/oauth/callback?" in args[2]:
            record.args = (*args[:2], args[2].split("?", 1)[0] + "?[oculto]", *args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(_RedactOAuthQuery())
scheduler = BackgroundScheduler(timezone=ZoneInfo(settings.timezone))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not settings.scheduler_enabled:  # p. ej. simulacro de recuperación: sin tareas automáticas ni correos
        logger.warning("Tareas programadas desactivadas (SCHEDULER_ENABLED=false)")
        yield
        return
    # Reporte diario: se programa siempre; sin SMTP queda registrado como fallido y visible en el panel.
    hour, minute = map(int, settings.report_time.split(":"))
    scheduler.add_job(send_daily_report, "cron", hour=hour, minute=minute,
                      id="daily-report", replace_existing=True, coalesce=True,
                      misfire_grace_time=3600)
    if not (settings.smtp_host and settings.smtp_user and settings.smtp_password):
        logger.warning("SMTP no configurado: el reporte diario se registrará como fallido hasta configurarlo")
    if settings.discovery_enabled:
        scheduler.add_job(run_getonbrd, "interval", hours=settings.discovery_interval_hours,
                          id="discovery-getonbrd", replace_existing=True, coalesce=True, max_instances=1,
                          next_run_time=datetime.now(ZoneInfo(settings.timezone)) + timedelta(minutes=1))
    # Phase 6: recover interrupted attempts, reconcile uncertain ones and run due retries.
    scheduler.add_job(process_due, "interval", minutes=1, id="submissions", replace_existing=True,
                      coalesce=True, max_instances=1)
    # Gmail (read only): poll for recruiting emails; a no-op until a mailbox is connected.
    scheduler.add_job(gmail_sync, "interval", minutes=settings.gmail_poll_minutes, id="gmail-sync",
                      replace_existing=True, coalesce=True, max_instances=1)
    # Fase 7: pasada de la política cada 10 minutos (no hace nada en modo manual o con la parada activa).
    scheduler.add_job(autonomy_run, "interval", minutes=10, id="autonomy", replace_existing=True,
                      coalesce=True, max_instances=1)
    # Fase 9: retención de datos que ya no se necesitan (03:30; si el equipo estaba apagado, al iniciar).
    scheduler.add_job(scheduled_retention, "cron", hour=3, minute=30, id="retention", replace_existing=True,
                      coalesce=True, misfire_grace_time=86400)
    if scheduler.get_jobs():
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(
    title="AI Job Hunter API",
    version="0.3.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.api_docs_enabled else None,
    redoc_url=None,
    openapi_url="/openapi.json" if settings.api_docs_enabled else None,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "api"])
app.add_middleware(AuditMiddleware)
app.add_middleware(RequestSizeLimitMiddleware)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    if request.url.path.startswith("/api/"):  # JSON/file API: nothing may render or run
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    return response


app.include_router(router)
app.include_router(auth_router)
app.include_router(packages_router)
app.include_router(sources_router)
app.include_router(submissions_router)
app.include_router(gmail_router)
app.include_router(autonomy_router)
app.include_router(reports_router)
app.include_router(privacy_router)
