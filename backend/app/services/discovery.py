"""Job discovery: read the source feed, keep relevant offers, deduplicate and keep provenance."""
from __future__ import annotations

import hashlib
import logging
import re
import threading
import unicodedata
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, text, update

from ..database import SessionLocal, engine
from ..models import CompanySource, DiscoveryRun, JobOffer
from .job_sources import ats, getonbrd

logger = logging.getLogger(__name__)

# Only Trainee..Senior offers are kept (Expert is excluded).
ALLOWED_SENIORITIES = {"Trainee", "Junior", "Semi Senior", "Senior"}
# An offer belongs to a profile when its category matches or its title contains a keyword.
PROFILE_RULES = {
    "software_developer": {
        "categories": {"programming", "mobile developer"},
        "keywords": ["full stack", "fullstack", "full-stack", "desarrollador", "developer", "programador", "frontend",
                     "front-end", "front end", "backend", "back-end", "back end", "software engineer",
                     "ingeniero de software", "angular", "react", "node", "typescript", "javascript", "python"],
    },
    "data_analyst": {
        "categories": {"data science analytics"},
        "keywords": ["analista de datos", "data analyst", "analista bi", "bi analyst", "business intelligence",
                     "power bi", "analytics", "analista de informacion", "reporting", "data engineer", "ingeniero de datos"],
    },
    "ai_engineer": {
        "categories": {"machine learning ai"},
        "keywords": ["machine learning", "inteligencia artificial", "ai engineer", "ml engineer", "data scientist",
                     "cientifico de datos", "deep learning", "llm", "genai", "ia generativa", "computer vision", "mlops"],
    },
}
# Categories never relevant to the three profiles ("Sales Developer" is not a developer job).
EXCLUDED_CATEGORIES = {"sales", "digital marketing", "advertising media", "hr", "people hr"}
MAX_SEARCH_LOOKUPS = 30
# Commercial roles that contain "developer" (ATS boards have no category to exclude them).
NON_TECH_TITLE_RE = re.compile(r"business develop|sales develop|desarrollo de negocio|desarrollador de negocio|"
                               r"\b(bdr|sdr)\b|account (executive|manager)|ejecutivo comercial", re.I)
REQUIRED_FIELDS = ("company", "requirements", "countries", "published_at", "expires_at", "remote_modality", "tags")
# Company ATS boards and manual offers never publish a closing date.
REQUIRED_FIELDS_NO_EXPIRY = tuple(field for field in REQUIRED_FIELDS if field != "expires_at")
ATS_ALLOWED_SENIORITIES = ALLOWED_SENIORITIES | {None}  # unknown seniority: let the evaluator read the text
_vocabulary: dict[str, str] = {}
_lock = threading.Lock()  # hilos del mismo proceso (planificador y endpoint manual)
# OPS.10: bloqueo consultivo de SESIÓN de PostgreSQL reservado para la búsqueda de ofertas. Excluye a otros procesos
# contra la misma base y PostgreSQL lo libera solo si el proceso muere. Distinto de LIMIT_LOCK (718293014, envíos).
DISCOVERY_LOCK_KEY = 718293020
# Salvaguarda adicional de la recuperación: más que el peor caso de una búsqueda (~37 min con los límites de red).
RECOVERY_MIN_AGE = timedelta(hours=2)
RECOVERED_ERROR = ("Ejecución interrumpida: quedó en running sin cierre normal (el proceso se detuvo o perdió la conexión). "
                   "Cierre automático durante la recuperación de una búsqueda posterior; su finalización real no pudo determinarse.")


def _normalize(value: str | None) -> str:
    decomposed = unicodedata.normalize("NFKD", (value or "").casefold())
    ascii_text = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", ascii_text).strip()


def dedupe_key(offer: dict) -> str:
    """Same company + same title across sources = same posting."""
    return f"{_normalize(offer.get('company'))}|{_normalize(offer.get('title'))}"[:400]


def classify(offer: dict) -> tuple[list[str], list[str]]:
    """Return (profile types, matched rules) for an offer."""
    title = f" {_normalize(offer.get('title'))} "
    category = _normalize(offer.get("category"))
    profiles, matched = [], []
    if category in EXCLUDED_CATEGORIES or NON_TECH_TITLE_RE.search(offer.get("title") or ""):
        return profiles, matched
    for profile_type, rules in PROFILE_RULES.items():
        hits = [keyword for keyword in rules["keywords"] if f" {_normalize(keyword)} " in title]
        if category in rules["categories"]:
            hits.insert(0, f"categoría: {offer.get('category')}")
        if hits:
            profiles.append(profile_type)
            matched.extend(hits)
    return profiles, sorted(set(matched))


