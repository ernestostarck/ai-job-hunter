"""Phase 6: deliver an approved package through an authorized channel and keep verifiable proof.

State machine (every change is written to the append-only submission_events table):

    ready ──► submitting ──► confirmed            (receipt verified against the platform)
      │            ├──────► failed                (rejected, or out of attempts)
      │            ├──────► retry_wait ──► submitting   (transient error; same idempotency key)
      │            └──────► uncertain ──► confirmed | retry_wait | failed   (status lookup first, RF-008)
      ├──► confirmed  (assisted channel: the person submitted and recorded the confirmation)
      └──► cancelled

Guarantees:
- only an approved package whose content is unchanged since approval is sent (digest check before every attempt);
- documents are frozen when the submission is created and re-hashed before each attempt and against the receipt;
- one live submission per offer (DB partial unique index) plus duplicate checks across sources and the manual log;
- the same idempotency key on every attempt, and a status lookup before retrying an uncertain attempt;
- the daily limit (RF-008) counts confirmed and in-flight submissions;
- consent fields are never filled automatically: only those the person ticked for this submission;
- nothing is reported as sent without a verified receipt or recorded evidence (RF-007).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from docx import Document
from sqlalchemy import func, or_, text

from ..core.config import settings
from ..database import SessionLocal
from ..models import Application, ApplicationEvent, ApplicationPackage, CandidateProfile, JobOffer, Submission, SubmissionEvent
from . import application_prep as prep
from .discovery import _normalize
from .submission_adapters import PilotAdapter, SubmitOutcome

logger = logging.getLogger(__name__)
LIVE_STATES = ("ready", "submitting", "retry_wait", "uncertain", "confirmed")
IN_FLIGHT_STATES = ("ready", "submitting", "retry_wait", "uncertain")
TRANSITIONS = {
    "ready": {"submitting", "confirmed", "cancelled"},
    "submitting": {"confirmed", "failed", "retry_wait", "uncertain"},
    "retry_wait": {"submitting", "cancelled", "failed"},
    "uncertain": {"confirmed", "retry_wait", "failed"},
    "confirmed": set(), "failed": set(), "cancelled": set(),
}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TEL_RE = re.compile(r"^\+?[0-9 ()-]{7,20}$")
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
EVIDENCE_TYPES = {b"\x89PNG": (".png", "image/png"), b"\xff\xd8\xff": (".jpg", "image/jpeg"), b"%PDF-": (".pdf", "application/pdf")}
LIMIT_LOCK = 718293014  # same advisory lock as the manual log in api/routes.py


class SubmissionError(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def _now() -> datetime:
    return datetime.now(ZoneInfo(settings.timezone))


def storage() -> Path:
    return Path(settings.cv_storage_path) / "submissions"


def pilot_adapter() -> PilotAdapter | None:
    return PilotAdapter(settings.pilot_ats_url, settings.submission_timeout_seconds) if settings.pilot_ats_url else None


def channel_for(offer: JobOffer) -> str:
    return "pilot_ats" if offer.source == PilotAdapter.source and settings.pilot_ats_url else "assisted"


# ---------------------------------------------------------------- package integrity

def package_digest(package: ApplicationPackage) -> str:
    """Fingerprint of exactly what was reviewed: CV bytes, letter, answers, profile and language."""
    digest = hashlib.sha256(Path(package.cv_path).read_bytes())
    content = {"letter": package.cover_letter, "profile": package.profile_type, "language": package.language,
               "answers": [{"q": a.get("question"), "a": a.get("answer"), "f": a.get("field")} for a in package.answers or []]}
    digest.update(json.dumps(content, sort_keys=True, ensure_ascii=False).encode())
    return digest.hexdigest()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _docx_text(path: Path) -> str:
    return _normalize(" ".join(paragraph.text for paragraph in Document(str(path)).paragraphs))


def check_documents(documents: list[dict], profile: CandidateProfile, offer: JobOffer) -> list[str]:
    """6.3: the files are the frozen ones, unaltered, and belong to this candidate and this offer."""
    errors = []
    for doc in documents:
        path = Path(doc["path"])
        if not path.is_file() or storage() not in path.parents:
            errors.append(f"Falta el documento congelado «{doc['kind']}»")
            continue
        if _sha256(path) != doc["sha256"]:
            errors.append(f"El documento «{doc['kind']}» cambió después de prepararse el envío")
            continue
        try:
            content = _docx_text(path)
        except Exception:
            errors.append(f"El documento «{doc['kind']}» no es un DOCX válido")
            continue
        if doc["kind"] == "cv" and _normalize(profile.full_name) not in content:
            errors.append("El CV no contiene tu nombre: no corresponde a tu perfil")
        if doc["kind"] == "letter":
            mentions = [m for m in (_normalize(offer.company), _normalize(offer.title)) if m]
            if mentions and not any(m in content for m in mentions):
                errors.append("La carta no menciona la empresa ni el cargo de esta oferta")
    return errors


def freeze_documents(submission_id: int, package: ApplicationPackage, profile: CandidateProfile) -> list[dict]:
    folder = storage() / str(submission_id)
    folder.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", _normalize(profile.full_name).title()).strip("-") or "Candidato"
    cv, letter = folder / "cv.docx", folder / "carta.docx"
    cv.write_bytes(Path(package.cv_path).read_bytes())
    letter.write_bytes(prep.letter_docx(package.cover_letter).getvalue())
    return [{"kind": kind, "path": str(path), "filename": f"{label}-{slug}.docx", "content_type": DOCX,
             "size": path.stat().st_size, "sha256": _sha256(path)}
            for kind, label, path in (("cv", "CV", cv), ("letter", "Carta", letter))]


# ---------------------------------------------------------------- form mapping

ASSISTED_FORM = [
    {"name": "full_name", "label": "Nombre completo", "type": "text", "required": True, "max_length": 200},
    {"name": "email", "label": "Correo electrónico", "type": "email", "required": True, "max_length": 320},
    {"name": "phone", "label": "Teléfono", "type": "tel", "required": True, "max_length": 40},
    {"name": "linkedin", "label": "LinkedIn", "type": "url", "required": False, "max_length": 500},
    {"name": "github", "label": "GitHub", "type": "url", "required": False, "max_length": 500},
    {"name": "portfolio", "label": "Portafolio", "type": "url", "required": False, "max_length": 500},
    {"name": "resume", "label": "Currículum", "type": "file", "required": True, "accept": [".docx"], "max_bytes": 10_000_000},
    {"name": "cover_letter", "label": "Carta de presentación", "type": "file", "required": False, "accept": [".docx"], "max_bytes": 10_000_000},
]
FILE_FIELDS = {"resume": "cv", "cv": "cv", "curriculum": "cv", "cover_letter": "letter", "letter": "letter"}


def _split_name(full_name: str | None) -> tuple[str, str]:
    parts = (full_name or "").split()
    return (parts[0], " ".join(parts[1:])) if len(parts) > 1 else ((parts[0], "") if parts else ("", ""))


def _profile_values(profile: CandidateProfile) -> dict[str, str | None]:
    first, last = _split_name(profile.full_name)
    return {"first_name": first, "last_name": last, "full_name": profile.full_name, "name": profile.full_name,
            "email": profile.email, "phone": profile.phone, "linkedin": profile.linkedin_url,
            "github": profile.github_url, "portfolio": profile.portfolio_url, "website": profile.portfolio_url,
            "location": profile.location_country, "country": profile.location_country, "cover_letter_text": None}


def _answer_for(field: dict, answers: list[dict]) -> dict | None:
    label = _normalize(field["label"])
    for answer in answers:
        if answer.get("field") == field["name"] or _normalize(answer.get("question")) == label:
            return answer
    return None


def _check_value(field: dict, value: str) -> tuple[str, str | None]:
    """Returns (normalized value, error)."""
    kind = field["type"]
    if len(value) > field.get("max_length", 10_000):
        return value, f"supera {field['max_length']} caracteres"
    if kind == "email" and not EMAIL_RE.match(value):
        return value, "no es un correo válido"
    if kind == "tel" and not TEL_RE.match(value):
        return value, "no es un teléfono válido"
    if kind == "url" and not value.startswith("https://"):
        return value, "debe ser un enlace https"
    if kind == "select":
        match = next((o for o in field["options"] if _normalize(o) == _normalize(value)), None)
        if match is None:
            return value, "debe ser una de: " + ", ".join(field["options"])
        return match, None
    return value, None


def map_form(schema: list[dict], profile: CandidateProfile, package: ApplicationPackage, consents: set[str]) -> dict:
    """Fill a form from the profile and the approved package only. Never invents an answer."""
    profile_values = _profile_values(profile)
    profile_values["cover_letter_text"] = package.cover_letter
    fields, errors, unanswered, consent_fields = [], [], [], []
    for field in schema:
        entry = {"name": field["name"], "label": field["label"], "type": field["type"], "required": field["required"],
                 "value": None, "source": None, "status": "ok"}
        if field["type"] == "checkbox" or field.get("consent"):
            consent_fields.append({"name": field["name"], "label": field["label"], "required": field["required"]})
            entry["source"] = "Tu consentimiento explícito"
            if field["name"] in consents:
                entry["value"] = "true"
            elif field["required"]:
                entry["status"] = "consent"
            fields.append(entry)
            continue
        if field["type"] == "file":
            kind = FILE_FIELDS.get(field["name"])
            entry["value"], entry["source"] = kind, "Paquete aprobado" if kind else None
            if kind is None and field["required"]:
                entry["status"] = "missing"
                errors.append(f"«{field['label']}»: no hay un documento que corresponda a este adjunto")
            elif kind and not any(ext in (".docx",) for ext in field.get("accept", [".docx"])):
                entry["status"] = "invalid"
                errors.append(f"«{field['label']}» no acepta DOCX")
            fields.append(entry)
            continue
        if field["name"] in profile_values:
            value, entry["source"] = (profile_values[field["name"]] or "").strip(), "Perfil"
        else:
            answer = _answer_for(field, package.answers or [])
            value = (answer or {}).get("answer", "").strip() if answer and answer.get("status") == "answered" else ""
            entry["source"] = (answer or {}).get("source") or "Respuesta del paquete"
            if not value and field["required"]:
                unanswered.append(field)
        if not value:
            if field["required"]:
                entry["status"] = "missing"
                errors.append(f"«{field['label']}» es obligatorio y no tiene respuesta aprobada")
            fields.append(entry)
            continue
        value, problem = _check_value(field, value)
        entry["value"] = value
        if problem:
            entry["status"] = "invalid"
            errors.append(f"«{field['label']}» {problem}")
        fields.append(entry)
    missing_consents = [c["label"] for c in consent_fields if c["required"] and c["name"] not in consents]
    return {"fields": fields, "errors": errors, "unanswered": unanswered, "consents": consent_fields,
            "missing_consents": missing_consents}


def align_select_answers(package: ApplicationPackage, schema: list[dict]) -> bool:
    """Preguntas de opción múltiple del formulario: la respuesta del paquete adopta sus opciones y, si no es una de
    ellas, vuelve a quedar pendiente (con lista desplegable en el panel) en vez de bloquear el envío sin salida."""
    changed, answers = False, []
    selects = {_normalize(f["label"]): f for f in schema if f["type"] == "select"}
    by_name = {f["name"]: f for f in selects.values()}
    for answer in package.answers or []:
        field = by_name.get(answer.get("field")) or selects.get(_normalize(answer.get("question")))
        if field is None:
            answers.append(answer)
            continue
        updated = {**answer, "field": field["name"], "options": field["options"]}
        valid = next((o for o in field["options"] if _normalize(o) == _normalize(answer.get("answer"))), None)
        if valid is None and answer.get("answer"):
            updated.update(answer="", status="pending", source="Elige una de las opciones del formulario")
        elif valid is not None:
            updated["answer"] = valid
        changed |= updated != answer
        answers.append(updated)
    if changed:
        package.answers, package.status, package.approved_digest = answers, "draft", None
    return changed


def add_unanswered_questions(package: ApplicationPackage, unanswered: list[dict]) -> bool:
    """Platform questions without an approved answer become pending answers in the package (needs re-approval)."""
    existing = {a.get("field") for a in package.answers} | {_normalize(a.get("question")) for a in package.answers}
    new = [f for f in unanswered if f["name"] not in existing and _normalize(f["label"]) not in existing]
    if not new:
        return False
    package.answers = list(package.answers) + [
        {"question": f["label"], "answer": "", "status": "pending", "source": "Pregunta del formulario", "field": f["name"],
         **({"options": f["options"]} if f.get("options") else {})} for f in new]
    package.status, package.approved_digest = "draft", None
    return True


# ---------------------------------------------------------------- rules before creating a submission

def daily_usage(db) -> int:
    zone = ZoneInfo(settings.timezone)
    today = datetime.now(zone).date()
    start = datetime.combine(today, time.min, tzinfo=zone)
    end = start + timedelta(days=1)
    submitted = db.query(func.count(Application.id)).filter(
        Application.status == "submitted", Application.submitted_at >= start, Application.submitted_at < end).scalar() or 0
    in_flight = db.query(func.count(Submission.id)).filter(
        Submission.state.in_(IN_FLIGHT_STATES), Submission.created_at >= start, Submission.created_at < end).scalar() or 0
    return submitted + in_flight


def lock_daily_limit(db) -> None:
    """Serialize: concurrent requests cannot both pass the cap."""
    db.execute(text(f"SELECT pg_advisory_xact_lock({LIMIT_LOCK})"))
    if daily_usage(db) >= settings.daily_application_limit:
        raise SubmissionError(f"Se alcanzó el máximo de {settings.daily_application_limit} postulaciones diarias "
                              "(incluye las que están en curso)", 429)


def duplicate_reason(db, offer: JobOffer) -> str | None:
    group = {offer.id, offer.duplicate_of_id} - {None}
    same = db.query(JobOffer.id).filter(or_(JobOffer.id.in_(group), JobOffer.duplicate_of_id.in_(group),
                                            JobOffer.dedupe_key == offer.dedupe_key))
    live = db.query(Submission).filter(Submission.offer_id.in_(same), Submission.state.in_(LIVE_STATES)).first()
    if live:
        return f"Ya existe el envío #{live.id} ({live.state}) para esta oferta o su duplicado"
    logged = db.query(Application).filter(Application.job_url == offer.url).first()
    if logged is None and offer.company:
        logged = next((a for a in db.query(Application).filter(Application.company.ilike(offer.company)).all()
                       if _normalize(a.role) == _normalize(offer.title)), None)
    if logged:
        return f"Ya registraste una postulación a «{logged.role}» en {logged.company}"
    return None


def preflight(db, package: ApplicationPackage, acknowledge_exclusions: bool) -> list[str]:
    offer = package.offer
    errors = []
    if package.status != "approved" or not package.approved_digest:
        errors.append("La postulación debe estar aprobada en la Bandeja")
    elif package_digest(package) != package.approved_digest:
        errors.append("La postulación cambió después de aprobarse: revísala y apruébala de nuevo")
    if any(i.get("level") == "error" for i in package.validation or []):
        errors.append("La validación factual tiene errores")
    if any(a.get("status") != "answered" for a in package.answers or []):
        errors.append("Hay preguntas pendientes")
    if offer.status != "active" or (offer.expires_at and offer.expires_at < datetime.now(offer.expires_at.tzinfo)):
        errors.append("La oferta ya no está vigente")
    if offer.evaluation and offer.evaluation.decision == "no_cumple" and not acknowledge_exclusions:
        errors.append("La oferta tiene requisitos excluyentes: confirma que igualmente quieres postular")
    reason = duplicate_reason(db, offer)
    if reason:
        errors.append(reason)
    return errors


# ---------------------------------------------------------------- state machine

def transition(db, submission: Submission, to_state: str, actor: str, detail: str | None = None) -> None:
    if to_state not in TRANSITIONS[submission.state]:
        raise SubmissionError(f"Transición no permitida: {submission.state} → {to_state}")
    db.add(SubmissionEvent(submission_id=submission.id, from_state=submission.state, to_state=to_state, actor=actor,
                           detail=(detail or "")[:2000] or None))
    submission.state, submission.updated_at = to_state, _now()


def form_schema(package: ApplicationPackage) -> list[dict]:
    """Formulario que se llenará: el del ATS piloto o, en el canal asistido, datos de contacto + respuestas del paquete."""
    if channel_for(package.offer) == "pilot_ats":
        try:
            return pilot_adapter().form(package.offer.external_id)
        except Exception as exc:
            raise SubmissionError(f"No se pudo leer el formulario del ATS piloto ({type(exc).__name__})", 502) from exc
    schema = list(ASSISTED_FORM)
    for answer in package.answers or []:
        schema.append({"name": answer.get("field") or f"q_{len(schema)}", "label": answer["question"],
                       "type": "textarea", "required": True, "max_length": 4000})
    return schema


def authorize(db, package: ApplicationPackage, profile: CandidateProfile, consents: set[str], acknowledge_exclusions: bool,
              actor: str = "user", decision_id: int | None = None) -> Submission:
    """Punto único para crear un envío (manual o por política): mismas reglas, consentimientos, límite y registro.

    Se ejecuta dentro de la transacción de quien llama; el paquete ya debe estar revalidado."""
    if paused(db):
        raise SubmissionError("Los envíos están detenidos (parada de emergencia). Reanúdalos en Autonomía.", 423)
    mapped = map_form(form_schema(package), profile, package, consents)
    unknown = consents - {c["name"] for c in mapped["consents"]}
    blocking = preflight(db, package, acknowledge_exclusions) + mapped["errors"]
    if unknown:
        blocking.append("Consentimientos que el formulario no pide: " + ", ".join(sorted(unknown)))
    if mapped["missing_consents"]:
        blocking.append("Falta tu consentimiento explícito: " + "; ".join(mapped["missing_consents"]))
    if blocking:
        raise SubmissionError("No se puede enviar: " + " · ".join(blocking))
    lock_daily_limit(db)
    given = [{"name": c["name"], "label": c["label"], "given_at": _now().isoformat(),
              "by": "tú" if actor == "user" else "consentimiento permanente de la política"}
             for c in mapped["consents"] if c["name"] in consents]
    submission = create(db, package, profile, mapped["fields"], given, actor)
    submission.policy_decision_id = decision_id
    if acknowledge_exclusions and package.offer.evaluation and package.offer.evaluation.decision == "no_cumple":
        db.add(SubmissionEvent(submission_id=submission.id, from_state="ready", to_state="ready", actor=actor,
                               detail="Confirmó postular pese a requisitos excluyentes"))
    return submission


def paused(db) -> bool:
    """Parada de emergencia (fase 7): mientras esté activa no sale ningún envío, manual ni automático."""
    from ..models import AutonomyState
    state = db.get(AutonomyState, 1)
    return bool(state and state.paused)


def create(db, package: ApplicationPackage, profile: CandidateProfile, fields: list[dict], consents: list[dict],
           actor: str = "user") -> Submission:
    """Called inside the caller's transaction, after preflight and lock_daily_limit."""
    submission = Submission(package_id=package.id, offer_id=package.offer_id, channel=channel_for(package.offer),
                            state="ready", idempotency_key=uuid.uuid4().hex + uuid.uuid4().hex[:16],
                            package_digest=package.approved_digest, fields=fields, consents=consents, documents=[])
    db.add(submission)
    db.flush()  # the partial unique index rejects a second live submission for the offer here
    submission.documents = freeze_documents(submission.id, package, profile)
    db.add(SubmissionEvent(submission_id=submission.id, from_state=None, to_state="ready", actor=actor,
                           detail=f"Canal {submission.channel}; consentimientos: {len(consents)}"))
    return submission


