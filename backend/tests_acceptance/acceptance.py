"""Fase 10.2: prueba de aceptación del flujo completo con datos controlados (entorno aislado ajh-accept).

Recorre: CV -> extracción -> búsqueda -> evaluación -> paquete -> aprobación -> envío (ATS piloto) -> reintento ->
correo de la empresa -> cambio de estado -> política autónoma -> parada de emergencia -> métricas -> reporte ->
privacidad -> auditoría. Imprime un resumen JSON (una línea por paso) y termina con código 1 si algún paso falla.
"""
from __future__ import annotations

import base64
import io
import json
import sys
import time
import traceback
import urllib.error
import urllib.request
import uuid
import zipfile
from datetime import datetime, timezone

from docx import Document

BASE = "http://127.0.0.1:8000"
TOKEN = open("/run/secrets/api_token").read().strip()
RESULTS: list[dict] = []
STATE: dict = {}

CV_LINES = """VALENTINA PRUEBA
DESARROLLADORA PYTHON
+56 9 1111 2222 | valentina.prueba@example.com | LinkedIn: linkedin.com/in/valentina-prueba
RESUMEN PROFESIONAL
Desarrolladora de software con experiencia construyendo APIs y aplicaciones web.
EXPERIENCIA PROFESIONAL
Empresa Uno — Desarrolladora Python  |  mar. 2023 – Actualidad
• Desarrollé APIs REST con FastAPI y PostgreSQL para sistemas internos.
• Implementé contenedores con Docker y control de versiones con Git.
Empresa Dos — Analista de datos  |  ene. 2022 – feb. 2023
• Construí reportes con SQL, Excel y Power BI.
COMPETENCIAS TÉCNICAS
• Programación: Python, SQL, JavaScript, TypeScript
• Frameworks: FastAPI, React
• Herramientas: Git, Docker, Power BI, Excel
PROYECTOS DESTACADOS
Proyecto Uno — Plataforma de seguimiento: API con FastAPI, PostgreSQL y Docker para gestionar solicitudes.
EDUCACIÓN
Ingeniería Civil en Informática — Universidad de Prueba (2022)
CERTIFICACIONES E IDIOMAS
Español nativo | Inglés intermedio
""".splitlines()
ANSWERS = {"q_salary": "A convenir (prueba de aceptación)", "q_availability": "Inmediata",
           "q_motivation": "Me interesa construir APIs con Python en un equipo que valora la calidad."}


