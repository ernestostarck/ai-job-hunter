"""Evaluate every active offer against the verified profile and store the result."""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from ..database import SessionLocal
from ..models import CandidateProfile, Experience, JobEvaluation, JobOffer, ProfileEvidence, Skill
from .evaluator import EVALUATOR_VERSION, build_candidate, evaluate_best

logger = logging.getLogger(__name__)


_run_lock = threading.Lock()  # discovery, the API and background refreshes never evaluate concurrently


def run_evaluations() -> dict:
    with _run_lock:
        return _run_evaluations()


def _run_evaluations() -> dict:
    with SessionLocal() as db:
        profile = db.get(CandidateProfile, 1)
        if profile is None:
            return {"status": "skipped", "reason": "Perfil no configurado"}
        verified = ProfileEvidence.status == "verified"
        experiences = db.query(Experience).filter(Experience.evidence.any(verified)).all()
        skills = db.query(Skill).filter(Skill.evidence.any(verified)).all()
        candidate = build_candidate(profile, experiences, skills)
        counts = {"apta": 0, "revisar": 0, "no_cumple": 0}
        now = datetime.now(timezone.utc)
        for offer in db.query(JobOffer).filter(JobOffer.status == "active", JobOffer.duplicate_of_id.is_(None)):
            result = evaluate_best(offer, candidate)
            evaluation = offer.evaluation or JobEvaluation(offer_id=offer.id)
            for key, value in result.items():
                setattr(evaluation, key, value)
            evaluation.evaluator_version = EVALUATOR_VERSION
            evaluation.evaluated_at = now
            if offer.evaluation is None:
                db.add(evaluation)
            counts[result["decision"]] += 1
        db.commit()
        return {"status": "ok", "evaluated": sum(counts.values()), **counts,
                "candidate_years": candidate["years"], "candidate_english": candidate["english"]}


_refresh_lock = threading.Lock()
_refresh_requested = threading.Event()


def refresh_evaluations_async() -> None:
    """Re-evaluate in the background after the profile changes; bursts of changes collapse into one run."""
    _refresh_requested.set()
    if not _refresh_lock.acquire(blocking=False):
        return  # a worker is running and will pick up the request

    def worker():
        try:
            while _refresh_requested.is_set():
                _refresh_requested.clear()
                try:
                    run_evaluations()
                except Exception:
                    logger.exception("Background re-evaluation failed")
        finally:
            _refresh_lock.release()

    threading.Thread(target=worker, name="re-evaluate", daemon=True).start()