def _record_application(db, submission: Submission, note: str) -> None:
    offer = submission.offer
    record = db.query(Application).filter(Application.job_url == offer.url).one_or_none()
    if record is None:
        record = Application(company=(offer.company or "Empresa no indicada")[:200], role=offer.title[:200],
                             job_url=offer.url, status="submitted", submitted_at=_now(), notes=note[:4000])
        db.add(record)
        db.flush()
        db.add(ApplicationEvent(application_id=record.id, from_status=None, to_status="submitted", source="submission",
                                detail=note[:2000]))
    submission.application_id = record.id


def _verify_receipt(adapter: PilotAdapter, submission: Submission, receipt: dict | None) -> str | None:
    """Independent check: fetch the receipt back and compare key, job and attachment hashes. None = verified."""
    if not receipt or not receipt.get("receipt_id"):
        return "La plataforma no devolvió un comprobante"
    remote = adapter.receipt(str(receipt["receipt_id"]))
    if remote is None:
        return "El comprobante no existe en la plataforma"
    if remote.get("idempotency_key") != submission.idempotency_key or remote.get("job_id") != submission.offer.external_id:
        return "El comprobante corresponde a otra postulación"
    hashes = {doc["kind"]: doc["sha256"] for doc in submission.documents}
    sent = {f["name"]: hashes[f["value"]] for f in submission.fields if f["type"] == "file" and f["value"] in hashes}
    received = {a.get("field"): a.get("sha256") for a in remote.get("attachments") or []}
    if any(received.get(name) != digest for name, digest in sent.items()):
        return "Los adjuntos recibidos no coinciden con los documentos enviados"
    return None


