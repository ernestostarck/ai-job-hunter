"""Email Processing Agent: classify a recruiting email and link it to an application.

Deterministic local rules (no LLM): an email is untrusted content and can never give instructions to the
system. A status only changes when the message is reliably linked to one application (company evidence plus
role, receipt code or a single open application with that company); otherwise it stays pending for review.
"""
from __future__ import annotations

import base64
import re
from datetime import datetime, timedelta, timezone
from email.utils import getaddresses, parseaddr

from lxml import html as lxml_html

from .discovery import _normalize

MAX_BODY = 60_000
EXCERPT = 6_000

# Order = precedence: a rejection that thanks you for applying is a rejection.
CATEGORY_RULES: list[tuple[str, re.Pattern]] = [
    ("rejection", re.compile(
        r"no (continuaremos|seguiremos|avanzaremos|podremos avanzar|podremos continuar)|no (has|haz) sido seleccionad|"
        r"no (fue|fuiste|quedaste) seleccionad|(otros|otro|otras) (candidat|perfiles|postulantes)|"
        r"decidimos (no avanzar|no continuar|continuar con otr|seguir con otr|avanzar con otr)|lamentamos (informar|comunicar)|"
        r"unfortunately|regret to inform|not (be )?moving forward|decided to (move forward|proceed|pursue|go) with other|"
        r"other candidates|not been selected|will not be (moving|proceeding)|position has been filled")),
    ("offer", re.compile(
        r"carta oferta|propuesta (economica|de contratacion|formal|laboral formal)|nos complace ofrecer|"
        r"queremos ofrecerte (el|la|un|una)|offer letter|pleased to (offer|extend)|formal offer|extend(ing)? (you )?an offer")),
    ("technical_test", re.compile(
        r"prueba tecnica|desafio tecnico|test tecnico|evaluacion tecnica|ejercicio tecnico|caso tecnico|"
        r"coding (challenge|test|exercise|assessment)|technical (test|assessment|challenge|exercise)|take home|"
        r"hackerrank|codility|codesignal|testgorilla|coderbyte")),
    ("interview", re.compile(
        r"(invitamos|invitarte|invitacion) a (una |la )?(entrevista|conversacion|reunion)|"
        r"(agendar|coordinar|programar|confirmar) (una |la |tu )?(entrevista|reunion|llamada|videollamada|conversacion)|"
        r"disponibilidad para (una |la )?(entrevista|reunion|llamada)|entrevista (el|este|el proximo) (lunes|martes|miercoles|jueves|viernes|dia)|"
        r"invite you (to|for) (an |a )?(interview|call|chat)|interview invitation|schedule (a|an|your) (interview|call|meeting|chat)|"
        r"availability for (an |a )?(interview|call)|calendly|phone screen|screening call")),
    ("info_request", re.compile(
        r"(necesitamos|requerimos|solicitamos) (que|tu|tus|el|la|los|las|informacion|documentos|antecedentes|completar)|"
        r"por favor (envia|envianos|completa|adjunta|responde)|completar (el|un|este) formulario|"
        r"please (provide|send|complete|submit|fill)|additional (information|documents)")),
    ("received", re.compile(
        r"(hemos|ha sido|fue) recibid|recibimos tu (postulacion|cv|solicitud|aplicacion)|"
        r"gracias por (postular|tu postulacion|tu interes|aplicar|enviar)|postulacion (fue |ha sido )?(recibida|registrada|exitosa|enviada)|"
        r"thank(s| you) for (applying|your application|your interest)|application (has been |was )?(received|submitted)|"
        r"we (have )?received your application")),
    ("follow_up", re.compile(
        r"postulacion|proceso de seleccion|candidatura|\bapplication\b|recruit|reclutamiento|hiring")),
]
CATEGORY_LABELS = {"received": "Postulación recibida", "interview": "Invitación a entrevista", "info_request": "Solicitud de información",
                   "technical_test": "Prueba técnica", "rejection": "Rechazo", "offer": "Oferta laboral",
                   "follow_up": "Seguimiento", "unrelated": "No relacionado"}
TARGET_STATUS = {"received": "submitted", "technical_test": "technical_test", "interview": "interview",
                 "rejection": "rejected", "offer": "offer_received"}
STATUS_RANK = {"discovered": 0, "evaluated": 0, "prepared": 0, "submitted": 1, "in_review": 2, "technical_test": 3,
               "interview": 3, "offer_received": 9, "rejected": 9, "withdrawn": 9}
COMPANY_STOPWORDS = {"spa", "ltda", "sa", "s", "a", "inc", "llc", "ltd", "chile", "group", "grupo", "the", "de", "la", "el",
                     "y", "and", "company", "co", "corp", "sandbox"}
