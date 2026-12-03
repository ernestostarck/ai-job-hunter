"""Fase 8: métricas de actividad y resultados para el panel y el reporte diario.

Las postulaciones del ATS piloto son de prueba: se excluyen por defecto de los indicadores
(se pueden incluir con include_sandbox) para que las tasas reflejen solo la búsqueda real.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, time, timedelta
from statistics import median
from zoneinfo import ZoneInfo

from sqlalchemy import func

from ..core.config import settings
from ..models import (Application, ApplicationEvent, ApplicationPackage, BackupRun, DiscoveryRun, EmailIntegration, EmailMessage,
                      JobEvaluation, JobOffer, PolicyDecision, Submission)
from . import autonomy

SANDBOX_MARK = "pilot-ats.invalid"
RESPONDED = {"in_review", "technical_test", "interview", "offer_received", "rejected"}
ADVANCED = {"technical_test", "interview", "offer_received"}
SOURCE_LABELS = {"getonbrd": "Get on Board", "manual": "Registro manual", "pilot": "ATS piloto (sandbox)"}


def zone() -> ZoneInfo:
    return ZoneInfo(settings.timezone)


def is_sandbox(application: Application) -> bool:
    return SANDBOX_MARK in (application.job_url or "")


def source_label(source: str) -> str:
    if source in SOURCE_LABELS:
        return SOURCE_LABELS[source]
    ats, _, board = source.partition(":")
    return f"{board.capitalize()} ({ats.capitalize()})" if board else source


def week_start(moment: datetime) -> datetime:
    local = moment.astimezone(zone())
    return datetime.combine(local.date() - timedelta(days=local.weekday()), time.min, tzinfo=zone())


def rate(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def first_response_days(applications: list[Application], events: list[ApplicationEvent]) -> list[float]:
    """Días entre el envío y el primer cambio de estado posterior al envío (respuesta de la empresa)."""
    by_app: dict[int, list[ApplicationEvent]] = {}
    for event in events:
        by_app.setdefault(event.application_id, []).append(event)
    days = []
    for app in applications:
        if not app.submitted_at:
            continue
        responses = [e.occurred_at for e in by_app.get(app.id, []) if e.to_status in RESPONDED and e.occurred_at >= app.submitted_at]
        if responses:
            days.append(round((min(responses) - app.submitted_at).total_seconds() / 86400, 1))
    return days


def dashboard(db, include_sandbox: bool = False, weeks: int = 8) -> dict:
    now = datetime.now(zone())
    applications = [a for a in db.query(Application).all() if include_sandbox or not is_sandbox(a)]
    submitted = [a for a in applications if a.submitted_at]
    app_ids = {a.id for a in applications}
    events = [e for e in db.query(ApplicationEvent).all() if e.application_id in app_ids]
    statuses = Counter(a.status for a in applications)

    offers = db.query(JobOffer).filter(JobOffer.status == "active", JobOffer.duplicate_of_id.is_(None))
    if not include_sandbox:
        offers = offers.filter(JobOffer.source != "pilot")
    offers = offers.all()
    evaluations = {e.offer_id: e for e in db.query(JobEvaluation).filter(JobEvaluation.offer_id.in_([o.id for o in offers]))} if offers else {}
    decisions = Counter(e.decision for e in evaluations.values())
    packages = [p for p in db.query(ApplicationPackage).all() if include_sandbox or p.offer.source != "pilot"]

    responded = [a for a in submitted if a.status in RESPONDED]
    advanced = [a for a in submitted if a.status in ADVANCED]
    days = first_response_days(submitted, events)
    funnel = [
        {"key": "offers", "label": "Ofertas vigentes", "value": len(offers)},
        {"key": "apta", "label": "Aptas", "value": decisions.get("apta", 0)},
        {"key": "prepared", "label": "Preparadas", "value": sum(1 for p in packages if p.status != "discarded")},
        {"key": "submitted", "label": "Enviadas", "value": len(submitted)},
        {"key": "responded", "label": "Con respuesta", "value": len(responded)},
        {"key": "advanced", "label": "Entrevista o prueba", "value": len(advanced)},
        {"key": "offer", "label": "Ofertas recibidas", "value": statuses.get("offer_received", 0)},
    ]

    start = week_start(now) - timedelta(weeks=weeks - 1)
    buckets = [start + timedelta(weeks=i) for i in range(weeks)]
    sent_week = Counter(week_start(a.submitted_at) for a in submitted if a.submitted_at >= start)
    response_week = Counter(week_start(e.occurred_at) for e in events
                            if e.to_status in RESPONDED and e.from_status != e.to_status and e.occurred_at >= start)
    weekly = [{"week": b.date().isoformat(), "submitted": sent_week.get(b, 0), "responses": response_week.get(b, 0)} for b in buckets]

    by_source: dict[str, dict] = {}
    app_by_url = {a.job_url: a for a in applications}
    for offer in offers:
        row = by_source.setdefault(offer.source, {"source": offer.source, "label": source_label(offer.source), "offers": 0, "apta": 0, "submitted": 0, "responded": 0})
        row["offers"] += 1
        row["apta"] += int(evaluations.get(offer.id) is not None and evaluations[offer.id].decision == "apta")
    for offer in db.query(JobOffer).filter(JobOffer.url.in_(list(app_by_url))).all() if app_by_url else []:
        app = app_by_url[offer.url]
        row = by_source.setdefault(offer.source, {"source": offer.source, "label": source_label(offer.source), "offers": 0, "apta": 0, "submitted": 0, "responded": 0})
        row["submitted"] += int(app.submitted_at is not None)
        row["responded"] += int(app.status in RESPONDED)

    by_profile = []
    for profile in autonomy.PROFILE_TYPES:
        evals = [e for e in evaluations.values() if e.profile_type == profile]
        by_profile.append({"profile_type": profile, "evaluated": len(evals), "apta": sum(1 for e in evals if e.decision == "apta"),
                           "avg_score": round(sum(e.score for e in evals) / len(evals)) if evals else None})

    by_area = areas(db, offers, evaluations, packages, applications)

    return {
        "generated_at": now, "include_sandbox": include_sandbox, "by_area": by_area,
        "kpis": {"submitted": len(submitted), "response_rate": rate(len(responded), len(submitted)),
                 "interview_rate": rate(len(advanced), len(submitted)), "offers_received": statuses.get("offer_received", 0),
                 "rejected": statuses.get("rejected", 0), "median_days_to_response": median(days) if days else None,
                 "submitted_last_7_days": sum(1 for a in submitted if a.submitted_at >= now - timedelta(days=7)),
                 "apta_active": decisions.get("apta", 0)},
        "funnel": funnel, "weekly": weekly, "statuses": dict(statuses),
        "by_source": sorted(by_source.values(), key=lambda r: (-r["offers"], r["label"])), "by_profile": by_profile,
        "pending": pending(db), "health": health(db),
    }


def areas(db, offers: list[JobOffer], evaluations: dict[int, JobEvaluation], packages: list[ApplicationPackage],
          applications: list[Application]) -> list[dict]:
    """Embudo completo por área (Desarrollo de Software, Data Analyst, IA).

    Una oferta vigente cuenta en cada área que le corresponde; la evaluación, el paquete y la postulación cuentan
    en un solo área: la del perfil con el que se evaluó o preparó (el paquete manda sobre la evaluación).
    """
    package_by_offer = {p.offer_id: p for p in packages}
    linked = {o.url: o for o in db.query(JobOffer).filter(JobOffer.url.in_([a.job_url for a in applications]))} if applications else {}
    linked_evals = {e.offer_id: e for e in db.query(JobEvaluation).filter(JobEvaluation.offer_id.in_([o.id for o in linked.values()]))} if linked else {}

    def area_of_application(app: Application) -> str | None:
        offer = linked.get(app.job_url)
        if offer is None:
            return None
        package = package_by_offer.get(offer.id)
        evaluation = linked_evals.get(offer.id)
        return package.profile_type if package else evaluation.profile_type if evaluation else None

    app_area = {a.id: area_of_application(a) for a in applications}
    rows = []
    for area in autonomy.PROFILE_TYPES:
        area_offers = [o for o in offers if area in (o.profile_types or [])]
        evals = [e for e in evaluations.values() if e.profile_type == area]
        sent = [a for a in applications if a.submitted_at and app_area[a.id] == area]
        demanded = Counter(tag for o in area_offers for tag in (o.tags or []))
        gaps = Counter(tag for e in evals if e.decision != "no_cumple" for tag in (e.missing_tags or []))
        rows.append({
            "profile_type": area, "offers": len(area_offers), "evaluated": len(evals),
            "apta": sum(1 for e in evals if e.decision == "apta"), "revisar": sum(1 for e in evals if e.decision == "revisar"),
            "no_cumple": sum(1 for e in evals if e.decision == "no_cumple"),
            "avg_score": round(sum(e.score for e in evals) / len(evals)) if evals else None,
            "prepared": sum(1 for p in packages if p.profile_type == area and p.status != "discarded"),
            "submitted": len(sent), "responded": sum(1 for a in sent if a.status in RESPONDED),
            "advanced": sum(1 for a in sent if a.status in ADVANCED),
            "response_rate": rate(sum(1 for a in sent if a.status in RESPONDED), len(sent)),
            "top_tags": [{"tag": tag, "count": n} for tag, n in demanded.most_common(6)],
            "top_gaps": [{"tag": tag, "count": n} for tag, n in gaps.most_common(5)],
        })
    return rows


def pending(db) -> dict:
    """Lo que espera una acción tuya, en orden de urgencia."""
    latest: dict[int, PolicyDecision] = {}
    for row in db.query(PolicyDecision).order_by(PolicyDecision.id.desc()).limit(2000):
        latest.setdefault(row.offer_id, row)
    queue = sum(1 for d in latest.values() if d.outcome == "needs_human")
    return {
        "email_alerts": db.query(func.count(EmailMessage.id)).filter(EmailMessage.needs_action.is_(True), EmailMessage.reviewed_at.is_(None)).scalar() or 0,
        "email_pending": db.query(func.count(EmailMessage.id)).filter(EmailMessage.state == "pending").scalar() or 0,
        "assisted_ready": db.query(func.count(Submission.id)).filter(Submission.channel == "assisted", Submission.state == "ready").scalar() or 0,
        "submissions_uncertain": db.query(func.count(Submission.id)).filter(Submission.state.in_(("uncertain", "retry_wait"))).scalar() or 0,
        "packages_draft": db.query(func.count(ApplicationPackage.id)).filter(ApplicationPackage.status == "draft").scalar() or 0,
        "packages_approved_unsent": sum(1 for p in db.query(ApplicationPackage).filter(ApplicationPackage.status == "approved")
                                        if not db.query(Submission.id).filter(Submission.offer_id == p.offer_id,
                                                                              Submission.state.in_(svc_live())).first()),
        "policy_queue": queue,
        "followups": len(followups(db)),
    }


def followups(db, include_sandbox: bool = False) -> list[dict]:
    """Postulaciones enviadas que siguen sin respuesta tras FOLLOWUP_DAYS: candidatas a un correo de seguimiento."""
    limit = datetime.now(zone()) - timedelta(days=settings.followup_days)
    rows = db.query(Application).filter(Application.status == "submitted", Application.submitted_at.isnot(None),
                                        Application.submitted_at <= limit).order_by(Application.submitted_at).all()
    now = datetime.now(zone())
    return [{"id": a.id, "company": a.company, "role": a.role, "url": a.job_url, "days": (now - a.submitted_at).days}
            for a in rows if include_sandbox or not is_sandbox(a)]


def svc_live() -> tuple:
    from .submissions import LIVE_STATES
    return LIVE_STATES


BACKUP_MAX_AGE = timedelta(hours=36)
VERIFY_MAX_AGE = timedelta(days=8)


def backups(db) -> dict:
    """Respaldos al día: uno correcto en las últimas 36 h y una verificación o simulacro correcto en los últimos 8 días."""
    now = datetime.now(zone())
    last = {kind: db.query(BackupRun).filter(BackupRun.kind == kind).order_by(BackupRun.id.desc()).first()
            for kind in ("backup", "verify", "drill")}
    last_ok = {kind: db.query(BackupRun).filter(BackupRun.kind == kind, BackupRun.status == "ok").order_by(BackupRun.id.desc()).first()
               for kind in ("backup", "verify", "drill")}
    checks = [r for r in (last_ok["verify"], last_ok["drill"]) if r]
    newest_check = max(checks, key=lambda r: r.created_at) if checks else None
    backup_ok = bool(last_ok["backup"] and now - last_ok["backup"].created_at <= BACKUP_MAX_AGE)
    check_ok = bool(newest_check and now - newest_check.created_at <= VERIFY_MAX_AGE)
    failed = [k for k, r in last.items() if r and r.status == "failed"]

    def view(run):
        return {"at": run.created_at, "status": run.status, "file": run.file_name, "size": run.size_bytes,
                "detail": run.detail, "copied_to": bool(run.copied_to)} if run else None
    return {"ok": backup_ok and check_ok and not failed, "backup_ok": backup_ok, "check_ok": check_ok, "failed": failed,
            "last_backup": view(last_ok["backup"]), "last_verify": view(last_ok["verify"]), "last_drill": view(last_ok["drill"]),
            "last_attempts": {k: view(r) for k, r in last.items()}}


def health(db) -> dict:
    """Estado de los procesos automáticos: si algo dejó de funcionar, se ve aquí y en el reporte."""
    now = datetime.now(zone())
    run = db.query(DiscoveryRun).filter(DiscoveryRun.source == "getonbrd").order_by(DiscoveryRun.id.desc()).first()
    gmail = db.query(EmailIntegration).filter_by(provider="gmail").one_or_none()
    sender = db.query(EmailIntegration).filter_by(provider="gmail_send").one_or_none()
    state = autonomy.state(db)
    config = autonomy.config_of(autonomy.current_policy(db))
    discovery_stale = run is None or now - run.started_at > timedelta(hours=settings.discovery_interval_hours * 2 + 1)
    return {
        "discovery": {"last_run_at": run.started_at if run else None, "status": run.status if run else None,
                      "ok": bool(run and run.status in ("ok", "partial") and not discovery_stale)},
        "gmail": {"status": gmail.status if gmail else "disconnected", "last_sync_at": gmail.last_sync_at if gmail else None,
                  "last_sync_status": gmail.last_sync_status if gmail else None,
                  "ok": bool(gmail and gmail.status == "connected" and gmail.last_sync_status in ("ok", "partial"))},
        "autonomy": {"mode": config.mode, "paused": state.paused, "paused_reason": state.paused_reason, "ok": not state.paused},
        "backup": backups(db),
        "report": {"smtp_configured": bool(settings.smtp_host and settings.smtp_user and settings.smtp_password),
                   "gmail_send": bool(sender and sender.status == "connected"), "report_time": settings.report_time,
                   "ok": bool(settings.smtp_host and settings.smtp_user and settings.smtp_password) or bool(sender and sender.status == "connected")},
    }
