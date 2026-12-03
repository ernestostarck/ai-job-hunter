"""Phase 5: prepare a reviewable application package from verified facts only (RF-005, RF-006).

Nothing here sends anything. Every sentence of the cover letter and every answer is built from
verified profile data; whatever the profile cannot back up is left as a pending question."""
from __future__ import annotations

import re
from datetime import date
from io import BytesIO

from docx import Document
from docx.shared import Inches, Pt

from .evaluator import DEGREE_TAGS, SKILL_ALIASES, _norm, english_level, level_label

MONTHS_ES = ["ene.", "feb.", "mar.", "abr.", "may.", "jun.", "jul.", "ago.", "sept.", "oct.", "nov.", "dic."]
MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
PROFILE_LABELS = {
    "es": {"software_developer": "desarrollo de software", "data_analyst": "análisis de datos",
           "ai_engineer": "inteligencia artificial"},
    "en": {"software_developer": "software development", "data_analyst": "data analysis",
           "ai_engineer": "artificial intelligence"},
}
CERTIFICATION_RE = re.compile(r"certific|certified|certificate", re.I)
YEARS_CLAIM_RE = re.compile(r"\b(\d{1,2})\s*(?:\+\s*)?(?:años|anos|years)\b", re.I)


# ---------------------------------------------------------------- facts

def verified_facts(db, profile_type: str | None):
    """Verified experiences/skills that belong to the chosen job profile (all of them when None)."""
    from ..models import Experience, ProfileEvidence, Skill
    verified = ProfileEvidence.status == "verified"
    experiences = [e for e in db.query(Experience).filter(Experience.evidence.any(verified)).all()
                   if profile_type is None or not e.profile_types or profile_type in e.profile_types]
    skills = [s for s in db.query(Skill).filter(Skill.evidence.any(verified)).all()
              if profile_type is None or not s.profile_types or profile_type in s.profile_types]
    return experiences, skills


def _covers(skill_name: str) -> set[str]:
    return {_norm(skill_name), *(_norm(alias) for alias in SKILL_ALIASES.get(skill_name.casefold(), []))}


def _period(experience, language: str) -> str:
    months = MONTHS_EN if language == "en" else MONTHS_ES
    start = f"{months[experience.start_date.month - 1]} {experience.start_date.year}"
    if experience.is_current:
        return f"{start} – {'present' if language == 'en' else 'actualidad'}"
    if experience.end_date:
        return f"{start} – {months[experience.end_date.month - 1]} {experience.end_date.year}"
    return start


def _months(experience) -> int:
    end = experience.end_date or date.today()
    return max(0, (end.year - experience.start_date.year) * 12 + end.month - experience.start_date.month + 1)


def _words(text: str | None) -> set[str]:
    return {word[:6] for word in re.findall(r"[a-z0-9+#]{4,}", _norm(text))}


# ---------------------------------------------------------------- adaptation (5.1, 5.2)

def adapt(offer, experiences, skills, language: str) -> dict:
    """Order verified skills/experiences by relevance to the offer; never add anything."""
    offer_tags = [tag for tag in (offer.tags or [])]
    offer_tag_keys = {_norm(tag): tag for tag in offer_tags}
    offer_words = _words(" ".join(filter(None, (offer.title, offer.requirements, offer.description))))

    def skill_rank(skill):
        hits = [offer_tag_keys[key] for key in _covers(skill.name) if key in offer_tag_keys]
        return (-len(hits), skill.name.casefold()), hits

    ranked_skills, matched_tags = [], set()
    for skill in sorted(skills, key=lambda s: skill_rank(s)[0]):
        ranked_skills.append(skill)
        matched_tags.update(skill_rank(skill)[1])
    for tag in DEGREE_TAGS:  # covered by the engineering degree, mentioned only in the letter context
        if tag in offer_tag_keys:
            matched_tags.add(offer_tag_keys[tag])
    position_key = "position_en" if language == "en" else "position"
    description_key = "description_en" if language == "en" else "description"

    def experience_rank(experience):
        text = f"{getattr(experience, position_key) or ''} {getattr(experience, description_key) or ''}"
        return (-len(_words(text) & offer_words), -experience.start_date.toordinal())

    ranked_experiences = sorted(
        [e for e in experiences if getattr(e, position_key) and getattr(e, description_key)], key=experience_rank)
    missing = [tag for tag in offer_tags if tag not in matched_tags]
    return {"skills": ranked_skills, "experiences": ranked_experiences,
            "keywords_matched": sorted(matched_tags), "keywords_missing": missing}


def choose_language(offer, profile, experiences) -> tuple[str, list[str]]:
    notes = []
    if offer.language == "en":
        has_english = bool((profile.professional_summary_en or "").strip()) and any(
            e.position_en and e.description_en for e in experiences)
        if has_english:
            return "en", notes
        notes.append("La oferta está en inglés, pero tu perfil no tiene datos en inglés: el paquete se preparó en "
                     "español. Completa los campos en inglés para generarlo en ese idioma.")
    return "es", notes


