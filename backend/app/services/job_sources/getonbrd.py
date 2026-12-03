"""Read-only connector for Get on Board's public jobs feed (one request returns every published job)."""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from xml.etree import ElementTree

from lxml import html as lxml_html

SOURCE = "getonbrd"
FEED_URL = "https://www.getonbrd.com/jobs/feed.xml"
USER_AGENT = "AIJobHunter/0.1 (personal job search; local)"
TIMEOUT_SECONDS = 60
MAX_FEED_BYTES = 20_000_000
# Feed "experience" values -> labels shown in the app.
SENIORITY_LABELS = {"No experience required": "Trainee", "Junior": "Junior", "Semi Senior": "Semi Senior",
                    "Senior": "Senior", "Expert": "Expert"}
SALARY_RE = re.compile(r"(?P<min>\d[\d.,]*)\s*(?:-\s*(?P<max>\d[\d.,]*))?\s*(?P<currency>[A-Z]{3})?(?:/(?P<period>\w+))?")


def fetch_feed() -> list[dict]:
    """Download the feed once and return normalized offers."""
    request = urllib.request.Request(FEED_URL, headers={"User-Agent": USER_AGENT, "Accept": "application/xml"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 (fixed https URL)
        content = response.read(MAX_FEED_BYTES + 1)
    if len(content) > MAX_FEED_BYTES:
        raise ValueError("Feed exceeds size limit")
    # No DTDs: blocks entity-expansion ("billion laughs") and external-entity tricks in remote XML.
    head = content[:4096].upper()
    if b"<!DOCTYPE" in head or b"<!ENTITY" in content.upper():
        raise ValueError("Feed contains a DTD or entity declarations")
    root = ElementTree.fromstring(content)
    return [normalize(job) for job in root.findall("job")]


API_URL = "https://www.getonbrd.com/api/v0"
# Categories whose public listing is read to add modality, language and technology tags.
DETAIL_CATEGORIES = ("programming", "data-science-analytics", "machine-learning-ai", "mobile-developer", "sysadmin-devops-qa")
DETAIL_PER_PAGE = 100
DETAIL_MAX_PAGES = 5
REQUEST_DELAY_SECONDS = 1.0


def fetch_details() -> tuple[dict[str, dict], dict[str, str], int, list[str]]:
    """Read the public category listings (the per-job endpoint requires auth).

    Returns (details by job id, technology vocabulary {keyword: tag name}, requests made, errors)."""
    details: dict[str, dict] = {}
    vocabulary: dict[str, str] = {}
    requests_made, errors = 0, []
    for category in DETAIL_CATEGORIES:
        page, total_pages = 1, 1
        while page <= min(total_pages, DETAIL_MAX_PAGES):
            if requests_made:
                time.sleep(REQUEST_DELAY_SECONDS)
            params = urllib.parse.urlencode({"per_page": DETAIL_PER_PAGE, "page": page, "expand": '["tags"]'})
            request = urllib.request.Request(f"{API_URL}/categories/{category}/jobs?{params}",
                                             headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
            requests_made += 1
            try:
                with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 (fixed https host)
                    payload = json.loads(response.read(MAX_FEED_BYTES))
            except Exception as exc:
                errors.append(f"{category} p{page}: {type(exc).__name__}")
                break
            total_pages = int((payload.get("meta") or {}).get("total_pages") or 1)
            for item in payload.get("data") or []:
                details[str(item.get("id"))] = _detail(item, vocabulary)
            page += 1
    return details, vocabulary, requests_made, errors


def _detail(item: dict, vocabulary: dict[str, str]) -> dict:
    attributes = item.get("attributes") or {}
    tags = []
    for tag in ((attributes.get("tags") or {}).get("data") or []):
        name = ((tag.get("attributes") or {}).get("name") or tag.get("id") or "").strip()
        if not name:
            continue
        tags.append(name)
        keywords = (tag.get("attributes") or {}).get("keywords") or ""
        for keyword in [name, *keywords.split(",")]:
            keyword = keyword.strip().casefold()
            if len(keyword) >= 2:
                vocabulary.setdefault(keyword, name)
    lang = attributes.get("lang")
    return {
        "remote_modality": attributes.get("remote_modality"),
        "remote": attributes.get("remote"),
        "remote_zone": attributes.get("remote_zone"),
        "language": lang if lang in ("es", "en", "pt") else None,
        "tags": list(dict.fromkeys(tags)),
        "benefits": _text(attributes.get("benefits")),
    }


def search_detail(job_id: str, title: str, vocabulary: dict[str, str]) -> dict | None:
    """Find one job's details through the public text search (used for jobs outside DETAIL_CATEGORIES)."""
    time.sleep(REQUEST_DELAY_SECONDS)
    params = urllib.parse.urlencode({"query": title[:120], "per_page": 20, "page": 1, "expand": '["tags"]'})
    request = urllib.request.Request(f"{API_URL}/search/jobs?{params}",
                                     headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 (fixed https host)
        payload = json.loads(response.read(MAX_FEED_BYTES))
    for item in payload.get("data") or []:
        if str(item.get("id")) == job_id:
            return _detail(item, vocabulary)
    return None


def tags_from_text(text: str, vocabulary: dict[str, str]) -> list[str]:
    """Technologies named in the offer text, using Get on Board's own tag names and synonyms."""
    haystack = f" {re.sub(r'[^a-z0-9+#./ ]+', ' ', text.casefold())} "
    found = []
    for keyword, name in vocabulary.items():
        if len(keyword) <= 2 and not keyword.isalpha():
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(keyword)}(?![a-z0-9])", haystack):
            found.append(name)
    return list(dict.fromkeys(found))[:25]


def safe_url(value: str | None) -> str | None:
    """Only https links to Get on Board itself; anything else (javascript:, data:, other hosts) is dropped."""
    parsed = urllib.parse.urlsplit(value or "")
    host = (parsed.hostname or "").casefold()
    if parsed.scheme == "https" and (host == "getonbrd.com" or host.endswith(".getonbrd.com")):
        return urllib.parse.urlunsplit(parsed)
    return None


def _field(job, tag: str) -> str | None:
    value = (job.findtext(tag) or "").strip()
    return value or None


def _text(value: str | None) -> str | None:
    if not value:
        return None
    # Block tags become line breaks so list items don't run together.
    value = re.sub(r"(?i)<(br\s*/?|/p|/li|/div|/h[1-6]|/ul|/ol)\s*>", "\n", value)
    try:
        text = lxml_html.fromstring(value).text_content()
    except Exception:
        text = value
    text = re.sub(r"^getonbrd\.com\s*[—-]\s*", "", text.strip())
    return "\n".join(line.strip() for line in text.splitlines() if line.strip()) or None


def _number(value: str | None) -> int | None:
    digits = re.sub(r"[^\d]", "", value or "")
    return int(digits) if digits and len(digits) <= 9 else None


def _date(value: str | None, pattern: str) -> datetime | None:
    try:
        return datetime.strptime(value, pattern).replace(tzinfo=timezone.utc) if value else None
    except ValueError:
        return None


def normalize(job) -> dict:
    countries = [part.strip() for part in (_field(job, "country") or "").split(",") if part.strip()]
    salary = SALARY_RE.search(_field(job, "salary") or "")
    remote = "Remote" in countries
    experience = _field(job, "experience")
    external_id = _field(job, "id") or _field(job, "referencenumber") or ""
    return {
        "source": SOURCE,
        "external_id": external_id[:200],
        "url": safe_url(_field(job, "url")) or f"https://www.getonbrd.com/jobs/{urllib.parse.quote(external_id)}",
        "title": (_field(job, "title") or "")[:300],
        "company": (_field(job, "company") or "")[:200] or None,
        "company_country": None,
        "countries": countries,
        "city": (_field(job, "city") or "")[:120] or None,
        "remote": remote,
        "remote_modality": "remote" if remote else None,
        "language": None,
        "category": _field(job, "category"),
        "seniority": SENIORITY_LABELS.get(experience or "", experience),
        "employment_type": _field(job, "jobtype"),
        "tags": [],
        "min_salary": _number(salary.group("min")) if salary else None,
        "max_salary": _number(salary.group("max")) if salary else None,
        "salary_currency": salary.group("currency") if salary else None,
        "description": _text(_field(job, "content")),
        "requirements": _text(_field(job, "description")),
        "benefits": None,
        "published_at": _date(_field(job, "date"), "%Y-%m-%d %H:%M:%S UTC"),
        "expires_at": _date(_field(job, "expire"), "%d/%m/%Y"),
        "raw": {child.tag: (child.text or "").strip()[:20_000] for child in job
                if child.tag not in ("company_logo_url",)},
    }
