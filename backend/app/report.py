"""Fase 8.5: reporte diario por correo.

Resume el día: postulaciones enviadas, cambios de estado, correos detectados, ofertas aptas nuevas, lo que
espera tu acción y el estado de los procesos automáticos. Se genera en HTML (sin imágenes ni scripts; todo texto
externo se escapa) y en texto plano. Cada envío o intento queda en report_runs; el envío programado no se repite
si ya salió ese día. La vista previa y el .eml funcionan sin SMTP.
"""
from __future__ import annotations

import html
import smtplib
import ssl
from collections import Counter
from datetime import date, datetime, time, timedelta
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from .core.config import settings
from .database import SessionLocal
from .models import Application, ApplicationEvent, EmailMessage as Mail, JobEvaluation, JobOffer, ReportRun
from .services import metrics
from .services.email_agent import CATEGORY_LABELS

STATUS_LABELS = {"submitted": "Postulada", "in_review": "En revisión", "technical_test": "Evaluación técnica",
                 "interview": "Entrevista", "rejected": "Rechazada", "offer_received": "Oferta recibida", "withdrawn": "Retirada",
                 "discovered": "Descubierta", "evaluated": "Evaluada", "prepared": "Preparada"}
PENDING_LABELS = {"email_alerts": "Alertas de correo sin atender", "email_pending": "Correos por revisar",
                  "assisted_ready": "Envíos asistidos sin comprobante", "submissions_uncertain": "Envíos inciertos o en reintento",
                  "packages_draft": "Postulaciones en borrador", "packages_approved_unsent": "Aprobadas sin enviar",
                  "policy_queue": "Ofertas que requieren tu decisión",
                  "followups": "Postulaciones sin respuesta para hacer seguimiento"}


def _bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=metrics.zone())
    return start, start + timedelta(days=1)


def build(db, day: date | None = None) -> dict:
    day = day or datetime.now(metrics.zone()).date()
    start, end = _bounds(day)
    sent = db.query(Application).filter(Application.submitted_at >= start, Application.submitted_at < end).order_by(Application.submitted_at).all()
    apps = {a.id: a for a in db.query(Application).all()}
    changes = [e for e in db.query(ApplicationEvent).filter(ApplicationEvent.occurred_at >= start, ApplicationEvent.occurred_at < end)
               .order_by(ApplicationEvent.id) if e.from_status and e.from_status != e.to_status]
    mails = db.query(Mail).filter(Mail.processed_at >= start, Mail.processed_at < end, Mail.state != "ignored").order_by(Mail.received_at).all()
    new_offers = (db.query(JobOffer, JobEvaluation).join(JobEvaluation, JobEvaluation.offer_id == JobOffer.id)
                  .filter(JobOffer.first_seen_at >= start, JobOffer.first_seen_at < end, JobOffer.source != "pilot",
                          JobOffer.status == "active", JobEvaluation.decision == "apta")
                  .order_by(JobEvaluation.score.desc()).limit(8).all())
    board = metrics.dashboard(db)
    return {
        "date": day.isoformat(),
        "sent": [{"company": a.company, "role": a.role, "url": a.job_url, "sandbox": metrics.is_sandbox(a),
                  "at": a.submitted_at.astimezone(metrics.zone()).strftime("%H:%M")} for a in sent],
        "changes": [{"company": apps[e.application_id].company, "role": apps[e.application_id].role,
                     "from": STATUS_LABELS.get(e.from_status, e.from_status), "to": STATUS_LABELS.get(e.to_status, e.to_status),
                     "source": {"email": "correo", "user": "tú", "submission": "envío"}.get(e.source, e.source)}
                    for e in changes if e.application_id in apps],
        "mail_counts": dict(Counter(CATEGORY_LABELS.get(m.category, m.category) for m in mails)),
        "mail_alerts": [{"subject": m.subject, "from": m.from_name or m.from_address, "category": CATEGORY_LABELS.get(m.category, m.category)}
                        for m in mails if m.needs_action and not m.reviewed_at][:10],
        "new_offers": [{"title": o.title, "company": o.company, "score": e.score, "url": o.url} for o, e in new_offers],
        "followups": metrics.followups(db),
        "pending": board["pending"], "health": board["health"], "kpis": board["kpis"],
    }


# ---------------------------------------------------------------- formato

def _pct(value) -> str:
    return "—" if value is None else f"{round(value * 100)} %"


