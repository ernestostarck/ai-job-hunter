import hashlib
import logging
import os
import threading
from datetime import datetime, time, timedelta
from smtplib import SMTPException
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import ValidationError
from sqlalchemy import Text, cast, func, text
from sqlalchemy.orm import contains_eager
from sqlalchemy.exc import IntegrityError

from ..core.config import settings
from ..core.security import require_api_token
from ..database import SessionLocal, engine
from ..models import Application, AuditEvent, CandidateProfile, CVVersion, DiscoveryRun, Experience, JobEvaluation, JobOffer, ProfileEvidence, Skill
from ..schemas import (
    ApplicationCreate, ApplicationRead, ApplicationStatusUpdate, CVExtractionApply, CVExtractionRead,
    CVGenerate, CVRead,
    EvidenceCreate, EvidenceRead, EvidenceReview, ExperienceCreate, ExperienceRead,
    ExtractedExperienceApply, ExtractedProfileApply,
    CVUploadRead, DiscoveryRunRead, EvaluationReview, JobOfferRead, ProfileRead, ProfileUpsert, SkillCreate, SkillRead,
)
from ..services.cv_generator import generate_cv
from ..services.cv_extractor import extract_cv
from ..services.discovery import run_getonbrd
from ..services.evaluation_runner import refresh_evaluations_async, run_evaluations

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", dependencies=[Depends(require_api_token)])
CV_MAX_BYTES = 10 * 1024 * 1024
CV_TYPES = {".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


@router.get("/health")
def health():
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:
        logger.exception("Database health check failed")
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    # G-F: commit con el que se construyó la imagen (Deploy-Local.ps1 lo fija al construir; "dev" fuera de un despliegue).
    return {"status": "ok", "database": "ok", "local_time": datetime.now(ZoneInfo(settings.timezone)).isoformat(),
            "revision": os.environ.get("AJH_REVISION") or "dev"}


@router.get("/profile", response_model=ProfileRead)
def get_profile():
    with SessionLocal() as db:
        profile = db.get(CandidateProfile, 1)
        if profile is None:
            raise HTTPException(status_code=404, detail="El perfil todavía no está configurado")
        return profile


@router.put("/profile", response_model=ProfileRead)
def save_profile(data: ProfileUpsert):
    with SessionLocal() as db:
        profile = db.get(CandidateProfile, 1)
        if profile is None:
            profile = CandidateProfile(id=1, **data.model_dump(mode="json"))
            db.add(profile)
        else:
            for key, value in data.model_dump(mode="json").items():
                setattr(profile, key, value)
        db.commit()
        db.refresh(profile)
        return profile


@router.post("/profile/cvs/generate")
def generate_profile_cv(data: CVGenerate):
    with SessionLocal() as db:
        profile = db.get(CandidateProfile, 1)
        if profile is None:
            raise HTTPException(status_code=409, detail="Configura primero el perfil profesional")
        experiences = db.query(Experience).filter_by(candidate_id=1).filter(
            Experience.evidence.any(ProfileEvidence.status == "verified")).all()
        skills = db.query(Skill).filter_by(candidate_id=1).filter(
            Skill.evidence.any(ProfileEvidence.status == "verified")).all()
        experiences = [e for e in experiences if not e.profile_types or data.profile_type in e.profile_types]
        skills = [s for s in skills if not s.profile_types or data.profile_type in s.profile_types]
        if data.language == "en":
            experiences = [e for e in experiences if e.position_en and e.description_en]
        else:
            experiences = [e for e in experiences if e.position and e.description]
        if not experiences and not skills:
            raise HTTPException(status_code=409, detail="No hay experiencias ni competencias verificadas para generar el CV")
        if data.language == "en":
            untranslated = [e.id for e in experiences if not e.position_en or not e.description_en]
            if untranslated:
                raise HTTPException(status_code=409, detail={
                    "message": "Completa las traducciones al inglés de estos antecedentes antes de generar el CV",
                    "experience_ids": untranslated,
                })
        try:
            document = generate_cv(profile, data.language, experiences, skills, data.profile_type)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        content = document.getvalue()
        checksum = hashlib.sha256(content).hexdigest()
        storage_dir = Path(settings.cv_storage_path)
        storage_dir.mkdir(parents=True, exist_ok=True)
        stored_path = storage_dir / f"generated-{uuid4().hex}.docx"
        stored_path.write_bytes(content)
        evidence_ids = sorted({ev.id for fact in [*experiences, *skills] for ev in fact.evidence if ev.status == "verified"})
        record = CVVersion(
            candidate_id=1,
            profile_type=data.profile_type,
            language=data.language,
            version=data.version,
            original_filename=f"CV-{data.profile_type}-{data.language}.docx",
            file_path=str(stored_path),
            checksum=checksum,
            document_kind="generated",
            evidence_ids=evidence_ids,
        )
        db.add(record)
        try:
            db.commit()
        except Exception:
            db.rollback()
            stored_path.unlink(missing_ok=True)
            raise
        return FileResponse(stored_path, filename=record.original_filename,
                            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/profile/experiences", response_model=list[ExperienceRead])
def list_experiences():
    with SessionLocal() as db:
        return db.query(Experience).filter_by(candidate_id=1).order_by(Experience.start_date.desc()).all()


@router.post("/profile/experiences", response_model=ExperienceRead, status_code=status.HTTP_201_CREATED)
def create_experience(data: ExperienceCreate):
    with SessionLocal() as db:
        if db.get(CandidateProfile, 1) is None:
            raise HTTPException(status_code=409, detail="Configura primero el perfil profesional")
        item = Experience(candidate_id=1, **data.model_dump(mode="json"))
        db.add(item)
        db.commit()
        db.refresh(item)
        refresh_evaluations_async()
        return item


@router.put("/profile/experiences/{experience_id}", response_model=ExperienceRead)
def replace_experience(experience_id: int, data: ExperienceCreate):
    with SessionLocal() as db:
        item = db.get(Experience, experience_id)
        if item is None or item.candidate_id != 1:
            raise HTTPException(status_code=404, detail="Experiencia no encontrada")
        for key, value in data.model_dump(mode="json").items():
            setattr(item, key, value)
        db.commit()
        db.refresh(item)
        refresh_evaluations_async()
        return item


@router.delete("/profile/experiences/{experience_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_experience(experience_id: int):
    with SessionLocal() as db:
        item = db.get(Experience, experience_id)
        if item is None or item.candidate_id != 1:
            raise HTTPException(status_code=404, detail="Experiencia no encontrada")
        db.delete(item)
        db.commit()
        refresh_evaluations_async()


@router.get("/profile/skills", response_model=list[SkillRead])
def list_skills():
    with SessionLocal() as db:
        return db.query(Skill).filter_by(candidate_id=1).order_by(Skill.name.asc()).all()


@router.post("/profile/skills", response_model=SkillRead, status_code=status.HTTP_201_CREATED)
def create_skill(data: SkillCreate):
    with SessionLocal() as db:
        if db.get(CandidateProfile, 1) is None:
            raise HTTPException(status_code=409, detail="Configura primero el perfil profesional")
        duplicate = db.query(Skill).filter(Skill.candidate_id == 1, func.lower(Skill.name) == data.name.strip().lower()).first()
        if duplicate:
            raise HTTPException(status_code=409, detail="La competencia ya está registrada")
        item = Skill(candidate_id=1, **data.model_dump())
        item.name = item.name.strip()
        db.add(item)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="La competencia ya está registrada") from exc
        db.refresh(item)
        refresh_evaluations_async()
        return item


@router.put("/profile/skills/{skill_id}", response_model=SkillRead)
def replace_skill(skill_id: int, data: SkillCreate):
    with SessionLocal() as db:
        item = db.get(Skill, skill_id)
        if item is None or item.candidate_id != 1:
            raise HTTPException(status_code=404, detail="Competencia no encontrada")
        duplicate = db.query(Skill).filter(Skill.candidate_id == 1, Skill.id != skill_id,
                                           func.lower(Skill.name) == data.name.strip().lower()).first()
        if duplicate:
            raise HTTPException(status_code=409, detail="La competencia ya está registrada")
        for key, value in data.model_dump().items():
            setattr(item, key, value)
        item.name = item.name.strip()
        db.commit()
        db.refresh(item)
        refresh_evaluations_async()
        return item


@router.delete("/profile/skills/{skill_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_skill(skill_id: int):
    with SessionLocal() as db:
        item = db.get(Skill, skill_id)
        if item is None or item.candidate_id != 1:
            raise HTTPException(status_code=404, detail="Competencia no encontrada")
        db.delete(item)
        db.commit()
        refresh_evaluations_async()


def _create_evidence(db, target_kind: str, target_id: int, data: EvidenceCreate):
    target_model = Skill if target_kind == "skill" else Experience
    target = db.get(target_model, target_id)
    if target is None or target.candidate_id != 1:
        raise HTTPException(status_code=404, detail="Antecedente no encontrado")
    if data.source_cv_id is not None:
        source_cv = db.get(CVVersion, data.source_cv_id)
        if source_cv is None or source_cv.candidate_id != 1 or source_cv.document_kind != "source":
            raise HTTPException(status_code=422, detail="La evidencia debe apuntar a un CV original cargado")
    target_key = "skill_id" if target_kind == "skill" else "experience_id"
    record = ProfileEvidence(**{target_key: target_id}, **data.model_dump(mode="json"))
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


@router.post("/profile/skills/{skill_id}/evidence", response_model=EvidenceRead, status_code=status.HTTP_201_CREATED)
def add_skill_evidence(skill_id: int, data: EvidenceCreate):
    with SessionLocal() as db:
        return _create_evidence(db, "skill", skill_id, data)


@router.post("/profile/experiences/{experience_id}/evidence", response_model=EvidenceRead, status_code=status.HTTP_201_CREATED)
def add_experience_evidence(experience_id: int, data: EvidenceCreate):
    with SessionLocal() as db:
        return _create_evidence(db, "experience", experience_id, data)


@router.get("/profile/evidence", response_model=list[EvidenceRead])
def list_profile_evidence(status_filter: str | None = Query(default=None, alias="status", pattern="^(pending|verified|rejected)$")):
    with SessionLocal() as db:
        query = db.query(ProfileEvidence)
        if status_filter:
            query = query.filter(ProfileEvidence.status == status_filter)
        return query.order_by(ProfileEvidence.created_at.desc()).all()


@router.patch("/profile/evidence/{evidence_id}", response_model=EvidenceRead)
def review_evidence(evidence_id: int, data: EvidenceReview):
    with SessionLocal() as db:
        item = db.get(ProfileEvidence, evidence_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Evidencia no encontrada")
        item.status = data.status
        item.reviewed_at = datetime.now(ZoneInfo(settings.timezone))
        item.reviewed_by = "candidate"
        db.commit()
        db.refresh(item)
        refresh_evaluations_async()
        return item


@router.get("/profile/verified-facts")
def get_verified_facts():
    with SessionLocal() as db:
        experiences = db.query(Experience).filter_by(candidate_id=1).filter(
            Experience.evidence.any(ProfileEvidence.status == "verified")).all()
        skills = db.query(Skill).filter_by(candidate_id=1).filter(
            Skill.evidence.any(ProfileEvidence.status == "verified")).all()
        return {
            "experiences": [{"id": e.id, "company": e.company, "position": e.position,
                             "position_en": e.position_en, "description": e.description,
                             "description_en": e.description_en, "start_date": e.start_date,
                             "end_date": e.end_date, "is_current": e.is_current,
                             "profile_types": e.profile_types,
                             "evidence_ids": [ev.id for ev in e.evidence if ev.status == "verified"]}
                            for e in experiences],
            "skills": [{"id": s.id, "name": s.name, "category": s.category,
                        "proficiency": s.proficiency, "profile_types": s.profile_types,
                        "evidence_ids": [ev.id for ev in s.evidence if ev.status == "verified"]}
                       for s in skills],
        }


@router.get("/profile/readiness")
def get_profile_readiness():
    expected = {"software_developer", "data_analyst", "ai_engineer"}
    with SessionLocal() as db:
        profile = db.get(CandidateProfile, 1)
        source_cvs = db.query(CVVersion).filter_by(candidate_id=1, document_kind="source").all()
        loaded_types = {cv.profile_type for cv in source_cvs}
        return {
            "profile_configured": profile is not None,
            "missing_cv_profiles": sorted(expected - loaded_types),
            "source_cv_count": len(source_cvs),
            "verified_experience_count": db.query(Experience).filter_by(candidate_id=1).filter(
                Experience.evidence.any(ProfileEvidence.status == "verified")).count(),
            "verified_skill_count": db.query(Skill).filter_by(candidate_id=1).filter(
                Skill.evidence.any(ProfileEvidence.status == "verified")).count(),
            "pending_evidence_count": db.query(ProfileEvidence).filter_by(status="pending").count(),
            "english_profile_ready": bool(profile and profile.professional_title_en and profile.professional_summary_en),
        }


@router.get("/cvs", response_model=list[CVRead])
def list_cvs():
    with SessionLocal() as db:
        return db.query(CVVersion).order_by(CVVersion.created_at.desc()).all()


@router.post("/cvs", response_model=CVUploadRead, status_code=status.HTTP_201_CREATED)
async def upload_cv(profile_type: str = Query(pattern="^(software_developer|data_analyst|ai_engineer)$"),
                    language: str = Query(pattern="^(es|en)$"), version: str = Query(min_length=1, max_length=80),
                    file: UploadFile = File(...)):
    extension = Path(file.filename or "").suffix.lower()
    if extension not in CV_TYPES or file.content_type not in (*CV_TYPES.values(), "application/octet-stream"):
        raise HTTPException(status_code=415, detail="Solo se aceptan archivos PDF o DOCX")
    content = await file.read(CV_MAX_BYTES + 1)
    if len(content) > CV_MAX_BYTES:
        raise HTTPException(status_code=413, detail="El archivo supera el límite de 10 MB")
    if (extension == ".pdf" and not content.startswith(b"%PDF-")) or (extension == ".docx" and not content.startswith(b"PK\x03\x04")):
        raise HTTPException(status_code=415, detail="El contenido del archivo no coincide con su extensión")
    # Parsing/OCR is CPU-bound and can take minutes: run it off the event loop so the API stays responsive.
    return await run_in_threadpool(_store_cv, content, extension, profile_type, language, version,
                                   Path(file.filename or "cv").name[:255])


_extraction_slot = threading.BoundedSemaphore(1)  # one CV parse/OCR at a time


def _store_cv(content: bytes, extension: str, profile_type: str, language: str, version: str, filename: str):
    checksum = hashlib.sha256(content).hexdigest()
    with SessionLocal() as db:
        if db.query(CVVersion.id).filter_by(checksum=checksum).first():
            raise HTTPException(status_code=409, detail="Este archivo ya está cargado")
    if not _extraction_slot.acquire(timeout=300):
        raise HTTPException(status_code=503, detail="Hay otro CV procesándose. Intenta de nuevo en unos minutos.")
    try:
        extraction = extract_cv(content, extension)
    except Exception as exc:
        # Never expose parser details or CV content in API errors/logs.
        logger.warning("CV extraction failed (%s)", type(exc).__name__)
        raise HTTPException(status_code=422, detail="No se pudo extraer el documento. Verifica que sea un PDF o DOCX válido") from exc
    finally:
        _extraction_slot.release()
    storage_dir = Path(settings.cv_storage_path)
    storage_dir.mkdir(parents=True, exist_ok=True)
    stored_path = storage_dir / f"{uuid4().hex}{extension}"
    stored_path.write_bytes(content)
    with SessionLocal() as db:
        if db.get(CandidateProfile, 1) is None:
            # Primer uso: el primer CV crea el perfil; la extracción lo completa a continuación.
            db.add(CandidateProfile(id=1, preferred_languages=[], salary_preferences={}))
            db.flush()
        record = CVVersion(candidate_id=1, profile_type=profile_type, language=language, version=version,
                           original_filename=filename,
                           file_path=str(stored_path), checksum=checksum, extracted_data=extraction)
        db.add(record)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            stored_path.unlink(missing_ok=True)
            raise HTTPException(status_code=409, detail="Este archivo ya está cargado") from exc
        # Incorporate the extracted facts right away (evidence verified as "cv_auto", rejectable later).
        auto_applied = None
        try:
            auto_applied = _apply_extraction(db, record.id)
        except Exception as exc:
            db.rollback()
            logger.warning("Automatic CV incorporation failed (%s)", type(exc).__name__)
        db.refresh(record)
        if auto_applied:
            refresh_evaluations_async()
        return {
            **CVRead.model_validate(record, from_attributes=True).model_dump(),
            "extraction": extraction,
            "auto_applied": auto_applied,
        }


@router.get("/cvs/{cv_id}/extraction", response_model=CVExtractionRead)
def get_cv_extraction(cv_id: int):
    with SessionLocal() as db:
        record = db.get(CVVersion, cv_id)
        if record is None or record.candidate_id != 1 or record.document_kind != "source":
            raise HTTPException(status_code=404, detail="CV original no encontrado")
        # Retry old scan-only drafts created before local OCR was available.
        if record.extracted_data is None or (
            record.extracted_data.get("requires_ocr")
            and not (record.extracted_data.get("ocr") or {}).get("performed")
        ):
            path = Path(record.file_path)
            if not path.is_file():
                raise HTTPException(status_code=404, detail="Archivo del CV no encontrado en almacenamiento local")
            try:
                record.extracted_data = extract_cv(path.read_bytes(), path.suffix.lower())
            except Exception as exc:
                logger.warning("CV extraction failed (%s)", type(exc).__name__)
                raise HTTPException(status_code=422, detail="No se pudo extraer el documento local") from exc
            db.commit()
            db.refresh(record)
        return {
            "cv_id": record.id,
            "profile_type": record.profile_type,
            "language": record.language,
            "status": "reviewed" if record.extraction_reviewed_at else "pending_review",
            "extraction": record.extracted_data,
        }


def _auto_apply_payload(record: CVVersion) -> CVExtractionApply:
    """Build an apply payload from the raw extraction, dropping fields that fail validation."""
    extraction = record.extracted_data or {}
    profile_fields = {}
    for key, value in (extraction.get("profile_candidates") or {}).items():
        if not value:
            continue
        try:
            ExtractedProfileApply(**{key: value})
            profile_fields[key] = value
        except ValidationError:
            pass
    experiences = []
    text_key = "description" if record.language == "es" else "description_en"
    position_key = "position" if record.language == "es" else "position_en"
    for item in extraction.get("experiences") or []:
        head = (item.get("role_or_company") or "").split("|")[0].strip()
        company = item.get("company") or head
        position = item.get("position") or head
        try:
            experiences.append(ExtractedExperienceApply(
                company=company, **{position_key: position, text_key: item.get("description_candidate") or position},
                start_date=item.get("start_date"), end_date=item.get("end_date"), is_current=bool(item.get("is_current")),
                profile_types=[record.profile_type], source_excerpt=item.get("source_line"),
            ))
        except ValidationError:
            logger.info("Skipped an extracted experience that failed validation")
    skills = []
    for item in extraction.get("skills") or []:
        name, category = (item, "technical") if isinstance(item, str) else (item.get("name") or "", item.get("category") or "technical")
        if name.strip():
            skills.append(SkillCreate(name=name.strip()[:120], category=category, profile_types=[record.profile_type]))
    return CVExtractionApply(
        profile=ExtractedProfileApply(**profile_fields), experiences=experiences[:30], skills=skills[:100],
        education=[e for e in extraction.get("education_candidates") or [] if e][:50],
        certifications=[c for c in extraction.get("certification_candidates") or [] if c][:50],
    )


@router.post("/cvs/{cv_id}/apply-extraction")
def apply_cv_extraction(cv_id: int, data: CVExtractionApply):
    with SessionLocal() as db:
        result = _apply_extraction(db, cv_id, data)
    refresh_evaluations_async()
    return result


def _apply_extraction(db, cv_id: int, data: CVExtractionApply | None = None):
    """Merge a CV into the profile. data=None means automatic mode: build the payload from the
    extraction, only fill empty profile fields and mark the CV-sourced evidence as verified."""
    auto = data is None
    record = db.get(CVVersion, cv_id)
    if record is None or record.candidate_id != 1 or record.document_kind != "source":
        raise HTTPException(status_code=404, detail="CV original no encontrado")
    if record.extracted_data is None:
        raise HTTPException(status_code=409, detail="No hay datos extraídos para revisar")
    if record.extraction_reviewed_at is not None:
        raise HTTPException(status_code=409, detail="La extracción de este CV ya fue incorporada")
    profile = db.get(CandidateProfile, 1)
    if profile is None:
        raise HTTPException(status_code=409, detail="Configura primero el perfil profesional")
    if data is None:
        data = _auto_apply_payload(record)

    evidence_status = {"status": "pending"}
    if auto:
        evidence_status = {"status": "verified", "reviewed_by": "cv_auto",
                           "reviewed_at": datetime.now(ZoneInfo(settings.timezone))}
        languages = (record.extracted_data or {}).get("languages") or []
        if languages and not profile.preferred_languages:
            profile.preferred_languages = languages

    profile_data = data.profile.model_dump(exclude_unset=True, mode="json")

    # Each CV belongs to one job profile: keep its own title/summary and projects.
    suffix = "_en" if record.language == "en" else ""
    variants = dict(profile.profile_variants or {})
    variant = dict(variants.get(record.profile_type) or {})
    for source_key, target_key in (("professional_title", "title"), ("professional_summary", "summary")):
        value = profile_data.get(source_key)
        if value and value.strip():
            variant[target_key + suffix] = value.strip()
    variants[record.profile_type] = variant
    profile.profile_variants = variants
    projects = [dict(item) for item in (profile.projects or [])]
    project_index = {(item.get("name", "").casefold(), item.get("language")): item for item in projects}
    for item in (record.extracted_data or {}).get("projects") or []:
        name = (item.get("name") or "").strip()
        if not name:
            continue
        existing = project_index.get((name.casefold(), record.language))
        if existing is None:
            existing = {"name": name, "description": item.get("description"), "language": record.language,
                        "profile_types": [], "source_cv_id": record.id}
            projects.append(existing)
            project_index[(name.casefold(), record.language)] = existing
        existing["profile_types"] = sorted(set(existing["profile_types"]) | {record.profile_type})
    profile.projects = projects
    updated_fields = []
    for key, value in profile_data.items():
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        target_key = key
        if key in ("professional_summary", "professional_title") and record.language == "en":
            target_key = f"{key}_en"
        if auto and getattr(profile, target_key):
            continue  # several CVs: the first one fills the profile, later ones never overwrite it
        setattr(profile, target_key, value)
        updated_fields.append(target_key)

    for field_name, values in (("education", data.education), ("certifications", data.certifications)):
        stored = list(getattr(profile, field_name) or [])
        known = {(str(item.get("text", "")).casefold(), item.get("language")) for item in stored if isinstance(item, dict)}
        for value in values:
            cleaned = value.strip()
            key = (cleaned.casefold(), record.language)
            if cleaned and key not in known:
                stored.append({"text": cleaned, "language": record.language, "source_cv_id": record.id})
                known.add(key)
        setattr(profile, field_name, stored)

    current_experiences = db.query(Experience).filter_by(candidate_id=1).all()
    experience_index = {
        (item.company.casefold(), (item.position or item.position_en or "").casefold(), item.start_date): item
        for item in current_experiences
    }
    experiences_added = 0
    evidence_added = 0
    for candidate in data.experiences:
        experience_data = candidate.model_dump(exclude={"source_excerpt"}, mode="json")
        candidate_position = candidate.position or candidate.position_en or ""
        key = (candidate.company.strip().casefold(), candidate_position.strip().casefold(), candidate.start_date)
        experience = experience_index.get(key)
        if experience is None:
            experience = Experience(candidate_id=1, **experience_data)
            db.add(experience)
            db.flush()
            experience_index[key] = experience
            experiences_added += 1
        else:
            for field_name in ("position", "position_en", "description", "description_en"):
                candidate_value = getattr(candidate, field_name)
                if candidate_value and not getattr(experience, field_name):
                    setattr(experience, field_name, candidate_value)
            # Same job listed in several CVs: keep one record usable by every profile.
            experience.profile_types = sorted(set(experience.profile_types or []) | set(candidate.profile_types))
        if not any(evidence.source_cv_id == record.id for evidence in experience.evidence):
            excerpt = candidate.source_excerpt or candidate.description or candidate.description_en or ""
            db.add(ProfileEvidence(experience_id=experience.id, source_type="cv", source_cv_id=record.id,
                                   excerpt=excerpt[:4000], **evidence_status))
            evidence_added += 1

    known_skills = {item.name.casefold(): item for item in db.query(Skill).filter_by(candidate_id=1).all()}
    skills_added = 0
    for candidate in data.skills:
        name = candidate.name.strip()
        if not name:
            continue
        skill = known_skills.get(name.casefold())
        if skill is None:
            skill = Skill(candidate_id=1, **candidate.model_dump())
            skill.name = name
            db.add(skill)
            db.flush()
            known_skills[name.casefold()] = skill
            skills_added += 1
        else:
            skill.profile_types = sorted(set(skill.profile_types or []) | set(candidate.profile_types))
        if not any(evidence.source_cv_id == record.id for evidence in skill.evidence):
            db.add(ProfileEvidence(skill_id=skill.id, source_type="cv", source_cv_id=record.id,
                                   excerpt=name, **evidence_status))
            evidence_added += 1

    record.extraction_reviewed_at = datetime.now(ZoneInfo(settings.timezone))
    db.commit()
    return {
        "cv_id": record.id,
        "status": "reviewed",
        "profile_fields_updated": updated_fields,
        "experiences_added": experiences_added,
        "skills_added": skills_added,
        "evidence_pending_review": evidence_added,
    }


@router.get("/cvs/{cv_id}/download")
def download_cv(cv_id: int):
    with SessionLocal() as db:
        record = db.get(CVVersion, cv_id)
        if record is None:
            raise HTTPException(status_code=404, detail="CV no encontrado")
        path = Path(record.file_path)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Archivo del CV no encontrado en almacenamiento local")
        return FileResponse(path, filename=record.original_filename,
                            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/applications", response_model=list[ApplicationRead])
def list_applications(limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0)):
    with SessionLocal() as db:
        return db.query(Application).order_by(Application.created_at.desc()).offset(offset).limit(limit).all()


@router.post("/applications", response_model=ApplicationRead, status_code=status.HTTP_201_CREATED)
def add_application(data: ApplicationCreate):
    with SessionLocal() as db:
        item = Application(**data.model_dump(mode="json"))
        if item.status == "submitted":
            check_daily_limit(db)
            item.submitted_at = datetime.now(ZoneInfo(settings.timezone))
        db.add(item)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Esta oferta ya está registrada") from exc
        db.refresh(item)
        return item


@router.patch("/applications/{application_id}", response_model=ApplicationRead)
def update_application(application_id: int, data: ApplicationStatusUpdate):
    with SessionLocal() as db:
        item = db.get(Application, application_id)
        if item is None:
            raise HTTPException(status_code=404, detail="Postulación no encontrada")
        if data.status == "submitted" and item.status != "submitted":
            check_daily_limit(db)
            item.submitted_at = datetime.now(ZoneInfo(settings.timezone))
        if data.status != item.status:
            from ..models import ApplicationEvent
            db.add(ApplicationEvent(application_id=item.id, from_status=item.status, to_status=data.status,
                                    source="user", detail="Cambio manual de estado"))
        item.status = data.status
        if data.notes is not None:
            item.notes = data.notes
        db.commit()
        db.refresh(item)
        return item


def check_daily_limit(db):
    """Same cap and lock as automated submissions: logged + in-flight submissions (RF-008)."""
    from ..services.submissions import SubmissionError, lock_daily_limit
    try:
        lock_daily_limit(db)
    except SubmissionError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@router.post("/offers/discover")
def discover_offers():
    """Run the Get on Board connector now (also runs on a schedule)."""
    return run_getonbrd()


@router.get("/offers", response_model=list[JobOfferRead])
def list_offers(profile_type: str | None = Query(default=None, pattern="^(software_developer|data_analyst|ai_engineer)$"),
                status_filter: str = Query(default="active", alias="status", pattern="^(active|stale|all)$"),
                include_duplicates: bool = False,
                decision: str | None = Query(default=None, pattern="^(apta|revisar|no_cumple)$"),
                limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0)):
    with SessionLocal() as db:
        # Filtro, orden y paginación en SQL, con la evaluación en la misma consulta (fase 10: medición de límites).
        query = db.query(JobOffer).outerjoin(JobEvaluation, JobEvaluation.offer_id == JobOffer.id).options(contains_eager(JobOffer.evaluation))
        if status_filter != "all":
            query = query.filter(JobOffer.status == status_filter)
        if not include_duplicates:
            query = query.filter(JobOffer.duplicate_of_id.is_(None))
        if profile_type:
            query = query.filter(cast(JobOffer.profile_types, Text).like(f'%"{profile_type}"%'))
        if decision:
            query = query.filter(JobEvaluation.decision == decision)
        # Mejor puntaje primero; las ofertas sin evaluar al final.
        query = query.order_by(JobEvaluation.score.desc().nullslast(), JobOffer.published_at.desc().nullslast(), JobOffer.id.desc())
        return query.offset(offset).limit(limit).all()


@router.get("/offers/runs", response_model=list[DiscoveryRunRead])
def list_discovery_runs(limit: int = Query(default=20, ge=1, le=100)):
    with SessionLocal() as db:
        return db.query(DiscoveryRun).order_by(DiscoveryRun.id.desc()).limit(limit).all()


@router.post("/evaluations/run")
def evaluate_offers():
    """Re-evaluate every active offer (e.g. after verifying or rejecting profile evidence)."""
    return run_evaluations()


@router.patch("/evaluations/{offer_id}/review")
def review_evaluation(offer_id: int, data: EvaluationReview):
    """The candidate marks an evaluation as relevant or as a false positive (4.5)."""
    with SessionLocal() as db:
        evaluation = db.query(JobEvaluation).filter_by(offer_id=offer_id).one_or_none()
        if evaluation is None:
            raise HTTPException(status_code=404, detail="Evaluación no encontrada")
        evaluation.user_verdict = data.verdict
        evaluation.user_note = data.note
        evaluation.reviewed_at = datetime.now(ZoneInfo(settings.timezone))
        db.commit()
        return {"offer_id": offer_id, "user_verdict": evaluation.user_verdict}


@router.get("/audit")
def list_audit_events(limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0)):
    """Most recent state-changing requests (append-only log)."""
    with SessionLocal() as db:
        rows = db.query(AuditEvent).order_by(AuditEvent.id.desc()).offset(offset).limit(limit).all()
        return [{"id": r.id, "occurred_at": r.occurred_at, "actor": r.actor, "method": r.method, "path": r.path,
                 "status_code": r.status_code, "duration_ms": r.duration_ms, "target": r.target} for r in rows]
