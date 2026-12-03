import secrets

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from ..core.config import settings
from ..core.security import (SESSION_COOKIE, SESSION_TTL_SECONDS, check_login_allowed, create_browser_session,
                             is_valid_browser_session, record_login_failure, revoke_browser_session, session_origins)

router = APIRouter(prefix="/api/auth", tags=["authentication"])


class SessionLogin(BaseModel):
    token: str = Field(min_length=32, max_length=512)


@router.get("/session")
def get_session(request: Request):
    return {"authenticated": is_valid_browser_session(request.cookies.get(SESSION_COOKIE))}


@router.post("/session")
def login(data: SessionLogin, request: Request, response: Response):
    origin = request.headers.get("origin")
    if origin is not None and origin not in session_origins():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Origen no permitido")
    check_login_allowed()
    expected = settings.api_token.get_secret_value()
    if not secrets.compare_digest(data.token.encode("utf-8"), expected.encode("utf-8")):
        record_login_failure()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token incorrecto")
    revoke_browser_session(request.cookies.get(SESSION_COOKIE))
    response.set_cookie(
        key=SESSION_COOKIE,
        value=create_browser_session(),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=False,  # The application is bound to localhost over HTTP.
        samesite="strict",
        path="/api/",
    )
    response.headers["Cache-Control"] = "no-store"
    return {"authenticated": True}


@router.delete("/session")
def logout(request: Request, response: Response):
    revoke_browser_session(request.cookies.get(SESSION_COOKIE))
    response.delete_cookie(key=SESSION_COOKIE, path="/api/", httponly=True, samesite="strict")
    response.headers["Cache-Control"] = "no-store"
    return {"authenticated": False}
