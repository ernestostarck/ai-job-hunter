"""API de la fase 7: política de autonomía, parada de emergencia, ejecución y trazabilidad de decisiones."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..core.config import settings
from ..core.security import require_api_token
from ..database import SessionLocal
from ..models import ApplicationPackage, AutonomyPolicy, JobOffer, PolicyDecision, Submission
from ..services import autonomy
from ..services import submissions as svc

router = APIRouter(prefix="/api/autonomy", dependencies=[Depends(require_api_token)])


class PolicyUpdate(BaseModel):
    config: autonomy.PolicyConfig
    note: str | None = Field(default=None, max_length=500)
    confirm_autonomous: bool = False


class PauseRequest(BaseModel):
    reason: str = Field(default="Detenido por ti", max_length=500)


def _policy(policy: AutonomyPolicy) -> dict:
    return {"version": policy.id, "created_at": policy.created_at, "actor": policy.actor, "note": policy.note,
            "config": policy.config}


def _decision(decision: PolicyDecision, offer: JobOffer | None) -> dict:
    return {"id": decision.id, "created_at": decision.created_at, "offer_id": decision.offer_id,
            "offer": {"title": offer.title, "company": offer.company, "url": offer.url, "source": offer.source} if offer else None,
            "package_id": decision.package_id, "policy_version": decision.policy_version, "mode": decision.mode,
            "outcome": decision.outcome, "reasons": decision.reasons}


@router.get("")
def overview():
    with SessionLocal() as db:
        policy = autonomy.current_policy(db)
        item = autonomy.state(db)
        db.commit()
        config = autonomy.config_of(policy)
        consents = sorted({c["label"] for (items,) in db.query(Submission.consents).all() for c in items or [] if c.get("label")})
        questions = sorted({a["question"] for (answers,) in db.query(ApplicationPackage.answers).all()
                            for a in answers or [] if a.get("question")})
        return {
            "policy": _policy(policy), "mode_labels": autonomy.MODE_LABELS,
            "state": {"paused": item.paused, "paused_at": item.paused_at, "paused_by": item.paused_by,
                      "paused_reason": item.paused_reason, "consecutive_failures": item.consecutive_failures,
                      "last_run_at": item.last_run_at, "last_run_summary": item.last_run_summary},
            "limits": autonomy.limit_rules(db, config), "global_daily_cap": settings.daily_application_limit,
            "usage": svc.daily_usage(db), "known_consents": consents, "known_questions": questions,
        }


@router.put("/policy")
def update_policy(data: PolicyUpdate):
    """Cada cambio crea una versión nueva; activar el modo autónomo exige confirmación explícita."""
    with SessionLocal() as db:
        current = autonomy.config_of(autonomy.current_policy(db))
        if data.config.mode == "autonomous" and current.mode != "autonomous" and not data.confirm_autonomous:
            raise HTTPException(status_code=409, detail="Confirma que autorizas envíos automáticos dentro de esta política")
        if data.config.daily_limit > settings.daily_application_limit:
            raise HTTPException(status_code=422, detail=f"El límite diario no puede superar el máximo global ({settings.daily_application_limit})")
        policy = autonomy.save_policy(db, data.config, "user", data.note)
        db.commit()
        return _policy(policy)


@router.get("/policy/versions")
def versions(limit: int = Query(default=50, ge=1, le=200)):
    with SessionLocal() as db:
        rows = db.query(AutonomyPolicy).order_by(AutonomyPolicy.id.desc()).limit(limit).all()
        result = []
        for index, row in enumerate(rows):
            previous = rows[index + 1].config if index + 1 < len(rows) else {}
            changed = sorted(k for k in set(row.config) | set(previous) if row.config.get(k) != previous.get(k)) if previous else []
            result.append({**_policy(row), "mode": row.config.get("mode"), "changed": changed})
        return result


@router.post("/pause")
def pause(data: PauseRequest):
    with SessionLocal() as db:
        autonomy.pause(db, "user", data.reason or "Detenido por ti")
        db.commit()
    return {"paused": True}


@router.post("/resume")
def resume():
    with SessionLocal() as db:
        autonomy.resume(db)
        db.commit()
    return {"paused": False}


@router.post("/run")
def run_now():
    return autonomy.run_once("user")


@router.get("/decisions")
def decisions(outcome: str | None = Query(default=None, pattern="^(allowed|deferred|needs_human|blocked)$"),
              offer_id: int | None = None, limit: int = Query(default=100, ge=1, le=500)):
    with SessionLocal() as db:
        query = db.query(PolicyDecision)
        if outcome:
            query = query.filter(PolicyDecision.outcome == outcome)
        if offer_id:
            query = query.filter(PolicyDecision.offer_id == offer_id)
        rows = query.order_by(PolicyDecision.id.desc()).limit(limit).all()
        offers = {o.id: o for o in db.query(JobOffer).filter(JobOffer.id.in_({r.offer_id for r in rows}))}
        return [_decision(r, offers.get(r.offer_id)) for r in rows]


@router.get("/queue")
def queue():
    """Ofertas cuya última decisión pide tu intervención (7.2) y que aún no tienen envío."""
    with SessionLocal() as db:
        latest = {}
        for row in db.query(PolicyDecision).order_by(PolicyDecision.id.desc()).limit(2000):
            latest.setdefault(row.offer_id, row)
        result = []
        for offer_id, row in latest.items():
            offer = db.get(JobOffer, offer_id)
            if row.outcome == "needs_human" and offer and offer.status == "active" and not svc.duplicate_reason(db, offer):
                result.append(_decision(row, offer))
        return result
