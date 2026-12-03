"""Phase 5 API: prepare, review, edit, approve or discard application packages. Approval sends nothing:
submitting is a separate, explicit action (api/submissions.py)."""
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from typing import Literal

from ..core.config import settings
from ..core.security import require_api_token
from ..database import SessionLocal
from sqlalchemy.orm import object_session

from ..models import ApplicationPackage, CandidateProfile, JobOffer, Submission
from ..services import application_prep as prep, submissions
from ..services.cv_generator import generate_cv

router = APIRouter(prefix="/api/packages", dependencies=[Depends(require_api_token)])
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class AnswerEdit(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    answer: str = Field(default="", max_length=4000)


class PackageEdit(BaseModel):
    cover_letter: str | None = Field(default=None, max_length=10_000)
    answers: list[AnswerEdit] | None = Field(default=None, max_length=40)
    status: Literal["draft", "approved", "discarded"] | None = None


def _now():
    return datetime.now(ZoneInfo(settings.timezone))


def _tag_vocabulary(db) -> set[str]:
    vocabulary = set()
    for (tags,) in db.query(JobOffer.tags).all():
        vocabulary.update(prep._norm(tag) for tag in tags or [])
    return vocabulary


def _revalidate(db, package: ApplicationPackage) -> None:
    # Any verified skill or experience is a true statement, whatever job profile it was loaded from.
    experiences, skills = prep.verified_facts(db, None)
    profile = db.get(CandidateProfile, 1)
    issues = prep.validate(package.cover_letter, skills, experiences, profile, package.offer, _tag_vocabulary(db))
    # Facts the package was built from must still be verified now (evidence can be rejected later).
    verified_ids = {("skill", s.id) for s in skills} | {("experience", e.id) for e in experiences}
    for fact in package.facts_used or []:
        if fact.get("type") in ("skill", "experience") and (fact["type"], fact.get("id")) not in verified_ids:
            issues.append({"level": "error", "message": f"Usa «{fact.get('text')}», que ya no está verificado en tu perfil. Regenera el paquete."})
    package.validation = issues


def _latest_submission(package: ApplicationPackage) -> dict | None:
    session = object_session(package)
    item = session.query(Submission).filter(Submission.offer_id == package.offer_id).order_by(Submission.id.desc()).first() if session else None
    if item is None:
        return None
    return {"id": item.id, "state": item.state, "channel": item.channel,
            "receipt_id": (item.receipt or {}).get("receipt_id"), "confirmed_at": item.confirmed_at}


def _read(package: ApplicationPackage) -> dict:
    offer = package.offer
    pending = [a["question"] for a in package.answers if a.get("status") != "answered"]
    errors = [i for i in package.validation if i.get("level") == "error"]
    return {
        "id": package.id, "offer_id": package.offer_id, "status": package.status,
        "profile_type": package.profile_type, "language": package.language,
        "channel": submissions.channel_for(offer),
        "submission": _latest_submission(package),
        "offer": {"title": offer.title, "company": offer.company, "url": offer.url, "source": offer.source,
                  "score": offer.evaluation.score if offer.evaluation else None,
                  "decision": offer.evaluation.decision if offer.evaluation else None},
        "cover_letter": package.cover_letter, "answers": package.answers, "facts_used": package.facts_used,
        "keywords_matched": package.keywords_matched, "keywords_missing": package.keywords_missing,
        "validation": package.validation, "notes": package.notes,
        "can_approve": not errors and not pending, "pending_questions": len(pending), "validation_errors": len(errors),
        "created_at": package.created_at, "updated_at": package.updated_at, "reviewed_at": package.reviewed_at,
    }


@router.post("/prepare/{offer_id}")
def prepare_package(offer_id: int, force: bool = False, regenerate: bool = False):
    """Build the CV, cover letter and answers for an offer from verified facts only."""
    with SessionLocal() as db:
        offer = db.get(JobOffer, offer_id)
        if offer is None:
            raise HTTPException(status_code=404, detail="Oferta no encontrada")
        evaluation = offer.evaluation
        if evaluation is None:
            raise HTTPException(status_code=409, detail="Evalúa la oferta antes de preparar la postulación")
        if evaluation.decision == "no_cumple" and not force:
            raise HTTPException(status_code=409, detail="La oferta tiene requisitos excluyentes: " + "; ".join(evaluation.exclusions[:3]))
        existing = db.query(ApplicationPackage).filter_by(offer_id=offer_id).one_or_none()
        if existing and not regenerate:
            return _read(existing)
        profile = db.get(CandidateProfile, 1)
        profile_type = evaluation.profile_type
        experiences, skills = prep.verified_facts(db, profile_type)
        language, notes = prep.choose_language(offer, profile, experiences)
        adapted = prep.adapt(offer, experiences, skills, language)
        if not adapted["experiences"] and not adapted["skills"]:
            raise HTTPException(status_code=409, detail="No hay experiencias ni competencias verificadas para este perfil")
        try:
            document = generate_cv(profile, language, adapted["experiences"], adapted["skills"], profile_type)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        storage = Path(settings.cv_storage_path) / "packages"
        storage.mkdir(parents=True, exist_ok=True)
        cv_path = storage / f"{uuid4().hex}.docx"
        cv_path.write_bytes(document.getvalue())
        letter, facts = prep.cover_letter(offer, profile, adapted, profile_type, language)
        if evaluation.decision == "no_cumple":
            notes.append("Preparada pese a requisitos excluyentes: " + "; ".join(evaluation.exclusions[:3]))
        package = existing or ApplicationPackage(offer_id=offer_id)
        if existing and existing.cv_path:
            Path(existing.cv_path).unlink(missing_ok=True)
        package.profile_type, package.language, package.status = profile_type, language, "draft"
        package.cv_path, package.cover_letter, package.facts_used = str(cv_path), letter, facts
        package.answers = prep.answers(offer, profile, experiences, evaluation, language)
        package.keywords_matched, package.keywords_missing = adapted["keywords_matched"], adapted["keywords_missing"]
        package.notes, package.updated_at, package.reviewed_at = notes, _now(), None
        package.approved_digest = None
        package.offer = offer
        if existing is None:
            db.add(package)
        _revalidate(db, package)
        db.commit()
        db.refresh(package)
        return _read(package)


@router.get("")
def list_packages(status: str | None = Query(default=None, pattern="^(draft|approved|discarded)$")):
    with SessionLocal() as db:
        query = db.query(ApplicationPackage)
        if status:
            query = query.filter(ApplicationPackage.status == status)
        packages = query.order_by(ApplicationPackage.updated_at.desc()).all()
        for package in packages:
            if package.status != "discarded":
                _revalidate(db, package)  # surfaces facts that stopped being verified since preparation
        db.commit()
        return [_read(p) for p in packages]


@router.get("/{package_id}")
def get_package(package_id: int):
    with SessionLocal() as db:
        package = db.get(ApplicationPackage, package_id)
        if package is None:
            raise HTTPException(status_code=404, detail="Postulación preparada no encontrada")
        return _read(package)


@router.patch("/{package_id}")
def edit_package(package_id: int, data: PackageEdit):
    """Edit the letter/answers (re-validated) or approve/discard. Approval never sends anything."""
    with SessionLocal() as db:
        package = db.get(ApplicationPackage, package_id)
        if package is None:
            raise HTTPException(status_code=404, detail="Postulación preparada no encontrada")
        if data.cover_letter is not None:
            package.cover_letter = data.cover_letter.strip()
        if data.answers is not None:
            previous = {a["question"]: a for a in package.answers}
            package.answers = [{
                **{k: v for k, v in previous.get(item.question, {}).items() if k in ("field", "options")},
                "question": item.question, "answer": item.answer.strip(),
                "status": "answered" if item.answer.strip() else "pending",
                "source": (previous.get(item.question, {}).get("source")
                           if previous.get(item.question, {}).get("answer") == item.answer.strip() else "Escrita por ti"),
            } for item in data.answers]
        if data.cover_letter is not None or data.answers is not None:
            _revalidate(db, package)
            if package.status == "approved":
                package.status = "draft"  # edited after approval: needs a new review
        if data.status:
            if data.status == "approved":
                _revalidate(db, package)  # approve against the profile as it is now
            current = _read(package)
            if data.status == "approved" and not current["can_approve"]:
                raise HTTPException(status_code=409, detail=(
                    f"No se puede aprobar: {current['validation_errors']} errores de validación y "
                    f"{current['pending_questions']} preguntas pendientes"))
            package.status = data.status
            package.reviewed_at = _now()
            # Fingerprint of exactly what was approved; a submission refuses anything else (phase 6).
            package.approved_digest = submissions.package_digest(package) if data.status == "approved" else None
        elif package.status != "approved":
            package.approved_digest = None
        package.updated_at = _now()
        db.commit()
        db.refresh(package)
        return _read(package)


@router.get("/{package_id}/cv")
def download_package_cv(package_id: int):
    with SessionLocal() as db:
        package = db.get(ApplicationPackage, package_id)
        if package is None or not Path(package.cv_path).is_file():
            raise HTTPException(status_code=404, detail="CV no encontrado")
        name = f"CV-{package.profile_type}-{package.language}-oferta-{package.offer_id}.docx"
        return FileResponse(package.cv_path, filename=name, media_type=DOCX, headers={"Cache-Control": "no-store"})


@router.get("/{package_id}/letter")
def download_package_letter(package_id: int):
    with SessionLocal() as db:
        package = db.get(ApplicationPackage, package_id)
        if package is None:
            raise HTTPException(status_code=404, detail="Postulación preparada no encontrada")
        name = f"Carta-oferta-{package.offer_id}.docx"
        return StreamingResponse(prep.letter_docx(package.cover_letter), media_type=DOCX,
                                 headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})
