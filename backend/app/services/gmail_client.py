"""Gmail connector: OAuth 2.0 (authorization code + PKCE) with the read-only scope, and the Gmail REST API.

- Scope: gmail.readonly only. The connector can never send, modify or delete mail.
- The refresh token is encrypted at rest (AES-256-GCM) with a key kept in a Docker secret, so a database dump
  or backup alone does not grant mailbox access. Access tokens live only in memory.
- OAuth state values are single use, expire in 10 minutes and are bound to a PKCE verifier.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import secrets
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..core.config import settings

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
# Autorización aparte, solo para enviar el reporte diario a tu propia dirección (no puede leer ni modificar).
SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
SCOPES = {"read": SCOPE, "send": SEND_SCOPE}
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
TIMEOUT = 20
MAX_RESPONSE = 5_000_000
AAD = b"ai-job-hunter:gmail-refresh-token:v1"
STATE_TTL = 600


class GmailError(Exception):
    pass


class ReauthorizationRequired(GmailError):
    """Google rejected the refresh token (revoked, expired or password changed)."""


# G-B: clasificación explícita. Todas son GmailError, así que quien ya captura GmailError sigue funcionando igual.
class TransientGmailError(GmailError):
    """Timeout, conexión interrumpida, respuesta truncada, 429 o 5xx: se puede reintentar más tarde."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class AccessTokenExpired(GmailError):
    """401 de la API: el token de acceso venció o fue rechazado; se renueva con el refresh token y se reintenta."""


class PermanentGmailError(GmailError):
    """403 de permisos, 404 u otro 4xx: reintentar no lo arregla."""


TRANSIENT_HTTP = {429, 500, 502, 503, 504}
RATE_LIMIT_REASONS = {"rateLimitExceeded", "userRateLimitExceeded"}
# Errores de red de urllib/http.client/ssl (HTTPError, subclase de URLError, se clasifica antes por su código).
NETWORK_ERRORS = (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException, ssl.SSLError)