TITLE_STOPWORDS = {"de", "del", "la", "el", "en", "y", "para", "con", "a", "o", "the", "of", "and", "for", "jr", "sr",
                   "piloto", "remoto", "remote", "hibrido", "hybrid"}
ATS_DOMAINS = ("greenhouse.io", "lever.co", "ashbyhq.com", "getonbrd.com", "workable.com", "smartrecruiters.com",
               "bamboohr.com", "teamtailor", "breezy.hr", "recruitee.com", "jobvite.com", "myworkday", "linkedin.com",
               "computrabajo", "laborum", "trabajando.com", "hiringroom", "buk.cl", "indeed", "glassdoor")


# ---------------------------------------------------------------- MIME parsing

def _b64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def _walk(part: dict, found: dict) -> None:
    mime = part.get("mimeType", "")
    data = (part.get("body") or {}).get("data")
    filename = part.get("filename")
    if data and not filename and mime in ("text/plain", "text/html") and mime not in found:
        found[mime] = _b64(data)[:MAX_BODY * 2]
    for child in part.get("parts") or []:
        _walk(child, found)


def _html_text(raw: bytes) -> str:
    try:
        tree = lxml_html.fromstring(raw)
    except Exception:
        return re.sub(r"<[^>]+>", " ", raw.decode("utf-8", "replace"))
    for node in tree.xpath("//script|//style|//head"):
        node.drop_tree()
    return tree.text_content()


def parse(message: dict) -> dict:
    """Gmail API message (format=full) -> plain fields. Nothing is fetched: links and images are ignored."""
    payload = message.get("payload") or {}
    headers = {h.get("name", "").lower(): h.get("value", "") for h in payload.get("headers") or []}
    found: dict[str, bytes] = {}
    _walk(payload, found)
    if "text/plain" in found:
        body = found["text/plain"].decode("utf-8", "replace")
    elif "text/html" in found:
        body = _html_text(found["text/html"])
    else:
        body = message.get("snippet", "")
    body = re.sub(r"[ \t\r\f\v]+", " ", re.sub(r"\n\s*\n+", "\n\n", body)).strip()[:MAX_BODY]
    name, address = parseaddr(headers.get("from", ""))
    received = datetime.fromtimestamp(int(message.get("internalDate", "0")) / 1000, tz=timezone.utc)
    return {
        "gmail_id": message["id"], "thread_id": message.get("threadId"), "received_at": received,
        "from_name": name[:200], "from_address": address.lower()[:320], "subject": headers.get("subject", "")[:500],
        "to": [a for _, a in getaddresses([headers.get("to", "")])][:20], "body": body,
        "bulk": bool(headers.get("list-unsubscribe") or headers.get("precedence", "").lower() in ("bulk", "list"))
                or looks_bulk(body),
        "label_ids": message.get("labelIds") or [],
        "message_id": headers.get("message-id", "")[:300],
        "own_report": bool(headers.get("x-ai-job-hunter")) or headers.get("message-id", "").rstrip(">").endswith("@ai-job-hunter.local")
                      or (headers.get("subject", "").startswith("AI Job Hunter · ") and address.lower() in
                          [a.lower() for _, a in getaddresses([headers.get("to", "")])]),
    }


# ---------------------------------------------------------------- classification

CONDITIONAL_RE = re.compile(r"\b(si (tu|su) (perfil|postulacion|candidatura)|si (avanzas|quedas|eres|resultas|calificas|cumples)|"
                            r"en caso (de|que)|de ser seleccionad|if (you|your) (are|profile|application|move|advance|qualify)|"
                            r"should (you|your)|in case)\b")


def classify(subject: str, body: str) -> str:
    """Conditional sentences ("si avanzas, te contactaremos para una entrevista") describe the process, not an event."""
    sentences = re.split(r"(?<=[.!?\n])", f"{subject}\n{body[:20_000]}")
    text = _normalize(" ".join(s for s in sentences if not CONDITIONAL_RE.search(_normalize(s))))
    for category, pattern in CATEGORY_RULES:
        if pattern.search(text):
            return category
    return "unrelated"


# ---------------------------------------------------------------- matching

def _tokens(value: str, stop: set[str]) -> list[str]:
    return [t for t in _normalize(value).split() if len(t) >= 2 and t not in stop]


