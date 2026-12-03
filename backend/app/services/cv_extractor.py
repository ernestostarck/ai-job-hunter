"""Local PDF/DOCX text extraction and bounded, local OCR for scanned PDFs."""
from __future__ import annotations

import io
import re
import subprocess
import unicodedata
import zipfile
from datetime import date

import pypdfium2 as pdfium
from docx import Document
from pypdf import PdfReader

MAX_PAGES = 40
MAX_TEXT_CHARS = 100_000
MAX_DOCX_ENTRIES = 2_000
MAX_DOCX_EXPANDED_BYTES = 50 * 1024 * 1024
MAX_OCR_PAGES = 12
MAX_OCR_PAGE_PIXELS = 24_000_000
OCR_DPI = 150
OCR_TIMEOUT_SECONDS = 15
MIN_PAGE_TEXT = 80

EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
URL_RE = re.compile(r"(?:https?://)?(?:www\.)?[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}(?:/[^\s|,;]*)?", re.I)
PHONE_RE = re.compile(r"(?<!\w)(?:\+?\d[\d ()-]{7,}\d)(?!\w)")
MONTHS = {"ene": 1, "jan": 1, "feb": 2, "mar": 3, "abr": 4, "apr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8, "aug": 8,
          "sep": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12, "dec": 12}
_MONTH = r"(?:(?P<{0}m>[a-záéíóú]{{3,10}})\.?\s+)?(?P<{0}y>(?:19|20)\d{{2}})"
DATE_RE = re.compile(
    _MONTH.format("s")
    + r"(?:\s*[-–—]\s*(?:" + _MONTH.format("e") + r"|(?P<now>actualidad|presente|present|hoy|current)))?",
    re.I,
)
BULLET_RE = re.compile(r"^\s*(?:[•·▪●◦*\-–]|o(?=\s))\s+")
LANGUAGE_LEVEL_RE = re.compile(
    r"\b(nativo|nativa|native|b[áa]sico|basic|intermedio|intermediate|avanzado|advanced|fluido|fluent|biling[üu]e|bilingual|[abc][12])\b",
    re.I,
)
SECTION_NAMES = {
    "profile": ("perfil profesional", "resumen profesional", "professional summary", "summary", "profile", "sobre mi", "about me"),
    "experience": ("experiencia", "experiencia laboral", "experiencia profesional", "work experience", "professional experience", "experience", "employment", "career history"),
    "education": ("educacion", "educacion superior", "formacion", "formacion academica", "education", "academic background", "academic history"),
    "skills": ("habilidades", "habilidades tecnicas", "competencias", "competencias tecnicas", "competencias digitales", "conocimientos", "conocimientos tecnicos", "aptitudes", "herramientas", "tecnologias", "skills", "technical skills", "technical expertise", "technologies", "stack", "stack tecnologico"),
    "projects": ("proyectos", "proyectos destacados", "proyectos relevantes", "projects", "featured projects", "selected projects"),
    "certifications": ("certificaciones", "certificados", "cursos y certificaciones", "certifications", "certificates", "licenses", "licencias", "cursos"),
    "languages": ("idiomas", "languages"),
}
SKILL_GROUP_CATEGORY = {"herramientas": "tool", "tools": "tool", "idiomas": "language", "languages": "language",
                        "habilidades blandas": "soft_skill", "soft skills": "soft_skill"}


