import hashlib
import os
import re
import secrets
from pathlib import Path

from fastapi import HTTPException, Request, Response
from filelock import FileLock, Timeout

from store import postgres_store

SESSIONS_DIR = Path("sessions")
SESSIONS_DIR.mkdir(exist_ok=True)
# Fixed lock stripes keep the number of lock files bounded and avoid unlink races.
LOCK_DIR = SESSIONS_DIR / ".locks"
LOCK_DIR.mkdir(exist_ok=True)
OWNER_COOKIE = "rpa_owner"


def owner_digest(request: Request) -> str:
    token = request.cookies.get(OWNER_COOKIE, "")
    return hashlib.sha256(token.encode()).hexdigest() if token else ""


def set_owner(request: Request, response: Response) -> str:
    digest = owner_digest(request)
    if digest:
        return digest
    token = secrets.token_urlsafe(32)
    response.set_cookie(
        OWNER_COOKIE, token, httponly=True, samesite="strict",
        secure=os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true",
        max_age=30 * 24 * 60 * 60,
    )
    return hashlib.sha256(token.encode()).hexdigest()


def session_lock(session_id: str) -> FileLock:
    if not re.fullmatch(r"[0-9a-f]{8}", session_id):
        raise HTTPException(404, "Session not found")
    return FileLock(LOCK_DIR / f"{session_id[:3]}.lock", timeout=2, thread_local=False)


def require_owner(session_id: str, request: Request):
    digest = owner_digest(request)
    if not digest or not postgres_store.owns_session(session_id, digest):
        raise HTTPException(404, "Session not found")


def owned_session(session_id: str, request: Request):
    require_owner(session_id, request)
    try:
        with session_lock(session_id):
            require_owner(session_id, request)
            session = postgres_store.get_session(session_id)
            if not session:
                raise HTTPException(404, "Session not found")
            if session["status"] == "deleting" and request.method != "DELETE":
                raise HTTPException(409, "Session deletion is pending.")
            yield
    except Timeout as exc:
        raise HTTPException(409, "Session is busy. Retry when its current operation finishes.") from exc