def retry_after(headers) -> float | None:
    """Segundos de Retry-After (número o fecha HTTP); None si no viene o no se entiende."""
    value = (headers.get("Retry-After") if headers is not None else None) or ""
    value = value.strip()
    if not value:
        return None
    if value.isdigit():
        return float(value)
    try:
        return max(0.0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


def _error_detail(exc: urllib.error.HTTPError) -> tuple[str, set[str]]:
    """(código de error OAuth, motivos de la API de Gmail) desde el cuerpo JSON de la respuesta de error."""
    try:
        body = json.loads(exc.read(10_000) or b"{}")
    except (ValueError, OSError):
        return "", set()
    error = body.get("error", "")
    if isinstance(error, dict):  # API de Gmail: {"error": {"code", "message", "errors": [{"reason"}]}}
        return "", {str(e.get("reason", "")) for e in error.get("errors") or [] if isinstance(e, dict)}
    return str(error), set()


def classify_http(exc: urllib.error.HTTPError, *, token_endpoint: bool = False) -> GmailError:
    """Convierte un error HTTP de Google en la excepción que corresponde (sin incluir tokens ni contenido)."""
    error, reasons = _error_detail(exc)
    code = exc.code
    if token_endpoint and error == "invalid_grant":
        return ReauthorizationRequired("Google rechazó la autorización; vuelve a conectar Gmail")
    if code in TRANSIENT_HTTP or (code == 403 and reasons & RATE_LIMIT_REASONS):
        return TransientGmailError(f"Google respondió HTTP {code}" + (" (límite de uso)" if code in (403, 429) else ""),
                                   retry_after(exc.headers))
    if token_endpoint:
        return PermanentGmailError(f"Google respondió HTTP {code} {error}".strip())
    if code == 401:
        return AccessTokenExpired("Token de acceso rechazado")
    if code == 403:
        return PermanentGmailError("Gmail respondió HTTP 403 (permisos insuficientes)")
    if code == 404:
        return PermanentGmailError("Gmail respondió HTTP 404 (el correo ya no existe)")
    return PermanentGmailError(f"Gmail respondió HTTP {code}")


def as_transient(exc: BaseException) -> TransientGmailError:
    """Error de red o respuesta inválida -> transitorio. Solo el tipo: el texto podría incluir URLs."""
    return TransientGmailError(f"Error de red o respuesta inválida ({type(exc).__name__})")


# ---------------------------------------------------------------- configuration and secrets

def client_config() -> dict | None:
    """OAuth client downloaded from Google Cloud (JSON with an "installed" or "web" section)."""
    path = settings.gmail_client_file
    try:
        raw = Path(path).read_text(encoding="utf-8").strip() if path else ""
    except OSError:
        return None
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    section = data.get("installed") or data.get("web") or data
    if not isinstance(section, dict) or not str(section.get("client_id", "")).endswith(".apps.googleusercontent.com") \
            or not section.get("client_secret"):
        return None
    return {"client_id": section["client_id"], "client_secret": section["client_secret"]}


def _key() -> bytes:
    try:
        key = bytes.fromhex(Path(settings.gmail_token_key_file).read_text(encoding="utf-8").strip())
    except (OSError, ValueError, TypeError) as exc:
        raise GmailError("Falta la clave de cifrado de Gmail (secrets/gmail_token_key.txt)") from exc
    if len(key) != 32:
        raise GmailError("La clave de cifrado de Gmail debe tener 32 bytes (64 caracteres hex)")
    return key


def configured() -> bool:
    try:
        _key()
    except GmailError:
        return False
    return client_config() is not None


def encrypt(token: str) -> str:
    nonce = secrets.token_bytes(12)
    return base64.b64encode(nonce + AESGCM(_key()).encrypt(nonce, token.encode(), AAD)).decode()


def decrypt(blob: str) -> str:
    data = base64.b64decode(blob)
    return AESGCM(_key()).decrypt(data[:12], data[12:], AAD).decode()


# ---------------------------------------------------------------- OAuth

_states: dict[str, dict] = {}
_states_lock = threading.Lock()


def authorization_url(return_to: str, purpose: str = "read") -> str:
    config = client_config()
    if config is None:
        raise GmailError("Gmail no está configurado: guarda el cliente OAuth en secrets/gmail_client.json")
    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(32)
    now = time.monotonic()
    with _states_lock:
        for key in [k for k, v in _states.items() if now - v["created"] > STATE_TTL]:
            del _states[key]
        if len(_states) >= 5:
            del _states[min(_states, key=lambda k: _states[k]["created"])]
        _states[state] = {"verifier": verifier, "created": now, "return_to": return_to, "purpose": purpose}
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": config["client_id"], "redirect_uri": settings.gmail_redirect_uri, "response_type": "code",
        "scope": SCOPES[purpose], "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })


def consume_state(state: str) -> dict | None:
    """Single use: a state can complete at most one authorization."""
    with _states_lock:
        entry = _states.pop(state, None)
    if entry is None or time.monotonic() - entry["created"] > STATE_TTL:
        return None
    return entry


def _post_form(url: str, data: dict) -> dict:
    request = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 (fixed Google host)
            return json.loads(response.read(MAX_RESPONSE) or b"{}")
    except urllib.error.HTTPError as exc:
        raise classify_http(exc, token_endpoint=True) from exc
    except NETWORK_ERRORS as exc:
        raise as_transient(exc) from exc
    except ValueError as exc:  # JSON truncado o inválido
        raise as_transient(exc) from exc


def exchange_code(code: str, verifier: str, purpose: str = "read") -> dict:
    config = client_config()
    if config is None:
        raise GmailError("Gmail no está configurado")
    tokens = _post_form(TOKEN_URL, {"code": code, "client_id": config["client_id"], "client_secret": config["client_secret"],
                                    "redirect_uri": settings.gmail_redirect_uri, "grant_type": "authorization_code",
                                    "code_verifier": verifier})
    granted = set(str(tokens.get("scope", "")).split())
    if SCOPES[purpose] not in granted:
        raise GmailError("No se concedió el permiso solicitado de Gmail")
    if purpose == "send" and SCOPE in granted or purpose == "read" and SEND_SCOPE in granted:
        raise GmailError("Google concedió permisos combinados; cada autorización debe tener un solo permiso")
    if not tokens.get("refresh_token"):
        raise GmailError("Google no entregó un refresh token; revoca el acceso en tu cuenta de Google y vuelve a conectar")
    return tokens


def refresh(refresh_token: str) -> tuple[str, float]:
    config = client_config()
    if config is None:
        raise GmailError("Gmail no está configurado")
    tokens = _post_form(TOKEN_URL, {"refresh_token": refresh_token, "client_id": config["client_id"],
                                    "client_secret": config["client_secret"], "grant_type": "refresh_token"})
    return tokens["access_token"], time.monotonic() + int(tokens.get("expires_in", 3600)) - 60


def revoke(token: str) -> None:
    try:
        _post_form(REVOKE_URL, {"token": token})
    except GmailError:
        pass  # already revoked or expired: the local copy is deleted anyway


# ---------------------------------------------------------------- Gmail API (read only)

def _get(path: str, access_token: str, params: dict | None = None) -> dict:
    url = API + path + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 (fixed Google host)
            return json.loads(response.read(MAX_RESPONSE) or b"{}")
    except urllib.error.HTTPError as exc:
        raise classify_http(exc) from exc
    except NETWORK_ERRORS as exc:
        raise as_transient(exc) from exc
    except ValueError as exc:  # JSON truncado o inválido
        raise as_transient(exc) from exc


def profile(access_token: str) -> dict:
    return _get("/profile", access_token)


def list_message_ids(access_token: str, query: str, limit: int) -> list[str]:
    ids, page = [], None
    while len(ids) < limit:
        params = {"q": query, "maxResults": min(100, limit - len(ids))}
        if page:
            params["pageToken"] = page
        data = _get("/messages", access_token, params)
        ids += [m["id"] for m in data.get("messages", []) if isinstance(m, dict) and str(m.get("id", "")).isalnum()]
        page = data.get("nextPageToken")
        if not page:
            break
    return ids


def get_message(access_token: str, message_id: str) -> dict:
    if not message_id.isalnum():
        raise GmailError("Identificador de mensaje inválido")
    return _get(f"/messages/{message_id}", access_token, {"format": "full"})


def send_raw(access_token: str, raw: bytes) -> dict:
    """users.messages.send (permiso gmail.send). Devuelve el id del mensaje enviado."""
    body = json.dumps({"raw": base64.urlsafe_b64encode(raw).decode()}).encode()
    request = urllib.request.Request(API + "/messages/send", data=body, method="POST",
                                     headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 (fixed Google host)
            return json.loads(response.read(MAX_RESPONSE) or b"{}")
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise ReauthorizationRequired("Token de envío rechazado") from exc
        raise GmailError(f"Gmail respondió HTTP {exc.code} al enviar") from exc