def call(method, path, body=None, headers=None, raw=False, timeout=120):
    data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
    request = urllib.request.Request(BASE + path, data=data, method=method,
                                     headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            content = response.read()
            return response.status, content if raw else json.loads(content or b"null")
    except urllib.error.HTTPError as error:
        content = error.read()
        try:
            return error.code, json.loads(content or b"null")
        except ValueError:
            return error.code, content


def step(name):
    def decorator(fn):
        started = time.perf_counter()
        try:
            detail = fn()
            RESULTS.append({"paso": name, "ok": True, "segundos": round(time.perf_counter() - started, 2), "detalle": detail})
        except Exception as exc:
            RESULTS.append({"paso": name, "ok": False, "segundos": round(time.perf_counter() - started, 2),
                            "detalle": f"{type(exc).__name__}: {exc}", "traza": traceback.format_exc()[-600:]})
        return fn
    return decorator


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def offer(external_id):
    status, offers = call("GET", "/api/offers?limit=500")
    return next(o for o in offers if o["external_id"] == external_id)


def approved_package(external_id):
    item = offer(external_id)
    status, package = call("POST", f"/api/packages/prepare/{item['id']}")
    check(status == 200, f"preparar: {status} {package}")
    status, preview = call("POST", f"/api/submissions/preview/{package['id']}")
    check(status == 200, f"vista previa: {preview}")
    status, package = call("GET", f"/api/packages/{package['id']}")
    answers = [{"question": a["question"], "answer": a["answer"] or ANSWERS.get(a.get("field"), "Respuesta de prueba")} for a in package["answers"]]
    status, package = call("PATCH", f"/api/packages/{package['id']}", {"answers": answers})
    check(status == 200, f"respuestas: {package}")
    check(package["validation_errors"] == 0, f"validación factual: {package['validation']}")
    status, package = call("PATCH", f"/api/packages/{package['id']}", {"status": "approved"})
    check(status == 200, f"aprobar: {package}")
    return package, preview


@step("1. Carga del CV y extracción automática")
def _():
    document = Document()
    for line in CV_LINES:
        document.add_paragraph(line)
    buffer = io.BytesIO()
    document.save(buffer)
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"cv-prueba.docx\"\r\n"
            "Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n").encode() + buffer.getvalue() + f"\r\n--{boundary}--\r\n".encode()
    started = time.perf_counter()
    status, cv = call("POST", "/api/cvs?profile_type=software_developer&language=es&version=aceptacion", body,
                      {"Content-Type": f"multipart/form-data; boundary={boundary}"})
    STATE["extraction_seconds"] = round(time.perf_counter() - started, 2)
    check(status == 201, f"subida: {status} {cv}")
    # Segundo CV (perfil Data Analyst), como hace la persona con sus tres CV: los datos se fusionan sin duplicar.
    second = Document()
    for line in CV_LINES:
        second.add_paragraph("ANALISTA DE DATOS" if line == "DESARROLLADORA PYTHON" else line)
    data = io.BytesIO()
    second.save(data)
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"cv-datos.docx\"\r\n"
            "Content-Type: application/vnd.openxmlformats-officedocument.wordprocessingml.document\r\n\r\n").encode() + data.getvalue() + f"\r\n--{boundary}--\r\n".encode()
    status, cv = call("POST", "/api/cvs?profile_type=data_analyst&language=es&version=aceptacion", body,
                      {"Content-Type": f"multipart/form-data; boundary={boundary}"})
    check(status == 201, f"segundo CV: {status} {cv}")
    status, facts = call("GET", "/api/profile/verified-facts")
    experiences, skills = facts.get("experiences", []), facts.get("skills", [])
    check(len(experiences) >= 2, f"experiencias verificadas: {len(experiences)}")
    check(len(skills) >= 8, f"competencias verificadas: {len(skills)}")
    status, profile = call("GET", "/api/profile")
    check(profile["full_name"] == "VALENTINA PRUEBA", f"nombre: {profile['full_name']}")
    return f"{len(experiences)} experiencias y {len(skills)} competencias verificadas en {STATE['extraction_seconds']} s"


@step("2. Búsqueda y evaluación de ofertas")
def _():
    status, result = call("POST", "/api/offers/discover")
    check(result.get("pilot", {}).get("status") == "ok", f"descubrimiento: {result}")
    target = offer("PILOT-PY-JR")
    check(target["evaluation"] and target["evaluation"]["decision"] == "apta", f"evaluación: {target['evaluation']}")
    return f"{result['pilot']['offers_seen']} ofertas del piloto; Python Junior: {target['evaluation']['score']} ({target['evaluation']['decision']})"


@step("3. Paquete: preparación, preguntas del formulario, validación y aprobación")
def _():
    package, preview = approved_package("PILOT-PY-JR")
    STATE["package_py"] = package
    check(len(preview["questions_added"]) == 3, f"preguntas agregadas: {preview['questions_added']}")
    return f"paquete #{package['id']} aprobado; {len(preview['questions_added'])} preguntas del formulario respondidas"


@step("4. Envío autorizado con consentimiento explícito y comprobante verificado")
def _():
    package = STATE["package_py"]
    status, refused = call("POST", "/api/submissions", {"package_id": package["id"], "confirm": True, "consents": []})
    check(status == 409 and "consentimiento" in str(refused), "debe exigir el consentimiento")
    status, submission = call("POST", "/api/submissions", {"package_id": package["id"], "confirm": True, "consents": ["consent_data"]})
    check(status == 201 and submission["state"] == "confirmed", f"envío: {submission}")
    check(submission["receipt"]["verification"] == "receipt+attachments", "comprobante sin verificar")
    STATE["receipt"] = submission["receipt"]["receipt_id"]
    STATE["application_id"] = submission["application_id"]
    status, again = call("POST", "/api/submissions", {"package_id": package["id"], "confirm": True, "consents": ["consent_data"]})
    check(status == 409, "un segundo envío a la misma oferta debe rechazarse")
    return f"comprobante {STATE['receipt']}; duplicado rechazado"