def run_discovery() -> dict:
    """Get on Board feed + every followed company board, then re-evaluate. Scheduler and API entry point.

    Orden (OPS.10): bloqueo del proceso → bloqueo consultivo de PostgreSQL (si otro proceso lo tiene: «skipped») →
    recuperación de ejecuciones interrumpidas → búsqueda → liberación del bloqueo consultivo → del bloqueo del proceso."""
    if not _lock.acquire(blocking=False):
        return {"status": "skipped", "reason": "Ya hay una búsqueda en curso"}
    try:
        try:
            lock_conn = _acquire_advisory_lock()
        except Exception as exc:
            logger.warning("Discovery: no se pudo solicitar el bloqueo de búsqueda (%s); no se inicia", type(exc).__name__)
            return {"status": "failed", "reason": "No se pudo obtener el bloqueo de búsqueda: la búsqueda no se inició",
                    "error": type(exc).__name__}
        if lock_conn is None:
            logger.info("Discovery: otro proceso tiene el bloqueo de búsqueda; no se inicia")
            return {"status": "skipped", "reason": "Otro proceso está ejecutando una búsqueda"}
        try:
            try:
                recovered = _recover_interrupted_runs()
            except Exception as exc:
                logger.warning("Discovery: falló la recuperación de ejecuciones interrumpidas (%s); no se inicia",
                               type(exc).__name__)
                return {"status": "failed", "reason": "No se pudieron cerrar las ejecuciones interrumpidas: la búsqueda no se inició",
                        "error": type(exc).__name__}
            result = _discover()
            result["recovered_runs"] = recovered
            return result
        finally:
            _release_advisory_lock(lock_conn)
    finally:
        _lock.release()


def _discover() -> dict:
    from ..core.config import settings
    enabled = set(settings.discovery_sources)  # habilitación gradual de fuentes (fase 10)
    result = _run_getonbrd() if "getonbrd" in enabled else {"status": "disabled"}
    result["companies"] = []
    if "companies" in enabled:
        try:
            result["companies"] = _run_companies()
        except Exception as exc:  # no se pudo leer la lista de empresas: no impide el piloto ni la reevaluación
            logger.warning("Company boards could not be listed (%s)", type(exc).__name__)
            result["companies_error"] = type(exc).__name__
    result["pilot"] = _run_pilot() if "pilot" in enabled else {"status": "disabled"}
    if (result.get("status") in ("ok", "partial") or any(c["status"] == "ok" for c in result["companies"])
            or result["pilot"].get("status") == "ok"):
        from .evaluation_runner import run_evaluations
        result["evaluation"] = run_evaluations()
    return result


run_getonbrd = run_discovery  # backwards-compatible name


# ---------------------------------------------------------------- OPS.10: exclusión, recuperación y cierre

