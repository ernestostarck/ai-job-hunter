"""API de privacidad (fase 9): inventario de datos, retención y exportación completa."""
from datetime import datetime

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from ..core.security import require_api_token
from ..database import SessionLocal
from ..models import BackupRun
from ..services import metrics, privacy

router = APIRouter(prefix="/api/privacy", dependencies=[Depends(require_api_token)])


@router.get("/inventory")
def inventory():
    with SessionLocal() as db:
        return privacy.inventory(db)


@router.get("/backups")
def backups(limit: int = 30):
    """Estado de respaldos, verificaciones y simulacros (los registran los scripts; la API solo lee)."""
    with SessionLocal() as db:
        rows = db.query(BackupRun).order_by(BackupRun.id.desc()).limit(min(max(limit, 1), 200)).all()
        return {"summary": metrics.backups(db),
                "runs": [{"id": r.id, "created_at": r.created_at, "kind": r.kind, "status": r.status, "file_name": r.file_name,
                          "size_bytes": r.size_bytes, "alembic_version": r.alembic_version, "detail": r.detail,
                          "copied_to": bool(r.copied_to)} for r in rows]}


@router.post("/retention/run")
def retention():
    return privacy.run_retention()


@router.get("/export")
def export():
    name = f"ai-job-hunter-mis-datos-{datetime.now():%Y%m%d-%H%M}.zip"
    return Response(privacy.export_zip(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})