def subject(data: dict) -> str:
    real = [s for s in data["sent"] if not s["sandbox"]]
    alerts = data["pending"]["email_alerts"]
    return (f"AI Job Hunter · {datetime.fromisoformat(data['date']):%d-%m-%Y} · {len(real)} enviadas"
            + (f" · {alerts} alertas" if alerts else ""))


def _health_lines(health: dict) -> list[tuple[bool, str]]:
    d, g, a = health["discovery"], health["gmail"], health["autonomy"]
    return [
        (d["ok"], f"Búsqueda de ofertas: {d['status'] or 'sin ejecuciones'}"),
        (g["ok"], f"Gmail: {g['status']}" + (f" (última sincronización {g['last_sync_status']})" if g["last_sync_status"] else "")),
        (a["ok"], f"Autonomía: modo {a['mode']}" + (f" · DETENIDA: {a['paused_reason']}" if a["paused"] else "")),
        _backup_line(health.get("backup")),
        (bool(health["report"].get("ok")), "Envío del reporte: " + ("SMTP" if health["report"].get("smtp_configured") else
                                                                    "Gmail (solo envío)" if health["report"].get("gmail_send") else "sin canal")),
    ]


def _backup_line(backup: dict | None) -> tuple[bool, str]:
    if not backup:
        return False, "Respaldos: sin información"
    last = backup.get("last_backup")
    text = "Respaldos: " + (f"último {last['at']:%d-%m %H:%M}" if last else "ninguno correcto")
    if not backup["check_ok"]:
        text += " · sin verificación reciente"
    if backup["failed"]:
        text += " · último intento fallido: " + ", ".join(backup["failed"])
    return backup["ok"], text


def render_text(data: dict) -> str:
    out = [subject(data), ""]
    out.append(f"POSTULACIONES ENVIADAS HOY ({len(data['sent'])})")
    out += [f"- {s['at']} {s['company']} — {s['role']}{' [sandbox]' if s['sandbox'] else ''}" for s in data["sent"]] or ["- Ninguna"]
    out += ["", f"CAMBIOS DE ESTADO ({len(data['changes'])})"]
    out += [f"- {c['company']} — {c['role']}: {c['from']} → {c['to']} ({c['source']})" for c in data["changes"]] or ["- Ninguno"]
    out += ["", "CORREOS DE POSTULACIONES"]
    out += [f"- {k}: {v}" for k, v in data["mail_counts"].items()] or ["- Ninguno"]
    out += [f"  ! {m['category']}: {m['subject']} ({m['from']})" for m in data["mail_alerts"]]
    out += ["", "OFERTAS APTAS NUEVAS"]
    out += [f"- {o['score']} · {o['title']} — {o['company']} {o['url']}" for o in data["new_offers"]] or ["- Ninguna"]
    out += ["", f"SIN RESPUESTA HACE MÁS DE {settings.followup_days} DÍAS ({len(data['followups'])})"]
    out += [f"- {f['company']} — {f['role']}: {f['days']} días" for f in data["followups"][:10]] or ["- Ninguna"]
    out += ["", "ESPERA TU ACCIÓN"]
    out += [f"- {PENDING_LABELS[k]}: {v}" for k, v in data["pending"].items() if v] or ["- Nada pendiente"]
    k = data["kpis"]
    out += ["", f"INDICADORES: {k['submitted']} enviadas · respuesta {_pct(k['response_rate'])} · entrevista o prueba {_pct(k['interview_rate'])}"
            f" · {k['offers_received']} ofertas recibidas", "", "ESTADO DEL SISTEMA"]
    out += [f"- {'OK' if ok else 'REVISAR'} · {text}" for ok, text in _health_lines(data["health"])]
    out += ["", "Reporte generado localmente por AI Job Hunter."]
    return "\n".join(out)


def _link(url: str | None, text: str) -> str:
    safe = html.escape(text)
    if url and url.startswith("https://") and "pilot-ats.invalid" not in url:
        return f'<a href="{html.escape(url, quote=True)}" style="color:#3647c4">{safe}</a>'
    return safe