def _acquire_advisory_lock():
    """Conexión DEDICADA (fuera de las sesiones de trabajo) con el bloqueo consultivo de sesión adquirido.

    Devuelve None si otro proceso lo tiene. Lanza si la base no responde (nunca se asume que se obtuvo).
    AUTOCOMMIT: la conexión no deja una transacción abierta durante toda la búsqueda."""
    conn = engine.connect()
    try:
        conn.execution_options(isolation_level="AUTOCOMMIT")
        acquired = bool(conn.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": DISCOVERY_LOCK_KEY}).scalar())
    except Exception:
        conn.close()
        raise
    if not acquired:
        conn.close()
        return None
    return conn


def _release_advisory_lock(conn) -> None:
    """Libera el bloqueo y solo entonces devuelve la conexión al pool. Si no se puede confirmar la liberación, la conexión
    se invalida (se cierra en el servidor, que libera el bloqueo) en lugar de volver al pool con el bloqueo puesto."""
    released = False
    try:
        released = bool(conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": DISCOVERY_LOCK_KEY}).scalar())
        if not released:
            logger.error("Discovery: el bloqueo de búsqueda ya no estaba activo al terminar (sesión perdida o reiniciada): "
                         "la exclusión entre procesos pudo no estar garantizada durante esta búsqueda")
    except Exception as exc:
        logger.error("Discovery: no se pudo liberar el bloqueo de búsqueda (%s); PostgreSQL lo libera al cerrar la sesión. "
                     "La exclusión entre procesos pudo no estar garantizada", type(exc).__name__)
    finally:
        try:
            if not released:
                conn.invalidate()
            conn.close()
        except Exception as exc:
            logger.warning("Discovery: no se pudo cerrar la conexión del bloqueo (%s)", type(exc).__name__)


def _recover_interrupted_runs() -> int:
    """Solo con el bloqueo consultivo adquirido: ningún proceso vivo está buscando, así que una fila «running» es de un
    proceso que murió. La antigüedad mínima es una salvaguarda (sesión del bloqueo perdida), no un sustituto.
    finished_at queda NULL: el fin real se desconoce. Idempotente; nunca toca filas terminales ni otros campos."""
    with SessionLocal() as db:
        ids = db.execute(
            update(DiscoveryRun)
            .where(DiscoveryRun.status == "running", DiscoveryRun.started_at < func.now() - RECOVERY_MIN_AGE)
            .values(status="failed", error=RECOVERED_ERROR, finished_at=None)
            .returning(DiscoveryRun.id)
            .execution_options(synchronize_session=False)).scalars().all()
        db.commit()
    if ids:
        logger.warning("Discovery: %s ejecución(es) interrumpida(s) cerrada(s) por recuperación: %s", len(ids), sorted(ids))
    return len(ids)


def _close_run(run_id: int, error: str) -> bool | None:
    """Cierra como «failed» una ejecución que falló, en una sesión NUEVA. Solo si sigue «running»: nunca pisa un estado
    terminal (p. ej. un commit con resultado ambiguo que sí llegó a guardarse). None si el propio cierre falla."""
    try:
        with SessionLocal() as db:
            closed = db.execute(
                update(DiscoveryRun)
                .where(DiscoveryRun.id == run_id, DiscoveryRun.status == "running")
                .values(status="failed", error=error[:4000], finished_at=datetime.now(timezone.utc))
                .execution_options(synchronize_session=False)).rowcount
            db.commit()
    except Exception as exc:
        logger.error("Discovery: no se pudo cerrar la ejecución %s (%s); la cerrará la recuperación de una búsqueda posterior",
                     run_id, type(exc).__name__)
        return None
    if not closed:
        logger.info("Discovery: la ejecución %s ya tenía un estado terminal; no se modifica", run_id)
    return bool(closed)


def _fail_run(db, run_id: int, stage: str, exc: Exception) -> None:
    """Excepción no controlada tras crear la fila: rollback de la sesión que falló (si sigue abierta; al salir de su
    «with» ya se cerró con rollback) y cierre en una sesión independiente. Solo se guarda el tipo de excepción."""
    logger.warning("Discovery: excepción no controlada en %s (%s)", stage, type(exc).__name__)
    if db is not None:
        try:
            db.rollback()
        except Exception as rollback_exc:
            logger.warning("Discovery: rollback fallido tras el error en %s (%s)", stage, type(rollback_exc).__name__)
    _close_run(run_id, f"Excepción no controlada en {stage}: {type(exc).__name__}")


def _run_getonbrd() -> dict:
    """OPS.10: ninguna excepción posterior a crear la fila la deja «running»."""
    ctx: dict = {}
    try:
        return _collect_getonbrd(ctx)
    except Exception as exc:
        if "run_id" not in ctx:
            raise  # la fila no llegó a crearse: no hay nada que cerrar
        _fail_run(None, ctx["run_id"], "Get on Board", exc)
        return {"run_id": ctx["run_id"], "status": "failed", "errors": [type(exc).__name__]}


def _collect_getonbrd(ctx: dict) -> dict:
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:  # si sale por una excepción, la sesión se cierra con rollback
        run = DiscoveryRun(source=getonbrd.SOURCE, requests_made=1)
        db.add(run)
        db.commit()
        ctx["run_id"] = run.id
        try:
            feed = getonbrd.fetch_feed()
        except Exception as exc:
            logger.warning("Get on Board feed failed (%s)", type(exc).__name__)
            run.status, run.error, run.finished_at = "failed", type(exc).__name__, datetime.now(timezone.utc)
            db.commit()
            return {"run_id": run.id, "status": "failed", "errors": [type(exc).__name__]}

        details, vocabulary, detail_requests, errors = getonbrd.fetch_details()
        _vocabulary.update(vocabulary)
        run.requests_made += detail_requests
        kept_ids: set[int] = set()
        skipped = {"seniority": 0, "profile": 0, "expired": 0}
        enrichment = {"api": 0, "text_tags": 0, "no_modality": 0, "search_lookups": 0}
        for data in feed:
            if not data["external_id"] or not data["title"]:
                continue
            if data["seniority"] not in ALLOWED_SENIORITIES:
                skipped["seniority"] += 1
                continue
            if data["expires_at"] and data["expires_at"] < now:
                skipped["expired"] += 1
                continue
            profiles, matched = classify(data)
            if not profiles:
                skipped["profile"] += 1
                continue
            detail = details.get(data["external_id"])
            if detail is None and enrichment["search_lookups"] < MAX_SEARCH_LOOKUPS:
                enrichment["search_lookups"] += 1
                run.requests_made += 1
                try:
                    detail = getonbrd.search_detail(data["external_id"], data["title"], vocabulary)
                except Exception as exc:
                    errors.append(f"search {data['external_id'][:60]}: {type(exc).__name__}")
            _enrich(data, detail, vocabulary, enrichment)
            offer, created = _upsert(db, data, now)
            offer.profile_types, offer.matched_queries = profiles, matched
            kept_ids.add(offer.id)
            run.offers_new += int(created)
        db.flush()
        run.offers_seen = len(kept_ids)
        previous = (db.query(DiscoveryRun).filter(DiscoveryRun.source == getonbrd.SOURCE, DiscoveryRun.status == "ok",
                                                  DiscoveryRun.id != run.id).order_by(DiscoveryRun.id.desc()).first())
        if previous and previous.offers_seen >= 20 and run.offers_seen < previous.offers_seen * 0.5:
            # A truncated/empty feed must not wipe out every current offer.
            errors.append(f"Feed anómalo: {run.offers_seen} ofertas frente a {previous.offers_seen} en la ejecución anterior; "
                          "no se marcaron ofertas como vencidas")
        else:
            run.offers_stale = _mark_stale(db, getonbrd.SOURCE, kept_ids, now)
        run.status = "partial" if errors else "ok"
        run.error = "; ".join(errors)[:4000] or None
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        return {"run_id": run.id, "status": run.status, "requests_made": run.requests_made, "feed_size": len(feed),
                "offers_seen": run.offers_seen, "offers_new": run.offers_new, "offers_stale": run.offers_stale,
                "skipped": skipped, "enrichment": enrichment, "errors": errors}


def _enrich(data: dict, detail: dict | None, vocabulary: dict[str, str], counters: dict) -> None:
    """Add modality, language and technology tags; record where each value came from."""
    text = " ".join(filter(None, (data.get("title"), data.get("requirements"), data.get("description"))))
    if detail:
        counters["api"] += 1
        data["remote_modality"] = detail["remote_modality"] or data["remote_modality"]
        data["remote"] = detail["remote_modality"] in ("fully_remote", "remote_local") or bool(detail["remote"])
        data["language"] = detail["language"]
        data["benefits"] = detail["benefits"]
        data["tags"] = detail["tags"] or getonbrd.tags_from_text(text, vocabulary)
        data["raw"]["enrichment"] = {"modality": "api", "tags": "api" if detail["tags"] else "text",
                                     "remote_zone": detail.get("remote_zone")}
    else:
        data["tags"] = getonbrd.tags_from_text(text, vocabulary)
        data["raw"]["enrichment"] = {"modality": "feed" if data["remote_modality"] else None, "tags": "text"}
    if data["raw"]["enrichment"]["tags"] == "text":
        counters["text_tags"] += 1
    if not data["remote_modality"]:
        counters["no_modality"] += 1


def _upsert(db, data: dict, now: datetime) -> tuple[JobOffer, bool]:
    offer = db.query(JobOffer).filter_by(source=data["source"], external_id=data["external_id"]).one_or_none()
    created = offer is None
    if created:
        offer = JobOffer(source=data["source"], external_id=data["external_id"], first_seen_at=now)
        db.add(offer)
    for key, value in data.items():
        if key not in ("source", "external_id"):
            setattr(offer, key, value)
    required = REQUIRED_FIELDS if data["source"] == getonbrd.SOURCE else REQUIRED_FIELDS_NO_EXPIRY
    offer.missing_fields = [field for field in required if not data.get(field)]
    offer.dedupe_key = dedupe_key(data)
    offer.last_seen_at = now
    offer.status = "active"
    db.flush()
    original = db.query(JobOffer).filter(JobOffer.dedupe_key == offer.dedupe_key, JobOffer.id != offer.id,
                                         JobOffer.duplicate_of_id.is_(None)).order_by(JobOffer.id).first()
    offer.duplicate_of_id = original.id if original and original.id < offer.id else None
    return offer, created


# Vocabulario base de tecnologías: la detección no debe depender de que Get on Board esté habilitado (fase 10).
BASE_TECH = {name.casefold(): name for name in (
    "Python", "Java", "JavaScript", "TypeScript", "Go", "Golang", "Rust", "C#", "C++", "PHP", "Ruby", "Kotlin", "Swift", "Scala", "R",
    "SQL", "PostgreSQL", "MySQL", "SQL Server", "Oracle", "MongoDB", "Redis", "Elasticsearch", "BigQuery", "Snowflake", "Redshift",
    "FastAPI", "Django", "Flask", "Spring", "Spring Boot", ".NET", "Node.js", "Express", "NestJS", "Laravel", "Rails",
    "React", "Angular", "Vue", "Next.js", "HTML", "CSS", "Tailwind", "Redux", "GraphQL", "REST", "APIs REST",
    "Docker", "Kubernetes", "Terraform", "Ansible", "Jenkins", "GitHub Actions", "GitLab CI", "CI/CD", "Git", "Linux",
    "AWS", "Azure", "GCP", "Google Cloud", "Firebase", "Serverless",
    "Power BI", "Tableau", "Looker", "Excel", "Pandas", "NumPy", "Spark", "PySpark", "Airflow", "dbt", "Kafka", "ETL", "Hadoop",
    "Machine Learning", "Deep Learning", "TensorFlow", "PyTorch", "Keras", "scikit-learn", "NLP", "Computer Vision", "LLM",
    "OpenCV", "MLOps", "Jupyter", "Selenium", "Cypress", "Jest", "Pytest", "Android", "iOS", "Flutter", "React Native",
)}


def _tag_vocabulary(db) -> dict[str, str]:
    """Technology names/synonyms: base vocabulary plus Get on Board's tags (this run, else those stored)."""
    if _vocabulary:
        return {**BASE_TECH, **_vocabulary}
    vocabulary = dict(BASE_TECH)
    for (tags,) in db.query(JobOffer.tags).filter(JobOffer.source == getonbrd.SOURCE).all():
        for tag in tags or []:
            if len(tag) >= 2:
                vocabulary.setdefault(tag.casefold(), tag)
    return vocabulary


def _run_companies() -> list[dict]:
    results = []
    with SessionLocal() as db:
        sources = db.query(CompanySource).filter_by(enabled=True).order_by(CompanySource.id).all()
        vocabulary = _tag_vocabulary(db)
        for source in sources:
            results.append(_run_company_isolated(db, source, vocabulary))
    return results


def _run_company_isolated(db, source: CompanySource, vocabulary: dict[str, str]) -> dict:
    """OPS.10: el fallo de una empresa no corta las siguientes, ni el piloto, ni la reevaluación, y no deja su fila abierta."""
    source_id, company, board, kind = source.id, source.company, source.board, source.ats
    ctx: dict = {}
    try:
        return _run_company(db, source, vocabulary, ctx)
    except Exception as exc:
        key = ctx.get("key") or f"{kind}:{board}"
        if "run_id" in ctx:
            _fail_run(db, ctx["run_id"], f"el tablero {key}", exc)
        else:  # falló antes de crear la fila: nada que cerrar, pero la sesión compartida debe quedar utilizable
            logger.warning("Discovery: la empresa %s falló antes de iniciar su ejecución (%s)", source_id, type(exc).__name__)
            try:
                db.rollback()
            except Exception as rollback_exc:
                logger.warning("Discovery: rollback fallido (%s)", type(rollback_exc).__name__)
        _mark_source_failed(source_id, type(exc).__name__)
        return {"source": key, "company": company, "status": "failed", "error": type(exc).__name__}


def _mark_source_failed(source_id: int, error: str) -> None:
    """Igual que el fallo de lectura ya existente: el estado de la empresa refleja el fallo (sesión independiente)."""
    try:
        with SessionLocal() as db:
            db.execute(update(CompanySource).where(CompanySource.id == source_id).values(
                last_run_at=datetime.now(timezone.utc), last_status="failed", last_error=error[:300])
                .execution_options(synchronize_session=False))
            db.commit()
    except Exception as exc:
        logger.warning("Discovery: no se pudo registrar el fallo de la empresa %s (%s)", source_id, type(exc).__name__)


def _run_company(db, source: CompanySource, vocabulary: dict[str, str], ctx: dict | None = None) -> dict:
    ctx = {} if ctx is None else ctx
    now = datetime.now(timezone.utc)
    key = ats.source_key(source.ats, source.board)
    ctx["key"] = key
    run = DiscoveryRun(source=key, requests_made=1)
    db.add(run)
    db.commit()
    ctx["run_id"] = run.id
    try:
        offers = ats.fetch(source.ats, source.board, source.company)
    except Exception as exc:
        logger.warning("ATS board %s failed (%s)", key, type(exc).__name__)
        run.status, run.error, run.finished_at = "failed", type(exc).__name__, datetime.now(timezone.utc)
        source.last_run_at, source.last_status, source.last_error = now, "failed", type(exc).__name__
        db.commit()
        return {"source": key, "company": source.company, "status": "failed", "error": type(exc).__name__}
    kept_ids: set[int] = set()
    for data in offers:
        if data["seniority"] not in ATS_ALLOWED_SENIORITIES or not data["url"]:
            continue
        profiles, matched = classify(data)
        if not profiles:
            continue
        text = " ".join(filter(None, (data["title"], data["requirements"], data["description"])))
        data["tags"] = getonbrd.tags_from_text(text, vocabulary)
        data["raw"]["enrichment"] = {"modality": "ats", "tags": "text"}
        offer, created = _upsert(db, data, now)
        offer.profile_types, offer.matched_queries = profiles, matched
        kept_ids.add(offer.id)
        run.offers_new += int(created)
    db.flush()
    run.offers_seen = len(kept_ids)
    previous = (db.query(DiscoveryRun).filter(DiscoveryRun.source == key, DiscoveryRun.status == "ok",
                                              DiscoveryRun.id != run.id).order_by(DiscoveryRun.id.desc()).first())
    if previous and previous.offers_seen >= 10 and run.offers_seen < previous.offers_seen * 0.5:
        run.status, run.error = "partial", "Respuesta anómala: no se marcaron ofertas como vencidas"
    else:
        run.offers_stale = _mark_stale(db, key, kept_ids, now)
        run.status = "ok"
    run.finished_at = datetime.now(timezone.utc)
    source.last_run_at, source.last_status = now, run.status
    source.last_count, source.last_error = run.offers_seen, run.error
    db.commit()
    return {"source": key, "company": source.company, "status": run.status, "offers_seen": run.offers_seen,
            "offers_new": run.offers_new, "offers_stale": run.offers_stale}


PILOT_MODALITY = {"hybrid": "hybrid", "remote_local": "remote_local", "fully_remote": "fully_remote", "onsite": "no_remote"}


def _run_pilot() -> dict:
    """Sandbox jobs from the controlled pilot ATS (phase 6). Disabled when PILOT_ATS_URL is empty.

    OPS.10: ninguna excepción posterior a crear la fila la deja «running»."""
    ctx: dict = {}
    try:
        return _collect_pilot(ctx)
    except Exception as exc:
        if "run_id" not in ctx:
            raise  # la fila no llegó a crearse: no hay nada que cerrar
        _fail_run(None, ctx["run_id"], "el ATS piloto", exc)
        return {"status": "failed", "error": type(exc).__name__}


def _collect_pilot(ctx: dict) -> dict:
    from ..core.config import settings
    from .submission_adapters import PilotAdapter
    if not settings.pilot_ats_url:
        return {"status": "disabled"}
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:  # si sale por una excepción, la sesión se cierra con rollback
        run = DiscoveryRun(source=PilotAdapter.source, requests_made=1)
        db.add(run)
        db.commit()
        ctx["run_id"] = run.id
        try:
            jobs = PilotAdapter(settings.pilot_ats_url, settings.submission_timeout_seconds).jobs()
        except Exception as exc:
            run.status, run.error, run.finished_at = "failed", type(exc).__name__, datetime.now(timezone.utc)
            db.commit()
            return {"status": "failed", "error": type(exc).__name__}
        vocabulary, kept_ids = _tag_vocabulary(db), set()
        for job in jobs:
            text = " ".join(filter(None, (job.get("title"), job.get("description"))))
            data = {
                "source": PilotAdapter.source, "external_id": job["id"], "url": ats.safe_https(job.get("url")) or "",
                "title": str(job.get("title") or "")[:300], "company": str(job.get("company") or "")[:200] or None,
                "company_country": "CL", "countries": ["Chile"], "city": "Santiago",
                "remote_modality": PILOT_MODALITY.get(job.get("workplace")),
                "remote": job.get("workplace") in ("remote_local", "fully_remote"),
                "language": ats.detect_language(text), "category": None,
                "seniority": ats.infer_seniority(str(job.get("title") or "")), "employment_type": "Full time",
                "tags": getonbrd.tags_from_text(text, vocabulary), "min_salary": None, "max_salary": None,
                "salary_currency": None, "description": None, "requirements": str(job.get("description") or "")[:30_000],
                "benefits": None, "published_at": now, "expires_at": None,
                "raw": {"sandbox": True, "enrichment": {"modality": "pilot", "tags": "text"}},
            }
            profiles, matched = classify(data)
            if not data["url"] or not data["title"] or not profiles:
                continue
            offer, created = _upsert(db, data, now)
            offer.profile_types, offer.matched_queries = profiles, matched
            kept_ids.add(offer.id)
            run.offers_new += int(created)
        run.offers_seen = len(kept_ids)
        run.offers_stale = _mark_stale(db, PilotAdapter.source, kept_ids, now)
        run.status, run.finished_at = "ok", datetime.now(timezone.utc)
        db.commit()
        return {"status": "ok", "offers_seen": run.offers_seen, "offers_new": run.offers_new}


def add_manual_offer(data: dict) -> JobOffer:
    """An offer the candidate pasted from a portal that is not read automatically (LinkedIn, Laborum...)."""
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        text = "\n\n".join(filter(None, (data["title"], data.get("requirements"))))
        offer = {
            "source": "manual", "external_id": hashlib.sha256(data["url"].encode()).hexdigest()[:40], "url": data["url"],
            "title": data["title"], "company": data.get("company"), "company_country": None,
            "countries": data.get("countries") or [], "city": data.get("city"),
            "remote_modality": data.get("remote_modality"),
            "remote": data.get("remote_modality") in ("fully_remote", "remote_local"),
            "language": data.get("language") or ats.detect_language(text), "category": None,
            "seniority": data.get("seniority") or ats.infer_seniority(data["title"]),
            "employment_type": data.get("employment_type"),
            "tags": getonbrd.tags_from_text(text, _tag_vocabulary(db)), "min_salary": data.get("min_salary"),
            "max_salary": data.get("max_salary"), "salary_currency": data.get("salary_currency"),
            "description": None, "requirements": data.get("requirements"), "benefits": None,
            "published_at": now, "expires_at": None,
            "raw": {"entered_by": "candidate", "source_portal": data.get("source_portal"),
                    "enrichment": {"modality": "manual", "tags": "text"}},
        }
        record, _ = _upsert(db, offer, now)
        profiles, matched = classify(offer)
        record.profile_types = profiles or ["software_developer", "data_analyst", "ai_engineer"]
        record.matched_queries = matched or ["ingresada manualmente"]
        db.commit()
        db.refresh(record)
        return record


def _mark_stale(db, source: str, kept_ids: set[int], now: datetime) -> int:
    """The feed lists every open job: anything not kept in this run is no longer current for us."""
    stale = 0
    for offer in db.query(JobOffer).filter_by(source=source, status="active"):
        if offer.id not in kept_ids or (offer.expires_at and offer.expires_at < now):
            offer.status = "stale"
            stale += 1
    return stale
