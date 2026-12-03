"""Pilot ATS: a controlled job board with a candidate application API.

It lets the system exercise automated submission end to end (form schema, validation, attachments,
idempotency, retries and verifiable receipts) without touching any real employer: per AI-JOB-HUNTER.md
the first submissions are tested only in controlled forms. It runs as its own container on the internal
Docker network, has no internet access and stores applications in its own volume.

Fault injection is per job so every branch of the submission state machine can be exercised:
- PILOT-FLAKY answers 503 to the first attempt of every idempotency key (transient error, retry).
- PILOT-LOST stores the application and then answers too late (the client times out: uncertain result).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

DATA = Path(os.environ.get("PILOT_DATA_DIR", "/data"))
LOST_DELAY_SECONDS = float(os.environ.get("PILOT_LOST_DELAY_SECONDS", "15"))
RATE_LIMIT_PER_MINUTE = int(os.environ.get("PILOT_RATE_LIMIT_PER_MINUTE", "6"))
MAX_FILE_BYTES = 5 * 1024 * 1024
KEY_RE = re.compile(r"^[A-Za-z0-9-]{16,64}$")
COMPANY = "Empresa Piloto (sandbox)"

JOBS = {
    "PILOT-PY-JR": {
        "title": "Desarrollador/a Python Junior (piloto)", "location": "Santiago, Chile", "workplace": "hybrid",
        "description": "Buscamos desarrollador/a Python junior para construir APIs con FastAPI y PostgreSQL. "
                       "Requisitos: 1 año de experiencia con Python, SQL, Git y Docker. Deseable React y TypeScript. "
                       "Inglés intermedio deseable. Modalidad híbrida en Santiago.",
    },
    "PILOT-DATA-JR": {
        "title": "Analista de Datos Junior (piloto)", "location": "Santiago, Chile", "workplace": "remote_local",
        "description": "Analista de datos junior para reportería y dashboards. Requisitos: SQL, Python, Excel y Power BI. "
                       "1 año de experiencia en análisis de datos. Trabajo remoto desde Chile.",
    },
    "PILOT-FLAKY": {
        "title": "Desarrollador Full Stack Trainee (piloto · falla transitoria)", "location": "Santiago, Chile",
        "workplace": "hybrid", "fault": "transient",
        "description": "Práctica de desarrollo full stack con Python, JavaScript, React y SQL. Sin experiencia previa requerida. "
                       "Este aviso del piloto responde 503 al primer intento para probar los reintentos.",
    },
    "PILOT-LOST": {
        "title": "Machine Learning Engineer Junior (piloto · respuesta perdida)", "location": "Santiago, Chile",
        "workplace": "hybrid", "fault": "lost_response",
        "description": "Machine learning engineer junior: Python, scikit-learn, SQL y despliegue con Docker. 1 año de experiencia. "
                       "Este aviso del piloto registra la postulación y responde tarde para probar la conciliación.",
    },
}
FORM = [
    {"name": "first_name", "label": "Nombre", "type": "text", "required": True, "max_length": 100},
    {"name": "last_name", "label": "Apellidos", "type": "text", "required": True, "max_length": 100},
    {"name": "email", "label": "Correo electrónico", "type": "email", "required": True, "max_length": 200},
    {"name": "phone", "label": "Teléfono", "type": "tel", "required": True, "max_length": 40},
    {"name": "linkedin", "label": "Perfil de LinkedIn", "type": "url", "required": False, "max_length": 300},
    {"name": "github", "label": "GitHub", "type": "url", "required": False, "max_length": 300},
    {"name": "resume", "label": "Currículum (PDF o DOCX)", "type": "file", "required": True,
     "accept": [".pdf", ".docx"], "max_bytes": MAX_FILE_BYTES},
    {"name": "cover_letter", "label": "Carta de presentación", "type": "file", "required": False,
     "accept": [".pdf", ".docx"], "max_bytes": MAX_FILE_BYTES},
    {"name": "q_salary", "label": "¿Cuál es tu pretensión de renta líquida mensual (CLP)?", "type": "text",
     "required": True, "max_length": 200},
    {"name": "q_availability", "label": "¿Cuál es tu disponibilidad para comenzar?", "type": "select", "required": True,
     "options": ["Inmediata", "2 semanas", "1 mes", "Más de 1 mes"]},
    {"name": "q_motivation", "label": "¿Por qué te interesa este cargo?", "type": "textarea", "required": True,
     "max_length": 2000},
    {"name": "consent_data", "label": "Acepto que Empresa Piloto trate mis datos personales solo para este proceso de selección.",
     "type": "checkbox", "required": True, "consent": True},
]
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
TEL_RE = re.compile(r"^\+?[0-9 ()-]{7,20}$")

app = FastAPI(title="Pilot ATS (sandbox)", docs_url=None, redoc_url=None, openapi_url=None)
_lock = threading.Lock()
_requests: list[float] = []


def _db() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATA / "pilot.db", check_same_thread=False, isolation_level=None)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("""CREATE TABLE IF NOT EXISTS applications (
        receipt_id TEXT PRIMARY KEY, idempotency_key TEXT UNIQUE NOT NULL, job_id TEXT NOT NULL,
        payload_sha256 TEXT NOT NULL, received_at TEXT NOT NULL, body TEXT NOT NULL)""")
    connection.execute("CREATE TABLE IF NOT EXISTS attempts (idempotency_key TEXT PRIMARY KEY, count INTEGER NOT NULL)")
    return connection


_conn = _db()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _receipt(row) -> dict:
    return json.loads(row[0])


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/jobs")
def jobs():
    return [{"id": job_id, "company": COMPANY, "title": job["title"], "location": job["location"],
             "workplace": job["workplace"], "description": job["description"],
             "url": f"https://pilot-ats.invalid/jobs/{job_id}"} for job_id, job in JOBS.items()]


@app.get("/jobs/{job_id}/form")
def form(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(status_code=404, detail="job not found")
    return {"job_id": job_id, "fields": FORM}


def _validate(values: dict, files: dict) -> list[str]:
    errors = []
    known = {field["name"] for field in FORM}
    errors += [f"{name}: unknown field" for name in list(values) + list(files) if name not in known]
    for field in FORM:
        name, kind = field["name"], field["type"]
        if kind == "file":
            item = files.get(name)
            if item is None:
                if field["required"]:
                    errors.append(f"{name}: required")
                continue
            filename, content = item
            if not any(filename.lower().endswith(ext) for ext in field["accept"]):
                errors.append(f"{name}: file type not accepted")
            if len(content) > field["max_bytes"] or not content:
                errors.append(f"{name}: invalid size")
            continue
        value = (values.get(name) or "").strip()
        if not value:
            if field["required"]:
                errors.append(f"{name}: required")
            continue
        if len(value) > field.get("max_length", 4000):
            errors.append(f"{name}: too long")
        if kind == "email" and not EMAIL_RE.match(value):
            errors.append(f"{name}: invalid email")
        if kind == "tel" and not TEL_RE.match(value):
            errors.append(f"{name}: invalid phone")
        if kind == "url" and not value.startswith("https://"):
            errors.append(f"{name}: invalid url")
        if kind == "select" and value not in field["options"]:
            errors.append(f"{name}: invalid option")
        if kind == "checkbox" and value != "true":
            errors.append(f"{name}: must be accepted")
    return errors


def _rate_limited() -> bool:
    now = time.monotonic()
    with _lock:
        _requests[:] = [t for t in _requests if now - t < 60]
        if len(_requests) >= RATE_LIMIT_PER_MINUTE:
            return True
        _requests.append(now)
    return False


@app.post("/jobs/{job_id}/applications")
async def apply(job_id: str, request: Request):
    job = JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    key = request.headers.get("Idempotency-Key", "")
    if not KEY_RE.match(key):
        raise HTTPException(status_code=400, detail="Idempotency-Key header required")
    if _rate_limited():
        return JSONResponse(status_code=429, content={"detail": "rate limited"}, headers={"Retry-After": "60"})

    form_data = await request.form(max_files=4, max_fields=30, max_part_size=64 * 1024)
    values, files = {}, {}
    for name, value in form_data.multi_items():
        if hasattr(value, "read"):
            content = await value.read(MAX_FILE_BYTES + 1)
            files[name] = (Path(value.filename or "file").name, content)
        else:
            values[name] = str(value)
    attachments = [{"field": name, "filename": filename, "size": len(content),
                    "sha256": hashlib.sha256(content).hexdigest()} for name, (filename, content) in sorted(files.items())]
    payload_sha256 = hashlib.sha256(json.dumps({"values": values, "files": attachments}, sort_keys=True).encode()).hexdigest()

    existing = _conn.execute("SELECT body, payload_sha256 FROM applications WHERE idempotency_key = ?", (key,)).fetchone()
    if existing:
        if existing[1] != payload_sha256:
            raise HTTPException(status_code=409, detail="Idempotency-Key reused with a different payload")
        return JSONResponse(status_code=200, content=_receipt(existing))

    if job.get("fault") == "transient":
        with _lock:
            row = _conn.execute("SELECT count FROM attempts WHERE idempotency_key = ?", (key,)).fetchone()
            _conn.execute("INSERT INTO attempts VALUES (?, 1) ON CONFLICT(idempotency_key) DO UPDATE SET count = count + 1", (key,))
        if row is None:
            return JSONResponse(status_code=503, content={"detail": "temporarily unavailable"}, headers={"Retry-After": "5"})

    errors = _validate(values, files)
    if errors:
        return JSONResponse(status_code=422, content={"detail": "validation failed", "errors": errors})

    receipt_id = "PIL-" + uuid.uuid4().hex[:12].upper()
    folder = DATA / "files" / receipt_id
    folder.mkdir(parents=True, exist_ok=True)
    for name, (filename, content) in files.items():
        (folder / f"{name}{Path(filename).suffix.lower()}").write_bytes(content)
    receipt = {"receipt_id": receipt_id, "status": "received", "job_id": job_id, "company": COMPANY,
               "received_at": _now(), "idempotency_key": key, "fields_received": sorted(values),
               "attachments": attachments}
    with _lock:
        try:
            _conn.execute("INSERT INTO applications VALUES (?, ?, ?, ?, ?, ?)",
                          (receipt_id, key, job_id, payload_sha256, receipt["received_at"], json.dumps(receipt)))
        except sqlite3.IntegrityError:  # concurrent duplicate with the same key
            row = _conn.execute("SELECT body FROM applications WHERE idempotency_key = ?", (key,)).fetchone()
            return JSONResponse(status_code=200, content=_receipt(row))
    if job.get("fault") == "lost_response":
        await asyncio.sleep(LOST_DELAY_SECONDS)
    return JSONResponse(status_code=201, content=receipt)


@app.get("/applications")
def lookup(idempotency_key: str):
    row = _conn.execute("SELECT body FROM applications WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="no application for this key")
    return _receipt(row)


@app.get("/applications/{receipt_id}")
def receipt(receipt_id: str):
    row = _conn.execute("SELECT body FROM applications WHERE receipt_id = ?", (receipt_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="receipt not found")
    return _receipt(row)
