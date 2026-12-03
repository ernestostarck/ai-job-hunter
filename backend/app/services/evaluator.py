"""Local, rule-based job fit evaluation (RF-004): weighted dimensions + hard requirements, all explained."""
from __future__ import annotations

import re
import unicodedata
from datetime import date

EVALUATOR_VERSION = "rules-2"
WEIGHTS = {"technical": 0.30, "experience": 0.25, "education": 0.15,
           "responsibilities": 0.15, "language": 0.05, "conditions": 0.10}
MIN_SCORE = 85
CANDIDATE_COUNTRY = "Chile"
# Academic teaching counts half towards professional experience.
EXPERIENCE_WEIGHTS = {"profesor": 0.5, "tutor": 0.5, "ayudante": 0.5, "docente": 0.5}
SENIORITY_YEARS = {"Trainee": 0, "Junior": 1, "Semi Senior": 3, "Senior": 5}

# Get on Board tags that a verified candidate skill covers (lowercase).
SKILL_ALIASES = {
    "apis rest": ["rest api", "restful api", "rest api design", "api development", "api integration",
                  "api consumption", "api design", "http", "openapi", "swagger"],
    "html y css": ["html", "css", "scss"],
    "node.js": ["nodejs", "node", "npm"],
    "express": ["express.js", "expressjs"],
    "react": ["frontend development", "front-end"],
    "angular": ["frontend development", "front-end"],
    "javascript": ["front-end", "ajax"],
    "python": ["programming", "backend development"],
    "sql": ["postgresql", "mysql"],
    "git": ["github", "git flow"],
    "docker": ["containerization"],
    "machine learning": ["artificial intelligence", "model evaluation"],
    "deep learning": ["neural networks"],
    "procesamiento de imágenes": ["computer vision", "image processing"],
    "power bi": ["business intelligence", "dashboard development", "data presentation"],
    "dashboards": ["dashboard development", "data presentation"],
    "excel avanzado": ["excel", "microsoft office"],
    "limpieza y transformación de datos": ["data cleaning", "data transformation", "etl", "data processing",
                                           "data quality", "data validation"],
    "limpieza, transformación, normalización, homologación y validación de datos": [
        "data cleaning", "data transformation", "etl", "data processing", "data quality", "data validation"],
    "modelamiento de datos": ["data modeling", "database modeling", "database design"],
    "modelamiento y normalización de bases de datos": ["database design", "relational database modeling",
                                                       "database modeling", "data modeling"],
    "integración de fuentes": ["data integration", "system integration"],
    "análisis exploratorio": ["data analysis", "data mining"],
    "kpis e indicadores": ["kpis", "reporting"],
    "preparación de datasets": ["data processing"],
}
# Covered by the engineering degree itself.
DEGREE_TAGS = ["computer science", "computer engineering", "software development", "software engineering",
               "information technology", "programming fundamentals", "algorithms", "data structures",
               "object-oriented programming"]
# Tags that are not technologies.
IGNORED_TAGS = {"english", "spanish", "communication", "critical thinking", "analytical skills", "teamwork",
                "problem solving", "leadership", "distributed teams"}
STOPWORDS = set("""
para como con los las del que una por sus este esta más mas sobre entre desde hasta cada cuando donde
tener tienes contar cuentes deseable experiencia años conocimientos manejo trabajo equipo nivel capacidad
with will that this from have your our are you the and for into about their they them other years
experience knowledge strong ability skills working work team using such well also must plus nice
""".split())
CEFR = {"a1": 1, "a2": 2, "b1": 3, "b2": 4, "c1": 5, "c2": 6}
LEVEL_WORDS = [
    (r"nativ|native|biling", 6),
    (r"fluid|fluent|fluency|excellent|excelente|profici", 5),
    (r"intermedio[\s/-]*avanzado|intermedio alto|upper[\s-]*intermediate", 4),
    (r"avanzad|advanced", 5),
    (r"conversacional|conversational|strong|buen manejo|good|solid", 4),
    (r"intermedi", 3),
    (r"t[eé]cnico|technical|lectura|leer|reading|b[aá]sico|basic", 2),
]
DESIRABLE_RE = re.compile(r"deseable|ideal|idealmente|valorable|plus|nice to have|preferred|preferible|bonus|se valora", re.I)
MANDATORY_RE = re.compile(r"excluyente|indispensable|obligatori|required|requerid|must|imprescindible", re.I)
YEARS_RE = re.compile(
    r"(?P<min>\d{1,2})\s*(?:\+|\s*o\s+m[aá]s|\s*or\s+more)?\s*(?:(?:-|a|to)\s*(?P<max>\d{1,2})\s*)?\+?\s*(?:años|anos|years|yrs)",
    re.I)
