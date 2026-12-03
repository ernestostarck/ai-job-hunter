from datetime import date, datetime
from sqlalchemy import BigInteger, CheckConstraint, Date, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("job_url", name="uq_application_job_url"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(200))
    job_url: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(40), default="submitted")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class CandidateProfile(Base):
    __tablename__ = "candidate_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    full_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    linkedin_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    github_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    portfolio_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    professional_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    professional_title_en: Mapped[str | None] = mapped_column(String(200), nullable=True)
    professional_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    professional_summary_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    location_country: Mapped[str | None] = mapped_column(String(100), nullable=True)
    preferred_languages: Mapped[list] = mapped_column(JSON, default=list)
    salary_preferences: Mapped[dict] = mapped_column(JSON, default=dict)
    education: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    certifications: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    # {profile_type: {"title", "title_en", "summary", "summary_en"}}; falls back to the global fields.
    profile_variants: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    # [{"name", "description", "language", "profile_types", "source_cv_id"}]
    projects: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    availability: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    experiences: Mapped[list["Experience"]] = relationship(back_populates="candidate", cascade="all, delete-orphan")
    skills: Mapped[list["Skill"]] = relationship(back_populates="candidate", cascade="all, delete-orphan")


class CVVersion(Base):
    __tablename__ = "cv_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidate_profiles.id", ondelete="CASCADE"), index=True)
    profile_type: Mapped[str] = mapped_column(String(40))
    language: Mapped[str] = mapped_column(String(10))
    version: Mapped[str] = mapped_column(String(80))
    original_filename: Mapped[str] = mapped_column(String(255))
    file_path: Mapped[str] = mapped_column(Text)
    checksum: Mapped[str] = mapped_column(String(64), unique=True)
    document_kind: Mapped[str] = mapped_column(String(20), default="source", server_default="source")
    source_cv_id: Mapped[int | None] = mapped_column(ForeignKey("cv_versions.id", ondelete="SET NULL"), nullable=True)
    evidence_ids: Mapped[list] = mapped_column(JSON, default=list)
    extracted_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    extraction_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def extraction_status(self) -> str:
        if self.document_kind != "source":
            return "unavailable"
        if self.extracted_data is None:
            return "not_processed"
        return "reviewed" if self.extraction_reviewed_at else "pending_review"


