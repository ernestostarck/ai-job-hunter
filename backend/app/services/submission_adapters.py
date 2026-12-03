"""Submission channels. Each one only talks to a platform that authorizes candidate submissions.

- PilotAdapter: HTTP client for the controlled pilot ATS (automated end-to-end flow).
- Every other offer uses the assisted channel (the person submits on the employer's hosted form and
  records the confirmation), handled in services/submissions.py; it has no network adapter.

Platform responses are untrusted: schemas are validated and bounded, labels are only displayed, and
nothing a platform returns can change rules, mappings or what is sent.
"""
from __future__ import annotations

import http.client
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field

MAX_RESPONSE_BYTES = 1_000_000
FIELD_TYPES = {"text", "textarea", "email", "tel", "url", "select", "checkbox", "file"}
NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
JOB_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


@dataclass
class SubmitOutcome:
    kind: str  # accepted | rejected | retryable | uncertain
    receipt: dict | None = None
    errors: list[str] = field(default_factory=list)
    retry_after: int | None = None


def _clean_text(value, limit: int) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(value or ""))[:limit]


def validate_schema(data) -> list[dict]:
    """Accept only a bounded, well-formed form description."""
    fields = data.get("fields") if isinstance(data, dict) else None
    if not isinstance(fields, list) or not 1 <= len(fields) <= 50:
        raise ValueError("Formulario inválido")
    clean, names = [], set()
    for item in fields:
        if not isinstance(item, dict) or not NAME_RE.match(str(item.get("name", ""))) or item.get("type") not in FIELD_TYPES:
            raise ValueError("Campo de formulario inválido")
        if item["name"] in names:
            raise ValueError("Campo de formulario duplicado")
        names.add(item["name"])
        entry = {"name": item["name"], "type": item["type"], "label": _clean_text(item.get("label") or item["name"], 300),
                 "required": bool(item.get("required")), "consent": bool(item.get("consent"))}
        if item["type"] == "file":
            entry["accept"] = [str(ext).lower()[:10] for ext in (item.get("accept") or [".pdf", ".docx"])][:5]
            entry["max_bytes"] = min(int(item.get("max_bytes") or 5_000_000), 10_000_000)
        elif item["type"] == "select":
            options = item.get("options") or []
            if not isinstance(options, list) or not 1 <= len(options) <= 50:
                raise ValueError("Opciones inválidas")
            entry["options"] = [_clean_text(option, 200) for option in options]
        else:
            entry["max_length"] = min(int(item.get("max_length") or 4000), 10_000)
        clean.append(entry)
    return clean


def _multipart(values: dict[str, str], files: list[tuple[str, str, str, bytes]]) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in values.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode() + value.encode() + b"\r\n")
    for name, filename, content_type, content in files:
        safe_name = re.sub(r'[^A-Za-z0-9._-]', "_", filename)
        header = (f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{safe_name}"\r\n'
                  f"Content-Type: {content_type}\r\n\r\n").encode()
        parts.append(header + content + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class PilotAdapter:
    channel = "pilot_ats"
    source = "pilot"

    def __init__(self, base_url: str, timeout: float = 10):
        parsed = urllib.parse.urlsplit(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("PILOT_ATS_URL inválida")
        self.base = base_url.rstrip("/")
        self.timeout = timeout

    def _request(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
        request = urllib.request.Request(self.base + path, data=body, method=method,
                                         headers={"Accept": "application/json", **(headers or {})})
        with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310 (configured internal host)
            return response.status, json.loads(response.read(MAX_RESPONSE_BYTES) or b"null")

    def jobs(self) -> list[dict]:
        _, data = self._request("GET", "/jobs")
        if not isinstance(data, list):
            raise ValueError("Respuesta inválida")
        return [job for job in data[:200] if isinstance(job, dict) and JOB_ID_RE.match(str(job.get("id", "")))]

    def form(self, job_id: str) -> list[dict]:
        if not JOB_ID_RE.match(job_id):
            raise ValueError("Identificador de aviso inválido")
        _, data = self._request("GET", f"/jobs/{urllib.parse.quote(job_id)}/form")
        return validate_schema(data)

    def submit(self, job_id: str, values: dict[str, str], files: list[tuple[str, str, str, bytes]], key: str) -> SubmitOutcome:
        body, content_type = _multipart(values, files)
        try:
            status, data = self._request("POST", f"/jobs/{urllib.parse.quote(job_id)}/applications", body,
                                         {"Content-Type": content_type, "Idempotency-Key": key})
            return SubmitOutcome("accepted", receipt=data if isinstance(data, dict) else None)
        except urllib.error.HTTPError as exc:
            detail = _error_detail(exc)
            if exc.code in (429, 502, 503, 504) or exc.code >= 500:
                retry_after = exc.headers.get("Retry-After")
                return SubmitOutcome("retryable", errors=[f"HTTP {exc.code}: {detail}"],
                                     retry_after=int(retry_after) if retry_after and retry_after.isdigit() else None)
            return SubmitOutcome("rejected", errors=[f"HTTP {exc.code}: {detail}"])
        except urllib.error.URLError as exc:
            # Refused/unresolvable: the request never reached the platform, so retrying is safe.
            if isinstance(exc.reason, (ConnectionRefusedError, socket.gaierror)):
                return SubmitOutcome("retryable", errors=[f"Sin conexión: {type(exc.reason).__name__}"])
            return SubmitOutcome("uncertain", errors=[f"Conexión interrumpida: {type(exc.reason).__name__}"])
        except (TimeoutError, socket.timeout, http.client.RemoteDisconnected, ConnectionResetError) as exc:
            return SubmitOutcome("uncertain", errors=[f"Sin respuesta tras enviar: {type(exc).__name__}"])

    def lookup(self, key: str) -> dict | None:
        """Ask the platform whether it already holds an application for this idempotency key."""
        try:
            _, data = self._request("GET", "/applications?" + urllib.parse.urlencode({"idempotency_key": key}))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise
        return data if isinstance(data, dict) else None

    def receipt(self, receipt_id: str) -> dict | None:
        if not JOB_ID_RE.match(receipt_id):
            return None
        try:
            _, data = self._request("GET", f"/applications/{urllib.parse.quote(receipt_id)}")
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            raise
        return data if isinstance(data, dict) else None


def _error_detail(exc: urllib.error.HTTPError) -> str:
    try:
        data = json.loads(exc.read(20_000) or b"{}")
    except (ValueError, OSError):
        return exc.reason or ""
    errors = data.get("errors") if isinstance(data, dict) else None
    if isinstance(errors, list):
        return "; ".join(_clean_text(e, 200) for e in errors[:20])
    return _clean_text(data.get("detail") if isinstance(data, dict) else "", 300)