def _confirm_pilot(db, adapter: PilotAdapter, submission: Submission, receipt: dict | None, how: str) -> None:
    problem = _verify_receipt(adapter, submission, receipt)
    if problem:
        submission.last_error = problem
        transition(db, submission, "failed", "system", problem + ". Revisa la postulación directamente en la plataforma.")
        return
    submission.receipt = {**receipt, "verified_at": _now().isoformat(), "verification": "receipt+attachments"}
    submission.confirmed_at, submission.next_attempt_at, submission.last_error = _now(), None, None
    transition(db, submission, "confirmed", "system", f"{how}: comprobante {receipt['receipt_id']} verificado")
    _record_application(db, submission, f"Sandbox: enviada al ATS piloto. Comprobante {receipt['receipt_id']}.")


def _schedule_retry(db, submission: Submission, reason: str, retry_after: int | None) -> None:
    if submission.attempts >= settings.submission_max_attempts:
        transition(db, submission, "failed", "system", f"{reason}. Sin reintentos disponibles ({submission.attempts}).")
        return
    delay = max(retry_after or 0, 30 * 2 ** (submission.attempts - 1))
    submission.next_attempt_at = _now() + timedelta(seconds=min(delay, 3600))
    transition(db, submission, "retry_wait", "system", f"{reason}. Reintento automático en {delay} s con la misma clave.")