def _normalize(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    ascii_text = "".join(char for char in decomposed if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9 ]", " ", ascii_text).strip()


def _clean_line(line: str) -> str:
    return re.sub(r"\s+", " ", line).strip(" \t•|·-–—")


def _read_pdf(content: bytes) -> tuple[str, dict]:
    reader = PdfReader(io.BytesIO(content), strict=False)
    if reader.is_encrypted:
        raise ValueError("El PDF está protegido con contraseña; quita la protección y vuelve a cargarlo")
    if len(reader.pages) > MAX_PAGES:
        raise ValueError(f"El PDF supera el límite de {MAX_PAGES} páginas")

    page_texts = [(page.extract_text() or "")[:MAX_TEXT_CHARS] for page in reader.pages]
    sparse_pages = [index for index, page_text in enumerate(page_texts) if len(re.sub(r"\s", "", page_text)) < MIN_PAGE_TEXT]
    ocr_meta = {"performed": False, "pages_processed": 0, "pages_skipped_limit": 0, "status": "not_needed"}
    if sparse_pages:
        to_process = sparse_pages[:MAX_OCR_PAGES]
        ocr_meta["pages_skipped_limit"] = max(0, len(sparse_pages) - len(to_process))
        ocr_meta["status"] = "completed"
        try:
            rendered = pdfium.PdfDocument(content)
            for page_index in to_process:
                page = rendered[page_index]
                width_pt, height_pt = page.get_size()
                scale = OCR_DPI / 72
                if width_pt * scale * height_pt * scale > MAX_OCR_PAGE_PIXELS:
                    ocr_meta["pages_skipped_limit"] += 1
                    continue
                bitmap = page.render(scale=scale)
                image = io.BytesIO()
                bitmap.to_pil().save(image, format="PNG")
                result = subprocess.run(
                    ["tesseract", "stdin", "stdout", "-l", "spa+eng", "--psm", "3"],
                    input=image.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    timeout=OCR_TIMEOUT_SECONDS, check=False,
                )
                if result.returncode != 0:
                    raise RuntimeError("OCR engine failed")
                ocr_text = result.stdout.decode("utf-8", errors="replace")
                if len(re.sub(r"\s", "", ocr_text)) > len(re.sub(r"\s", "", page_texts[page_index])):
                    page_texts[page_index] = ocr_text
                ocr_meta["pages_processed"] += 1
                ocr_meta["performed"] = True
        except (FileNotFoundError, subprocess.TimeoutExpired, RuntimeError) as exc:
            raise ValueError("No se pudo completar el OCR local. Comprueba que Tesseract esté disponible") from exc
        finally:
            try:
                rendered.close()
            except (UnboundLocalError, AttributeError):
                pass
        if ocr_meta["pages_skipped_limit"]:
            ocr_meta["status"] = "partial"

    return "\n".join(page_texts)[:MAX_TEXT_CHARS], ocr_meta


def _read_docx(content: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_DOCX_ENTRIES or sum(item.file_size for item in entries) > MAX_DOCX_EXPANDED_BYTES:
            raise ValueError("El DOCX excede los límites de seguridad para extraerlo")
    document = Document(io.BytesIO(content))
    lines = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
    for table in document.tables:
        for row in table.rows:
            lines.append(" | ".join(cell.text.strip() for cell in row.cells if cell.text.strip()))
    return "\n".join(lines)[:MAX_TEXT_CHARS]


def _heading(line: str) -> tuple[str | None, str]:
    """Recognize standalone section headings (e.g. "EXPERIENCIA PROFESIONAL")."""
    normalized = _normalize(line)
    if not normalized or len(normalized) > 60 or BULLET_RE.match(line):
        return None, ""
    for section, aliases in SECTION_NAMES.items():
        for alias in aliases:
            if normalized == alias or normalized.startswith(alias + " "):
                return section, ""
    return None, ""


def _sections(lines: list[str]) -> dict[str, list[str]]:
    """Group raw lines (bullets kept) under their section; text before the first heading goes to "header"."""
    sections: dict[str, list[str]] = {name: [] for name in (*SECTION_NAMES, "header")}
    active = "header"
    for line in lines:
        heading, _ = _heading(line)
        if heading:
            active = heading
            continue
        sections[active].append(line.strip())
    return sections


def _bullet_items(lines: list[str]) -> list[str]:
    """Join wrapped lines: a bullet starts an item, plain lines continue the previous one."""
    items: list[str] = []
    for line in lines:
        if BULLET_RE.match(line) or not items:
            items.append(_clean_line(BULLET_RE.sub("", line)))
        else:
            items[-1] = f"{items[-1]} {_clean_line(line)}"
    return [item for item in items if item]


def _month(value: str | None) -> int | None:
    return MONTHS.get(_normalize(value)[:3]) if value else None


def _parse_dates(match: re.Match) -> tuple[str, str | None, bool]:
    start = date(int(match.group("sy")), _month(match.group("sm")) or 1, 1)
    if match.group("now"):
        return start.isoformat(), None, True
    if not match.group("ey"):
        return start.isoformat(), None, False
    end_year, end_month = int(match.group("ey")), _month(match.group("em"))
    if end_month:
        next_month = date(end_year + end_month // 12, end_month % 12 + 1, 1)
        end = date.fromordinal(next_month.toordinal() - 1)
    else:
        end = date(end_year, 12, 31)
    return start.isoformat(), end.isoformat(), False


def _split_company_role(text: str) -> tuple[str, str]:
    parts = re.split(r"\s+[—–-]\s+|\s+@\s+", text, maxsplit=1)
    return (parts[0].strip(), parts[1].strip()) if len(parts) == 2 else (text.strip(), text.strip())


def _extract_experiences(lines: list[str]) -> list[dict]:
    found: list[dict] = []
    current: dict | None = None
    body: list[str] = []

    def close():
        if current is not None:
            current["description_candidate"] = "\n".join(f"• {item}" for item in _bullet_items(body)) or None
            found.append(current)

    for line in lines:
        date_match = DATE_RE.search(line)
        header = _clean_line(line[:date_match.start()]) if date_match else ""
        if date_match and header and not BULLET_RE.match(line) and len(header) <= 220:
            close()
            body = []
            company, position = _split_company_role(header)
            start, end, is_current = _parse_dates(date_match)
            current = {"source_line": _clean_line(line), "role_or_company": header, "company": company[:200],
                       "position": position[:200], "start_date": start, "end_date": end, "is_current": is_current,
                       "confidence": "medium"}
        elif current is not None:
            body.append(line)
    close()
    return found[:30]


def _looks_like_phrase(items: list[str]) -> bool:
    """'Limpieza, transformación y validación de datos' is one skill, not three."""
    # Technologies are capitalized ("Machine Learning, Deep Learning"); an enumeration of lowercase
    # activities with at least one bare word is a single phrase.
    tail = items[1:]
    return (len(tail) >= 2 and all(item[:1].islower() for item in tail)
            and any(" " not in item for item in tail))


def _extract_skills(lines: list[str]) -> list[dict]:
    skills: list[dict] = []
    seen: set[str] = set()
    for item in _bullet_items(lines):
        group, _, values = item.partition(":") if ":" in item[:60] else ("", "", item)
        category = SKILL_GROUP_CATEGORY.get(_normalize(group), "technical")
        parts = [_clean_line(part) for part in re.split(r"[,;|]", values) if _clean_line(part)]
        if _looks_like_phrase(parts):
            parts = [_clean_line(values)]
        for name in parts:
            name = re.sub(r"\.$", "", name)
            key = name.casefold()
            if name and len(name) <= 120 and key not in seen:
                seen.add(key)
                skills.append({"name": name, "category": category, "group": _clean_line(group) or None})
    return skills[:100]


def _extract_education(lines: list[str]) -> list[str]:
    """'INSTITUCIÓN | 2020–2026' followed by the degree line -> 'Degree · INSTITUCIÓN | 2020–2026'."""
    entries: list[str] = []
    institution = ""
    for line in (_clean_line(BULLET_RE.sub("", raw)) for raw in lines):
        if not line:
            continue
        if (DATE_RE.search(line) and "|" in line) or line.isupper():
            if institution:
                entries.append(institution)
            institution = line
        else:
            entries.append(f"{line} · {institution}" if institution else line)
            institution = ""
    if institution:
        entries.append(institution)
    return entries[:50]


def _extract_projects(lines: list[str]) -> list[dict]:
    """Each project starts with 'Name: description'; wrapped lines continue it."""
    marked = [line if BULLET_RE.match(line) or not re.match(r"^[A-ZÁÉÍÓÚ][^:]{2,90}:\s", line) else f"• {line}"
              for line in lines]
    projects = []
    for item in _bullet_items(marked):
        name, _, description = item.partition(":")
        projects.append({"name": _clean_line(name)[:200], "description": _clean_line(description) or None})
    return projects[:30]


def _split_languages(lines: list[str]) -> tuple[list[str], list[str]]:
    """The certifications section often ends with 'Español nativo | Inglés intermedio'."""
    certifications, languages = [], []
    # A plain (non-bullet) language line must not be glued to the previous certification.
    lines = [f"• {line}" if not BULLET_RE.match(line) and LANGUAGE_LEVEL_RE.search(line) else line for line in lines]
    for item in _bullet_items(lines):
        if LANGUAGE_LEVEL_RE.search(item) and len(item) <= 120 and not re.search(r"\(\d{4}\)", item):
            languages.extend(_clean_line(part) for part in item.split("|") if _clean_line(part))
        else:
            certifications.append(item)
    return certifications[:50], languages[:10]


def _url(text: str, needle: str) -> str | None:
    for raw in URL_RE.findall(text):
        if needle in raw.lower() and "@" not in raw:
            return raw if raw.lower().startswith("http") else f"https://{raw}"
    return None


def extract_cv(content: bytes, extension: str) -> dict:
    """Return structured, local suggestions from a CV."""
    ocr_meta = {"performed": False, "pages_processed": 0, "pages_skipped_limit": 0, "status": "not_applicable"}
    if extension == ".pdf":
        raw_text, ocr_meta = _read_pdf(content)
    elif extension == ".docx":
        raw_text = _read_docx(content)
    else:
        raise ValueError("Formato no compatible para extracción")

    lines = [re.sub(r"\s+", " ", line).strip() for line in raw_text.splitlines()]
    lines = [line for line in lines if line]
    sections = _sections(lines)
    header = sections["header"]
    emails = list(dict.fromkeys(EMAIL_RE.findall(raw_text)))
    phones = list(dict.fromkeys(match.group(0).strip() for match in PHONE_RE.finditer(" ".join(header) or raw_text)))
    # Name/title: short header lines without contact data; skips running page headers like "NAME | CV Role".
    plain = [line for line in header[:8] if "|" not in line and "@" not in line and not PHONE_RE.search(line)
             and not DATE_RE.search(line) and len(line) <= 100]
    full_name = plain[0] if plain else None
    title = plain[1] if len(plain) > 1 and len(plain[1]) <= 120 else None
    portfolio = next((url for url in (_url(raw_text, key) for key in ("github.io", "vercel.app", "netlify.app")) if url), None)
    if not portfolio:
        label = re.search(r"(?:portafolio|portfolio|web)\s*:\s*(\S+)", raw_text, re.I)
        portfolio = _url(label.group(1), ".") if label else None
    certifications, languages = _split_languages(sections["certifications"] + sections["languages"])
    return {
        "extraction_status": "text_found" if raw_text.strip() else "no_text",
        "requires_ocr": bool(ocr_meta["performed"] or ocr_meta["status"] == "partial"),
        "ocr": ocr_meta,
        "profile_candidates": {
            "full_name": full_name,
            "professional_title": title,
            "email": emails[0] if emails else None,
            "phone": phones[0] if phones else None,
            "linkedin_url": _url(raw_text, "linkedin.com"),
            "github_url": _url(raw_text, "github.com/"),
            "portfolio_url": portfolio,
            "professional_summary": " ".join(sections["profile"])[:4000] or None,
        },
        "experiences": _extract_experiences(sections["experience"]),
        "skills": _extract_skills(sections["skills"]),
        "projects": _extract_projects(sections["projects"]),
        "education_candidates": _extract_education(sections["education"]),
        "certification_candidates": certifications,
        "languages": languages,
        "extracted_text_excerpt": raw_text[:12_000],
        "notice": "Datos extraídos localmente desde el CV.",
    }
