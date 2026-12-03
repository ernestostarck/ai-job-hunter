"""Fase 10.3: medición de límites de tiempo, tamaño de archivos y volumen (entorno aislado ajh-accept).

Mide con datos sintéticos: evaluación y consultas con miles de ofertas, procesamiento de correos, extracción de
CV (DOCX y PDF escaneado con OCR) y los límites de tamaño que la API debe rechazar. Imprime un JSON.
"""
from __future__ import annotations

import base64
import io
import json
import random
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone

from PIL import Image, ImageDraw

BASE = "http://127.0.0.1:8000"
TOKEN = open("/run/secrets/api_token").read().strip()
OFFERS = 5000
EMAILS = 500
TECH = ["Python", "SQL", "Docker", "React", "TypeScript", "FastAPI", "Django", "Java", "AWS", "Kubernetes", "Power BI",
        "Excel", "Spark", "Airflow", "TensorFlow", "PyTorch", "Go", "Node.js", "Angular", "Git"]
TITLES = ["Desarrollador Python {lvl}", "Data Analyst {lvl}", "Backend Engineer {lvl}", "Machine Learning Engineer {lvl}",
          "Analista BI {lvl}", "Full Stack Developer {lvl}", "Ingeniero de Datos {lvl}"]
LEVELS = ["Trainee", "Junior", "Semi Senior", "Senior"]
results: dict = {"fecha": datetime.now(timezone.utc).isoformat()}


def timed(fn):
    started = time.perf_counter()
    value = fn()
    return round(time.perf_counter() - started, 3), value


