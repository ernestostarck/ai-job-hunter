"""Phase 6 API: preview, submit (pilot ATS) or start an assisted submission, retries, reconciliation, evidence."""
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError

from ..core.config import settings
from ..core.security import require_api_token
from ..database import SessionLocal
from ..models import ApplicationPackage, CandidateProfile, Submission, SubmissionEvent
from ..services import autonomy
from ..services import submissions as svc
from .packages import _revalidate

router = APIRouter(prefix="/api/submissions", dependencies=[Depends(require_api_token)])
MAX_EVIDENCE_BYTES = 5 * 1024 * 1024
CHANNEL_LABELS = {"pilot_ats": "ATS piloto (envío automático verificado)",
                  "assisted": "Envío asistido: postulas en el formulario del empleador y registras el comprobante"}


class SubmissionCreate(BaseModel):
    package_id: int
    confirm: Literal[True] = Field(description="Confirmación explícita de la persona para este envío")
    consents: list[str] = Field(default_factory=list, max_length=20)
    acknowledge_exclusions: bool = False


def _http(exc: svc.SubmissionError) -> HTTPException:
    return HTTPException(status_code=exc.status, detail=str(exc))


def _read(submission: Submission, events: bool = False) -> dict:
    offer = submission.offer
    data = {
        "id": submission.id, "package_id": submission.package_id, "offer_id": submission.offer_id,
        "application_id": submission.application_id, "channel": submission.channel, "state": submission.state,
        "offer": {"title": offer.title, "company": offer.company, "url": offer.url, "source": offer.source},
        "attempts": submission.attempts, "max_attempts": settings.submission_max_attempts,
        "next_attempt_at": submission.next_attempt_at, "last_error": submission.last_error,
        "fields": submission.fields, "consents": submission.consents,
        "documents": [{k: d[k] for k in ("kind", "filename", "size", "sha256")} for d in submission.documents],
        "receipt": submission.receipt,
        "evidence": ({k: v for k, v in submission.evidence.items() if k != "file"} |
                     ({"file": {k: v for k, v in submission.evidence["file"].items() if k != "path"}}
                      if submission.evidence.get("file") else {})) if submission.evidence else None,
        "created_at": submission.created_at, "updated_at": submission.updated_at,
        "submitted_at": submission.submitted_at, "confirmed_at": submission.confirmed_at,
    }
    if events:
        with SessionLocal() as db:
            rows = db.query(SubmissionEvent).filter_by(submission_id=submission.id).order_by(SubmissionEvent.id).all()
            data["events"] = [{"at": e.occurred_at, "from": e.from_state, "to": e.to_state, "actor": e.actor,
                               "detail": e.detail} for e in rows]
    return data


def _schema_for(package: ApplicationPackage) -> list[dict]:
    try:
        return svc.form_schema(package)
    except svc.SubmissionError as exc:
        raise _http(exc) from exc


def _load_package(db, package_id: int) -> ApplicationPackage:
    package = db.get(ApplicationPackage, package_id)
    if package is None:
        raise HTTPException(status_code=404, detail="Postulación preparada no encontrada")
    return package


@router.get("/usage")
def usage():
    with SessionLocal() as db:
        return {"used": svc.daily_usage(db), "limit": settings.daily_application_limit,
                "pilot_enabled": bool(settings.pilot_ats_url)}


@router.get("")
def list_submissions(state: str | None = Query(default=None, pattern="^(ready|submitting|retry_wait|uncertain|confirmed|failed|cancelled)$")):
    with SessionLocal() as db:
        query = db.query(Submission)
        if state:
            query = query.filter(Submission.state == state)
        return [_read(s) for s in query.order_by(Submission.id.desc()).limit(200).all()]


@router.get("/{submission_id}")
def get_submission(submission_id: int):
    with SessionLocal() as db:
        submission = db.get(Submission, submission_id)
        if submission is None:
            raise HTTPException(status_code=404, detail="Envío no encontrado")
        return _read(submission, events=True)