def render_html(data: dict) -> str:
    e = html.escape
    cell = "padding:6px 8px;border-top:1px solid #e4e7ee;vertical-align:top"
    td = f'style="{cell}"'

    def section(title: str, rows: list[str], empty: str) -> str:
        body = "".join(rows) if rows else f'<tr><td style="{cell};color:#7a8296">{e(empty)}</td></tr>'
        return f'<h2 style="font-size:15px;margin:22px 0 6px">{e(title)}</h2><table style="width:100%;border-collapse:collapse;font-size:13px">{body}</table>'

    k = data["kpis"]
    tiles = "".join(f'<td style="padding:10px;background:#f4f5f8;border-radius:8px;text-align:center"><div style="font-size:20px;font-weight:700">{e(str(v))}</div>'
                    f'<div style="font-size:11px;color:#7a8296">{e(label)}</div></td><td style="width:8px"></td>'
                    for label, v in (("Enviadas (total)", k["submitted"]), ("Tasa de respuesta", _pct(k["response_rate"])),
                                     ("Entrevista o prueba", _pct(k["interview_rate"])), ("Ofertas recibidas", k["offers_received"])))
    parts = [
        f'<h1 style="font-size:18px;margin:0 0 4px">{e(subject(data))}</h1>',
        f'<table style="width:100%;border-collapse:separate;margin:12px 0"><tr>{tiles}</tr></table>',
        section(f"Postulaciones enviadas hoy ({len(data['sent'])})",
                [f'<tr><td {td}>{e(s["at"])}</td><td {td}>{_link(s["url"], s["role"])}<br><span style="color:#7a8296">{e(s["company"])}'
                 f'{" · sandbox" if s["sandbox"] else ""}</span></td></tr>' for s in data["sent"]], "Ninguna"),
        section(f"Cambios de estado ({len(data['changes'])})",
                [f'<tr><td {td}><b>{e(c["company"])}</b> — {e(c["role"])}</td><td {td}>{e(c["from"])} → <b>{e(c["to"])}</b><br>'
                 f'<span style="color:#7a8296">{e(c["source"])}</span></td></tr>' for c in data["changes"]], "Ninguno"),
        section("Correos de postulaciones",
                [f'<tr><td {td}>{e(name)}</td><td {td}>{count}</td></tr>' for name, count in data["mail_counts"].items()]
                + [f'<tr><td colspan="2" style="{cell};color:#8a5a12">! {e(m["category"])}: {e(m["subject"] or "")} ({e(m["from"] or "")})</td></tr>'
                   for m in data["mail_alerts"]], "Ninguno"),
        section("Ofertas aptas nuevas",
                [f'<tr><td {td}><b>{o["score"]}</b></td><td {td}>{_link(o["url"], o["title"])}<br><span style="color:#7a8296">{e(o["company"] or "")}</span></td></tr>'
                 for o in data["new_offers"]], "Ninguna"),
        section(f"Sin respuesta hace más de {settings.followup_days} días ({len(data['followups'])})",
                [f'<tr><td {td}>{_link(f["url"], f["role"])}<br><span style="color:#7a8296">{e(f["company"])}</span></td>'
                 f'<td {td}>{f["days"]} días</td></tr>' for f in data["followups"][:10]], "Ninguna"),
        section("Espera tu acción", [f'<tr><td {td}>{e(PENDING_LABELS[key])}</td><td {td}><b>{v}</b></td></tr>'
                                     for key, v in data["pending"].items() if v], "Nada pendiente"),
        section("Estado del sistema", [f'<tr><td style="{cell};color:{"#1f7a55" if ok else "#b4372f"}">{"OK" if ok else "REVISAR"}</td><td {td}>{e(text)}</td></tr>'
                                       for ok, text in _health_lines(data["health"])], ""),
        '<p style="font-size:11px;color:#7a8296;margin-top:22px">Reporte generado localmente por AI Job Hunter.</p>',
    ]
    return ('<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="color-scheme" content="light"></head>'
            '<body style="margin:0;padding:24px;background:#fff;color:#141a2a;font-family:Segoe UI,Arial,sans-serif">'
            f'<div style="max-width:680px;margin:0 auto">{"".join(parts)}</div></body></html>')


def message(data: dict) -> EmailMessage:
    mail = EmailMessage()
    mail["Subject"] = subject(data)
    mail["From"] = settings.smtp_from or settings.smtp_user or "ai-job-hunter@localhost"
    mail["To"] = settings.report_to
    mail["Date"] = formatdate(localtime=True)
    mail["Message-ID"] = make_msgid(domain="ai-job-hunter.local")
    # Gmail reemplaza el Message-ID al enviar por su API: esta cabecera identifica el reporte en el buzón.
    mail["X-AI-Job-Hunter"] = "daily-report"
    mail.set_content(render_text(data))
    mail.add_alternative(render_html(data), subtype="html")
    return mail


def _mask(address: str) -> str:
    user, _, domain = address.partition("@")
    return f"{user[:1]}***@{domain}" if domain else "***"


# ---------------------------------------------------------------- envío

def smtp_configured() -> bool:
    return bool(settings.smtp_host and settings.smtp_user and settings.smtp_password and settings.report_to)