def _payload(submission: Submission) -> tuple[dict[str, str], list[tuple[str, str, str, bytes]]]:
    docs = {doc["kind"]: doc for doc in submission.documents}
    values, files = {}, []
    for field in submission.fields:
        if field["type"] == "file":
            if field["value"] in docs:
                doc = docs[field["value"]]
                files.append((field["name"], doc["filename"], doc["content_type"], Path(doc["path"]).read_bytes()))
        elif field["value"]:
            values[field["name"]] = field["value"]
    return values, files


def execute(submission_id: int, actor: str = "user") -> None:
    """One delivery attempt through the pilot adapter. Network I/O happens outside any DB transaction."""
    adapter = pilot_adapter()
    if adapter is None:
        raise SubmissionError("El ATS piloto no está configurado (PILOT_ATS_URL)", 503)
    with SessionLocal() as db:
        submission = db.query(Submission).filter_by(id=submission_id).with_for_update(skip_locked=True).one_or_none()
        if submission is None:
            raise SubmissionError("El envío no existe o ya se está procesando")
        if submission.channel != "pilot_ats" or submission.state not in ("ready", "retry_wait"):
            raise SubmissionError(f"No se puede enviar en estado {submission.state}")
        if paused(db):
            raise SubmissionError("Los envíos están detenidos (parada de emergencia)", 423)
        package, profile = submission.package, db.get(CandidateProfile, 1)
        problems = check_documents(submission.documents, profile, submission.offer)
        if package.approved_digest != submission.package_digest:
            problems.append("La postulación aprobada cambió después de crear el envío")
        if problems:
            submission.last_error = "; ".join(problems)
            transition(db, submission, "failed", "system", "Verificación previa fallida: " + submission.last_error)
            db.commit()
            return
        submission.attempts += 1
        submission.submitted_at = submission.submitted_at or _now()
        transition(db, submission, "submitting", actor, f"Intento {submission.attempts}")
        db.commit()  # the attempt is on record before any byte leaves
        values, files = _payload(submission)
        job_id, key = submission.offer.external_id, submission.idempotency_key

    outcome: SubmitOutcome = adapter.submit(job_id, values, files, key)

    with SessionLocal() as db:
        submission = db.get(Submission, submission_id)
        error = "; ".join(outcome.errors) or None
        try:
            if outcome.kind == "accepted":
                _confirm_pilot(db, adapter, submission, outcome.receipt, f"Intento {submission.attempts}")
            elif outcome.kind == "rejected":
                submission.last_error = error
                transition(db, submission, "failed", "system", f"Rechazada por la plataforma: {error}")
            elif outcome.kind == "retryable":
                submission.last_error = error
                _schedule_retry(db, submission, f"Error transitorio: {error}", outcome.retry_after)
            else:
                submission.last_error = error
                submission.next_attempt_at = _now() + timedelta(seconds=30)
                transition(db, submission, "uncertain", "system",
                           f"{error}. Se consultará el estado antes de cualquier reintento.")
        except Exception as exc:  # verification itself failed (network): never assume success
            logger.warning("Receipt verification failed for submission %s (%s)", submission_id, type(exc).__name__)
            db.rollback()
            submission = db.get(Submission, submission_id)
            submission.last_error, submission.next_attempt_at = f"Verificación pendiente: {type(exc).__name__}", _now() + timedelta(seconds=60)
            transition(db, submission, "uncertain", "system", "Aceptada pero sin verificar el comprobante; se consultará de nuevo.")
        db.commit()


