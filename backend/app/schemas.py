from datetime import date, datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, HttpUrl, model_validator

ApplicationStatus = Literal["discovered", "evaluated", "prepared", "submitted", "in_review", "technical_test", "interview", "rejected", "offer_received", "withdrawn"]
ProfileType = Literal["software_developer", "data_analyst", "ai_engineer"]
Language = Literal["es", "en"]
EvidenceSource = Literal["cv", "certificate", "portfolio", "manual"]
EvidenceStatus = Literal["pending", "verified", "rejected"]
SkillCategory = Literal["technical", "language", "tool", "domain", "soft_skill"]


class ApplicationCreate(BaseModel):
    company: str = Field(min_length=1, max_length=200)
    role: str = Field(min_length=1, max_length=200)
    job_url: HttpUrl
    status: ApplicationStatus = "submitted"
    notes: str | None = Field(default=None, max_length=4000)


class ApplicationStatusUpdate(BaseModel):
    status: ApplicationStatus
    notes: str | None = Field(default=None, max_length=4000)


class ApplicationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    company: str
    role: str
    job_url: str
    status: ApplicationStatus
    created_at: datetime
    submitted_at: datetime | None
    notes: str | None


class ProfileUpsert(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    linkedin_url: HttpUrl | None = None
    github_url: HttpUrl | None = None
    portfolio_url: HttpUrl | None = None
    professional_title: str | None = Field(default=None, max_length=200)
    professional_title_en: str | None = Field(default=None, max_length=200)
    professional_summary: str | None = None
    professional_summary_en: str | None = None
    location_country: str | None = Field(default=None, max_length=100)
    preferred_languages: list[str] = Field(default_factory=list)
    salary_preferences: dict[str, str | int | float | None] = Field(default_factory=dict)
    education: list[dict[str, str | int]] = Field(default_factory=list)
    certifications: list[dict[str, str | int]] = Field(default_factory=list)
    availability: str | None = Field(default=None, max_length=200)


class ProfileRead(ProfileUpsert):
    id: int
    profile_variants: dict = Field(default_factory=dict)
    projects: list = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class CVRead(BaseModel):
    id: int
    profile_type: ProfileType
    language: Language
    version: str
    original_filename: str
    checksum: str
    document_kind: Literal["source", "generated"] = "source"
    source_cv_id: int | None = None
    extraction_status: Literal["pending_review", "reviewed", "not_processed", "unavailable"] = "unavailable"
    created_at: datetime


class CVUploadRead(CVRead):
    extraction: dict
    auto_applied: dict | None = None


class CVExtractionRead(BaseModel):
    cv_id: int
    profile_type: ProfileType
    language: Language
    status: Literal["pending_review", "reviewed"]
    extraction: dict


class ExtractedProfileApply(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    professional_title: str | None = Field(default=None, max_length=200)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=40)
    linkedin_url: HttpUrl | None = None
    github_url: HttpUrl | None = None
    portfolio_url: HttpUrl | None = None
    professional_summary: str | None = None


class ExperienceCreate(BaseModel):
    company: str = Field(min_length=1, max_length=200)
    position: str | None = Field(default=None, max_length=200)
    position_en: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=8000)
    description_en: str | None = Field(default=None, max_length=8000)
    start_date: date
    end_date: date | None = None
    is_current: bool = False
    location: str | None = Field(default=None, max_length=200)
    profile_types: list[ProfileType] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_dates(self):
        if not self.position and not self.position_en:
            raise ValueError("Indica el cargo en español o inglés")
        if not self.description and not self.description_en:
            raise ValueError("Indica la descripción en español o inglés")
        if self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date no puede ser anterior a start_date")
        if self.is_current and self.end_date:
            raise ValueError("Una experiencia actual no debe tener end_date")
        return self


class ExperienceRead(ExperienceCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int
    candidate_id: int


class SkillCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: SkillCategory
    proficiency: str | None = Field(default=None, max_length=40)
    profile_types: list[ProfileType] = Field(default_factory=list)


class ExtractedExperienceApply(ExperienceCreate):
    source_excerpt: str | None = Field(default=None, max_length=4000)


class CVExtractionApply(BaseModel):
    profile: ExtractedProfileApply = Field(default_factory=ExtractedProfileApply)
    experiences: list[ExtractedExperienceApply] = Field(default_factory=list, max_length=30)
    skills: list[SkillCreate] = Field(default_factory=list, max_length=100)
    education: list[str] = Field(default_factory=list, max_length=50)
    certifications: list[str] = Field(default_factory=list, max_length=50)


class SkillRead(SkillCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int
    candidate_id: int


class EvidenceCreate(BaseModel):
    source_type: EvidenceSource
    source_cv_id: int | None = None
    source_url: HttpUrl | None = None
    excerpt: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def validate_source(self):
        if self.source_url is not None and self.source_url.scheme != "https":
            raise ValueError("source_url debe usar HTTPS")
        if self.source_type == "cv" and not self.source_cv_id:
            raise ValueError("source_cv_id es obligatorio para evidencia de tipo cv")
        if self.source_type in ("certificate", "portfolio") and not self.source_url:
            raise ValueError("source_url es obligatorio para esta evidencia")
        if self.source_type == "manual" and not self.excerpt:
            raise ValueError("Describe la evidencia manual")
        if self.source_type != "cv" and self.source_cv_id:
            raise ValueError("source_cv_id solo se permite con source_type=cv")
        return self


class EvidenceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    skill_id: int | None
    experience_id: int | None
    source_type: EvidenceSource
    source_cv_id: int | None
    source_url: str | None
    excerpt: str | None
    status: EvidenceStatus
    reviewed_at: datetime | None
    reviewed_by: str | None
    created_at: datetime


class EvidenceReview(BaseModel):
    status: Literal["verified", "rejected"]


class CVGenerate(BaseModel):
    profile_type: ProfileType
    language: Language
    version: str = Field(min_length=1, max_length=80)


class JobEvaluationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    profile_type: str
    score: int
    dimension_scores: dict
    decision: str
    fit_level: str
    exclusions: list
    pending: list
    reasons: list
    requirements: dict
    matched_tags: list
    missing_tags: list
    evaluator_version: str
    evaluated_at: datetime
    user_verdict: str | None
    user_note: str | None


class EvaluationReview(BaseModel):
    verdict: Literal["relevant", "not_relevant"] | None = None
    note: str | None = Field(default=None, max_length=2000)


class JobOfferRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    source: str
    external_id: str
    url: str
    title: str
    company: str | None
    company_country: str | None
    countries: list
    remote: bool | None
    remote_modality: str | None
    language: str | None
    category: str | None
    seniority: str | None
    tags: list
    min_salary: int | None
    max_salary: int | None
    description: str | None
    requirements: str | None
    benefits: str | None
    published_at: datetime | None
    expires_at: datetime | None
    salary_currency: str | None
    city: str | None
    employment_type: str | None
    profile_types: list
    matched_queries: list
    missing_fields: list
    duplicate_of_id: int | None
    status: str
    first_seen_at: datetime
    last_seen_at: datetime
    evaluation: JobEvaluationRead | None = None


class DiscoveryRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    source: str
    started_at: datetime
    finished_at: datetime | None
    status: str
    requests_made: int
    offers_seen: int
    offers_new: int
    offers_stale: int
    error: str | None
