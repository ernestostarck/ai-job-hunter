"""API de la fase 8: métricas del panel y reporte diario (vista previa, .eml, envío e historial)."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from ..core.config import settings
from ..core.security import require_api_token
from ..database import SessionLocal
from ..models import ReportRun
from .. import report
from ..services import metrics

router = APIRouter(prefix="/api", dependencies=[Depends(require_api_token)])


@router.get("/metrics")
def dashboard(include_sandbox: bool = False, weeks: int = Query(default=8, ge=2, le=26)):
    with SessionLocal() as db:
        data = metrics.dashboard(db, include_sandbox, weeks)
        db.commit()  # crea la fila de estado de autonomía si faltaba
        return data


@router.get("/reports/preview")
def preview(day: date | None = None):
    with SessionLocal() as db:
        data = report.build(db, day)
        db.commit()
    return {"subject": report.subject(data), "html": report.render_html(data), "text": report.render_text(data),
            "smtp_configured": report.smtp_configured(), "gmail_send": report.gmail_send_ready(),
            "channel": report.channel(), "report_time": settings.report_time}


@router.get("/reports/preview.eml")
def preview_eml(day: date | None = None):
    with SessionLocal() as db:
        data = report.build(db, day)
        db.commit()
    return Response(report.message(data).as_bytes(), media_type="message/rfc822",
                    headers={"Content-Disposition": f'attachment; filename="reporte-{data["date"]}.eml"', "Cache-Control": "no-store"})


@router.post("/reports/send-now")
def send_now():
    return report.send("manual")


@router.post("/reports/{run_id}/verify")
def verify(run_id: int):
    """Comprueba en el buzón (solo lectura) que el reporte llegó, buscándolo por su Message-ID."""
    try:
        verified = report.verify_delivery(run_id)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"No se pudo consultar Gmail ({type(exc).__name__})") from exc
    return {"verified": verified}


@router.get("/reports/history")
def history(limit: int = Query(default=30, ge=1, le=200)):
    with SessionLocal() as db:
        return [{"id": r.id, "created_at": r.created_at, "report_date": r.report_date, "trigger": r.trigger, "status": r.status,
                 "recipient": r.recipient, "error": r.error, "summary": r.summary, "channel": r.channel,
                 "verified_at": r.verified_at}
                for r in db.query(ReportRun).order_by(ReportRun.id.desc()).limit(limit)]