# ---------------------------------------------------------------- cover letter (5.3)

ACRONYMS = {"ai", "ia", "ml", "bi", "qa", "ux", "ui", "sql", "api", "it", "ti"}


def _title_case(value: str) -> str:
    """'ANALISTA DE DATOS' -> 'Analista de datos'; 'AI ENGINEER' -> 'AI engineer'."""
    if not value.isupper():
        return value
    words = [w.upper() if w.casefold() in ACRONYMS else w.lower() for w in value.split()]
    if words and words[0].islower():
        words[0] = words[0][:1].upper() + words[0][1:]
    return " ".join(words)


def _person_name(value: str | None) -> str:
    return " ".join(w.capitalize() for w in value.split()) if value and value.isupper() else (value or "")


def _join(items: list[str], language: str) -> str:
    conjunction = " and " if language == "en" else " y "
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + conjunction + items[-1]


def cover_letter(offer, profile, adapted: dict, profile_type: str, language: str) -> tuple[str, list[dict]]:
    """Template letter. Returns (text, facts used with their source)."""
    facts: list[dict] = []
    variant = (profile.profile_variants or {}).get(profile_type) or {}
    suffix = "_en" if language == "en" else ""
    title = variant.get("title" + suffix) or getattr(profile, "professional_title" + suffix) or ""
    title = _title_case(title)
    education = next((item["text"] for item in (profile.education or []) if item.get("language") == "es"), None)
    degree = education.split(" — ")[0].split(" · ")[0] if education else None
    skills = [s.name for s in adapted["skills"][:5]]
    experience = adapted["experiences"][0] if adapted["experiences"] else None
    company = offer.company or ("your company" if language == "en" else "su empresa")
    offer_words = _words(" ".join(filter(None, (offer.title, offer.requirements, " ".join(offer.tags or [])))))
    candidates = [(len(_words(f"{item.get('name')} {item.get('description')}") & offer_words), item)
                  for item in profile.projects or [] if profile_type in (item.get("profile_types") or [])]
    best = max(candidates, key=lambda pair: pair[0], default=(0, None))
    project = best[1] if best[0] >= 2 else None

    if language == "en":
        lines = [f"Dear {company} hiring team,", "",
                 f"I am writing to apply for the {offer.title} position."
                 + (f" I am a {title}" + (f" with a degree in {degree}" if degree else "") + "." if title else "")]
        if skills:
            lines.append(f"My verified skills relevant to this role include {_join(skills, 'en')}.")
        if experience:
            lines.append(f"Most recently, as {experience.position_en} at {experience.company} ({_period(experience, 'en')}), "
                         f"I gained hands-on experience related to {PROFILE_LABELS['en'][profile_type]}.")
        if project:
            lines.append(f"I also developed {project['name']}, which is related to the requirements of this position.")
        lines += ["", "I would welcome the opportunity to discuss how I can contribute to your team.", "",
                  "Kind regards,", _person_name(profile.full_name)]
    else:
        lines = [f"Estimado equipo de selección de {company}:", "",
                 f"Me dirijo a ustedes para postular al cargo de {offer.title}."
                 + (f" Soy titulado de {degree}" if degree else "") + (f" y me desempeño como {title}." if title else ".")]
        if skills:
            lines.append(f"Entre mis competencias acreditadas para este rol destacan {_join(skills, 'es')}.")
        if experience:
            lines.append(f"En mi experiencia más afín, como {experience.position} en {experience.company} "
                         f"({_period(experience, 'es')}), trabajé en tareas relacionadas con {PROFILE_LABELS['es'][profile_type]}.")
        if project:
            lines.append(f"Además, desarrollé el proyecto {project['name']}, relacionado con los requisitos del cargo.")
        lines += ["", "Quedo atento a la posibilidad de conversar sobre cómo puedo aportar a su equipo.", "",
                  "Saludos cordiales,", _person_name(profile.full_name)]

    if degree:
        facts.append({"type": "education", "text": degree})
    facts += [{"type": "skill", "id": s.id, "text": s.name, "evidence": [e.id for e in s.evidence if e.status == "verified"]}
              for s in adapted["skills"][:5]]
    if experience:
        facts.append({"type": "experience", "id": experience.id, "text": f"{experience.position} — {experience.company}",
                      "evidence": [e.id for e in experience.evidence if e.status == "verified"]})
    if project:
        facts.append({"type": "project", "text": project["name"]})
    return "\n".join(lines).replace(" .", ".").strip(), facts


# ---------------------------------------------------------------- answers (RF-006)