@step("5. Falla transitoria: reintento con la misma clave")
def _():
    package, _ = approved_package("PILOT-FLAKY")
    status, submission = call("POST", "/api/submissions", {"package_id": package["id"], "confirm": True, "consents": ["consent_data"]})
    check(submission["state"] == "retry_wait", f"estado tras 503: {submission['state']}")
    status, submission = call("POST", f"/api/submissions/{submission['id']}/retry")
    check(submission["state"] == "confirmed" and submission["attempts"] == 2, f"reintento: {submission['state']} {submission['attempts']}")
    return "503 -> reintento -> confirmado (2 intentos, misma clave)"


@step("6. Correo de la empresa: vinculación y cambio de estado")
def _():
    from app.database import SessionLocal
    from app.models import Application, ApplicationEvent
    from app.services import email_sync
    body = (f"Hola Valentina,\n\nGracias por tu postulación al cargo Desarrollador/a Python Junior (piloto). "
            f"Nos gustaría invitarte a una entrevista. Tu código de postulación es {STATE['receipt']}.\n\nEquipo de Empresa Piloto")
    raw = {"id": "acept" + uuid.uuid4().hex[:12], "threadId": "t1", "internalDate": str(int(time.time() * 1000)),
           "payload": {"mimeType": "text/plain", "headers": [
               {"name": "From", "value": "Talento Empresa Piloto <talento@empresapiloto.cl>"},
               {"name": "To", "value": "valentina.prueba@example.com"},
               {"name": "Subject", "value": "Entrevista: Desarrollador/a Python Junior (piloto)"}],
               "body": {"data": base64.urlsafe_b64encode(body.encode()).decode().rstrip("=")}}}
    with SessionLocal() as db:
        message = email_sync.process(db, raw, email_sync.candidates(db))
        db.commit()
        check(message.state == "linked" and message.category == "interview", f"correo: {message.state} {message.category}")
        application = db.get(Application, STATE["application_id"])
        check(application.status == "interview", f"estado: {application.status}")
        events = db.query(ApplicationEvent).filter_by(application_id=application.id, source="email").count()
        check(events == 1, "falta el evento del historial")
    return "correo vinculado por el código de comprobante; Postulada -> Entrevista con evidencia"


@step("7. Política autónoma: aprueba y envía dentro de las reglas")
def _():
    status, overview = call("GET", "/api/autonomy")
    # El CV de prueba es de desarrollo: las ofertas restantes del piloto (datos, ML) quedan en «revisar»;
    # la política de prueba las acepta desde 60 puntos para ejercitar el envío autónomo.
    config = {**overview["policy"]["config"], "mode": "autonomous", "min_interval_minutes": 0, "hourly_limit": 10,
              "decisions": ["apta", "revisar"], "min_score": 60,
              "window": {"start": "00:00", "end": "23:59", "weekdays": [0, 1, 2, 3, 4, 5, 6]},
              "standing_consents": ["Acepto que Empresa Piloto trate mis datos personales solo para este proceso de selección."],
              "standard_answers": [{"question": "¿Cuál es tu pretensión de renta líquida mensual (CLP)?", "answer": ANSWERS["q_salary"]},
                                   {"question": "¿Cuál es tu disponibilidad para comenzar?", "answer": ANSWERS["q_availability"]},
                                   {"question": "¿Por qué te interesa este cargo?", "answer": ANSWERS["q_motivation"]},
                                   {"question": "¿Cuál es tu pretensión de renta?", "answer": ANSWERS["q_salary"]},
                                   {"question": "¿Por qué te interesa trabajar en {empresa}?",
                                    "answer": "Me interesa aportar en {empresa} con mi experiencia en datos y desarrollo."}]}
    status, _ = call("PUT", "/api/autonomy/policy", {"config": config})
    check(status == 409, "el modo autónomo debe exigir confirmación")
    status, policy = call("PUT", "/api/autonomy/policy", {"config": config, "confirm_autonomous": True, "note": "aceptación"})
    check(status == 200, f"política: {policy}")
    submitted = []
    for _ in range(3):
        status, run = call("POST", "/api/autonomy/run", timeout=180)
        if run.get("submitted"):
            submitted.append(run["submitted"])
    if not submitted:
        status, decisions = call("GET", "/api/autonomy/decisions?limit=20")
        detail = [(d["offer"]["title"][:30], d["outcome"], [r["detail"] for r in d["reasons"] if not r["ok"]]) for d in decisions]
        check(False, f"la política no envió nada: {detail}")
    status, item = call("GET", f"/api/submissions/{submitted[0]}")
    check(item["state"] in ("confirmed", "uncertain"), f"envío autónomo: {item['state']}")
    if item["state"] == "uncertain":
        status, item = call("POST", f"/api/submissions/{item['id']}/retry")
    check(item["state"] == "confirmed", f"tras conciliar: {item['state']}")
    status, decisions = call("GET", "/api/autonomy/decisions?outcome=allowed")
    check(decisions, "sin decisiones registradas")
    return f"{len(submitted)} envío(s) autónomo(s) confirmados; {len(decisions)} decisiones 'permitida' registradas"