def reconcile(submission_id: int, actor: str = "system") -> None:
    """Resolve an uncertain attempt by asking the platform for the idempotency key (RF-008)."""
    adapter = pilot_adapter()
    if adapter is None:
        raise SubmissionError("El ATS piloto no está configurado (PILOT_ATS_URL)", 503)
    with SessionLocal() as db:
        submission = db.query(Submission).filter_by(id=submission_id).with_for_update(skip_locked=True).one_or_none()
        if submission is None or submission.state != "uncertain":
            raise SubmissionError("Solo se concilian envíos con resultado incierto")
        try:
            found = adapter.lookup(submission.idempotency_key)
            if found:
                _confirm_pilot(db, adapter, submission, found, "Conciliación")
            else:
                _schedule_retry(db, submission, "La plataforma no tiene la postulación", None)
        except Exception as exc:
            submission.last_error = f"Consulta de estado fallida: {type(exc).__name__}"
            submission.next_attempt_at = _now() + timedelta(seconds=60)
            submission.updated_at = _now()
        db.commit()


def process_due() -> dict:
    """Scheduler: recover interrupted attempts, reconcile uncertain ones, run due retries."""
    done = {"recovered": 0, "reconciled": 0, "retried": 0}
    stale_before = _now() - timedelta(seconds=settings.submission_timeout_seconds * 3 + 30)
    with SessionLocal() as db:
        for submission in db.query(Submission).filter(Submission.state == "submitting", Submission.updated_at < stale_before)\
                .with_for_update(skip_locked=True):
            submission.next_attempt_at = _now()
            transition(db, submission, "uncertain", "system", "Intento interrumpido (reinicio o caída): se consultará el estado")
            done["recovered"] += 1
        db.commit()
        due = [(s.id, s.state) for s in db.query(Submission).filter(
            Submission.channel == "pilot_ats", Submission.state.in_(("uncertain", "retry_wait")),
            Submission.next_attempt_at <= _now())]
    for submission_id, state in due:
        try:
            if state == "uncertain":
                reconcile(submission_id)
                done["reconciled"] += 1
            else:
                execute(submission_id, actor="system")
                done["retried"] += 1
        except SubmissionError:
            continue
        except Exception as exc:
            logger.warning("Submission %s processing failed (%s)", submission_id, type(exc).__name__)
    return done