def gmail_send_ready() -> bool:
    from .services import email_sync
    return email_sync.integration_status("send") == "connected"


def channel() -> str | None:
    """SMTP si está configurado; si no, la API de Gmail con el permiso de solo envío. Sin REPORT_TO no hay canal."""
    if not settings.report_to:
        return None
    if smtp_configured():
        return "smtp"
    if gmail_send_ready():
        return "gmail_api"
    return None


def _deliver(mail: EmailMessage, via: str) -> str:
    """Envía y devuelve la referencia para verificar la recepción."""
    if via == "smtp":
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
            smtp.starttls(context=ssl.create_default_context())  # verifica el certificado del servidor
            smtp.login(settings.smtp_user, settings.smtp_password.get_secret_value())
            smtp.send_message(mail)
        return mail["Message-ID"]
    from .services import email_sync, gmail_client
    # El permiso de envío se usa solo para el reporte y solo hacia REPORT_TO.
    if mail["To"] != settings.report_to:
        raise gmail_client.GmailError("Destinatario no permitido")
    sent = gmail_client.send_raw(email_sync.send_access_token(), mail.as_bytes())
    return f"gmail:{sent.get('id', '')}"


def send(trigger: str = "schedule", day: date | None = None) -> dict:
    """trigger: schedule (no se repite si ya salió hoy) | manual."""
    from .services.gmail_client import GmailError
    with SessionLocal() as db:
        data = build(db, day)
        summary = {"sent": len(data["sent"]), "changes": len(data["changes"]), "alerts": data["pending"]["email_alerts"],
                   "followups": len(data["followups"])}
        run = ReportRun(report_date=date.fromisoformat(data["date"]), trigger=trigger, recipient=_mask(settings.report_to),
                        summary=summary, channel=channel())
        if trigger == "schedule" and db.query(ReportRun.id).filter_by(report_date=run.report_date, status="sent").first():
            run.status, run.error = "skipped", "Ya se envió el reporte de este día"
        elif not settings.report_to:
            run.status, run.error = "failed", "Falta el destinatario: define REPORT_TO en .env"
        elif run.channel is None:
            run.status = "failed"
            run.error = "Sin canal de envío: configura SMTP o autoriza el envío con Gmail"
        else:
            mail = message(data)
            try:
                run.message_id = _deliver(mail, run.channel)[:300]
                run.status = "sent"
            except (smtplib.SMTPException, OSError, GmailError) as exc:
                run.status, run.error = "failed", f"{type(exc).__name__}: {str(exc)[:200]}"
        db.add(run)
        db.commit()
        return {"status": run.status, "error": run.error, "channel": run.channel, "id": run.id, **summary}


def verify_delivery(run_id: int) -> bool:
    """Confirma con el permiso de lectura que el reporte llegó a la bandeja de entrada.

    Gmail API: el mensaje enviado (id devuelto por Gmail) debe tener la etiqueta INBOX.
    SMTP: se busca por su Message-ID."""
    from .services import email_sync, gmail_client
    with SessionLocal() as db:
        run = db.get(ReportRun, run_id)
        if run is None or run.status != "sent" or not run.message_id:
            return False
        if run.verified_at:
            return True
        message_id = run.message_id.strip("<>")
    token = email_sync.read_access_token()
    if token is None:
        return False
    if message_id.startswith("gmail:"):
        gmail_id = message_id.split(":", 1)[1]
        try:
            labels = gmail_client._get(f"/messages/{gmail_id}", token, {"format": "minimal"}).get("labelIds") or [] if gmail_id.isalnum() else []
        except gmail_client.GmailError:
            labels = []
        found = "INBOX" in labels
    else:
        found = bool(gmail_client.list_message_ids(token, f"rfc822msgid:{message_id}", 1))
    if found:
        with SessionLocal() as db:
            db.get(ReportRun, run_id).verified_at = datetime.now(metrics.zone())
            db.commit()
    return bool(found)


def verify_pending_deliveries() -> None:
    """Cada sincronización de Gmail revisa los reportes enviados en las últimas 48 h aún sin verificar."""
    since = datetime.now(metrics.zone()) - timedelta(hours=48)
    with SessionLocal() as db:
        ids = [r.id for r in db.query(ReportRun).filter(ReportRun.status == "sent", ReportRun.verified_at.is_(None),
                                                        ReportRun.message_id.isnot(None), ReportRun.created_at >= since)]
    for run_id in ids:
        verify_delivery(run_id)


def send_daily_report() -> dict:
    """Tarea programada (REPORT_TIME)."""
    return send("schedule")