@step("8. Parada de emergencia")
def _():
    call("POST", "/api/autonomy/pause", {"reason": "Prueba de aceptación"})
    try:
        status, run = call("POST", "/api/autonomy/run")
        check(run["status"] == "paused", f"la pasada debe detenerse: {run}")
        status, packages = call("GET", "/api/packages")
        status, refused = call("POST", "/api/submissions", {"package_id": packages[0]["id"], "confirm": True, "consents": ["consent_data"]})
        check(status in (409, 423), f"envío con parada activa: {status}")
    finally:
        call("POST", "/api/autonomy/resume")
    call("PUT", "/api/autonomy/policy", {"config": {"mode": "manual"}, "note": "fin de la aceptación"})
    return "pasadas y envíos bloqueados; reanudado y vuelto a modo manual"


@step("9. Métricas y reporte diario")
def _():
    status, metrics = call("GET", "/api/metrics?include_sandbox=true")
    funnel = {f["key"]: f["value"] for f in metrics["funnel"]}
    check(funnel["submitted"] >= 3 and funnel["advanced"] >= 1, f"embudo: {funnel}")
    status, preview = call("GET", "/api/reports/preview")
    check("Postulada → Entrevista" in preview["text"] or "Postulada → Entrevista" in preview["text"], "el reporte no muestra el cambio de estado")
    check("<script" not in preview["html"].lower(), "HTML del reporte inseguro")
    status, sent = call("POST", "/api/reports/send-now")
    check(sent["status"] == "failed" and "canal" in sent["error"], f"sin canal debe registrarse como fallido: {sent}")
    return f"embudo {funnel}; reporte generado y su intento registrado"


@step("10. Privacidad y auditoría")
def _():
    status, content = call("GET", "/api/privacy/export", raw=True)
    archive = zipfile.ZipFile(io.BytesIO(content))
    profile = json.loads(archive.read("perfil.json"))
    check(profile["perfil"][0]["full_name"] == "VALENTINA PRUEBA", "exportación incompleta")
    check(TOKEN not in content.decode("latin-1"), "la exportación contiene el token")
    status, retention = call("POST", "/api/privacy/retention/run")
    check(status == 200, "retención")
    status, audit = call("GET", "/api/audit?limit=200")
    items = audit if isinstance(audit, list) else audit.get("items", [])
    check(len(items) >= 20, f"auditoría: {len(items)} eventos")
    return f"exportación con {len(archive.namelist())} archivos; {len(items)} eventos de auditoría"


ok = all(r["ok"] for r in RESULTS)
print(json.dumps({"aceptacion": RESULTS, "ok": ok, "fecha": datetime.now(timezone.utc).isoformat(),
                  "extraccion_cv_segundos": STATE.get("extraction_seconds")}, ensure_ascii=False))
sys.exit(0 if ok else 1)
