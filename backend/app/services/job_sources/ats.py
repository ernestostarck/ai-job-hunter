"""Read-only connectors for the public job-board APIs of applicant tracking systems.

Greenhouse Job Board API, Lever Postings API and Ashby Public Job Posting API are documented, public
and unauthenticated for reading published jobs. Nothing here applies or uses employer credentials."""
from __future__ import annotations

import html
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from .getonbrd import USER_AGENT, _text

ATS_TYPES = ("greenhouse", "lever", "ashby")
TIMEOUT_SECONDS = 30
MAX_BYTES = 20_000_000
REQUEST_DELAY_SECONDS = 1.0
BOARD_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$", re.I)

CHILE_RE = re.compile(r"\bchile\b|\bsantiago\b|regi[oó]n metropolitana", re.I)
GLOBAL_REMOTE_RE = re.compile(r"anywhere|worldwide|global|any location|cualquier lugar", re.I)
LATAM_RE = re.compile(r"latam|latin america|am[eé]rica latina|latinoam[eé]rica|south america|sudam[eé]rica|"
                      r"sur am[eé]rica|\bamericas\b", re.I)
REMOTE_RE = re.compile(r"\bremot[eo]\b|\bremote\b|work from home|teletrabajo", re.I)
HYBRID_RE = re.compile(r"h[ií]brid[oa]?|hybrid", re.I)

SENIORITY_RULES = [
    (re.compile(r"\b(chief|cto|ceo|cfo|head|director|vp|vice president|principal|staff|lead|l[ií]der|manager|gerente|jefe|architect|arquitect)", re.I), "Expert"),
    (re.compile(r"\b(trainee|intern|internship|pr[aá]ctica|practicante|becari|graduate|reci[eé]n egresad)", re.I), "Trainee"),
    (re.compile(r"\b(junior|jr\.?)\b", re.I), "Junior"),
    (re.compile(r"\b(semi[\s-]?senior|ssr|mid[\s-]?level|\bmid\b)", re.I), "Semi Senior"),
    (re.compile(r"\b(senior|sr\.?)\b", re.I), "Senior"),
]
SPANISH_HINTS = re.compile(r"\b(el|la|los|las|de|para|con|experiencia|conocimientos|buscamos|requisitos|años)\b", re.I)
ENGLISH_HINTS = re.compile(r"\b(the|and|with|you|we|experience|requirements|years|our|will)\b", re.I)


def source_key(ats: str, board: str) -> str:
    return f"{ats}:{board.casefold()}"


def _get(url: str):
    time.sleep(REQUEST_DELAY_SECONDS)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 (fixed https hosts)
        body = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("Response exceeds size limit")
    return json.loads(body)


def safe_https(url: str | None) -> str | None:
    parsed = urllib.parse.urlsplit(url or "")
    return urllib.parse.urlunsplit(parsed) if parsed.scheme == "https" and parsed.hostname else None


def infer_seniority(title: str) -> str | None:
    for pattern, label in SENIORITY_RULES:
        if pattern.search(title or ""):
            return label
    return None


def detect_language(text: str) -> str | None:
    sample = (text or "")[:4000]
    spanish, english = len(SPANISH_HINTS.findall(sample)), len(ENGLISH_HINTS.findall(sample))
    if spanish + english < 8:
        return None
    return "es" if spanish >= english else "en"


def accessibility(location: str, workplace: str | None) -> tuple[bool, str | None, list[str]]:
    """(accessible from Chile, normalized modality, countries) from free-text location + workplace type."""
    text = f"{location or ''} {workplace or ''}"
    in_chile = bool(CHILE_RE.search(location or ""))
    workplace = (workplace or "").casefold().replace("-", "").replace("_", "")
    remote = workplace == "remote" or (not workplace and bool(REMOTE_RE.search(text)))
    hybrid = workplace == "hybrid" or (not workplace and bool(HYBRID_RE.search(text)))
    countries = ["Chile"] if in_chile else []
    if remote:
        if GLOBAL_REMOTE_RE.search(text):
            return True, "fully_remote", countries + ["Remote"]
        if in_chile or LATAM_RE.search(text):
            return True, "remote_local", (countries if in_chile else countries + ["Remote"])
        return False, "remote_local", [location] if location else []
    if hybrid:
        return in_chile, "hybrid", countries or ([location] if location else [])
    if workplace in ("onsite", "inoffice", "office"):
        return in_chile, "no_remote", countries or ([location] if location else [])
    return in_chile, ("no_remote" if in_chile else None), countries or ([location] if location else [])