def answers(offer, profile, experiences, evaluation, language: str) -> list[dict]:
    """Common application questions, answered only with profile data; otherwise pending."""
    result = []

    def add(question: str, answer: str | None, source: str | None):
        result.append({"question": question, "answer": answer or "", "status": "answered" if answer else "pending",
                       "source": source if answer else None})

    lines = [f"{e.position or e.position_en} en {e.company} ({_period(e, 'es')}, {_months(e)} {'mes' if _months(e) == 1 else 'meses'})" for e in
             sorted(experiences, key=lambda e: e.start_date, reverse=True)]
    add("¿Cuál es tu experiencia laboral relacionada?", "; ".join(lines) or None, "Experiencias verificadas")
    english = next((lang for lang in (profile.preferred_languages or []) if re.search(r"ingl|english", _norm(lang))), None)
    add("¿Cuál es tu nivel de inglés?",
        f"{english} (nivel declarado en el CV: {level_label(english_level(english))})" if english else None, "Idiomas del CV")
    add("¿Cuál es tu disponibilidad para comenzar?", profile.availability, "Perfil: disponibilidad")
    salary = profile.salary_preferences or {}
    salary_text = ", ".join(f"{k}: {v}" for k, v in salary.items() if v not in (None, "")) or None
    add("¿Cuál es tu pretensión de renta?", salary_text, "Perfil: pretensión salarial")
    add("¿Tienes autorización para trabajar en el país de la oferta?",
        "Resido en Chile." if _lives_in_chile(profile) and "Chile" in (offer.countries or []) else None,
        "Perfil: país de residencia")
    add(f"¿Por qué te interesa trabajar en {offer.company or 'esta empresa'}?", None, None)
    for item in (evaluation.exclusions or []) + (evaluation.pending or []):
        add(f"Requisito de la oferta: {item}", None, None)
    return result


def _lives_in_chile(profile) -> bool:
    return (profile.location_country or "Chile").casefold() == "chile"


# ---------------------------------------------------------------- factual validation (5.4)

def validate(text: str, skills, experiences, profile, offer, tag_vocabulary: set[str]) -> list[dict]:
    """Flag claims in the letter that the verified profile does not back up."""
    issues = []
    lowered = _norm(text)
    # The candidate's own professional titles (from their CV) are not technology claims ("Full-stack developer").
    titles = [getattr(profile, "professional_title", None), getattr(profile, "professional_title_en", None)] + [
        v.get(k) for v in (getattr(profile, "profile_variants", None) or {}).values() for k in ("title", "title_en")]
    for title in sorted({_norm(t) for t in titles if t}, key=len, reverse=True):
        lowered = lowered.replace(title, " ")
    covered = set()
    for skill in skills:
        covered |= _covers(skill.name)
    covered |= set(DEGREE_TAGS)
    for tag in sorted(tag_vocabulary):
        if len(tag) < 3 or tag in covered:
            continue
        if re.search(rf"(?<![a-z0-9]){re.escape(tag)}(?![a-z0-9])", lowered) and tag not in _norm(offer.title or ""):
            issues.append({"level": "error", "message": f"Menciona «{tag}», que no está entre tus competencias verificadas."})
    allowed_years = {round(_months(e) / 12) for e in experiences} | {int(_months(e) / 12) for e in experiences}
    for match in YEARS_CLAIM_RE.finditer(text):
        if int(match.group(1)) not in allowed_years:
            issues.append({"level": "error", "message": f"Afirma «{match.group(0)}» de experiencia, que no coincide con tus experiencias verificadas."})
    if CERTIFICATION_RE.search(text):
        certifications = " ".join(_norm(item.get("text")) for item in (profile.certifications or []))
        for sentence in re.split(r"[.\n]", text):
            distinctive = [w for w in re.findall(r"[a-z]{5,}", _norm(sentence)) if not CERTIFICATION_RE.search(w) and w not in ("google", "tengo", "cuento")]
            if CERTIFICATION_RE.search(sentence) and sum(1 for word in distinctive if word[:6] in certifications) < 2:
                issues.append({"level": "error", "message": f"Menciona una certificación no registrada: «{sentence.strip()[:120]}»"})
    known_companies = {_norm(e.company) for e in experiences} | {_norm(offer.company)}
    own_text = _norm(" ".join(item.get("text", "") for item in (profile.education or [])))
    for match in re.finditer(r"\b(?:en|at)\s+([A-Z][\w&.-]+(?:\s+[A-Z][\w&.-]+){0,3})", text):
        name = _norm(match.group(1))
        if name and name not in own_text and not any(name in company or company in name for company in known_companies if company):
            if not re.match(r"(?i)^(chile|santiago|su|the)\b", match.group(1)):
                issues.append({"level": "warning", "message": f"Menciona «{match.group(1)}»: confirma que es una experiencia u organización real de tu perfil."})
    return issues


# ---------------------------------------------------------------- documents

def letter_docx(text: str) -> BytesIO:
    document = Document()
    section = document.sections[0]
    section.left_margin = section.right_margin = Inches(1)
    for line in text.split("\n"):
        paragraph = document.add_paragraph(line)
        paragraph.paragraph_format.space_after = Pt(6)
    buffer = BytesIO()
    document.save(buffer)
    buffer.seek(0)
    return buffer
