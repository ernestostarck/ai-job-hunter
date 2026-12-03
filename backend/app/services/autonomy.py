"""Fase 7: políticas y autonomía controlada.

La política (versionada, solo se agregan versiones) decide qué puede hacer el sistema sin intervención:

- modo «manual»: el sistema no actúa solo; las reglas se muestran como información en cada envío.
- modo «supervisado»: prepara y valida las postulaciones que cumplen la política y las deja en tu cola.
- modo «autónomo»: además las aprueba y envía, pero solo por canales que lo permiten (hoy, el ATS piloto),
  dentro de la ventana horaria y los límites, y solo si no falta evidencia ni consentimiento.

Cada evaluación queda en policy_decisions con todas las reglas revisadas y la versión de la política (7.4).
La parada de emergencia detiene todo envío; varios fallos seguidos la activan sola (7.5).
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
from datetime import datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from ..core.config import settings
from ..database import SessionLocal
from ..models import (ApplicationPackage, AutonomyPolicy, AutonomyState, CandidateProfile, JobEvaluation, JobOffer,
                      PolicyDecision, Submission)
from . import submissions as svc
from .discovery import _normalize

logger = logging.getLogger(__name__)
_run_lock = threading.Lock()
PROFILE_TYPES = ("software_developer", "data_analyst", "ai_engineer")
MODE_LABELS = {"manual": "Manual", "supervised": "Supervisado", "autonomous": "Autónomo"}
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


# ---------------------------------------------------------------- configuración

class Window(BaseModel):
    start: str = Field(default="09:00", pattern=HHMM)
    end: str = Field(default="19:00", pattern=HHMM)
    weekdays: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4], max_length=7)

    @field_validator("weekdays")
    @classmethod
    def valid_days(cls, value: list[int]) -> list[int]:
        if any(day not in range(7) for day in value):
            raise ValueError("Días de la semana: 0 (lunes) a 6 (domingo)")
        return sorted(set(value))


class StandardAnswer(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    answer: str = Field(min_length=1, max_length=4000)


class PolicyConfig(BaseModel):
    mode: Literal["manual", "supervised", "autonomous"] = "manual"
    min_score: int = Field(default=85, ge=50, le=100)
    decisions: list[Literal["apta", "revisar"]] = Field(default_factory=lambda: ["apta"], min_length=1)
    profile_types: list[Literal["software_developer", "data_analyst", "ai_engineer"]] = Field(default_factory=lambda: list(PROFILE_TYPES), min_length=1)
    seniorities: list[Literal["Trainee", "Junior", "Semi Senior", "Senior"]] = Field(
        default_factory=lambda: ["Trainee", "Junior", "Semi Senior", "Senior"], min_length=1)
    modalities: list[Literal["fully_remote", "remote_local", "hybrid", "no_remote"]] = Field(
        default_factory=lambda: ["fully_remote", "remote_local", "hybrid", "no_remote"], min_length=1)
    countries: list[str] = Field(default_factory=lambda: ["Chile"], max_length=20)
    cities: list[str] = Field(default_factory=list, max_length=30)
    min_salary: int | None = Field(default=None, ge=0, le=100_000_000)
    salary_currency: str = Field(default="CLP", pattern=r"^[A-Z]{3}$")
    unknown_salary: Literal["allow", "human"] = "allow"
    exclude_companies: list[str] = Field(default_factory=list, max_length=100)
    exclude_keywords: list[str] = Field(default_factory=list, max_length=100)
    channels: list[Literal["pilot_ats"]] = Field(default_factory=lambda: ["pilot_ats"])
    daily_limit: int = Field(default=5, ge=1, le=100)
    hourly_limit: int = Field(default=2, ge=1, le=20)
    min_interval_minutes: int = Field(default=20, ge=0, le=1440)
    window: Window = Field(default_factory=Window)
    max_consecutive_failures: int = Field(default=3, ge=1, le=10)
    standing_consents: list[str] = Field(default_factory=list, max_length=20)
    standard_answers: list[StandardAnswer] = Field(default_factory=list, max_length=30)

    @field_validator("countries", "cities", "exclude_companies", "exclude_keywords", "standing_consents")
    @classmethod
    def clean_list(cls, value: list[str]) -> list[str]:
        cleaned = []
        for item in value:
            item = " ".join(str(item).split())[:300]
            if item and item not in cleaned:
                cleaned.append(item)
        return cleaned


def current_policy(db) -> AutonomyPolicy:
    policy = db.query(AutonomyPolicy).order_by(AutonomyPolicy.id.desc()).first()
    if policy is None:
        policy = AutonomyPolicy(actor="system", note="Política inicial (modo manual)", config=PolicyConfig().model_dump())
        db.add(policy)
        db.flush()
    return policy


def config_of(policy: AutonomyPolicy) -> PolicyConfig:
    return PolicyConfig.model_validate(policy.config)


def save_policy(db, config: PolicyConfig, actor: str, note: str | None) -> AutonomyPolicy:
    previous = current_policy(db)
    if previous.config == config.model_dump():
        return previous
    policy = AutonomyPolicy(actor=actor, note=(note or "")[:500] or None, config=config.model_dump())
    db.add(policy)
    db.flush()
    return policy


def state(db) -> AutonomyState:
    item = db.get(AutonomyState, 1)
    if item is None:
        item = AutonomyState(id=1, paused=False, consecutive_failures=0)
        db.add(item)
        db.flush()
    return item


def pause(db, by: str, reason: str) -> None:
    item = state(db)
    item.paused, item.paused_at, item.paused_by, item.paused_reason = True, _now(), by, reason[:500]


def resume(db) -> None:
    item = state(db)
    item.paused, item.paused_at, item.paused_by, item.paused_reason, item.consecutive_failures = False, None, None, None, 0


def _now() -> datetime:
    return datetime.now(ZoneInfo(settings.timezone))


# ---------------------------------------------------------------- reglas

def _rule(reasons: list, rule: str, ok: bool, detail: str, kind: str = "block") -> None:
    """kind: block (la oferta no corresponde), human (falta evidencia o una decisión tuya), defer (esperar)."""
    reasons.append({"rule": rule, "ok": ok, "detail": detail, "kind": kind})


def _contains_any(text: str, terms: list[str]) -> str | None:
    normalized = f" {_normalize(text)} "
    return next((t for t in terms if f" {_normalize(t)} " in normalized), None)


def offer_rules(db, offer: JobOffer, config: PolicyConfig) -> list[dict]:
    """7.1: compatibilidad, renta, ubicación y modalidad, más vigencia, duplicados y canal."""
    reasons: list[dict] = []
    evaluation: JobEvaluation | None = offer.evaluation
    if evaluation is None:
        _rule(reasons, "evaluación", False, "La oferta aún no está evaluada", "human")
        return reasons
    _rule(reasons, "decisión", evaluation.decision in config.decisions,
          f"Evaluación «{evaluation.decision}»; la política acepta: {', '.join(config.decisions)}")
    _rule(reasons, "puntaje", evaluation.score >= config.min_score, f"Puntaje {evaluation.score} (mínimo {config.min_score})")
    _rule(reasons, "excluyentes", not evaluation.exclusions,
          "Sin requisitos excluyentes" if not evaluation.exclusions else "Excluyentes: " + "; ".join(evaluation.exclusions[:3]))
    _rule(reasons, "perfil", evaluation.profile_type in config.profile_types, f"Perfil sugerido: {evaluation.profile_type}")
    if offer.seniority:
        _rule(reasons, "seniority", offer.seniority in config.seniorities, f"Seniority {offer.seniority}")
    else:
        _rule(reasons, "seniority", False, "La oferta no indica seniority", "human")
    if offer.remote_modality:
        _rule(reasons, "modalidad", offer.remote_modality in config.modalities, f"Modalidad {offer.remote_modality}")
    else:
        _rule(reasons, "modalidad", False, "La oferta no indica modalidad", "human")
    countries = {_normalize(c) for c in offer.countries or []}
    allowed = {_normalize(c) for c in config.countries}
    if offer.remote_modality == "fully_remote":
        _rule(reasons, "ubicación", True, "Remoto global")
    else:
        _rule(reasons, "ubicación", bool(countries & allowed),
              f"Países de la oferta: {', '.join(offer.countries or []) or 'sin indicar'}", "block" if countries else "human")
        if config.cities and offer.remote_modality in ("hybrid", "no_remote"):
            city_ok = _normalize(offer.city) in {_normalize(c) for c in config.cities}
            _rule(reasons, "ciudad", city_ok, f"Ciudad: {offer.city or 'sin indicar'}", "block" if offer.city else "human")
    if config.min_salary:
        top = offer.max_salary or offer.min_salary
        if top and (offer.salary_currency or "").upper() == config.salary_currency:
            _rule(reasons, "renta", top >= config.min_salary,
                  f"Renta hasta {top:,} {config.salary_currency} (mínimo {config.min_salary:,})".replace(",", "."))
        else:
            _rule(reasons, "renta", config.unknown_salary == "allow",
                  "La oferta no informa renta en " + config.salary_currency, "human")
    company = _contains_any(offer.company or "", config.exclude_companies)
    _rule(reasons, "empresas excluidas", company is None, f"Empresa excluida: {company}" if company else "Empresa no excluida")
    keyword = _contains_any(f"{offer.title} {offer.requirements or ''}", config.exclude_keywords)
    _rule(reasons, "palabras excluidas", keyword is None, f"Contiene «{keyword}»" if keyword else "Sin palabras excluidas")
    vigente = offer.status == "active" and not (offer.expires_at and offer.expires_at < datetime.now(offer.expires_at.tzinfo))
    _rule(reasons, "vigencia", vigente, "Oferta vigente" if vigente else "Oferta vencida")
    duplicate = svc.duplicate_reason(db, offer)
    _rule(reasons, "duplicados", duplicate is None, duplicate or "Sin postulaciones previas")
    channel = svc.channel_for(offer)
    _rule(reasons, "canal", channel in config.channels,
          "Envío automático disponible (ATS piloto)" if channel in config.channels else
          "Esta plataforma no permite envío automático autorizado: requiere envío asistido por ti", "human")
    return reasons


def limit_rules(db, config: PolicyConfig, now: datetime | None = None) -> list[dict]:
    """7.3: ventana horaria, días, límites diarios/por hora y pausa entre envíos."""
    now = now or _now()
    reasons: list[dict] = []
    start, end = time.fromisoformat(config.window.start), time.fromisoformat(config.window.end)
    _rule(reasons, "día", now.weekday() in config.window.weekdays, f"Hoy es día {now.weekday()} (permitidos {config.window.weekdays})", "defer")
    _rule(reasons, "horario", start <= now.time() < end, f"Ventana {config.window.start}–{config.window.end}", "defer")
    daily = min(config.daily_limit, settings.daily_application_limit)
    used = svc.daily_usage(db)
    _rule(reasons, "límite diario", used < daily, f"{used} de {daily} hoy", "defer")
    hour = db.query(func.count(Submission.id)).filter(Submission.created_at >= now - timedelta(hours=1)).scalar() or 0
    _rule(reasons, "límite por hora", hour < config.hourly_limit, f"{hour} de {config.hourly_limit} en la última hora", "defer")
    last = db.query(func.max(Submission.created_at)).scalar()
    wait_ok = last is None or now - last >= timedelta(minutes=config.min_interval_minutes)
    _rule(reasons, "pausa entre envíos", wait_ok, f"Mínimo {config.min_interval_minutes} min entre envíos", "defer")
    return reasons


def outcome_of(reasons: list[dict]) -> str:
    failed = [r for r in reasons if not r["ok"]]
    if any(r["kind"] == "block" for r in failed):
        return "blocked"
    if any(r["kind"] == "human" for r in failed):
        return "needs_human"
    if any(r["kind"] == "defer" for r in failed):
        return "deferred"
    return "allowed"


def apply_standard_answers(package: ApplicationPackage, config: PolicyConfig, version: int) -> int:
    """Responde preguntas pendientes con respuestas estándar que aprobaste (coincidencia exacta de la pregunta).

    «{empresa}» en la pregunta coincide con el nombre de la empresa de la oferta y en la respuesta se reemplaza por él,
    para preguntas como «¿Por qué te interesa trabajar en {empresa}?»."""
    company = (getattr(getattr(package, "offer", None), "company", None) or "").strip()
    known = {_normalize(a.question): a.answer for a in config.standard_answers}
    filled, answers = 0, []
    for answer in package.answers or []:
        question = answer.get("question") or ""
        text = known.get(_normalize(question))
        if text is None and company:
            text = next((a.answer for a in config.standard_answers
                         if "{empresa}" in a.question and _normalize(a.question.replace("{empresa}", company)) == _normalize(question)), None)
        if text and company:
            text = text.replace("{empresa}", company)
        if answer.get("status") != "answered" and text:
            answer = {**answer, "answer": text, "status": "answered", "source": f"Respuesta estándar (política v{version})"}
            filled += 1
        answers.append(answer)
    if filled:
        package.answers, package.status, package.approved_digest = answers, "draft", None
    return filled


def package_rules(db, package: ApplicationPackage, config: PolicyConfig) -> tuple[list[dict], set[str]]:
    """7.2: falta de evidencia, preguntas sin respuesta aprobada o consentimientos no autorizados → decisión humana."""
    from ..api.packages import _revalidate
    reasons: list[dict] = []
    _revalidate(db, package)
    errors = [i["message"] for i in package.validation or [] if i.get("level") == "error"]
    _rule(reasons, "evidencia", not errors, "La carta solo usa hechos verificados" if not errors else "; ".join(errors[:3]), "human")
    schema = svc.form_schema(package)
    profile = db.get(CandidateProfile, 1)
    svc.align_select_answers(package, schema)
    mapped = svc.map_form(schema, profile, package, set())
    if svc.add_unanswered_questions(package, mapped["unanswered"]):
        mapped = svc.map_form(schema, profile, package, set())
    pending = [a["question"] for a in package.answers or [] if a.get("status") != "answered"]
    _rule(reasons, "respuestas", not pending,
          "Todas las preguntas tienen respuesta aprobada" if not pending else "Sin respuesta aprobada: " + "; ".join(pending[:4]), "human")
    standing = {_normalize(c) for c in config.standing_consents}
    consents = {c["name"] for c in mapped["consents"] if _normalize(c["label"]) in standing}
    missing = [c["label"] for c in mapped["consents"] if c["required"] and c["name"] not in consents]
    _rule(reasons, "consentimientos", not missing,
          "Consentimientos autorizados de antemano" if not missing else "Requiere tu consentimiento: " + "; ".join(missing), "human")
    other = [e for e in mapped["errors"] if "no tiene respuesta aprobada" not in e]
    _rule(reasons, "formulario", not other, "Formulario completo y válido" if not other else "; ".join(other[:3]), "human")
    return reasons, consents


def _hash(policy_id: int, offer: JobOffer, package_id: int | None, outcome: str, reasons: list[dict]) -> str:
    key = {"p": policy_id, "o": offer.id, "k": package_id, "r": outcome,
           "e": [offer.evaluation.score, offer.evaluation.decision] if offer.evaluation else None,
           "x": [(r["rule"], r["ok"], r["detail"]) for r in reasons]}
    return hashlib.sha256(json.dumps(key, sort_keys=True, default=str).encode()).hexdigest()


def record(db, policy: AutonomyPolicy, offer: JobOffer, package_id: int | None, outcome: str, reasons: list[dict]) -> PolicyDecision:
    """Registra la decisión salvo que sea idéntica a la última de esa oferta (evita repetir en cada ejecución)."""
    digest = _hash(policy.id, offer, package_id, outcome, reasons)
    last = db.query(PolicyDecision).filter_by(offer_id=offer.id).order_by(PolicyDecision.id.desc()).first()
    if last and last.inputs_hash == digest:
        return last
    decision = PolicyDecision(offer_id=offer.id, package_id=package_id, policy_version=policy.id,
                              mode=config_of(policy).mode, outcome=outcome, reasons=reasons, inputs_hash=digest)
    db.add(decision)
    db.flush()
    return decision


def explain(db, offer: JobOffer) -> dict:
    """Evaluación informativa (sin registrar) para mostrar en la vista previa de un envío manual."""
    policy = current_policy(db)
    config = config_of(policy)
    reasons = offer_rules(db, offer, config)
    return {"version": policy.id, "mode": config.mode, "outcome": outcome_of(reasons), "reasons": reasons}


# ---------------------------------------------------------------- ejecución

def _candidates(db, config: PolicyConfig) -> list[JobOffer]:
    return (db.query(JobOffer).join(JobEvaluation, JobEvaluation.offer_id == JobOffer.id)
            .filter(JobOffer.status == "active", JobOffer.duplicate_of_id.is_(None),
                    JobEvaluation.decision.in_(config.decisions), JobEvaluation.score >= config.min_score)
            .order_by(JobEvaluation.score.desc(), JobOffer.id).limit(100).all())


def run_once(actor: str = "system") -> dict:
    """Una pasada de la política. Como máximo un envío por pasada (respeta la pausa entre envíos)."""
    if not _run_lock.acquire(blocking=False):
        return {"status": "skipped", "reason": "Ya hay una ejecución en curso"}
    try:
        summary = _run(actor)
    except Exception as exc:  # 7.5: un error inesperado detiene la autonomía hasta que lo revises
        logger.exception("Autonomy run failed")
        with SessionLocal() as db:
            pause(db, "system", f"Error inesperado en la ejecución automática: {type(exc).__name__}")
            db.commit()
        summary = {"status": "error", "error": type(exc).__name__}
    finally:
        _run_lock.release()
    with SessionLocal() as db:
        item = state(db)
        item.last_run_at, item.last_run_summary = _now(), {**summary, "actor": actor}
        db.commit()
    return summary


def _run(actor: str) -> dict:
    from ..api.packages import prepare_package
    summary = {"status": "ok", "evaluated": 0, "decisions": {}, "prepared": 0, "submitted": None}
    with SessionLocal() as db:
        policy = current_policy(db)
        config = config_of(policy)
        item = state(db)
        db.commit()
        if config.mode == "manual":
            return {**summary, "status": "manual"}
        if item.paused:
            return {**summary, "status": "paused"}
        limits = limit_rules(db, config)
        offers = [o.id for o in _candidates(db, config)]
    for offer_id in offers:
        with SessionLocal() as db:
            offer = db.get(JobOffer, offer_id)
            policy = current_policy(db)
            if svc.duplicate_reason(db, offer):
                continue  # ya postulada: no se registra en cada pasada
            reasons = offer_rules(db, offer, config)
            package = db.query(ApplicationPackage).filter_by(offer_id=offer.id).one_or_none()
            if package is not None and package.status == "discarded":
                _rule(reasons, "descartada", False, "Descartaste esta postulación en la Bandeja")
            outcome = outcome_of(reasons)
            summary["evaluated"] += 1
            # En modo supervisado también se preparan las ofertas que irán por envío asistido.
            only_channel = [r["rule"] for r in reasons if not r["ok"]] == ["canal"]
            if outcome == "blocked" or outcome == "needs_human" and not (config.mode == "supervised" and only_channel):
                record(db, policy, offer, package.id if package else None, outcome, reasons)
                db.commit()
                summary["decisions"][outcome] = summary["decisions"].get(outcome, 0) + 1
                continue
        # Cumple la política: preparar y revisar el paquete.
        if package is None:
            try:
                prepare_package(offer_id)
                summary["prepared"] += 1
            except HTTPException as exc:
                with SessionLocal() as db:
                    offer = db.get(JobOffer, offer_id)
                    _rule(reasons, "preparación", False, str(exc.detail), "human")
                    record(db, current_policy(db), offer, None, "needs_human", reasons)
                    db.commit()
                continue
        with SessionLocal() as db:
            offer = db.get(JobOffer, offer_id)
            policy = current_policy(db)
            package = db.query(ApplicationPackage).filter_by(offer_id=offer_id).one()
            try:
                svc.align_select_answers(package, svc.form_schema(package))
            except svc.SubmissionError:
                pass
            apply_standard_answers(package, config, policy.id)
            try:
                checks, consents = package_rules(db, package, config)
            except svc.SubmissionError as exc:
                checks, consents = [{"rule": "formulario", "ok": False, "detail": str(exc), "kind": "human"}], set()
            reasons = reasons + checks
            if config.mode == "supervised":
                _rule(reasons, "modo", False, "Modo supervisado: revisa y envía tú", "human")
            elif outcome_of(reasons) == "allowed":
                reasons += limits
            outcome = outcome_of(reasons)
            decision = record(db, policy, offer, package.id, outcome, reasons)
            summary["decisions"][outcome] = summary["decisions"].get(outcome, 0) + 1
            if outcome != "allowed":
                db.commit()
                if outcome == "deferred":
                    return {**summary, "status": "deferred"}  # los límites valen para todas: terminar la pasada
                continue
            # Aprobación por política: el contenido exacto queda fijado por su huella.
            package.status, package.reviewed_at = "approved", _now()
            package.approved_digest = svc.package_digest(package)
            package.notes = list(package.notes or []) + [f"Aprobada por la política v{policy.id} (modo autónomo)"]
            try:
                submission = svc.authorize(db, package, db.get(CandidateProfile, 1), consents, False, "system", decision.id)
                db.commit()
            except (svc.SubmissionError, IntegrityError) as exc:
                db.rollback()
                logger.warning("Autonomous submission refused for offer %s: %s", offer_id, exc)
                continue
            submission_id = submission.id
        try:
            svc.execute(submission_id, actor="system")
        except svc.SubmissionError:
            pass
        _after_submission(submission_id, config)
        summary["submitted"] = submission_id
        return summary
    return summary


def _after_submission(submission_id: int, config: PolicyConfig) -> None:
    """Disyuntor (7.5): fallos seguidos detienen la autonomía hasta que la reanudes."""
    with SessionLocal() as db:
        submission = db.get(Submission, submission_id)
        item = state(db)
        if submission.state == "confirmed":
            item.consecutive_failures = 0
        elif submission.state == "failed":
            item.consecutive_failures += 1
            if item.consecutive_failures >= config.max_consecutive_failures:
                pause(db, "system", f"{item.consecutive_failures} envíos fallidos seguidos; último: {submission.last_error or 'sin detalle'}")
        db.commit()


def scheduled_run() -> None:
    try:
        run_once("system")
    except Exception as exc:
        logger.warning("Autonomy scheduler failed (%s)", type(exc).__name__)