EXPERIENCE_CONTEXT_RE = re.compile(r"experien|trabajando|working|as an?|building|desarroll|en roles|en cargos|professional", re.I)
POSTGRAD_RE = re.compile(r"mag[ií]ster|master'?s|maestr[ií]a|ph\.?\s?d|doctorado", re.I)
DEGREE_RE = re.compile(r"t[ií]tulo|titulad|licenciad|degree|bachelor|profesional universitario", re.I)
# "inglés intermedio/avanzado (intermedio excluyente)": the level right before "excluyente" is the real minimum.
MANDATORY_LEVEL_RE = re.compile(r"\b([abc][12]|b[aá]sico|intermedio|avanzado|fluido|nativo)\s*\)?\s*(?:es\s+)?(?:excluyente|indispensable)", re.I)
RELATED_FIELD_RE = re.compile(r"inform[aá]tic|computaci|computer|software|sistemas|telecomunicac|ingenier[ií]a civil|"
                              r"ciencias de la computaci|tecnolog[ií]as? de la informaci|af[ií]n|related|equivalent|"
                              r"stem|engineering", re.I)
AUTHORIZATION_RE = re.compile(r"\bvisas?\b|work permit|authori[sz]ed to work|autorizaci[oó]n (?:de|para) trabaj|"
                              r"permiso de (?:trabajo|residencia)|residencia legal|right to work|\bciudadan[ií]a\b|citizenship",
                              re.I)