class Experience(Base):
    __tablename__ = "experiences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidate_profiles.id", ondelete="CASCADE"), index=True)
    company: Mapped[str] = mapped_column(String(200))
    position: Mapped[str | None] = mapped_column(String(200), nullable=True)
    position_en: Mapped[str | None] = mapped_column(String(200), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    description_en: Mapped[str | None] = mapped_column(Text, nullable=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_current: Mapped[bool] = mapped_column(default=False, server_default="false")
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    profile_types: Mapped[list] = mapped_column(JSON, default=list)
    candidate: Mapped[CandidateProfile] = relationship(back_populates="experiences")
    evidence: Mapped[list["ProfileEvidence"]] = relationship(back_populates="experience", cascade="all, delete-orphan")


class Skill(Base):
    __tablename__ = "skills"
    __table_args__ = (UniqueConstraint("candidate_id", "name", name="uq_skill_candidate_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    candidate_id: Mapped[int] = mapped_column(ForeignKey("candidate_profiles.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(40))
    proficiency: Mapped[str | None] = mapped_column(String(40), nullable=True)
    profile_types: Mapped[list] = mapped_column(JSON, default=list)
    candidate: Mapped[CandidateProfile] = relationship(back_populates="skills")
    evidence: Mapped[list["ProfileEvidence"]] = relationship(back_populates="skill", cascade="all, delete-orphan")


class ProfileEvidence(Base):
    __tablename__ = "profile_evidence"
    __table_args__ = (
        CheckConstraint("(skill_id IS NOT NULL) <> (experience_id IS NOT NULL)", name="ck_evidence_one_target"),
        CheckConstraint("status IN ('pending', 'verified', 'rejected')", name="ck_evidence_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    skill_id: Mapped[int | None] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"), nullable=True, index=True)
    experience_id: Mapped[int | None] = mapped_column(ForeignKey("experiences.id", ondelete="CASCADE"), nullable=True, index=True)
    source_type: Mapped[str] = mapped_column(String(30))
    source_cv_id: Mapped[int | None] = mapped_column(ForeignKey("cv_versions.id", ondelete="SET NULL"), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    skill: Mapped[Skill | None] = relationship(back_populates="evidence")
    experience: Mapped[Experience | None] = relationship(back_populates="evidence")


class JobOffer(Base):
    """A job posting read from an authorized source, normalized to a common shape."""
    __tablename__ = "job_offers"
    __table_args__ = (UniqueConstraint("source", "external_id", name="uq_job_offer_source_external"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40), index=True)
    external_id: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(String(300))
    company: Mapped[str | None] = mapped_column(String(200), nullable=True)
    company_country: Mapped[str | None] = mapped_column(String(10), nullable=True)
    countries: Mapped[list] = mapped_column(JSON, default=list)
    remote: Mapped[bool | None] = mapped_column(nullable=True)
    remote_modality: Mapped[str | None] = mapped_column(String(40), nullable=True)
    language: Mapped[str | None] = mapped_column(String(20), nullable=True)
    category: Mapped[str | None] = mapped_column(String(120), nullable=True)
    seniority: Mapped[str | None] = mapped_column(String(60), nullable=True)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    min_salary: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_salary: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    requirements: Mapped[str | None] = mapped_column(Text, nullable=True)
    benefits: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    salary_currency: Mapped[str | None] = mapped_column(String(10), nullable=True)
    city: Mapped[str | None] = mapped_column(String(120), nullable=True)
    employment_type: Mapped[str | None] = mapped_column(String(60), nullable=True)
    profile_types: Mapped[list] = mapped_column(JSON, default=list)
    matched_queries: Mapped[list] = mapped_column(JSON, default=list)
    missing_fields: Mapped[list] = mapped_column(JSON, default=list)
    dedupe_key: Mapped[str] = mapped_column(String(400), index=True)
    duplicate_of_id: Mapped[int | None] = mapped_column(ForeignKey("job_offers.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | stale
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    evaluation: Mapped["JobEvaluation | None"] = relationship(back_populates="offer", uselist=False,
                                                             cascade="all, delete-orphan")


class DiscoveryRun(Base):
    """One execution of a source connector, for provenance and rate-limit accounting."""
    __tablename__ = "discovery_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | ok | partial | failed
    requests_made: Mapped[int] = mapped_column(Integer, default=0)
    offers_seen: Mapped[int] = mapped_column(Integer, default=0)
    offers_new: Mapped[int] = mapped_column(Integer, default=0)
    offers_stale: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class JobEvaluation(Base):
    """Fit of one offer against the candidate profile (one row per offer, refreshed on each run)."""
    __tablename__ = "job_evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey("job_offers.id", ondelete="CASCADE"), unique=True, index=True)
    profile_type: Mapped[str] = mapped_column(String(40))
    score: Mapped[int] = mapped_column(Integer)
    dimension_scores: Mapped[dict] = mapped_column(JSON, default=dict)
    decision: Mapped[str] = mapped_column(String(20))  # apta | revisar | no_cumple
    fit_level: Mapped[str] = mapped_column(String(10))  # alto | medio | bajo
    exclusions: Mapped[list] = mapped_column(JSON, default=list)
    pending: Mapped[list] = mapped_column(JSON, default=list)
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    requirements: Mapped[dict] = mapped_column(JSON, default=dict)
    matched_tags: Mapped[list] = mapped_column(JSON, default=list)
    missing_tags: Mapped[list] = mapped_column(JSON, default=list)
    evaluator_version: Mapped[str] = mapped_column(String(40))
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    user_verdict: Mapped[str | None] = mapped_column(String(20), nullable=True)  # relevant | not_relevant
    user_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    offer: Mapped["JobOffer"] = relationship(back_populates="evaluation")


class ApplicationPackage(Base):
    """A prepared, reviewable application for one offer. Never sent automatically."""
    __tablename__ = "application_packages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey("job_offers.id", ondelete="CASCADE"), unique=True, index=True)
    profile_type: Mapped[str] = mapped_column(String(40))
    language: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | approved | discarded
    cv_path: Mapped[str] = mapped_column(Text)
    cover_letter: Mapped[str] = mapped_column(Text)
    answers: Mapped[list] = mapped_column(JSON, default=list)
    facts_used: Mapped[list] = mapped_column(JSON, default=list)
    keywords_matched: Mapped[list] = mapped_column(JSON, default=list)
    keywords_missing: Mapped[list] = mapped_column(JSON, default=list)
    validation: Mapped[list] = mapped_column(JSON, default=list)
    notes: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    offer: Mapped["JobOffer"] = relationship()


class AuditEvent(Base):
    """Append-only record of every state-changing request (RF-012). No bodies, tokens or personal data."""
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    actor: Mapped[str] = mapped_column(String(40))
    method: Mapped[str] = mapped_column(String(10))
    path: Mapped[str] = mapped_column(String(300))
    status_code: Mapped[int] = mapped_column(Integer)
    duration_ms: Mapped[int] = mapped_column(Integer)
    target: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # G-C: acciones de negocio (method="EVENT"), escritas en la misma transacción que el cambio. Sin claves foráneas:
    # la auditoría sobrevive a la retención de las entidades. Solo identificadores y estados, nunca contenido.
    action: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    email_message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    application_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sync_item_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    from_value: Mapped[str | None] = mapped_column(String(60), nullable=True)
    to_value: Mapped[str | None] = mapped_column(String(60), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)


class CompanySource(Base):
    """A company whose public ATS job board is followed (Greenhouse, Lever or Ashby)."""
    __tablename__ = "company_sources"
    __table_args__ = (UniqueConstraint("ats", "board", name="uq_company_source_board"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company: Mapped[str] = mapped_column(String(200))
    ats: Mapped[str] = mapped_column(String(20))
    board: Mapped[str] = mapped_column(String(100))
    enabled: Mapped[bool] = mapped_column(default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Submission(Base):
    """One authorized attempt to deliver an approved package through a channel (RF-007/RF-008).

    The idempotency key is sent with every attempt, so a retry can never create a second application.
    At most one live submission per offer (partial unique index in migration 0013).
    """
    __tablename__ = "submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    package_id: Mapped[int] = mapped_column(ForeignKey("application_packages.id", ondelete="RESTRICT"), index=True)
    offer_id: Mapped[int] = mapped_column(ForeignKey("job_offers.id", ondelete="RESTRICT"), index=True)
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL"), nullable=True)
    policy_decision_id: Mapped[int | None] = mapped_column(ForeignKey("policy_decisions.id", ondelete="RESTRICT"), nullable=True)
    channel: Mapped[str] = mapped_column(String(20))  # pilot_ats | assisted
    state: Mapped[str] = mapped_column(String(20), default="ready", index=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), unique=True)
    package_digest: Mapped[str] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fields: Mapped[list] = mapped_column(JSON, default=list)
    documents: Mapped[list] = mapped_column(JSON, default=list)
    consents: Mapped[list] = mapped_column(JSON, default=list)
    receipt: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    offer: Mapped["JobOffer"] = relationship()
    package: Mapped["ApplicationPackage"] = relationship()


class SubmissionEvent(Base):
    """Append-only history of every submission state change (UPDATE/DELETE blocked by trigger)."""
    __tablename__ = "submission_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id", ondelete="RESTRICT"), index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    from_state: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_state: Mapped[str] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(20))  # user | system
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)


class EmailIntegration(Base):
    """Connected mailbox (one per installation). The refresh token is stored encrypted (AES-256-GCM)."""
    __tablename__ = "email_integrations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(20), unique=True)  # gmail
    email_address: Mapped[str | None] = mapped_column(String(320), nullable=True)
    refresh_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    scope: Mapped[str | None] = mapped_column(String(300), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="disconnected")  # connected | reauthorize | disconnected
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    watermark: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    messages_seen: Mapped[int] = mapped_column(Integer, default=0)


class EmailMessage(Base):
    """A processed email. Only job-related messages keep content; the rest keep just their id (not reprocessed)."""
    __tablename__ = "email_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    gmail_id: Mapped[str] = mapped_column(String(64), unique=True)
    thread_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    from_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    from_address: Mapped[str | None] = mapped_column(String(320), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(500), nullable=True)
    body_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    body_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    category: Mapped[str] = mapped_column(String(20))
    state: Mapped[str] = mapped_column(String(20), index=True)  # linked | pending | ignored | dismissed
    application_id: Mapped[int | None] = mapped_column(ForeignKey("applications.id", ondelete="SET NULL"), nullable=True, index=True)
    match_score: Mapped[int] = mapped_column(Integer, default=0)
    match_reasons: Mapped[list] = mapped_column(JSON, default=list)
    action: Mapped[str | None] = mapped_column(String(300), nullable=True)
    needs_action: Mapped[bool] = mapped_column(default=False)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmailSyncItem(Base):
    """Cola de sincronización de Gmail: un correo descubierto en la ventana y su avance (pendiente, procesado o fallido).

    Permite recuperar ventanas mayores que el tope por pasada, reanudar tras una interrupción y reintentar fallos sin
    perderlos. Solo guarda el identificador de Gmail, intentos y la clase del último error: nunca asunto, remitente,
    contenido ni adjuntos.
    """
    __tablename__ = "email_sync_items"
    __table_args__ = (UniqueConstraint("integration_id", "gmail_id", name="uq_email_sync_item"),
                      CheckConstraint("state IN ('pending', 'done', 'failed', 'dismissed')", name="ck_email_sync_item_state"),
                      CheckConstraint("attempts >= 0", name="ck_email_sync_item_attempts"))

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    integration_id: Mapped[int] = mapped_column(ForeignKey("email_integrations.id", ondelete="RESTRICT"), index=True)
    gmail_id: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(20), default="pending")  # pending | done | failed | dismissed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(120), nullable=True)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # G-B: no se vuelve a descargar antes de esta hora (espera creciente tras un fallo). NULL = disponible ahora.
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # G-C: descarte explícito (resuelve el elemento sin borrarlo; no se vuelve a descargar ni a encolar).
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)


class EmailSyncRun(Base):
    """G-C: una fila por pasada de sincronización de Gmail (historial; solo metadatos y contadores).

    Contadores de la pasada: listed = identificadores listados en la ventana; queued = nuevos en la cola;
    processed = correos descargados y guardados; ignored/linked/pending = cómo quedaron esos procesados;
    errors = fallos de descarga o procesamiento en la pasada. Estado de la cola al terminar: backlog = pendientes;
    failed = fallidos.
    """
    __tablename__ = "email_sync_runs"
    __table_args__ = (CheckConstraint("status IN ('running', 'ok', 'partial', 'error', 'reauthorize', 'interrupted')",
                                      name="ck_email_sync_run_status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    integration_id: Mapped[int] = mapped_column(ForeignKey("email_integrations.id", ondelete="RESTRICT"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)
    listed: Mapped[int] = mapped_column(Integer, default=0)
    queued: Mapped[int] = mapped_column(Integer, default=0)
    processed: Mapped[int] = mapped_column(Integer, default=0)
    ignored: Mapped[int] = mapped_column(Integer, default=0)
    linked: Mapped[int] = mapped_column(Integer, default=0)
    pending: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    backlog: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    checkpoint_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    checkpoint_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)


class ApplicationEvent(Base):
    """Append-only history of an application's status (email, person or submission)."""
    __tablename__ = "application_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="RESTRICT"), index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    from_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    to_status: Mapped[str] = mapped_column(String(40))
    source: Mapped[str] = mapped_column(String(20))  # email | user | submission
    email_message_id: Mapped[int | None] = mapped_column(ForeignKey("email_messages.id", ondelete="RESTRICT"), nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)


class AutonomyPolicy(Base):
    """Versión de la política de autonomía (fase 7). Solo se agregan versiones: la vigente es la de mayor id."""
    __tablename__ = "autonomy_policies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actor: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    config: Mapped[dict] = mapped_column(JSON)


class AutonomyState(Base):
    """Estado operativo (fila única): parada de emergencia, fallos seguidos y última ejecución."""
    __tablename__ = "autonomy_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paused: Mapped[bool] = mapped_column(default=False)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paused_by: Mapped[str | None] = mapped_column(String(20), nullable=True)
    paused_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class PolicyDecision(Base):
    """Decisión de la política sobre una oferta, con cada regla evaluada (append-only, RF-012)."""
    __tablename__ = "policy_decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    offer_id: Mapped[int] = mapped_column(ForeignKey("job_offers.id", ondelete="RESTRICT"), index=True)
    package_id: Mapped[int | None] = mapped_column(ForeignKey("application_packages.id", ondelete="RESTRICT"), nullable=True)
    policy_version: Mapped[int] = mapped_column(ForeignKey("autonomy_policies.id", ondelete="RESTRICT"))
    mode: Mapped[str] = mapped_column(String(20))
    outcome: Mapped[str] = mapped_column(String(20), index=True)  # allowed | deferred | needs_human | blocked
    reasons: Mapped[list] = mapped_column(JSON, default=list)
    inputs_hash: Mapped[str] = mapped_column(String(64), index=True)


class ReportRun(Base):
    """Cada envío (o intento) del reporte diario. El destinatario se guarda enmascarado."""
    __tablename__ = "report_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    report_date: Mapped[date] = mapped_column(Date, index=True)
    trigger: Mapped[str] = mapped_column(String(20))  # schedule | manual
    status: Mapped[str] = mapped_column(String(20))  # sent | failed | skipped
    recipient: Mapped[str | None] = mapped_column(String(320), nullable=True)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    channel: Mapped[str | None] = mapped_column(String(20), nullable=True)  # smtp | gmail_api
    message_id: Mapped[str | None] = mapped_column(String(300), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BackupRun(Base):
    """Respaldos, verificaciones y simulacros de recuperación. Lo escriben los scripts; la API solo puede leerlo."""
    __tablename__ = "backup_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    kind: Mapped[str] = mapped_column(String(20))  # backup | verify | drill | restore
    status: Mapped[str] = mapped_column(String(20))  # ok | failed
    file_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    alembic_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    copied_to: Mapped[str | None] = mapped_column(String(300), nullable=True)