@router.post("/preview/{package_id}")
def preview(package_id: int, acknowledge_exclusions: bool = False):
    """What would be sent: every field with its value and source, blocking problems and required consents.

    Questions in the platform's form that the package does not answer are added to the package as
    pending answers (the package goes back to draft and needs a new review)."""
    with SessionLocal() as db:
        package = _load_package(db, package_id)
        profile = db.get(CandidateProfile, 1)
        if package.status != "discarded":
            _revalidate(db, package)
        schema = _schema_for(package)
        aligned = package.status != "discarded" and svc.align_select_answers(package, schema)
        mapped = svc.map_form(schema, profile, package, set())
        added = package.status != "discarded" and svc.add_unanswered_questions(package, mapped["unanswered"])
        added = added or aligned
        blocking = svc.preflight(db, package, acknowledge_exclusions) + mapped["errors"]
        if svc.paused(db):
            blocking.insert(0, "Los envíos están detenidos (parada de emergencia). Reanúdalos en Autonomía.")
        db.commit()
        return {"package_id": package.id, "channel": svc.channel_for(package.offer),
                "channel_label": CHANNEL_LABELS[svc.channel_for(package.offer)],
                "fields": mapped["fields"], "consents": mapped["consents"], "blocking": blocking,
                "questions_added": [f["label"] for f in mapped["unanswered"]] if added else [],
                "requires_exclusion_ack": bool(package.offer.evaluation and package.offer.evaluation.decision == "no_cumple"),
                "usage": {"used": svc.daily_usage(db), "limit": settings.daily_application_limit},
                "policy": autonomy.explain(db, package.offer), "paused": svc.paused(db),
                "can_submit": not blocking}


@router.post("", status_code=201)
def create_submission(data: SubmissionCreate):
    """Explicit, per-offer authorization. Pilot ATS: delivered now and verified. Assisted: documents frozen, ready to submit."""
    with SessionLocal() as db:
        package = _load_package(db, data.package_id)
        profile = db.get(CandidateProfile, 1)
        _revalidate(db, package)
        try:
            submission = svc.authorize(db, package, profile, set(data.consents), data.acknowledge_exclusions)
            db.commit()
        except svc.SubmissionError as exc:
            db.rollback()
            raise _http(exc) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Ya hay un envío en curso o confirmado para esta oferta") from exc
        submission_id, channel = submission.id, submission.channel
    if channel == "pilot_ats":
        try:
            svc.execute(submission_id)
        except svc.SubmissionError as exc:
            raise _http(exc) from exc
    with SessionLocal() as db:
        return _read(db.get(Submission, submission_id), events=True)


@router.post("/{submission_id}/retry")
def retry(submission_id: int):
    """Manual retry: uncertain attempts are reconciled first (never resent blindly)."""
    with SessionLocal() as db:
        submission = db.get(Submission, submission_id)
        if submission is None:
            raise HTTPException(status_code=404, detail="Envío no encontrado")
        state = submission.state
    try:
        if state == "uncertain":
            svc.reconcile(submission_id, actor="user")
        else:
            svc.execute(submission_id, actor="user")
    except svc.SubmissionError as exc:
        raise _http(exc) from exc
    with SessionLocal() as db:
        return _read(db.get(Submission, submission_id), events=True)


@router.post("/{submission_id}/cancel")
def cancel(submission_id: int):
    with SessionLocal() as db:
        submission = db.query(Submission).filter_by(id=submission_id).with_for_update().one_or_none()
        if submission is None:
            raise HTTPException(status_code=404, detail="Envío no encontrado")
        if submission.state not in ("ready", "retry_wait"):
            raise HTTPException(status_code=409, detail="Solo se cancela un envío listo o en espera de reintento; "
                                                        "uno incierto se concilia primero")
        svc.transition(db, submission, "cancelled", "user", "Cancelado por la persona")
        db.commit()
        return _read(submission, events=True)


@router.post("/{submission_id}/evidence")
async def evidence(submission_id: int, confirmation_text: str = Form(default="", max_length=20_000),
                   confirmation_code: str = Form(default="", max_length=100), file: UploadFile | None = File(default=None)):
    content = None
    if file is not None and file.filename:
        data = await file.read(MAX_EVIDENCE_BYTES + 1)
        if len(data) > MAX_EVIDENCE_BYTES:
            raise HTTPException(status_code=413, detail="El comprobante supera 5 MB")
        content = (file.filename, data)
    with SessionLocal() as db:
        submission = db.query(Submission).filter_by(id=submission_id).with_for_update().one_or_none()
        if submission is None:
            raise HTTPException(status_code=404, detail="Envío no encontrado")
        try:
            svc.record_evidence(db, submission, confirmation_text, confirmation_code, content)
            db.commit()
        except svc.SubmissionError as exc:
            db.rollback()
            raise _http(exc) from exc
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Esta oferta ya figura en tu registro de postulaciones") from exc
        return _read(submission, events=True)


@router.get("/{submission_id}/documents/{kind}")
def document(submission_id: int, kind: Literal["cv", "letter", "evidence"]):
    with SessionLocal() as db:
        submission = db.get(Submission, submission_id)
        if submission is None:
            raise HTTPException(status_code=404, detail="Envío no encontrado")
        if kind == "evidence":
            meta = (submission.evidence or {}).get("file")
        else:
            meta = next((d for d in submission.documents if d["kind"] == kind), None)
        if not meta or not Path(meta["path"]).is_file():
            raise HTTPException(status_code=404, detail="Documento no encontrado")
        return FileResponse(meta["path"], filename=meta["filename"], media_type=meta["content_type"],
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