def http(method, path, body=None, headers=None, timeout=300):
    request = urllib.request.Request(BASE + path, data=body, method=method, headers={"Authorization": "Bearer " + TOKEN, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except (urllib.error.URLError, ConnectionError) as error:  # 413 anticipado: el servidor cierra antes de leer
        return 413 if "reset" in str(error).lower() or "broken pipe" in str(error).lower() else 0, b""


def synthetic_offers():
    from app.database import SessionLocal
    from app.models import JobOffer
    random.seed(7)
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        for i in range(OFFERS):
            level = random.choice(LEVELS)
            tags = random.sample(TECH, 5)
            title = random.choice(TITLES).format(lvl=level) + f" #{i}"
            years = random.choice([0, 1, 2, 3, 5])
            text = (f"Buscamos {title}. Requisitos: {years} años de experiencia con {', '.join(tags)}. "
                    f"{random.choice(['Inglés intermedio deseable.', 'Inglés avanzado excluyente.', 'Español nativo.'])} "
                    f"{random.choice(['Modalidad híbrida en Santiago.', 'Trabajo remoto desde Chile.', 'Presencial en Santiago.'])} "
                    + "Responsabilidades: diseñar, implementar y mantener soluciones. " * 6)
            db.add(JobOffer(source="bench", external_id=f"b{i}", url=f"https://example.invalid/oferta/{i}", title=title[:300],
                            company=f"Empresa {i % 400}", countries=["Chile"], remote_modality=random.choice(["hybrid", "remote_local", "no_remote", "fully_remote"]),
                            seniority=level, tags=tags, requirements=text, description=None, profile_types=["software_developer", "data_analyst", "ai_engineer"],
                            matched_queries=["bench"], missing_fields=[], dedupe_key=f"bench|{i}", status="active", raw={},
                            published_at=now, first_seen_at=now, last_seen_at=now, language="es"))
            if i % 1000 == 999:
                db.commit()
        db.commit()


def bench_offers():
    from app.services.evaluation_runner import run_evaluations
    insert_s, _ = timed(synthetic_offers)
    eval_s, summary = timed(run_evaluations)
    list_s, (status, body) = timed(lambda: http("GET", "/api/offers?limit=500"))
    metrics_s, _ = timed(lambda: http("GET", "/api/metrics?include_sandbox=true"))
    report_s, _ = timed(lambda: http("GET", "/api/reports/preview"))
    results["ofertas"] = {"cantidad": OFFERS, "insercion_s": insert_s, "evaluacion_s": eval_s,
                          "evaluacion_ms_por_oferta": round(eval_s * 1000 / OFFERS, 2), "resumen_evaluacion": summary,
                          "listar_500_s": list_s, "listar_500_bytes": len(body), "metricas_s": metrics_s, "reporte_s": report_s}


def bench_emails():
    from app.database import SessionLocal
    from app.services import email_sync
    subjects = ["Tu postulación", "Newsletter semanal", "Entrevista", "Oferta especial", "Proceso de selección", "Recibo de compra"]
    bodies = ["Gracias por postular, hemos recibido tu postulación al cargo.", "Nuevos cursos disponibles. Darse de baja aquí.",
              "Te invitamos a una entrevista para el cargo de analista.", "Descuentos esta semana en tu tienda favorita.",
              "Lamentamos informarte que avanzaremos con otros candidatos.", "Gracias por tu compra, adjuntamos tu boleta."]

    def run():
        processed = 0
        with SessionLocal() as db:
            pool = email_sync.candidates(db)
            for i in range(EMAILS):
                k = i % len(subjects)
                raw = {"id": "bench" + uuid.uuid4().hex[:16], "internalDate": str(int(time.time() * 1000)),
                       "payload": {"mimeType": "text/plain", "headers": [{"name": "From", "value": f"Remitente {k} <r{k}@ejemplo{k}.cl>"},
                                                                        {"name": "Subject", "value": subjects[k]}],
                                   "body": {"data": base64.urlsafe_b64encode((bodies[k] + " " + "texto " * 300).encode()).decode()}}}
                email_sync.process(db, raw, pool)
                processed += 1
            db.commit()
        return processed
    seconds, count = timed(run)
    results["correos"] = {"cantidad": count, "total_s": seconds, "ms_por_correo": round(seconds * 1000 / count, 2)}


def bench_cv():
    from docx import Document
    from app.services import cv_extractor as cx
    document = Document()
    for i in range(60):
        document.add_paragraph(f"Empresa {i} — Desarrolladora | mar. 2020 – dic. 2021")
        document.add_paragraph("• Desarrollé APIs con Python, SQL y Docker para procesos internos de la empresa.")
    buffer = io.BytesIO()
    document.save(buffer)
    docx_s, _ = timed(lambda: cx.extract_cv(buffer.getvalue(), ".docx"))
    pages = []
    for p in range(3):  # PDF escaneado: solo imagen, obliga a usar OCR
        image = Image.new("RGB", (1240, 1754), "white")
        draw = ImageDraw.Draw(image)
        for line in range(30):
            draw.text((80, 80 + line * 50), f"EXPERIENCIA {p}-{line}: Desarrolladora Python en Empresa {line}, 2021 - 2023", fill="black")
        pages.append(image)
    pdf = io.BytesIO()
    pages[0].save(pdf, "PDF", save_all=True, append_images=pages[1:], resolution=150)
    ocr_s, extracted = timed(lambda: cx.extract_cv(pdf.getvalue(), ".pdf"))
    results["cv"] = {"docx_120_parrafos_s": docx_s, "pdf_escaneado_3_paginas_ocr_s": ocr_s,
                     "ocr": extracted.get("ocr"), "limites": {"max_bytes": 10 * 1024 * 1024, "max_paginas": cx.MAX_PAGES,
                                                              "max_paginas_ocr": cx.MAX_OCR_PAGES, "ocr_dpi": cx.OCR_DPI,
                                                              "ocr_timeout_s_por_pagina": cx.OCR_TIMEOUT_SECONDS}}


def bench_sizes():
    boundary = uuid.uuid4().hex

    def upload(size):
        content = b"%PDF-1.4\n" + b"0" * (size - 9)
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"grande.pdf\"\r\nContent-Type: application/pdf\r\n\r\n").encode() \
               + content + f"\r\n--{boundary}--\r\n".encode()
        return http("POST", "/api/cvs?profile_type=software_developer&language=es&version=limite", body,
                    {"Content-Type": f"multipart/form-data; boundary={boundary}"})[0]
    results["tamanos"] = {"cv_10_5_MB": upload(int(10.5 * 1024 * 1024)), "peticion_12_MB": upload(12 * 1024 * 1024),
                          "esperado": "413 (o conexión cerrada) en ambos"}


for name, fn in (("cv", bench_cv), ("tamanos", bench_sizes), ("ofertas", bench_offers), ("correos", bench_emails)):
    try:
        fn()
    except Exception as exc:
        results[name] = {"error": f"{type(exc).__name__}: {exc}"}
print(json.dumps({"benchmark": results}, ensure_ascii=False, default=str))