def _offer(source: str, company: str, external_id: str, url: str | None, title: str, location: str,
           workplace: str | None, description: str | None, requirements: str | None, published: datetime | None,
           employment: str | None, salary: tuple | None, raw: dict) -> dict | None:
    accessible, modality, countries = accessibility(location, workplace)
    if not accessible or not title:
        return None
    text = " ".join(filter(None, (title, description, requirements)))
    salary_min, salary_max, currency = salary or (None, None, None)
    return {
        "source": source, "external_id": str(external_id)[:200], "url": safe_https(url) or "",
        "title": title.strip()[:300], "company": company[:200], "company_country": None, "countries": countries,
        "city": "Santiago" if re.search(r"santiago", location or "", re.I) else None,
        "remote": modality in ("fully_remote", "remote_local"), "remote_modality": modality,
        "language": detect_language(text), "category": None, "seniority": infer_seniority(title),
        "employment_type": employment, "tags": [], "min_salary": salary_min, "max_salary": salary_max,
        "salary_currency": currency, "description": description, "requirements": requirements, "benefits": None,
        "published_at": published, "expires_at": None, "raw": raw,
    }


def fetch(ats: str, board: str, company: str) -> list[dict]:
    if ats not in ATS_TYPES or not BOARD_RE.match(board):
        raise ValueError("ATS o identificador de tablero inválido")
    source = source_key(ats, board)
    offers: list[dict | None] = []
    if ats == "greenhouse":
        data = _get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true")
        for job in data.get("jobs") or []:
            content = _text(html.unescape(job.get("content") or ""))
            published = job.get("first_published") or job.get("updated_at")
            offers.append(_offer(source, company, job.get("id"), job.get("absolute_url"), job.get("title") or "",
                                 (job.get("location") or {}).get("name") or "", None, content, content,
                                 _iso(published), None, None,
                                 {"id": job.get("id"), "location": (job.get("location") or {}).get("name"),
                                  "departments": [d.get("name") for d in job.get("departments") or []]}))
    elif ats == "lever":
        data = _get(f"https://api.lever.co/v0/postings/{board}?mode=json")
        for job in data or []:
            categories = job.get("categories") or {}
            lists = "\n\n".join(f"{item.get('text', '')}\n{_text(item.get('content')) or ''}" for item in job.get("lists") or [])
            salary = job.get("salaryRange") or {}
            created = job.get("createdAt")
            offers.append(_offer(source, company, job.get("id"), job.get("hostedUrl"), job.get("text") or "",
                                 " ".join(filter(None, [categories.get("location"), *(categories.get("allLocations") or [])])),
                                 job.get("workplaceType"), job.get("descriptionPlain"), lists or job.get("additionalPlain"),
                                 datetime.fromtimestamp(created / 1000, tz=timezone.utc) if isinstance(created, (int, float)) else None,
                                 categories.get("commitment"),
                                 (salary.get("min"), salary.get("max"), salary.get("currency")) if salary else None,
                                 {"id": job.get("id"), "categories": categories, "workplaceType": job.get("workplaceType")}))
    else:  # ashby
        data = _get(f"https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true")
        for job in data.get("jobs") or []:
            if job.get("isListed") is False:
                continue
            locations = [job.get("location") or ""] + [(l.get("location") or "") for l in job.get("secondaryLocations") or []]
            workplace = job.get("workplaceType") or ("Remote" if job.get("isRemote") else None)
            text = job.get("descriptionPlain") or _text(job.get("descriptionHtml"))
            offers.append(_offer(source, company, job.get("id") or job.get("jobUrl"), job.get("jobUrl"), job.get("title") or "",
                                 " / ".join(filter(None, locations)), workplace, text, text, _iso(job.get("publishedAt")),
                                 job.get("employmentType"), None,
                                 {"id": job.get("id"), "locations": locations, "workplaceType": workplace,
                                  "compensation": (job.get("compensation") or {}).get("compensationTierSummary")}))
    return [offer for offer in offers if offer]


def _iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None
