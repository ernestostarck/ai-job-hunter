import hashlib
import secrets
import threading
import time

from fastapi import HTTPException, Request, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import settings

bearer_scheme = HTTPBearer(auto_error=False, scheme_name="Local API token")
MAX_API_REQUEST_BYTES = 11 * 1024 * 1024
SESSION_COOKIE = "aih_session"
SESSION_TTL_SECONDS = 8 * 60 * 60
SESSION_IDLE_SECONDS = 60 * 60
MAX_SESSIONS = 20
LOGIN_WINDOW_SECONDS = 5 * 60
LOGIN_MAX_FAILURES = 5

# Server-side sessions: an opaque random id in the cookie, only its hash kept in memory.
# Logout revokes immediately and an API restart invalidates every session.
_sessions: dict[str, dict[str, float]] = {}
_login_failures: list[float] = []
_lock = threading.Lock()


def session_origins() -> set[str]:
    """Origins allowed to send state-changing requests with the session cookie."""
    base = {"http://localhost:3000", "http://127.0.0.1:3000", "http://localhost:5173", "http://127.0.0.1:5173"}
    return base | set(settings.cors_origins)


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def create_browser_session() -> str:
    session_id = secrets.token_urlsafe(32)
    now = time.monotonic()
    with _lock:
        _purge(now)
        if len(_sessions) >= MAX_SESSIONS:  # drop the oldest
            del _sessions[min(_sessions, key=lambda key: _sessions[key]["created"])]
        _sessions[_hash(session_id)] = {"created": now, "seen": now}
    return session_id


def revoke_browser_session(value: str | None) -> None:
    if value:
        with _lock:
            _sessions.pop(_hash(value), None)


def is_valid_browser_session(value: str | None) -> bool:
    if not value or len(value) > 100:
        return False
    now = time.monotonic()
    with _lock:
        _purge(now)
        session = _sessions.get(_hash(value))
        if session is None:
            return False
        session["seen"] = now
        return True


def _purge(now: float) -> None:
    expired = [key for key, s in _sessions.items()
               if now - s["created"] > SESSION_TTL_SECONDS or now - s["seen"] > SESSION_IDLE_SECONDS]
    for key in expired:
        del _sessions[key]


def check_login_allowed() -> None:
    """At most LOGIN_MAX_FAILURES wrong tokens per LOGIN_WINDOW_SECONDS."""
    now = time.monotonic()
    with _lock:
        _login_failures[:] = [t for t in _login_failures if now - t < LOGIN_WINDOW_SECONDS]
        if len(_login_failures) >= LOGIN_MAX_FAILURES:
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                                detail="Demasiados intentos fallidos. Espera unos minutos.")


def record_login_failure() -> None:
    with _lock:
        _login_failures.append(time.monotonic())


def actor_of(request: Request) -> str:
    """Who made the request, for the audit log (never the credential itself)."""
    if request.headers.get("authorization", "").lower().startswith("bearer "):
        return "api_token"
    if request.cookies.get(SESSION_COOKIE):
        return "browser_session"
    return "anonymous"


class RequestSizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int = MAX_API_REQUEST_BYTES):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope.get("path", "").startswith("/api/"):
            await self.app(scope, receive, send)
            return
        content_length = next((value for name, value in scope.get("headers", []) if name.lower() == b"content-length"), None)
        if content_length:
            try:
                too_large = int(content_length) > self.max_bytes
            except ValueError:
                too_large = True
            if too_large:
                await self._reject(send)
                return

        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise RequestTooLarge
            return message

        try:
            await self.app(scope, limited_receive, send)
        except RequestTooLarge:
            await self._reject(send)

    async def _reject(self, send: Send) -> None:
        body = b'{"detail":"Request body too large"}'
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


class RequestTooLarge(Exception):
    pass


def require_api_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
) -> None:
    supplied = credentials.credentials if credentials and credentials.scheme.lower() == "bearer" else ""
    expected = settings.api_token.get_secret_value()
    if supplied and secrets.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
        return
    if is_valid_browser_session(request.cookies.get(SESSION_COOKIE)):
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.headers.get("origin") not in session_origins():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Origen no permitido para esta sesión")
        return
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Autenticación requerida",
        headers={"WWW-Authenticate": "Bearer"},
    )