def _norm(value: str | None) -> str:
    decomposed = unicodedata.normalize("NFKD", (value or "").casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _sentences(text: str | None) -> list[str]:
    return [part.strip() for part in re.split(r"[\n.;•]+", text or "") if part.strip()]


def english_level(text: str) -> int | None:
    lowered = _norm(text)
    code = re.search(r"\b([abc][12])\b", lowered)
    if code:
        return CEFR[code.group(1)]
    for pattern, level in LEVEL_WORDS:
        if re.search(pattern, lowered):
            return level
    return None


def level_label(level: int | None) -> str:
    return {1: "A1", 2: "A2 (básico/técnico)", 3: "B1 (intermedio)", 4: "B2 (intermedio alto)",
            5: "C1 (avanzado)", 6: "C2 (nativo)"}.get(level or 0, "no indicado")


# ---------------------------------------------------------------- candidate

def build_candidate(profile, experiences, skills, today: date | None = None) -> dict:
    """Snapshot of verified candidate facts used by every evaluation."""
    today = today or date.today()
    months = 0.0
    experience_lines = []
    for item in experiences:
        end = item.end_date or today
        span = max(0, (end.year - item.start_date.year) * 12 + end.month - item.start_date.month + 1)
        title = _norm(item.position or item.position_en)
        weight = next((w for key, w in EXPERIENCE_WEIGHTS.items() if key in title), 1.0)
        months += span * weight
        experience_lines.append(f"{item.position or item.position_en} en {item.company}: {span} meses"
                                + (f" (cuenta {int(weight * 100)}%)" if weight != 1 else ""))
    english = None
    for language in profile.preferred_languages or []:
        if re.search(r"ingl|english", _norm(language)):
            english = english_level(language)
    corpus_parts = [profile.professional_summary, profile.professional_summary_en]
    corpus_parts += [f"{e.position or ''} {e.description or ''} {e.position_en or ''} {e.description_en or ''}" for e in experiences]
    corpus_parts += [f"{p.get('name', '')} {p.get('description') or ''}" for p in (profile.projects or [])]
    corpus_parts += [s.name for s in skills]
    corpus = {word[:6] for word in re.findall(r"[a-z0-9+#]{4,}", _norm(" ".join(filter(None, corpus_parts))))}
    skills_by_profile: dict[str, set[str]] = {}
    for skill in skills:
        covered = {_norm(skill.name), *(_norm(alias) for alias in SKILL_ALIASES.get(skill.name.casefold(), []))}
        for profile_type in skill.profile_types or ["software_developer", "data_analyst", "ai_engineer"]:
            skills_by_profile.setdefault(profile_type, set()).update(covered)
    has_degree = bool(profile.education)
    if has_degree:
        for covered in skills_by_profile.values():
            covered.update(DEGREE_TAGS)
    return {
        "years": round(months / 12, 1),
        "experience_lines": experience_lines,
        "english": english,
        "has_degree": has_degree,
        "country": profile.location_country or CANDIDATE_COUNTRY,
        "skills_by_profile": skills_by_profile,
        "corpus": corpus,
    }


# ---------------------------------------------------------------- offer requirements (4.1)

def extract_requirements(offer) -> dict:
    text = "\n".join(filter(None, (offer.requirements, offer.description)))
    sentences = _sentences(text)
    years_required, years_mandatory, years_evidence = None, False, None
    english_required, english_mandatory, english_evidence = None, False, None
    postgrad, degree, degree_related, authorization = None, None, None, None
    for sentence in sentences:
        desirable = bool(DESIRABLE_RE.search(sentence))
        for match in YEARS_RE.finditer(sentence):
            window = sentence[max(0, match.start() - 60):match.end() + 60]
            years = int(match.group("min"))
            if 0 < years <= 15 and EXPERIENCE_CONTEXT_RE.search(window) and not desirable:
                if years_required is None or years > years_required:
                    years_required, years_evidence = years, sentence[:200]
                    years_mandatory = True
        if re.search(r"ingl[eé]s|english", sentence, re.I):
            explicit_minimum = MANDATORY_LEVEL_RE.search(sentence)
            level = english_level(explicit_minimum.group(1) if explicit_minimum else sentence)
            if level and (english_required is None or level > english_required) and not desirable:
                english_required, english_evidence = level, sentence[:200]
                english_mandatory = True
        if POSTGRAD_RE.search(sentence) and not desirable and postgrad is None:
            postgrad = sentence[:200]
        if DEGREE_RE.search(sentence) and degree is None:
            degree = sentence[:200]
            degree_related = bool(RELATED_FIELD_RE.search(sentence))
        if AUTHORIZATION_RE.search(sentence) and authorization is None:
            authorization = sentence[:200]
    if english_required is None and offer.language == "en":
        english_required, english_mandatory = 4, False
        english_evidence = "La oferta está publicada en inglés (se asume B2, sin nivel explícito)"
    return {
        "years_required": years_required, "years_mandatory": years_mandatory, "years_evidence": years_evidence,
        "english_required": english_required, "english_mandatory": english_mandatory, "english_evidence": english_evidence,
        "postgrad": postgrad, "degree": degree, "degree_related": degree_related, "authorization": authorization,
        "seniority": offer.seniority, "modality": offer.remote_modality, "countries": offer.countries or [],
        "employment_type": offer.employment_type,
    }


# ---------------------------------------------------------------- scoring (4.2, 4.3)

def _technical(offer, covered: set[str]) -> tuple[int, list[str], list[str]]:
    tags = [tag for tag in (offer.tags or []) if _norm(tag) not in IGNORED_TAGS]
    if not tags:
        return 50, [], []
    matched = [tag for tag in tags if _norm(tag) in covered]
    missing = [tag for tag in tags if _norm(tag) not in covered]
    return round(100 * len(matched) / len(tags)), matched, missing


def _responsibilities(offer, corpus: set[str]) -> tuple[int, list[str]]:
    words = re.findall(r"[a-z0-9+#]{5,}", _norm(offer.requirements or offer.description or ""))
    terms = list(dict.fromkeys(word for word in words if word not in STOPWORDS))[:80]
    if not terms:
        return 50, []
    matched = [term for term in terms if term[:6] in corpus]
    # Job texts are long and generic: covering ~40% of their terms already means a close match.
    return min(100, round(100 * len(matched) / len(terms) / 0.4)), matched[:12]


def evaluate(offer, candidate: dict, profile_type: str) -> dict:
    req = extract_requirements(offer)
    exclusions, pending, reasons = [], [], []
    scores = {}

    # Technical skills
    covered = candidate["skills_by_profile"].get(profile_type, set())
    scores["technical"], matched_tags, missing_tags = _technical(offer, covered)
    reasons.append(f"Tecnologías: cumples {len(matched_tags)} de {len(matched_tags) + len(missing_tags)}"
                   + (f" ({', '.join(matched_tags[:8])})" if matched_tags else ""))
    if missing_tags:
        reasons.append(f"Tecnologías que no acreditas: {', '.join(missing_tags[:10])}")

    # Experience
    implied = SENIORITY_YEARS.get(offer.seniority or "", None)
    required = req["years_required"] if req["years_required"] is not None else implied
    years = candidate["years"]
    scores["experience"] = 100 if not required else min(100, round(100 * years / required))
    source = "explícito en la oferta" if req["years_required"] is not None else f"implícito por seniority {offer.seniority}"
    reasons.append(f"Experiencia: acreditas {years} años; se piden {required if required is not None else 0} ({source})")
    if req["years_required"] is not None and req["years_required"] > years:
        exclusions.append(f"Requiere {req['years_required']} años de experiencia y acreditas {years}: «{req['years_evidence']}»")

    # Education
    if req["postgrad"]:
        scores["education"] = 40
        exclusions.append(f"Exige posgrado: «{req['postgrad']}»")
    elif req["degree"] and not candidate["has_degree"]:
        scores["education"] = 30
        exclusions.append(f"Exige título profesional: «{req['degree']}»")
    elif req["degree"] and not req["degree_related"]:
        scores["education"] = 60
        pending.append(f"El título pedido podría no ser de tu área: «{req['degree']}»")
    else:
        scores["education"] = 100
    reasons.append("Formación: " + ("sin requisito explícito" if not req["degree"] and not req["postgrad"]
                                   else f"se pide «{(req['postgrad'] or req['degree'])[:120]}»"))

    # Responsibilities
    scores["responsibilities"], matched_terms = _responsibilities(offer, candidate["corpus"])
    reasons.append(f"Responsabilidades: términos en común con tu experiencia: {', '.join(matched_terms[:8]) or 'pocos'}")

    # Language
    needed, have = req["english_required"], candidate["english"]
    if needed is None:
        scores["language"] = 100
    else:
        gap = max(0, needed - (have or 0))
        scores["language"] = max(0, 100 - 30 * gap)
        reasons.append(f"Inglés: se pide {level_label(needed)}; tienes {level_label(have)}")
        if gap and req["english_mandatory"]:
            exclusions.append(f"Requiere inglés {level_label(needed)} y declaras {level_label(have)}: «{req['english_evidence']}»")
        elif gap:
            pending.append(f"Verificar nivel de inglés: {req['english_evidence']}")

    # Conditions (location/modality + employment type)
    countries = offer.countries or []
    in_country = candidate["country"] in countries
    modality = offer.remote_modality
    if modality == "fully_remote":
        location_score = 100
    elif modality == "remote_local" or modality == "remote":
        location_score = 100 if in_country or "Remote" in countries else 0
        if not location_score:
            exclusions.append(f"Remoto solo desde {', '.join(countries)}")
    elif modality in ("hybrid", "no_remote"):
        location_score = (90 if modality == "hybrid" else 80) if in_country else 0
        if not in_country:
            exclusions.append(f"{'Híbrido' if modality == 'hybrid' else 'Presencial'} en {', '.join(countries) or 'otro país'}")
    else:
        location_score = 70
        pending.append("Modalidad no informada")
    employment_score = {"Full time": 100, "Práctica/Internship": 90, "Part time": 70, "Freelance": 70}.get(
        offer.employment_type or "", 85)
    scores["conditions"] = round((location_score + employment_score) / 2)
    reasons.append(f"Condiciones: {modality or 'modalidad no informada'}, {', '.join(countries[:3]) or 'sin país'}, "
                   f"{offer.employment_type or 'jornada no informada'}")
    if req["authorization"]:
        pending.append(f"Verificar autorización de trabajo/residencia: «{req['authorization']}»")

    total = round(sum(scores[key] * weight for key, weight in WEIGHTS.items()))
    if exclusions:
        decision = "no_cumple"
    elif total >= MIN_SCORE and not pending:
        decision = "apta"
    else:
        decision = "revisar"
    fit_level = "alto" if total >= MIN_SCORE else "medio" if total >= 70 else "bajo"
    return {
        "profile_type": profile_type, "score": total, "dimension_scores": scores, "decision": decision,
        "fit_level": fit_level, "exclusions": exclusions, "pending": pending, "reasons": reasons,
        "requirements": req, "matched_tags": matched_tags, "missing_tags": missing_tags,
    }


def evaluate_best(offer, candidate: dict) -> dict:
    """Evaluate against each matching job profile and keep the best (4.4)."""
    profile_types = offer.profile_types or ["software_developer"]
    results = [evaluate(offer, candidate, profile_type) for profile_type in profile_types]
    order = {"apta": 2, "revisar": 1, "no_cumple": 0}
    return max(results, key=lambda result: (order[result["decision"]], result["score"]))
