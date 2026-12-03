"""Fase 9: privacidad. Retención (borrar lo que ya no se necesita), inventario de datos y exportación completa.

Retención (diaria, 03:30):
- correos ignorados: solo guardan el identificador de Gmail; se borran tras RETENTION_IGNORED_EMAIL_DAYS;
- ofertas vencidas sin ninguna acción tuya (sin paquete, envío, decisión de política ni postulación) tras
  RETENTION_STALE_OFFER_DAYS; su evaluación se borra en cascada;
- archivos huérfanos en el almacenamiento de paquetes (de regeneraciones), con más de un día;
- historial de pasadas de Gmail (email_sync_runs) tras GMAIL_RUN_RETENTION_DAYS (90).
Nunca se borra el historial de auditoría, de envíos, de postulaciones ni de decisiones.
"""
from __future__ import annotations

import io
import json
import logging
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, inspect

from ..core.config import settings
from ..database import SessionLocal
from ..models import (Application, ApplicationEvent, ApplicationPackage, AutonomyPolicy, CandidateProfile, CVVersion,
                      EmailMessage, EmailSyncItem, EmailSyncRun, Experience, JobOffer, PolicyDecision, ProfileEvidence, Skill, Submission, SubmissionEvent)

logger = logging.getLogger(__name__)
_last_run: dict = {}


def run_retention() -> dict:
    now = datetime.now(timezone.utc)
    summary = {"ran_at": now.isoformat(), "ignored_emails": 0, "stale_offers": 0, "orphan_files": 0, "sync_runs": 0}
    with SessionLocal() as db:
        cutoff = now - timedelta(days=settings.retention_ignored_email_days)
        summary["ignored_emails"] = db.query(EmailMessage).filter(EmailMessage.state == "ignored", EmailMessage.received_at < cutoff)\
            .delete(synchronize_session=False)
        # Historial de pasadas de Gmail (G-C): solo metadatos; nada lo referencia (ni la cola ni la auditoría tienen
        # claves foráneas hacia él), así que borrarlo no afecta a otros registros. Nunca una pasada en curso.
        cutoff = now - timedelta(days=settings.gmail_run_retention_days)
        summary["sync_runs"] = db.query(EmailSyncRun).filter(EmailSyncRun.started_at < cutoff, EmailSyncRun.status != "running")\
            .delete(synchronize_session=False)
        cutoff = now - timedelta(days=settings.retention_stale_offer_days)
        used = set()
        for model in (ApplicationPackage, Submission, PolicyDecision):
            used |= {oid for (oid,) in db.query(model.offer_id).distinct()}
        logged = {url for (url,) in db.query(Application.job_url)}
        for offer in db.query(JobOffer).filter(JobOffer.status == "stale", JobOffer.last_seen_at < cutoff):
            if offer.id in used or offer.url in logged or db.query(JobOffer.id).filter(JobOffer.duplicate_of_id == offer.id).first():
                continue
            db.delete(offer)
            summary["stale_offers"] += 1
        referenced = {Path(p) for (p,) in db.query(ApplicationPackage.cv_path)}
        db.commit()
    folder = Path(settings.cv_storage_path) / "packages"
    if folder.is_dir():
        for path in folder.glob("*.docx"):
            if path not in referenced and time.time() - path.stat().st_mtime > 86400:
                path.unlink(missing_ok=True)
                summary["orphan_files"] += 1
    _last_run.clear()
    _last_run.update(summary)
    logger.info("Retención: %s", summary)
    return summary


def scheduled_retention() -> None:
    try:
        run_retention()
    except Exception as exc:
        logger.warning("Retention failed (%s)", type(exc).__name__)


def inventory(db) -> dict:
    """Qué datos personales y de actividad guarda el sistema, con su política de retención."""
    def count(model, *criteria):
        return db.query(func.count()).select_from(model).filter(*criteria).scalar() or 0
    storage = Path(settings.cv_storage_path)
    files = [p for p in storage.rglob("*") if p.is_file()] if storage.is_dir() else []
    return {
        "profile": {"experiences": count(Experience), "skills": count(Skill), "evidence": count(ProfileEvidence), "cvs": count(CVVersion)},
        "activity": {"offers": count(JobOffer), "packages": count(ApplicationPackage), "submissions": count(Submission),
                     "applications": count(Application), "application_events": count(ApplicationEvent),
                     "submission_events": count(SubmissionEvent), "policy_decisions": count(PolicyDecision)},
        "email": {"with_content": count(EmailMessage, EmailMessage.state != "ignored"),
                  "ids_only": count(EmailMessage, EmailMessage.state == "ignored"),
                  "sync_queue_ids": count(EmailSyncItem), "sync_runs": count(EmailSyncRun)},
        "files": {"count": len(files), "bytes": sum(p.stat().st_size for p in files)},
        "retention": {"ignored_email_days": settings.retention_ignored_email_days, "stale_offer_days": settings.retention_stale_offer_days,
                      "gmail_sync_run_days": settings.gmail_run_retention_days,
                      "last_run": _last_run or None},
    }


def _rows(db, model, exclude: tuple[str, ...] = ()) -> list[dict]:
    columns = [c.key for c in inspect(model).mapper.column_attrs if c.key not in exclude]
    out = []
    for row in db.query(model).order_by(*inspect(model).primary_key):
        out.append({c: _jsonable(getattr(row, c)) for c in columns})
    return out


def _jsonable(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def export_zip() -> bytes:
    """Todos tus datos en un ZIP: JSON por categoría + tus CV y documentos generados. Sin secretos ni tokens."""
    buffer = io.BytesIO()
    with SessionLocal() as db, zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        groups = {
            "perfil.json": {"perfil": _rows(db, CandidateProfile), "experiencias": _rows(db, Experience), "competencias": _rows(db, Skill),
                            "evidencias": _rows(db, ProfileEvidence), "cv": _rows(db, CVVersion, ("file_path",))},
            "postulaciones.json": {"postulaciones": _rows(db, Application), "historial": _rows(db, ApplicationEvent),
                                   "paquetes": _rows(db, ApplicationPackage, ("cv_path",)),
                                   "envios": _rows(db, Submission), "historial_envios": _rows(db, SubmissionEvent)},
            "correo.json": {"correos": [m for m in _rows(db, EmailMessage) if m["state"] != "ignored"]},
            "politica.json": {"versiones": _rows(db, AutonomyPolicy), "decisiones": _rows(db, PolicyDecision)},
        }
        for submission in groups["postulaciones.json"]["envios"]:  # rutas internas fuera; metadatos y huellas sí
            submission["documents"] = [{k: v for k, v in d.items() if k != "path"} for d in submission.get("documents") or []]
            if submission.get("evidence") and submission["evidence"].get("file"):
                submission["evidence"]["file"] = {k: v for k, v in submission["evidence"]["file"].items() if k != "path"}
        for name, content in groups.items():
            archive.writestr(name, json.dumps(content, ensure_ascii=False, indent=2, default=str))
        for cv in db.query(CVVersion):
            path = Path(cv.file_path)
            if path.is_file():
                archive.write(path, f"archivos/cv/{cv.id}-{Path(cv.original_filename).name}")
        for package in db.query(ApplicationPackage):
            path = Path(package.cv_path)
            if path.is_file():
                archive.write(path, f"archivos/paquetes/CV-oferta-{package.offer_id}.docx")
        archive.writestr("LEEME.txt", "Exportación de AI Job Hunter. Contiene datos personales: guárdala en un lugar seguro.\n"
                                      f"Generada: {datetime.now(timezone.utc).isoformat()}\n")
    return buffer.getvalue()