def score_candidate(parsed: dict, candidate: dict) -> tuple[int, list[str]]:
    """candidate: {company, role, since, codes}. Returns (score, reasons)."""
    text = _normalize(f"{parsed['subject']}\n{parsed['body'][:20_000]}")
    domain = parsed["from_address"].rsplit("@", 1)[-1]
    domain_flat = re.sub(r"[^a-z0-9]", "", domain)
    score, reasons, company_evidence = 0, [], False
    company_tokens = _tokens(candidate.get("company") or "", COMPANY_STOPWORDS)
    if company_tokens:
        slug = "".join(company_tokens)
        phrase = " ".join(company_tokens)
        if len(slug) >= 3 and slug in domain_flat:
            score, company_evidence = score + 4, True
            reasons.append(f"Remitente del dominio de {candidate['company']}")
        elif phrase in _normalize(parsed["from_name"]):
            score, company_evidence = score + 3, True
            reasons.append(f"Remitente «{parsed['from_name']}»")
        if re.search(rf"\b{re.escape(phrase)}\b", text):
            score, company_evidence = score + 3, True
            reasons.append(f"Menciona a {candidate['company']}")
    role_tokens = _tokens(candidate.get("role") or "", TITLE_STOPWORDS)
    if role_tokens:
        role = " ".join(role_tokens)
        hits = sum(1 for t in set(role_tokens) if re.search(rf"\b{re.escape(t)}\b", text))
        if role in text:
            score += 4
            reasons.append(f"Menciona el cargo «{candidate['role']}»")
        elif hits / len(set(role_tokens)) >= 0.6:
            score += 2
            reasons.append("Menciona la mayoría de las palabras del cargo")
    for code in candidate.get("codes") or []:
        if code and len(code) >= 5 and code.lower() in parsed["body"].lower() + parsed["subject"].lower():
            score += 6
            company_evidence = True
            reasons.append(f"Incluye el código {code}")
            break
    if any(d in domain for d in ATS_DOMAINS):
        reasons.append(f"Enviado por una plataforma de reclutamiento ({domain})")
    return (score if company_evidence else min(score, 2)), reasons


def match(parsed: dict, candidates: list[dict]) -> dict:
    """Pick the application this email is about, or none when the evidence is not conclusive."""
    ranked = []
    for candidate in candidates:
        since = candidate.get("since")
        if since and parsed["received_at"] < since - timedelta(days=1):
            continue  # an email older than the application cannot be about it
        score, reasons = score_candidate(parsed, candidate)
        if score > 0:
            ranked.append((score, reasons, candidate))
    ranked.sort(key=lambda item: item[0], reverse=True)
    if not ranked:
        return {"candidate": None, "score": 0, "reasons": [], "alternatives": []}
    best_score, reasons, best = ranked[0]
    second = ranked[1][0] if len(ranked) > 1 else 0
    same_company = [c for _, _, c in ranked if _normalize(c.get("company")) == _normalize(best.get("company"))]
    # Reliable: strong evidence, clearly ahead of the next candidate (or the only application with that company).
    reliable = best_score >= 5 and (best_score - second >= 3 or len(same_company) == 1 and second < best_score)
    return {"candidate": best if reliable else None, "score": best_score, "reasons": reasons,
            "alternatives": [{"key": c["key"], "score": s} for s, _, c in ranked[:5]]}


def status_change(current: str, category: str) -> str | None:
    """New status for a linked application, or None. Never moves backwards; final states need a person."""
    target = TARGET_STATUS.get(category)
    if target is None or target == current:
        return None
    current_rank, target_rank = STATUS_RANK.get(current, 0), STATUS_RANK[target]
    if current_rank >= 9:
        return None
    if target_rank > current_rank or (current_rank == target_rank == 3):
        return target
    return None


JOB_CONTEXT_RE = re.compile(
    r"postulacion|postulaste|postular|proceso de seleccion|candidat|vacante|\bcargo\b|\bpuesto\b|oferta laboral|"
    r"reclutamiento|reclutador|seleccion de personal|recursos humanos|talento|entrevista (tecnica|laboral|de trabajo)|"
    r"\bapplication\b|\bapplied\b|\bposition\b|\brole\b|recruit|hiring|job opening|talent acquisition")


BULK_RE = re.compile(r"unsubscribe|darte de baja|darse de baja|anular (la )?suscripcion|cancelar (tu |la )?suscripcion|"
                     r"dejar de recibir|email preferences|preferencias de correo|manage (your )?(email|notification) (settings|preferences)")


def looks_bulk(body: str) -> bool:
    """Boletines y avisos masivos: traen un enlace para darse de baja (además de la cabecera List-Unsubscribe)."""
    return bool(BULK_RE.search(_normalize(body[-6000:])))


def has_job_context(subject: str, body: str) -> bool:
    """Sin vínculo con una postulación, un correo solo se revisa si habla de un proceso de selección."""
    return bool(JOB_CONTEXT_RE.search(_normalize(f"{subject}\n{body[:20_000]}")))


def from_ats(address: str) -> bool:
    domain = address.rsplit("@", 1)[-1]
    return any(d in domain for d in ATS_DOMAINS)


def excerpt(body: str) -> str:
    return body[:EXCERPT]