# ---------------------------------------------------------------- assisted channel

def record_evidence(db, submission: Submission, confirmation_text: str, confirmation_code: str,
                    file: tuple[str, bytes] | None, actor: str = "user") -> None:
    """The person submitted on the employer's own form: store the confirmation they received
    (actor "system": the company's confirmation email found in Gmail)."""
    if submission.channel != "assisted" or submission.state != "ready":
        raise SubmissionError("Solo se registra el comprobante de un envío asistido en curso")
    confirmation_text, confirmation_code = confirmation_text.strip(), confirmation_code.strip()
    if len(confirmation_text) < 20 and not file:
        raise SubmissionError("Adjunta la captura o PDF de la confirmación, o pega el texto del correo o página de confirmación", 422)
    evidence = {"text": confirmation_text or None, "code": confirmation_code or None, "recorded_at": _now().isoformat(),
                "warnings": [], "source": "gmail" if actor == "system" else "person"}
    if file:
        filename, content = file
        kind = next((v for magic, v in EVIDENCE_TYPES.items() if content.startswith(magic)), None)
        if kind is None:
            raise SubmissionError("El comprobante debe ser PNG, JPG o PDF", 422)
        path = storage() / str(submission.id) / f"comprobante{kind[0]}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        evidence["file"] = {"path": str(path), "filename": Path(filename).name[:200], "content_type": kind[1],
                            "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    offer = submission.offer
    mentions = [m for m in (_normalize(offer.company), _normalize(offer.title)) if m]
    if confirmation_text and mentions and not any(m in _normalize(confirmation_text) for m in mentions):
        evidence["warnings"].append("El texto de confirmación no menciona la empresa ni el cargo")
    submission.evidence = evidence
    submission.submitted_at = submission.confirmed_at = _now()
    transition(db, submission, "confirmed", actor, ("Confirmación detectada en Gmail" if actor == "system" else "Envío asistido con comprobante") +
               (f" (código {confirmation_code[:60]})" if confirmation_code else ""))
    _record_application(db, submission, "Envío asistido en el formulario del empleador; comprobante guardado." +
                        (f" Código {confirmation_code[:60]}." if confirmation_code else ""))
