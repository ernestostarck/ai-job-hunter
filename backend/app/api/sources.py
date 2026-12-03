"""Followed company job boards (public ATS APIs) and offers entered manually by the candidate."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, HttpUrl, field_validator
from sqlalchemy.exc import IntegrityError

from ..core.security import require_api_token
from ..database import SessionLocal
from ..models import CompanySource
from ..schemas import JobOfferRead
from ..services import discovery
from ..services.evaluation_runner import run_evaluations
from ..services.job_sources import ats

router = APIRouter(prefix="/api", dependencies=[Depends(require_api_token)])


class CompanySourceCreate(BaseModel):
    company: str = Field(min_length=1, max_length=200)
    ats: Literal["greenhouse", "lever", "ashby"]
    board: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class CompanySourceUpdate(BaseModel):
    enabled: bool


class ManualOfferCreate(BaseModel):
    url: HttpUrl
    title: str = Field(min_length=3, max_length=300)
    company: str | None = Field(default=None, max_length=200)
    requirements: str = Field(min_length=80, max_length=30_000, description="Texto completo de la oferta, pegado por la persona")
    remote_modality: Literal["fully_remote", "remote_local", "hybrid", "no_remote"] | None = None
    seniority: Literal["Trainee", "Junior", "Semi Senior", "Senior"] | None = None
    countries: list[str] = Field(default_factory=lambda: ["Chile"], max_length=10)
    employment_type: str | None = Field(default=None, max_length=60)
    source_portal: str | None = Field(default=None, max_length=60)

    @field_validator("url")
    @classmethod
    def https_only(cls, value: HttpUrl):
        if value.scheme != "https":
            raise ValueError("El enlace de la oferta debe usar HTTPS")
        return value


def _read(source: CompanySource) -> dict:
    return {"id": source.id, "company": source.company, "ats": source.ats, "board": source.board,
            "enabled": source.enabled, "last_run_at": source.last_run_at, "last_status": source.last_status,
            "last_count": source.last_count, "last_error": source.last_error}


@router.get("/sources")
def list_sources():
    with SessionLocal() as db:
        return [_read(s) for s in db.query(CompanySource).order_by(CompanySource.company).all()]


@router.post("/sources", status_code=201)
async def add_source(data: CompanySourceCreate):
    """Follow a company board; the board is read once first to confirm it exists."""
    board = data.board.strip().lower()
    try:
        offers = await run_in_threadpool(ats.fetch, data.ats, board, data.company.strip())
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"No se pudo leer el tablero público {data.ats}/{board}. "
                                                    "Revisa el identificador (aparece en la URL de empleos de la empresa).") from exc
    with SessionLocal() as db:
        source = CompanySource(company=data.company.strip(), ats=data.ats, board=board, enabled=True)
        db.add(source)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail="Ese tablero ya está en tus fuentes") from exc
        db.refresh(source)
        return {**_read(source), "accessible_offers": len(offers)}


@router.patch("/sources/{source_id}")
def update_source(source_id: int, data: CompanySourceUpdate):
    with SessionLocal() as db:
        source = db.get(CompanySource, source_id)
        if source is None:
            raise HTTPException(status_code=404, detail="Fuente no encontrada")
        source.enabled = data.enabled
        db.commit()
        return _read(source)


@router.delete("/sources/{source_id}", status_code=204)
def delete_source(source_id: int):
    with SessionLocal() as db:
        source = db.get(CompanySource, source_id)
        if source is None:
            raise HTTPException(status_code=404, detail="Fuente no encontrada")
        db.delete(source)
        db.commit()


@router.post("/offers/manual", response_model=JobOfferRead, status_code=201)
def add_manual_offer(data: ManualOfferCreate):
    """Register an offer from a portal without an authorized API: the text is pasted, never fetched."""
    offer = discovery.add_manual_offer(data.model_dump(mode="json"))
    run_evaluations()
    with SessionLocal() as db:
        from ..models import JobOffer
        # Serialize while the session is open (the evaluation relationship is lazy-loaded).
        return JobOfferRead.model_validate(db.get(JobOffer, offer.id), from_attributes=True)
